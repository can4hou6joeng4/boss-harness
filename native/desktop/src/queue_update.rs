use serde_json::Value;

use crate::queue::{QueueKind, QueueSnapshot, QueueStatus};
use crate::{RpcError, valid_display_text};

const MAX_QUEUE_ID_CHARS: usize = 200;
pub(super) const MAX_QUEUE_INPUT_CHARS: usize = 100_000;

const QUEUE_UPDATE_UNSUPPORTED: &str = "当前内核不支持编辑队列消息";
const QUEUE_UPDATE_REJECTED: &str = "编辑被拒绝，请刷新队列后再试";
const QUEUE_UPDATE_UNCONFIRMED: &str = "编辑结果未确认，请刷新队列后再试，不会自动重试";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueUpdateTarget {
    pub(super) id: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueUpdateReceipt {
    pub(super) id: String,
}

pub(super) fn queue_update_params(thread_id: &str, queue_id: &str, input: &str) -> Value {
    serde_json::json!({"threadId": thread_id, "queueId": queue_id, "input": input})
}

pub(super) fn queue_update_target_for(
    snapshot: &QueueSnapshot,
    queue_id: &str,
) -> Option<QueueUpdateTarget> {
    snapshot
        .items
        .iter()
        .find(|item| {
            item.id == queue_id
                && item.kind == QueueKind::FollowUp
                && item.status == QueueStatus::Queued
        })
        .map(|item| QueueUpdateTarget {
            id: item.id.clone(),
        })
}

fn is_queue_update_rejection(code: Option<i64>) -> bool {
    matches!(code, Some(-32602 | -32003 | -32005))
}

pub(super) fn queue_update_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => QUEUE_UPDATE_UNSUPPORTED,
        code if is_queue_update_rejection(code) => QUEUE_UPDATE_REJECTED,
        _ => QUEUE_UPDATE_UNCONFIRMED,
    }
}

pub(super) fn queue_update_should_refresh(result: &Result<QueueUpdateReceipt, RpcError>) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => is_queue_update_rejection(error.code),
    }
}

pub(super) fn parse_queue_update_response(
    response: &Value,
    expected_queue_id: &str,
    expected_input: &str,
) -> Result<QueueUpdateReceipt, RpcError> {
    let item = response
        .get("queueItem")
        .filter(|value| value.is_object())
        .ok_or_else(|| RpcError::message("Harness queue/update 响应缺少队列项"))?;
    let id = item
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_QUEUE_ID_CHARS, false))
        .filter(|value| *value == expected_queue_id)
        .ok_or_else(|| RpcError::message("Harness queue/update 响应队列标识无效或不匹配"))?;
    if item.get("kind").and_then(Value::as_str) != Some("followUp") {
        return Err(RpcError::message("Harness queue/update 响应返回非后续消息"));
    }
    if item.get("status").and_then(Value::as_str) != Some("queued") {
        return Err(RpcError::message("Harness queue/update 响应状态不是排队中"));
    }
    let input = item
        .get("input")
        .and_then(Value::as_str)
        .ok_or_else(|| RpcError::message("Harness queue/update 响应缺少队列正文"))?;
    if input != expected_input {
        return Err(RpcError::message("Harness queue/update 响应队列正文不匹配"));
    }
    Ok(QueueUpdateReceipt { id: id.to_owned() })
}

pub(super) fn accepts_queue_update(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_queue_id: &str,
    target_queue_id: Option<&str>,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && target_queue_id == Some(event_queue_id)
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

    fn item(id: &str, status: QueueStatus, input: &str, truncated: bool) -> QueueItem {
        QueueItem {
            id: id.to_owned(),
            kind: QueueKind::FollowUp,
            status,
            input: input.to_owned(),
            input_truncated: truncated,
        }
    }

    fn snapshot(items: Vec<QueueItem>) -> QueueSnapshot {
        QueueSnapshot {
            total_items: items.len(),
            active_items: items
                .iter()
                .filter(|item| item.status == QueueStatus::Queued)
                .count(),
            counts: QueueCounts {
                queued: items
                    .iter()
                    .filter(|item| item.status == QueueStatus::Queued)
                    .count(),
                delivering: 0,
                paused: 0,
            },
            truncated: false,
            items,
        }
    }

    fn response(input: &str) -> Value {
        json!({"queueItem":{"id":"queue-1","kind":"followUp","status":"queued","input":input}})
    }

    #[test]
    fn params_and_target_are_bounded_to_queued_followups() {
        assert_eq!(
            queue_update_params("t1", "q1", "body"),
            json!({"threadId":"t1","queueId":"q1","input":"body"})
        );
        let astral = "\u{1F600}";
        assert_eq!(astral.chars().count(), 1);
        assert_eq!("a".repeat(100_000).chars().count(), MAX_QUEUE_INPUT_CHARS);
        assert_eq!(
            format!("{}", "\u{1F600}".repeat(MAX_QUEUE_INPUT_CHARS))
                .chars()
                .count(),
            MAX_QUEUE_INPUT_CHARS
        );
        let snapshot = snapshot(vec![
            item("q1", QueueStatus::Queued, "body", false),
            item("q2", QueueStatus::Delivering, "body", false),
            item("q3", QueueStatus::Queued, "preview", true),
        ]);
        let target = queue_update_target_for(&snapshot, "q1").expect("queued item");
        assert_eq!(target.id, "q1");
        let truncated = queue_update_target_for(&snapshot, "q3").expect("preview still target");
        assert_eq!(truncated.id, "q3");
        let mut steering = snapshot.clone();
        steering.items[0].kind = QueueKind::Steering;
        assert!(queue_update_target_for(&steering, "q1").is_none());
        assert!(queue_update_target_for(&snapshot, "q2").is_none());
        assert!(queue_update_target_for(&snapshot, "missing").is_none());
        assert!(!format!("{target:?}").contains("body"));
    }

    #[test]
    fn parses_receipt_and_discards_private_body() {
        let receipt =
            parse_queue_update_response(&response("private text"), "queue-1", "private text")
                .expect("valid response");
        assert_eq!(receipt.id, "queue-1");
        assert!(!format!("{receipt:?}").contains("private text"));
        for (field, value) in [
            ("id", json!("queue-2")),
            ("kind", json!("steering")),
            ("status", json!("delivering")),
            ("input", json!("other")),
        ] {
            let mut malformed = response("private text");
            malformed["queueItem"][field] = value;
            assert!(parse_queue_update_response(&malformed, "queue-1", "private text").is_err());
        }
        assert!(parse_queue_update_response(&json!({}), "queue-1", "private text").is_err());
    }

    #[test]
    fn maps_errors_and_refreshes_only_known_rejections() {
        for code in [
            Some(-32601),
            Some(-32602),
            Some(-32003),
            Some(-32004),
            Some(-32005),
            None,
        ] {
            let error = rpc_error(code);
            let text = queue_update_error_text(&error);
            assert!(!text.contains("private"));
            assert_eq!(
                queue_update_should_refresh(&Err(error)),
                matches!(code, Some(-32602 | -32003 | -32005))
            );
        }
        assert!(queue_update_should_refresh(&Ok(QueueUpdateReceipt {
            id: "q1".into()
        })));
    }

    #[test]
    fn binds_generation_request_thread_and_queue_id() {
        assert!(accepts_queue_update(
            2,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_update(
            1,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_update(
            2,
            2,
            6,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_update(
            2,
            2,
            7,
            7,
            "t1",
            Some("t2"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_update(
            2,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q2")
        ));
    }
}
