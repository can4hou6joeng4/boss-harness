use serde_json::Value;

use crate::queue::{QueueKind, QueueSnapshot, QueueStatus, safe_queue_text_with_limit};
use crate::{RpcError, valid_display_text};

const MAX_QUEUE_ID_CHARS: usize = 200;
const MAX_QUEUE_INPUT_CHARS: usize = 100_000;

pub(super) const QUEUE_GET_UNSUPPORTED: &str = "当前内核不支持读取队列消息正文";
pub(super) const QUEUE_GET_REJECTED: &str = "队列消息不存在或已变更，请刷新队列后再试";
pub(super) const QUEUE_GET_UNCONFIRMED: &str = "读取结果未确认，请关闭后重试，不会自动重试";

#[derive(Clone, PartialEq, Eq)]
pub(super) struct QueueGetTarget {
    pub(super) id: String,
    pub(super) kind: QueueKind,
    pub(super) status: QueueStatus,
    pub(super) preview: String,
    pub(super) input_truncated: bool,
}

impl std::fmt::Debug for QueueGetTarget {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("QueueGetTarget")
            .field("id", &self.id)
            .field("kind", &self.kind)
            .field("status", &self.status)
            .field("preview", &"[redacted]")
            .field("input_truncated", &self.input_truncated)
            .finish()
    }
}

#[derive(Clone, PartialEq, Eq)]
pub(super) struct QueueItemDetail {
    pub(super) id: String,
    pub(super) kind: QueueKind,
    pub(super) status: QueueStatus,
    pub(super) input: String,
    pub(super) input_truncated: bool,
}

impl std::fmt::Debug for QueueItemDetail {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("QueueItemDetail")
            .field("id", &self.id)
            .field("kind", &self.kind)
            .field("status", &self.status)
            .field("input", &"[redacted]")
            .field("input_truncated", &self.input_truncated)
            .finish()
    }
}

pub(super) fn queue_get_params(thread_id: &str, queue_id: &str) -> Value {
    serde_json::json!({"threadId": thread_id, "queueId": queue_id})
}

pub(super) fn queue_get_target_for(
    snapshot: &QueueSnapshot,
    queue_id: &str,
) -> Option<QueueGetTarget> {
    snapshot
        .items
        .iter()
        .find(|item| item.id == queue_id && item.input_truncated)
        .map(|item| QueueGetTarget {
            id: item.id.clone(),
            kind: item.kind,
            status: item.status,
            preview: item.input.clone(),
            input_truncated: item.input_truncated,
        })
}

pub(super) fn queue_get_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => QUEUE_GET_UNSUPPORTED,
        Some(-32602) => QUEUE_GET_REJECTED,
        _ => QUEUE_GET_UNCONFIRMED,
    }
}

pub(super) fn parse_queue_get_response(
    response: &Value,
    expected_queue_id: &str,
) -> Result<QueueItemDetail, RpcError> {
    parse_queue_get(response, expected_queue_id).map_err(RpcError::from)
}

fn parse_queue_get(response: &Value, expected_queue_id: &str) -> Result<QueueItemDetail, String> {
    let item = response
        .get("queueItem")
        .filter(|value| value.is_object())
        .ok_or_else(|| "Harness queue/get 响应缺少队列项".to_owned())?;
    let id = item
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_QUEUE_ID_CHARS, false))
        .ok_or_else(|| "Harness queue/get 响应返回无效队列标识".to_owned())?;
    if id != expected_queue_id {
        return Err("Harness queue/get 响应队列标识不匹配".to_owned());
    }
    let kind = match item.get("kind").and_then(Value::as_str) {
        Some("steering") => QueueKind::Steering,
        Some("followUp") => QueueKind::FollowUp,
        _ => return Err("Harness queue/get 响应返回未知队列类型".to_owned()),
    };
    let status = match item.get("status").and_then(Value::as_str) {
        Some("queued") => QueueStatus::Queued,
        Some("delivering") => QueueStatus::Delivering,
        Some("delivered") => QueueStatus::Delivered,
        Some("paused") => QueueStatus::Paused,
        Some("cancelled") => QueueStatus::Cancelled,
        _ => return Err("Harness queue/get 响应返回未知队列状态".to_owned()),
    };
    let input = item
        .get("input")
        .and_then(Value::as_str)
        .ok_or_else(|| "Harness queue/get 响应缺少队列正文".to_owned())?;
    if input.chars().count() > MAX_QUEUE_INPUT_CHARS {
        return Err("Harness queue/get 响应正文超过上限".to_owned());
    }
    let input_truncated = match item.get("inputTruncated") {
        None => false,
        Some(Value::Bool(value)) => *value,
        Some(_) => return Err("Harness queue/get 响应返回无效截断标记".to_owned()),
    };
    Ok(QueueItemDetail {
        id: id.to_owned(),
        kind,
        status,
        input: safe_queue_text_with_limit(input, MAX_QUEUE_INPUT_CHARS),
        input_truncated,
    })
}

