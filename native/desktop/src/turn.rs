use std::collections::{HashMap, VecDeque};

use serde_json::Value;

use crate::valid_display_text;

const TURN_EVENT_QUEUE_CAPACITY: usize = 32;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum TurnStatus {
    Running,
    Completed,
    Interrupted,
    Blocked,
    Error,
}

impl TurnStatus {
    pub(super) fn label(self) -> &'static str {
        match self {
            Self::Running => "运行中",
            Self::Completed => "已完成",
            Self::Interrupted => "已中断",
            Self::Blocked => "已阻塞",
            Self::Error => "异常",
        }
    }

    fn is_terminal(self) -> bool {
        !matches!(self, Self::Running)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct TurnStatusEvent {
    pub(super) thread_id: String,
    turn_id: String,
    pub(super) status: TurnStatus,
    coalesced_start: bool,
}

impl TurnStatusEvent {
    fn can_start_turn(&self, previous: Option<TurnStatus>) -> bool {
        self.status == TurnStatus::Running
            || self.coalesced_start
            || (self.status == TurnStatus::Error && previous.is_none_or(TurnStatus::is_terminal))
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct TurnState {
    turn_id: String,
    pub(super) status: TurnStatus,
}

impl TurnState {
    pub(super) fn turn_id(&self) -> &str {
        &self.turn_id
    }
}

pub(super) fn parse_turn_status_notification(frame: &Value) -> Option<TurnStatusEvent> {
    if frame.get("jsonrpc").and_then(Value::as_str) != Some("2.0") || frame.get("id").is_some() {
        return None;
    }
    let method = match frame.get("method").and_then(Value::as_str) {
        Some(method)
            if matches!(
                method,
                "turn/started" | "turn/completed" | "thread/updated" | "session/error"
            ) =>
        {
            method
        }
        _ => return None,
    };
    let params = match frame.get("params").and_then(Value::as_object) {
        Some(params) => params,
        None => return None,
    };
    let thread_id = params
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, 200, false))?;
    let turn_id = params
        .get("turnId")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, 200, false))?;
    let status = match method {
        "turn/started" => TurnStatus::Running,
        "session/error" => TurnStatus::Error,
        "turn/completed" | "thread/updated" => match params.get("status").and_then(Value::as_str) {
            Some("completed") => TurnStatus::Completed,
            Some("interrupted") => TurnStatus::Interrupted,
            Some("blocked") => TurnStatus::Blocked,
            Some("error") => TurnStatus::Error,
            _ => return None,
        },
        _ => unreachable!(),
    };
    Some(TurnStatusEvent {
        thread_id: thread_id.to_owned(),
        turn_id: turn_id.to_owned(),
        status,
        coalesced_start: false,
    })
}

pub(super) fn apply_turn_status(states: &mut HashMap<String, TurnState>, event: TurnStatusEvent) {
    match states.get_mut(&event.thread_id) {
        Some(current) if current.turn_id == event.turn_id => {
            if !current.status.is_terminal() {
                current.status = event.status;
            }
        }
        Some(current) if event.can_start_turn(Some(current.status)) => {
            *current = TurnState {
                turn_id: event.turn_id,
                status: event.status,
            };
        }
        Some(_) => {}
        None => {
            states.insert(
                event.thread_id,
                TurnState {
                    turn_id: event.turn_id,
                    status: event.status,
                },
            );
        }
    }
}

pub(super) fn accepts_turn_event_where(
    event_generation: u64,
    current_generation: u64,
    known_thread: impl FnOnce(&str) -> bool,
    current: Option<&TurnState>,
    event: &TurnStatusEvent,
) -> bool {
    if event_generation != current_generation || !known_thread(&event.thread_id) {
        return false;
    }
    current.is_some_and(|state| state.turn_id == event.turn_id)
        || event.can_start_turn(current.map(|state| state.status))
}

#[cfg(test)]
pub(super) fn accepts_turn_event(
    event_generation: u64,
    current_generation: u64,
    threads: &[crate::ThreadRow],
    current: Option<&TurnState>,
    event: &TurnStatusEvent,
) -> bool {
    accepts_turn_event_where(
        event_generation,
        current_generation,
        |thread_id| threads.iter().any(|thread| thread.id == thread_id),
        current,
        event,
    )
}

