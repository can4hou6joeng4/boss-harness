use serde_json::Value;

use crate::queue::{QueueKind, QueueSnapshot, QueueStatus};
use crate::{RpcError, valid_display_text};

const MAX_QUEUE_ID_CHARS: usize = 200;

const QUEUE_REMOVE_UNSUPPORTED: &str = "当前内核不支持撤回队列消息";
const QUEUE_REMOVE_REJECTED: &str = "撤回被拒绝，请刷新队列后再试";
const QUEUE_REMOVE_UNCONFIRMED: &str = "撤回结果未确认，请刷新队列后再试，不会自动重试";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueRemoval {
    pub(super) id: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueRemoveTarget {
    pub(super) id: String,
    pub(super) kind: QueueKind,
    pub(super) status: QueueStatus,
    pub(super) input: String,
    pub(super) input_truncated: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueFocusPending {
    pub(super) removed_id: String,
    pub(super) previous_order: Vec<String>,
}

pub(super) fn queue_remove_params(thread_id: &str, queue_id: &str) -> Value {
    serde_json::json!({"threadId": thread_id, "queueId": queue_id})
}

pub(super) fn queue_item_removable(status: QueueStatus) -> bool {
    matches!(status, QueueStatus::Queued | QueueStatus::Paused)
}

pub(super) fn removable_queue_order(snapshot: &QueueSnapshot) -> Vec<String> {
    snapshot
        .items
        .iter()
        .filter(|item| queue_item_removable(item.status))
        .map(|item| item.id.clone())
        .collect()
}

pub(super) fn queue_remove_target_for(
    snapshot: &QueueSnapshot,
    queue_id: &str,
) -> Option<QueueRemoveTarget> {
    snapshot
        .items
        .iter()
        .find(|item| item.id == queue_id && queue_item_removable(item.status))
        .map(|item| QueueRemoveTarget {
            id: item.id.clone(),
            kind: item.kind,
            status: item.status,
            input: item.input.clone(),
            input_truncated: item.input_truncated,
        })
}

pub(super) fn queue_remove_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => QUEUE_REMOVE_UNSUPPORTED,
        Some(-32602) => QUEUE_REMOVE_REJECTED,
        None => QUEUE_REMOVE_UNCONFIRMED,
        Some(_) => QUEUE_REMOVE_UNCONFIRMED,
    }
}

pub(super) fn queue_remove_should_refresh(result: &Result<QueueRemoval, RpcError>) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => error.code == Some(-32602),
    }
}

pub(super) fn parse_queue_remove_response(
    response: &Value,
    expected_queue_id: &str,
) -> Result<QueueRemoval, RpcError> {
    parse_queue_remove(response, expected_queue_id).map_err(RpcError::from)
}

fn parse_queue_remove(response: &Value, expected_queue_id: &str) -> Result<QueueRemoval, String> {
    let item = response
        .get("queueItem")
        .filter(|value| value.is_object())
        .ok_or_else(|| "Harness queue/remove 响应缺少队列项".to_owned())?;
    let id = item
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_QUEUE_ID_CHARS, false))
        .ok_or_else(|| "Harness queue/remove 响应返回无效队列标识".to_owned())?;
    if id != expected_queue_id {
        return Err("Harness queue/remove 响应队列标识不匹配".to_owned());
    }
    match item.get("kind").and_then(Value::as_str) {
        Some("steering" | "followUp") => {}
        _ => return Err("Harness queue/remove 响应返回未知队列类型".to_owned()),
    }
    if item.get("status").and_then(Value::as_str) != Some("cancelled") {
        return Err("Harness queue/remove 响应状态不是已撤回".to_owned());
    }
    if !item.get("input").is_some_and(Value::is_string) {
        return Err("Harness queue/remove 响应缺少队列正文".to_owned());
    }
    Ok(QueueRemoval { id: id.to_owned() })
}