pub(super) fn accepts_queue_get(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_queue_id: &str,
    current_queue_id: Option<&str>,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && current_queue_id == Some(event_queue_id)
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

    fn item(id: &str, input: &str, input_truncated: bool) -> QueueItem {
        QueueItem {
            id: id.to_owned(),
            kind: QueueKind::FollowUp,
            status: QueueStatus::Queued,
            input: input.to_owned(),
            input_truncated,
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
    fn get_params_carry_thread_and_queue_ids_only() {
        assert_eq!(
            queue_get_params("thread-1", "queue-1"),
            json!({"threadId": "thread-1", "queueId": "queue-1"})
        );
    }

    #[test]
    fn parses_detail_and_redacts_input_in_debug() {
        let secret = "private secret message body\nline two";
        let response = json!({
            "queueItem": {
                "id": "queue-1",
                "kind": "steering",
                "status": "paused",
                "input": secret,
                "inputTruncated": true,
                "extra": "ignored"
            }
        });
        let detail = parse_queue_get_response(&response, "queue-1").expect("valid response");
        assert_eq!(detail.id, "queue-1");
        assert_eq!(detail.kind, QueueKind::Steering);
        assert_eq!(detail.status, QueueStatus::Paused);
        assert_eq!(detail.input, secret);
        assert!(detail.input_truncated);
        let rendered = format!("{detail:?}");
        assert!(!rendered.contains(secret));
        assert!(!rendered.contains("private"));
        assert!(rendered.contains("[redacted]"));
    }

    #[test]
    fn accepts_absent_truncation_flag_and_all_known_states() {
        for (kind, status) in [
            ("steering", "queued"),
            ("followUp", "delivering"),
            ("followUp", "delivered"),
            ("steering", "paused"),
            ("followUp", "cancelled"),
        ] {
            let response = json!({
                "queueItem": {
                    "id": "queue-1",
                    "kind": kind,
                    "status": status,
                    "input": "body"
                }
            });
            let detail = parse_queue_get_response(&response, "queue-1").expect("valid response");
            assert!(!detail.input_truncated);
            assert_eq!(detail.input, "body");
        }
    }

    #[test]
    fn rejects_malformed_or_mismatched_get_responses() {
        for response in [
            json!({}),
            json!({"queueItem": null}),
            json!({"queueItem": []}),
            json!({"queueItem": {"kind": "followUp", "status": "queued", "input": "x"}}),
            json!({"queueItem": {"id": "", "kind": "followUp", "status": "queued", "input": "x"}}),
            json!({"queueItem": {"id": "q1\n", "kind": "followUp", "status": "queued", "input": "x"}}),
            json!({"queueItem": {"id": "q2", "kind": "followUp", "status": "queued", "input": "x"}}),
            json!({"queueItem": {"id": "q1", "kind": "other", "status": "queued", "input": "x"}}),
            json!({"queueItem": {"id": "q1", "kind": "followUp", "status": "unknown", "input": "x"}}),
            json!({"queueItem": {"id": "q1", "kind": "followUp", "status": "queued", "input": 1}}),
            json!({"queueItem": {"id": "q1", "kind": "followUp", "status": "queued"}}),
            json!({"queueItem": {"id": "q1", "kind": "followUp", "status": "queued", "input": "x", "inputTruncated": "yes"}}),
            json!({"queueItem": {"id": "q1", "kind": "followUp", "status": "queued", "input": "x", "inputTruncated": null}}),
        ] {
            assert!(parse_queue_get_response(&response, "q1").is_err());
        }
        assert!(
            parse_queue_get_response(
                &json!({"queueItem": {"id": "x".repeat(201), "kind": "followUp", "status": "queued", "input": "x"}}),
                &"x".repeat(201),
            )
            .is_err()
        );
        let oversized = "x".repeat(MAX_QUEUE_INPUT_CHARS + 1);
        assert!(
            parse_queue_get_response(
                &json!({"queueItem": {"id": "q1", "kind": "followUp", "status": "queued", "input": oversized, "inputTruncated": true}}),
                "q1",
            )
            .is_err()
        );
    }

    #[test]
    fn maps_get_errors_to_fixed_text_without_echo() {
        assert_eq!(
            queue_get_error_text(&rpc_error(Some(-32601))),
            QUEUE_GET_UNSUPPORTED
        );
        assert_eq!(
            queue_get_error_text(&rpc_error(Some(-32602))),
            QUEUE_GET_REJECTED
        );
        assert_eq!(
            queue_get_error_text(&rpc_error(Some(-32004))),
            QUEUE_GET_UNCONFIRMED
        );
        assert_eq!(
            queue_get_error_text(&rpc_error(None)),
            QUEUE_GET_UNCONFIRMED
        );
        for code in [Some(-32601), Some(-32602), Some(-32004), None] {
            let text = queue_get_error_text(&rpc_error(code));
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
        }
    }

    #[test]
    fn only_truncated_items_get_view_targets() {
        let snapshot = snapshot(vec![
            item("q1", "short preview", false),
            item("q2", "truncated preview…", true),
        ]);
        let target = queue_get_target_for(&snapshot, "q2").expect("truncated target");
        assert_eq!(target.id, "q2");
        assert_eq!(target.kind, QueueKind::FollowUp);
        assert_eq!(target.status, QueueStatus::Queued);
        assert_eq!(target.preview, "truncated preview…");
        assert!(target.input_truncated);
        assert!(queue_get_target_for(&snapshot, "q1").is_none());
        assert!(queue_get_target_for(&snapshot, "missing").is_none());
    }

    #[test]
    fn target_debug_redacts_preview() {
        let snapshot = snapshot(vec![item("q1", "private preview", true)]);
        let target = queue_get_target_for(&snapshot, "q1").expect("truncated target");
        let rendered = format!("{target:?}");
        assert!(!rendered.contains("private preview"));
        assert!(rendered.contains("[redacted]"));
    }

    #[test]
    fn accepts_input_at_the_limit_and_empty_input() {
        for input in ["x".repeat(MAX_QUEUE_INPUT_CHARS), String::new()] {
            let response = json!({
                "queueItem": {
                    "id": "q1",
                    "kind": "followUp",
                    "status": "queued",
                    "input": input
                }
            });
            let detail = parse_queue_get_response(&response, "q1").expect("valid boundary input");
            assert_eq!(detail.input.chars().count(), input.chars().count());
        }
    }

    #[test]
    fn sanitizes_controls_and_bidi_but_preserves_newline_and_tab() {
        let input = format!("one{}two{}three\n\tfour", '\0', '\u{202e}');
        let response = json!({
            "queueItem": {
                "id": "q1",
                "kind": "followUp",
                "status": "queued",
                "input": input
            }
        });
        let detail = parse_queue_get_response(&response, "q1").expect("valid response");
        assert_eq!(detail.input, "onetwothree\n\tfour");
    }

    #[test]
    fn binds_generation_request_thread_and_queue_id() {
        assert!(accepts_queue_get(
            2,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_get(
            1,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_get(
            2,
            2,
            6,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_get(
            2,
            2,
            7,
            7,
            "t2",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_get(2, 2, 7, 7, "t1", None, "q1", Some("q1")));
        assert!(!accepts_queue_get(
            2,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "q2",
            Some("q1")
        ));
        assert!(!accepts_queue_get(2, 2, 7, 7, "t1", Some("t1"), "q1", None));
    }
}
