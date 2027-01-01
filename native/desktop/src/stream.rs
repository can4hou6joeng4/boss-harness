use std::collections::HashMap;

use serde_json::Value;

use crate::valid_display_text;

const MAX_STREAM_ITEM_CHARS: usize = 8_000;
const MAX_THREAD_STREAMS: usize = 4;
pub(super) const MAX_STREAM_EVENT_QUEUE: usize = 32;

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct StreamDelta {
    pub(super) thread_id: String,
    pub(super) item_id: String,
    pub(super) text: String,
    pub(super) completed: bool,
    pub(super) truncated: bool,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(super) struct StreamEntry {
    text: String,
    completed: bool,
    truncated: bool,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(super) struct ThreadStreams {
    entries: HashMap<String, StreamEntry>,
    order: Vec<String>,
}

impl ThreadStreams {
    pub(super) fn clear(&mut self) {
        self.entries.clear();
        self.order.clear();
    }

    pub(super) fn reset_for_turn_end(&mut self) {
        self.clear();
    }

    pub(super) fn apply_delta(&mut self, item_id: &str, delta: &str) -> Option<StreamDelta> {
        if item_id.is_empty() || delta.is_empty() {
            return None;
        }
        let entry = self.entries.entry(item_id.to_owned()).or_default();
        if entry.completed {
            return None;
        }
        if !self.order.iter().any(|existing| existing == item_id) {
            self.order.push(item_id.to_owned());
        }
        let remaining = MAX_STREAM_ITEM_CHARS.saturating_sub(entry.text.chars().count());
        if remaining == 0 {
            entry.truncated = true;
            return None;
        }
        let accepted: String = delta.chars().take(remaining).collect();
        let accepted_count = accepted.chars().count();
        entry.text.push_str(&accepted);
        if accepted_count < delta.chars().count() {
            entry.truncated = true;
        }
        Some(StreamDelta {
            thread_id: String::new(),
            item_id: item_id.to_owned(),
            text: accepted,
            completed: false,
            truncated: entry.truncated,
        })
    }

    pub(super) fn apply_completed(
        &mut self,
        item_id: &str,
        kind: Option<&str>,
        text: Option<&str>,
        text_omitted: bool,
    ) -> Option<StreamDelta> {
        if item_id.is_empty() || !matches!(kind, Some("agentMessage")) {
            return None;
        }
        let entry = self.entries.get_mut(item_id)?;
        if entry.completed {
            return None;
        }
        entry.completed = true;
        let final_text = if text_omitted {
            "内容省略".to_owned()
        } else if let Some(text) = text {
            text.to_owned()
        } else {
            entry.text.clone()
        };
        let truncated = entry.truncated || final_text.chars().count() > MAX_STREAM_ITEM_CHARS;
        entry.text = final_text.chars().take(MAX_STREAM_ITEM_CHARS).collect();
        Some(StreamDelta {
            thread_id: String::new(),
            item_id: item_id.to_owned(),
            text: final_text.chars().take(MAX_STREAM_ITEM_CHARS).collect(),
            completed: true,
            truncated,
        })
    }

    #[cfg(test)]
    fn snapshot(&self) -> Vec<StreamDelta> {
        self.order
            .iter()
            .filter_map(|item_id| {
                let entry = self.entries.get(item_id)?;
                Some(StreamDelta {
                    thread_id: String::new(),
                    item_id: item_id.clone(),
                    text: entry.text.chars().take(MAX_STREAM_ITEM_CHARS).collect(),
                    completed: entry.completed,
                    truncated: entry.truncated,
                })
            })
            .collect()
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(super) struct StreamState {
    threads: HashMap<String, ThreadStreams>,
    order: Vec<String>,
}

impl StreamState {
    #[cfg(test)]
    fn clear(&mut self) {
        self.threads.clear();
    }

    pub(super) fn remove_thread(&mut self, thread_id: &str) {
        self.threads.remove(thread_id);
        self.order.retain(|existing| existing != thread_id);
    }

    #[cfg(test)]
    fn snapshot_for(&self, thread_id: &str) -> Vec<StreamDelta> {
        self.threads
            .get(thread_id)
            .map(ThreadStreams::snapshot)
            .unwrap_or_default()
    }

    #[cfg(test)]
    fn is_empty_for(&self, thread_id: &str) -> bool {
        self.threads
            .get(thread_id)
            .map(|streams| streams.entries.is_empty())
            .unwrap_or(true)
    }

    pub(super) fn wants_reconcile(
        &self,
        watched_thread: Option<&str>,
        event_thread: &str,
        terminal: bool,
        completed: bool,
    ) -> bool {
        watched_thread == Some(event_thread) && (terminal || completed)
    }

    fn touch(&mut self, thread_id: &str) -> &mut ThreadStreams {
        if !self.threads.contains_key(thread_id) && self.threads.len() >= MAX_THREAD_STREAMS {
            while let Some(oldest) = self.order.first().cloned() {
                if self.threads.remove(&oldest).is_some() {
                    break;
                }
                self.order.remove(0);
            }
        }
        if !self.order.iter().any(|existing| existing == thread_id) {
            self.order.push(thread_id.to_owned());
        }
        self.threads.entry(thread_id.to_owned()).or_default()
    }

    pub(super) fn apply_notification(&mut self, frame: &Value) -> Option<StreamDelta> {
        if frame.get("jsonrpc").and_then(Value::as_str) != Some("2.0") || frame.get("id").is_some()
        {
            return None;
        }
        let method = frame.get("method").and_then(Value::as_str)?;
        let params = frame.get("params").and_then(Value::as_object)?;
        let thread_id = params
            .get("threadId")
            .and_then(Value::as_str)
            .filter(|value| valid_display_text(value, 200, false))?;
        let item_id = params
            .get("itemId")
            .and_then(Value::as_str)
            .filter(|value| valid_display_text(value, 200, false))?;
        match method {
            "agentMessage/delta" => {
                let delta = params.get("delta").and_then(Value::as_str)?;
                let streams = self.touch(thread_id);
                let mut event = streams.apply_delta(item_id, delta)?;
                event.thread_id = thread_id.to_owned();
                Some(event)
            }
            "item/completed" => {
                let kind = params.get("kind").and_then(Value::as_str);
                let text = params.get("text").and_then(Value::as_str);
                let text_omitted = params
                    .get("textOmitted")
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                let streams = self.touch(thread_id);
                let mut event = streams.apply_completed(item_id, kind, text, text_omitted)?;
                event.thread_id = thread_id.to_owned();
                Some(event)
            }
            _ => None,
        }
    }

    pub(super) fn reset_thread_for_turn_end(&mut self, thread_id: &str) {
        if let Some(streams) = self.threads.get_mut(thread_id) {
            streams.reset_for_turn_end();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn delta_frame(thread_id: &str, item_id: &str, delta: &str) -> Value {
        json!({"jsonrpc":"2.0","method":"agentMessage/delta","params":{"threadId":thread_id,"itemId":item_id,"delta":delta}})
    }

    fn completed_frame(thread_id: &str, item_id: &str, text: Option<&str>) -> Value {
        let mut params = serde_json::Map::new();
        params.insert("threadId".into(), json!(thread_id));
        params.insert("itemId".into(), json!(item_id));
        params.insert("kind".into(), json!("agentMessage"));
        if let Some(text) = text {
            params.insert("text".into(), json!(text));
        }
        json!({"jsonrpc":"2.0","method":"item/completed","params":params})
    }

    #[test]
    fn delta_accumulates_in_order_and_snapshots_keep_insertion_order() {
        let mut state = StreamState::default();
        assert!(
            state
                .apply_notification(&delta_frame("t1", "i1", "你"))
                .is_some()
        );
        assert!(
            state
                .apply_notification(&delta_frame("t1", "i1", "好"))
                .is_some()
        );
        assert!(
            state
                .apply_notification(&delta_frame("t1", "i2", "世"))
                .is_some()
        );
        let snapshot = state.snapshot_for("t1");
        assert_eq!(snapshot.len(), 2);
        assert_eq!(snapshot[0].item_id, "i1");
        assert_eq!(snapshot[0].text, "你好");
        assert_eq!(snapshot[1].item_id, "i2");
        assert!(!snapshot[0].completed);
    }

    #[test]
    fn multibyte_characters_split_across_deltas_stay_intact() {
        let mut state = StreamState::default();
        state.apply_notification(&delta_frame("t1", "i1", "🌟"));
        state.apply_notification(&delta_frame("t1", "i1", "✨"));
        let snapshot = state.snapshot_for("t1");
        assert_eq!(snapshot[0].text, "🌟✨");
    }

    #[test]
    fn malformed_ids_and_non_object_params_are_dropped() {
        let mut state = StreamState::default();
        assert!(state
            .apply_notification(&json!({"jsonrpc":"2.0","method":"agentMessage/delta","params":{"threadId":{},"itemId":"i1","delta":"x"}}))
            .is_none());
        assert!(state
            .apply_notification(&json!({"jsonrpc":"2.0","method":"agentMessage/delta","params":{"threadId":"","itemId":"i1","delta":"x"}}))
            .is_none());
        assert!(state
            .apply_notification(&json!({"jsonrpc":"2.0","method":"agentMessage/delta","params":{"threadId":"t1","itemId":"","delta":"x"}}))
            .is_none());
        assert!(
            state
                .apply_notification(
                    &json!({"jsonrpc":"2.0","method":"agentMessage/delta","params":"not-an-object"})
                )
                .is_none()
        );
        assert!(state
            .apply_notification(&json!({"jsonrpc":"2.0","id":1,"method":"agentMessage/delta","params":{"threadId":"t1","itemId":"i1","delta":"x"}}))
            .is_none());
        assert!(state.snapshot_for("t1").is_empty());
    }

    #[test]
    fn completed_replaces_draft_and_late_deltas_are_dropped() {
        let mut state = StreamState::default();
        state.apply_notification(&delta_frame("t1", "i1", "草稿"));
        let completed = state
            .apply_notification(&completed_frame("t1", "i1", Some("终稿")))
            .expect("completed produces event");
        assert!(completed.completed);
        assert_eq!(completed.text, "终稿");
        assert!(
            state
                .apply_notification(&delta_frame("t1", "i1", "迟到"))
                .is_none()
        );
        let snapshot = state.snapshot_for("t1");
        assert_eq!(snapshot[0].text, "终稿");
        assert!(snapshot[0].completed);
    }

    #[test]
    fn completed_without_text_falls_back_to_accumulated_draft() {
        let mut state = StreamState::default();
        state.apply_notification(&delta_frame("t1", "i1", "累积草稿"));
        let completed = state
            .apply_notification(&completed_frame("t1", "i1", None))
            .expect("completed without text produces event");
        assert_eq!(completed.text, "累积草稿");
        assert!(completed.completed);
    }

    #[test]
    fn completed_with_text_omitted_shows_placeholder() {
        let mut state = StreamState::default();
        state.apply_notification(&delta_frame("t1", "i1", "草稿"));
        let frame = json!({"jsonrpc":"2.0","method":"item/completed","params":{"threadId":"t1","itemId":"i1","kind":"agentMessage","textOmitted":true}});
        let completed = state
            .apply_notification(&frame)
            .expect("omitted completed produces event");
        assert_eq!(completed.text, "内容省略");
        assert!(completed.completed);
    }

    #[test]
    fn completed_for_unknown_or_non_agent_item_is_ignored() {
        let mut state = StreamState::default();
        assert!(
            state
                .apply_notification(&completed_frame("t1", "missing", Some("x")))
                .is_none()
        );
        let tool_frame = json!({"jsonrpc":"2.0","method":"item/completed","params":{"threadId":"t1","itemId":"i1","kind":"toolCall","text":"x"}});
        assert!(state.apply_notification(&tool_frame).is_none());
        assert!(state.snapshot_for("t1").is_empty());
    }

    #[test]
    fn draft_truncation_stops_appending_but_keeps_completion() {
        let mut state = StreamState::default();
        let long = "x".repeat(MAX_STREAM_ITEM_CHARS + 100);
        let first = state
            .apply_notification(&delta_frame("t1", "i1", &long))
            .expect("first delta produces event");
        assert!(first.truncated);
        assert_eq!(first.text.chars().count(), MAX_STREAM_ITEM_CHARS);
        assert!(
            state
                .apply_notification(&delta_frame("t1", "i1", "more"))
                .is_none()
        );
        let completed = state
            .apply_notification(&completed_frame("t1", "i1", None))
            .expect("completed still produced after truncation");
        assert!(completed.completed);
        assert!(completed.truncated);
    }

    #[test]
    fn reconcile_wanted_only_for_watched_thread_on_terminal_or_completed() {
        let state = StreamState::default();
        assert!(state.wants_reconcile(Some("t1"), "t1", true, false));
        assert!(state.wants_reconcile(Some("t1"), "t1", false, true));
        assert!(!state.wants_reconcile(Some("t1"), "t2", true, false));
        assert!(!state.wants_reconcile(Some("t1"), "t1", false, false));
        assert!(!state.wants_reconcile(None, "t1", true, false));
    }

    #[test]
    fn thread_stream_count_is_bounded_and_evicts_oldest() {
        let mut state = StreamState::default();
        for index in 0..=MAX_THREAD_STREAMS {
            state.apply_notification(&delta_frame(&format!("t{index}"), "i1", "x"));
        }
        assert_eq!(state.threads.len(), MAX_THREAD_STREAMS);
        assert!(
            state
                .threads
                .get("t0")
                .map(ThreadStreams::snapshot)
                .is_none_or(|snapshot| snapshot.is_empty())
        );
        assert!(
            !state
                .threads
                .get(&format!("t{MAX_THREAD_STREAMS}"))
                .map(ThreadStreams::snapshot)
                .is_none_or(|snapshot| snapshot.is_empty())
        );
    }

    #[test]
    fn turn_end_resets_only_the_target_thread() {
        let mut state = StreamState::default();
        state.apply_notification(&delta_frame("t1", "i1", "a"));
        state.apply_notification(&delta_frame("t2", "i2", "b"));
        state.reset_thread_for_turn_end("t1");
        assert!(state.is_empty_for("t1"));
        assert!(!state.is_empty_for("t2"));
    }

    #[test]
    fn clear_and_remove_thread_drop_state() {
        let mut state = StreamState::default();
        state.apply_notification(&delta_frame("t1", "i1", "a"));
        state.remove_thread("t1");
        assert!(state.is_empty_for("t1"));
        state.apply_notification(&delta_frame("t2", "i2", "b"));
        state.clear();
        assert!(state.threads.is_empty());
    }

    #[test]
    fn unrelated_methods_and_missing_fields_are_ignored() {
        let mut state = StreamState::default();
        assert!(state
            .apply_notification(&json!({"jsonrpc":"2.0","method":"turn/started","params":{"threadId":"t1","turnId":"r1"}}))
            .is_none());
        assert!(state
            .apply_notification(&json!({"jsonrpc":"2.0","method":"agentMessage/delta","params":{"threadId":"t1"}}))
            .is_none());
        assert!(state.snapshot_for("t1").is_empty());
    }
}