pub(super) fn queue_focus_after_removal(
    previous: &[String],
    current: &[String],
    removed: &str,
) -> Option<String> {
    let candidates: Vec<&String> = current.iter().filter(|id| id.as_str() != removed).collect();
    if candidates.is_empty() {
        return None;
    }
    if let Some(index) = previous.iter().position(|id| id == removed) {
        for id in previous.iter().skip(index + 1) {
            if candidates.iter().any(|candidate| *candidate == id) {
                return Some(id.clone());
            }
        }
        for id in previous.iter().take(index).rev() {
            if candidates.iter().any(|candidate| *candidate == id) {
                return Some(id.clone());
            }
        }
    }
    candidates.first().map(|id| (*id).clone())
}

pub(super) fn accepts_queue_removal(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::queue::{QueueCounts, QueueItem};
    use serde_json::json;

    fn rpc_error(code: Option<i64>) -> RpcError {
        RpcError {
            message: "rpc error with private input".to_owned(),
            code,
            data: None,
        }
    }

    fn item(id: &str, status: QueueStatus) -> QueueItem {
        QueueItem {
            id: id.to_owned(),
            kind: QueueKind::FollowUp,
            status,
            input: format!("private input for {id}"),
            input_truncated: false,
        }
    }

    fn snapshot(items: Vec<QueueItem>) -> QueueSnapshot {
        let queued = items
            .iter()
            .filter(|item| item.status == QueueStatus::Queued)
            .count();
        let delivering = items
            .iter()
            .filter(|item| item.status == QueueStatus::Delivering)
            .count();
        let paused = items
            .iter()
            .filter(|item| item.status == QueueStatus::Paused)
            .count();
        QueueSnapshot {
            total_items: items.len(),
            active_items: queued + delivering + paused,
            counts: QueueCounts {
                queued,
                delivering,
                paused,
            },
            truncated: false,
            items,
        }
    }

    #[test]
    fn remove_params_carry_thread_and_queue_ids_only() {
        let params = queue_remove_params("thread-1", "queue-1");
        assert_eq!(
            params,
            json!({"threadId": "thread-1", "queueId": "queue-1"})
        );
    }

    #[test]
    fn parses_cancelled_removal_without_retaining_input() {
        let secret = "private secret message body";
        let response = json!({
            "queueItem": {
                "id": "queue-1",
                "kind": "followUp",
                "status": "cancelled",
                "input": secret,
                "inputTruncated": false,
                "extra": "ignored"
            }
        });
        let removal = parse_queue_remove_response(&response, "queue-1").expect("valid response");
        assert_eq!(removal.id, "queue-1");
        let rendered = format!("{removal:?}");
        assert!(!rendered.contains(secret));
        assert!(!rendered.contains("private"));
    }

    #[test]
    fn rejects_malformed_or_mismatched_removal_responses() {
        for response in [
            json!({}),
            json!({"queueItem": null}),
            json!({"queueItem": {"id": "q1", "kind": "followUp", "status": "queued", "input": "x"}}),
            json!({"queueItem": {"id": "q1", "kind": "followUp", "status": "delivered", "input": "x"}}),
            json!({"queueItem": {"id": "q1", "kind": "other", "status": "cancelled", "input": "x"}}),
            json!({"queueItem": {"id": "q1", "kind": "followUp", "status": "cancelled", "input": 1}}),
            json!({"queueItem": {"id": "q1", "kind": "followUp", "status": "cancelled"}}),
            json!({"queueItem": {"id": "", "kind": "followUp", "status": "cancelled", "input": "x"}}),
            json!({"queueItem": {"id": "q1\n", "kind": "followUp", "status": "cancelled", "input": "x"}}),
            json!({"queueItem": {"id": "q2", "kind": "followUp", "status": "cancelled", "input": "x"}}),
        ] {
            assert!(parse_queue_remove_response(&response, "q1").is_err());
        }
        assert!(parse_queue_remove_response(
            &json!({"queueItem": {"id": "x".repeat(201), "kind": "followUp", "status": "cancelled", "input": "x"}}),
            &"x".repeat(201),
        )
        .is_err());
        assert!(parse_queue_remove_response(
            &json!({"queueItem": {"id": "q1", "kind": "steering", "status": "cancelled", "input": "x", "inputTruncated": true}}),
            "q1",
        )
        .is_ok());
    }

    #[test]
    fn maps_remove_errors_to_fixed_text_without_echo() {
        assert_eq!(
            queue_remove_error_text(&rpc_error(Some(-32601))),
            "当前内核不支持撤回队列消息"
        );
        assert_eq!(
            queue_remove_error_text(&rpc_error(Some(-32602))),
            "撤回被拒绝，请刷新队列后再试"
        );
        assert_eq!(
            queue_remove_error_text(&rpc_error(Some(-32004))),
            "撤回结果未确认，请刷新队列后再试，不会自动重试"
        );
        assert_eq!(
            queue_remove_error_text(&rpc_error(None)),
            "撤回结果未确认，请刷新队列后再试，不会自动重试"
        );
        for code in [Some(-32601), Some(-32602), Some(-32004), None] {
            let text = queue_remove_error_text(&rpc_error(code));
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
        }
    }

    #[test]
    fn refreshes_only_after_success_or_explicit_rejection() {
        assert!(queue_remove_should_refresh(&Ok(QueueRemoval {
            id: "queue-1".to_owned()
        })));
        assert!(queue_remove_should_refresh(&Err(rpc_error(Some(-32602)))));
        assert!(!queue_remove_should_refresh(&Err(rpc_error(Some(-32601)))));
        assert!(!queue_remove_should_refresh(&Err(rpc_error(Some(-32004)))));
        assert!(!queue_remove_should_refresh(&Err(rpc_error(None))));
    }

    #[test]
    fn only_queued_and_paused_items_are_removable() {
        let snapshot = snapshot(vec![
            item("q1", QueueStatus::Queued),
            item("q2", QueueStatus::Delivering),
            item("q3", QueueStatus::Paused),
            item("q4", QueueStatus::Delivered),
            item("q5", QueueStatus::Cancelled),
        ]);
        assert_eq!(removable_queue_order(&snapshot), vec!["q1", "q3"]);
        let target = queue_remove_target_for(&snapshot, "q3").expect("paused removable");
        assert_eq!(target.id, "q3");
        assert_eq!(target.status, QueueStatus::Paused);
        assert!(target.input.contains("private input for q3"));
        assert!(queue_remove_target_for(&snapshot, "q2").is_none());
        assert!(queue_remove_target_for(&snapshot, "q4").is_none());
        assert!(queue_remove_target_for(&snapshot, "missing").is_none());
    }

    #[test]
    fn focus_moves_to_next_then_previous_removable_item() {
        let previous = vec![
            "a".to_owned(),
            "b".to_owned(),
            "c".to_owned(),
            "d".to_owned(),
        ];
        let current = vec!["a".to_owned(), "c".to_owned(), "d".to_owned()];
        assert_eq!(
            queue_focus_after_removal(&previous, &current, "b"),
            Some("c".to_owned())
        );
        let current = vec!["a".to_owned(), "b".to_owned(), "d".to_owned()];
        assert_eq!(
            queue_focus_after_removal(&previous, &current, "c"),
            Some("d".to_owned())
        );
        let current = vec!["a".to_owned(), "b".to_owned()];
        assert_eq!(
            queue_focus_after_removal(&previous, &current, "c"),
            Some("b".to_owned())
        );
        let current = vec!["x".to_owned(), "y".to_owned()];
        assert_eq!(
            queue_focus_after_removal(&previous, &current, "missing"),
            Some("x".to_owned())
        );
        assert_eq!(
            queue_focus_after_removal(&previous, &["a".to_owned()], "a"),
            None
        );
        assert_eq!(queue_focus_after_removal(&previous, &[], "a"), None);
    }

    #[test]
    fn removal_events_bind_generation_thread_and_request() {
        assert!(accepts_queue_removal(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1")
        ));
        assert!(!accepts_queue_removal(
            1,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1")
        ));
        assert!(!accepts_queue_removal(
            2,
            2,
            4,
            5,
            "thread-1",
            Some("thread-1")
        ));
        assert!(!accepts_queue_removal(2, 2, 5, 5, "thread-1", None));
        assert!(!accepts_queue_removal(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-2")
        ));
    }
}