pub(super) fn enqueue_turn_event(events: &mut VecDeque<TurnStatusEvent>, event: TurnStatusEvent) {
    if let Some(index) = events
        .iter()
        .position(|queued| queued.thread_id == event.thread_id)
    {
        let current = &mut events[index];
        if current.turn_id == event.turn_id {
            if current.status == TurnStatus::Running && event.status.is_terminal() {
                current.status = event.status;
                current.coalesced_start = true;
            }
            return;
        }
        if !event.can_start_turn(Some(current.status)) {
            return;
        }
        events.remove(index);
    }
    if events.len() == TURN_EVENT_QUEUE_CAPACITY {
        events.pop_front();
    }
    events.push_back(event);
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ThreadRow;
    use serde_json::json;

    #[test]
    fn turn_status_parser_validates_shape_and_whitelists_status() {
        let started = parse_turn_status_notification(&json!({
            "jsonrpc":"2.0", "method":"turn/started",
            "params":{"threadId":"thread-1","turnId":"turn-1"}
        }))
        .expect("event");
        assert_eq!(started.status, TurnStatus::Running);
        let completed = parse_turn_status_notification(&json!({
            "jsonrpc":"2.0", "method":"turn/completed",
            "params":{"threadId":"thread-1","turnId":"turn-1","status":"completed"}
        }))
        .expect("event");
        assert_eq!(completed.status, TurnStatus::Completed);
        let session_error = parse_turn_status_notification(&json!({
            "jsonrpc":"2.0", "method":"session/error",
            "params":{"threadId":"thread-1","turnId":"turn-failed","message":"private raw detail","code":"INTERNAL"}
        })).expect("session error projection");
        assert_eq!(session_error.status, TurnStatus::Error);
        assert_eq!(session_error.thread_id, "thread-1");
        assert_eq!(session_error.turn_id, "turn-failed");
        assert!(parse_turn_status_notification(&json!({
            "method":"turn/completed", "params":{"threadId":"thread-1","turnId":"turn-1","status":"unknown"}
        })).is_none());
        assert!(
            parse_turn_status_notification(&json!({
                "method":"turn/started", "params":{"threadId":"thread\n1","turnId":"turn-1"}
            }))
            .is_none()
        );
        assert!(
            parse_turn_status_notification(&json!({
                "jsonrpc":"2.0", "id":7, "method":"turn/started",
                "params":{"threadId":"thread-1","turnId":"turn-1"}
            }))
            .is_none()
        );
        assert!(
            parse_turn_status_notification(&json!({
                "jsonrpc":"2.0", "method":"unknown/notification", "params":[1,2]
            }))
            .is_none()
        );
        assert!(
            parse_turn_status_notification(&json!({
                "jsonrpc":"2.0", "method":"turn/completed", "params":{"threadId":"thread-1"}
            }))
            .is_none()
        );
    }

    #[test]
    fn terminal_turn_state_ignores_late_running_for_same_turn() {
        let mut states = HashMap::new();
        let event = TurnStatusEvent {
            thread_id: "thread-1".into(),
            turn_id: "turn-1".into(),
            status: TurnStatus::Completed,
            coalesced_start: false,
        };
        apply_turn_status(&mut states, event.clone());
        apply_turn_status(
            &mut states,
            TurnStatusEvent {
                status: TurnStatus::Running,
                ..event.clone()
            },
        );
        assert_eq!(states["thread-1"].status, TurnStatus::Completed);
        apply_turn_status(
            &mut states,
            TurnStatusEvent {
                thread_id: "thread-1".into(),
                turn_id: "turn-1".into(),
                status: TurnStatus::Error,
                coalesced_start: false,
            },
        );
        assert_eq!(states["thread-1"].status, TurnStatus::Completed);
        apply_turn_status(
            &mut states,
            TurnStatusEvent {
                status: TurnStatus::Error,
                ..event.clone()
            },
        );
        assert_eq!(states["thread-1"].status, TurnStatus::Completed);
        apply_turn_status(
            &mut states,
            TurnStatusEvent {
                thread_id: "thread-1".into(),
                turn_id: "turn-2".into(),
                status: TurnStatus::Error,
                coalesced_start: false,
            },
        );
        assert_eq!(states["thread-1"].turn_id, "turn-2");
        assert_eq!(states["thread-1"].status, TurnStatus::Error);
        apply_turn_status(
            &mut states,
            TurnStatusEvent {
                thread_id: "thread-1".into(),
                turn_id: "turn-2".into(),
                status: TurnStatus::Running,
                coalesced_start: false,
            },
        );
        assert_eq!(states["thread-1"].turn_id, "turn-2");
        assert_eq!(states["thread-1"].status, TurnStatus::Error);
    }

    #[test]
    fn turn_event_requires_current_generation_and_known_thread() {
        let threads = vec![ThreadRow {
            id: "thread-1".into(),
            title: "title".into(),
        }];
        let event = TurnStatusEvent {
            thread_id: "thread-1".into(),
            turn_id: "turn-1".into(),
            status: TurnStatus::Running,
            coalesced_start: false,
        };
        let current = None;
        assert!(accepts_turn_event(4, 4, &threads, current, &event));
        let current_generation = 4;
        assert!(!accepts_turn_event(
            3,
            current_generation,
            &threads,
            current,
            &event
        ));
        let unknown_thread = TurnStatusEvent {
            thread_id: "thread-2".into(),
            ..event
        };
        assert!(!accepts_turn_event(
            4,
            4,
            &threads,
            current,
            &unknown_thread
        ));
        let active = TurnState {
            turn_id: "turn-2".into(),
            status: TurnStatus::Running,
        };
        assert!(!accepts_turn_event(
            4,
            4,
            &threads,
            Some(&active),
            &TurnStatusEvent {
                thread_id: "thread-1".into(),
                turn_id: "turn-1".into(),
                status: TurnStatus::Error,
                coalesced_start: false,
            }
        ));
        assert!(!accepts_turn_event(
            4,
            4,
            &threads,
            Some(&active),
            &TurnStatusEvent {
                thread_id: "thread-1".into(),
                turn_id: "turn-3".into(),
                status: TurnStatus::Completed,
                coalesced_start: false,
            }
        ));
        assert!(accepts_turn_event(
            4,
            4,
            &threads,
            Some(&TurnState {
                turn_id: "turn-1".into(),
                status: TurnStatus::Completed,
            }),
            &TurnStatusEvent {
                thread_id: "thread-1".into(),
                turn_id: "turn-2".into(),
                status: TurnStatus::Error,
                coalesced_start: false,
            }
        ));
    }

    #[test]
    fn terminal_error_can_create_state_without_started_notification() {
        let mut states = HashMap::new();
        apply_turn_status(
            &mut states,
            TurnStatusEvent {
                thread_id: "thread-1".into(),
                turn_id: "turn-start-failed".into(),
                status: TurnStatus::Error,
                coalesced_start: false,
            },
        );
        assert_eq!(states["thread-1"].status, TurnStatus::Error);
    }

    #[test]
    fn turn_event_queue_coalesces_status_and_keeps_latest_turn() {
        let mut events = VecDeque::new();
        enqueue_turn_event(
            &mut events,
            TurnStatusEvent {
                thread_id: "thread-1".into(),
                turn_id: "turn-1".into(),
                status: TurnStatus::Running,
                coalesced_start: false,
            },
        );
        enqueue_turn_event(
            &mut events,
            TurnStatusEvent {
                thread_id: "thread-1".into(),
                turn_id: "turn-1".into(),
                status: TurnStatus::Completed,
                coalesced_start: false,
            },
        );
        enqueue_turn_event(
            &mut events,
            TurnStatusEvent {
                thread_id: "thread-1".into(),
                turn_id: "turn-2".into(),
                status: TurnStatus::Running,
                coalesced_start: false,
            },
        );
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].turn_id, "turn-2");
        assert_eq!(events[0].status, TurnStatus::Running);
    }
}
