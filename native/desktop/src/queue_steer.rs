use serde_json::Value;

use crate::queue::{QueueKind, QueueSnapshot, QueueStatus};
use crate::{RpcError, valid_display_text};

const MAX_QUEUE_ID_CHARS: usize = 200;
const MAX_TURN_ID_CHARS: usize = 128;
const MAX_QUEUE_INPUT_CHARS: usize = 100_000;

const QUEUE_STEER_UNSUPPORTED: &str = "当前内核不支持转为当前回合";
const QUEUE_STEER_REJECTED: &str = "转为当前回合被拒绝，请刷新队列后再试";
const QUEUE_STEER_UNCONFIRMED: &str = "转为当前回合结果未确认，请刷新队列后再试，不会自动重试";
pub(super) const QUEUE_STEER_SOURCE_UNAVAILABLE: &str =
    "队列消息不存在或状态未确认，请刷新队列后再试";
pub(super) const QUEUE_STEER_SOURCE_INELIGIBLE: &str =
    "这条消息当前不能转为当前回合，请刷新队列后再试";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueSteerTarget {
    pub(super) id: String,
    pub(super) expected_turn_id: Option<String>,
}

#[derive(Clone, PartialEq, Eq)]
pub(super) struct QueueSteerSource {
    pub(super) id: String,
    pub(super) kind: QueueKind,
    pub(super) status: QueueStatus,
    pub(super) input: String,
    pub(super) input_truncated: bool,
    pub(super) has_skill_ids: bool,
    pub(super) has_auto_compaction: bool,
}

impl std::fmt::Debug for QueueSteerSource {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("QueueSteerSource")
            .field("id", &self.id)
            .field("kind", &self.kind)
            .field("status", &self.status)
            .field("input", &"[redacted]")
            .field("input_truncated", &self.input_truncated)
            .field("has_skill_ids", &self.has_skill_ids)
            .field("has_auto_compaction", &self.has_auto_compaction)
            .finish()
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueSteerReceipt {
    pub(super) id: String,
    pub(super) expected_turn_id: String,
}

pub(super) fn queue_steer_params(thread_id: &str, queue_id: &str, expected_turn_id: &str) -> Value {
    serde_json::json!({
        "threadId": thread_id,
        "queueId": queue_id,
        "expectedTurnId": expected_turn_id
    })
}

pub(super) fn queue_steer_target_for(
    snapshot: &QueueSnapshot,
    queue_id: &str,
) -> Option<QueueSteerTarget> {
    snapshot
        .items
        .iter()
        .find(|item| {
            item.id == queue_id
                && item.kind == QueueKind::FollowUp
                && item.status == QueueStatus::Queued
        })
        .map(|item| QueueSteerTarget {
            id: item.id.clone(),
            expected_turn_id: None,
        })
}

pub(super) fn queue_steer_turn_valid(turn_id: &str) -> bool {
    !turn_id.trim().is_empty() && valid_display_text(turn_id, MAX_TURN_ID_CHARS, false)
}

pub(super) fn queue_steer_source_eligible(source: &QueueSteerSource) -> bool {
    source.kind == QueueKind::FollowUp
        && source.status == QueueStatus::Queued
        && !source.input_truncated
        && !source.has_skill_ids
        && !source.has_auto_compaction
}

pub(super) fn queue_steer_can_send(
    source: Option<&QueueSteerSource>,
    expected_turn_id: Option<&str>,
    running_turn_id: Option<&str>,
    live_queued_followup: bool,
) -> bool {
    live_queued_followup
        && expected_turn_id
            .filter(|expected| {
                queue_steer_turn_valid(expected) && running_turn_id == Some(*expected)
            })
            .is_some()
        && source.is_some_and(queue_steer_source_eligible)
}

fn is_queue_steer_rejection(code: Option<i64>) -> bool {
    matches!(code, Some(-32602 | -32003 | -32004 | -32005))
}

pub(super) fn queue_steer_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => QUEUE_STEER_UNSUPPORTED,
        code if is_queue_steer_rejection(code) => QUEUE_STEER_REJECTED,
        _ => QUEUE_STEER_UNCONFIRMED,
    }
}

pub(super) fn queue_steer_source_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => QUEUE_STEER_UNSUPPORTED,
        Some(-32602) => QUEUE_STEER_SOURCE_UNAVAILABLE,
        _ => QUEUE_STEER_SOURCE_UNAVAILABLE,
    }
}

pub(super) fn queue_steer_should_refresh(result: &Result<QueueSteerReceipt, RpcError>) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => is_queue_steer_rejection(error.code),
    }
}

pub(super) fn parse_queue_steer_source_response(
    response: &Value,
    expected_queue_id: &str,
) -> Result<QueueSteerSource, RpcError> {
    let item = response
        .get("queueItem")
        .filter(|value| value.is_object())
        .ok_or_else(|| RpcError::message("Harness queue/get 响应缺少队列项"))?;
    let id = item
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_QUEUE_ID_CHARS, false))
        .filter(|value| *value == expected_queue_id)
        .ok_or_else(|| RpcError::message("Harness queue/get 响应队列标识无效或不匹配"))?;
    let kind = match item.get("kind").and_then(Value::as_str) {
        Some("steering") => QueueKind::Steering,
        Some("followUp") => QueueKind::FollowUp,
        _ => return Err(RpcError::message("Harness queue/get 响应返回未知队列类型")),
    };
    let status = match item.get("status").and_then(Value::as_str) {
        Some("queued") => QueueStatus::Queued,
        Some("delivering") => QueueStatus::Delivering,
        Some("delivered") => QueueStatus::Delivered,
        Some("paused") => QueueStatus::Paused,
        Some("cancelled") => QueueStatus::Cancelled,
        _ => return Err(RpcError::message("Harness queue/get 响应返回未知队列状态")),
    };
    let input = item
        .get("input")
        .and_then(Value::as_str)
        .ok_or_else(|| RpcError::message("Harness queue/get 响应缺少队列正文"))?;
    if input.chars().count() > MAX_QUEUE_INPUT_CHARS {
        return Err(RpcError::message("Harness queue/get 响应正文超过上限"));
    }
    let input_truncated = match item.get("inputTruncated") {
        None => false,
        Some(Value::Bool(value)) => *value,
        Some(_) => return Err(RpcError::message("Harness queue/get 响应返回无效截断标记")),
    };
    let has_skill_ids = match item.get("skillIds") {
        None | Some(Value::Null) => false,
        Some(Value::Array(ids)) => {
            if ids.iter().any(|value| !value.is_string()) {
                return Err(RpcError::message("Harness queue/get 响应返回无效技能列表"));
            }
            !ids.is_empty()
        }
        Some(_) => return Err(RpcError::message("Harness queue/get 响应返回无效技能列表")),
    };
    let has_auto_compaction = match item.get("autoCompaction") {
        None | Some(Value::Null) => false,
        Some(Value::Object(_)) => true,
        Some(_) => {
            return Err(RpcError::message(
                "Harness queue/get 响应返回无效自动压缩设置",
            ));
        }
    };
    Ok(QueueSteerSource {
        id: id.to_owned(),
        kind,
        status,
        input: input.to_owned(),
        input_truncated,
        has_skill_ids,
        has_auto_compaction,
    })
}

pub(super) fn parse_queue_steer_response(
    response: &Value,
    expected_queue_id: &str,
    expected_turn_id: &str,
    expected_input: &str,
) -> Result<QueueSteerReceipt, RpcError> {
    let item = response
        .get("queueItem")
        .filter(|value| value.is_object())
        .ok_or_else(|| RpcError::message("Harness queue/steer 响应缺少队列项"))?;
    let id = item
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_QUEUE_ID_CHARS, false))
        .filter(|value| *value == expected_queue_id)
        .ok_or_else(|| RpcError::message("Harness queue/steer 响应队列标识无效或不匹配"))?;
    if item.get("kind").and_then(Value::as_str) != Some("steering") {
        return Err(RpcError::message(
            "Harness queue/steer 响应类型不是 steering",
        ));
    }
    if item.get("status").and_then(Value::as_str) != Some("queued") {
        return Err(RpcError::message("Harness queue/steer 响应状态不是排队中"));
    }
    let input = item
        .get("input")
        .and_then(Value::as_str)
        .ok_or_else(|| RpcError::message("Harness queue/steer 响应缺少队列正文"))?;
    if input != expected_input {
        return Err(RpcError::message("Harness queue/steer 响应队列正文不匹配"));
    }
    let turn_id = item
        .get("expectedTurnId")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_turn_id)
        .ok_or_else(|| RpcError::message("Harness queue/steer 响应预期回合标识不匹配"))?;
    Ok(QueueSteerReceipt {
        id: id.to_owned(),
        expected_turn_id: turn_id.to_owned(),
    })
}

pub(super) fn accepts_queue_steer(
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

    fn item(id: &str, status: QueueStatus) -> QueueItem {
        QueueItem {
            id: id.to_owned(),
            kind: QueueKind::FollowUp,
            status,
            input: "preview".to_owned(),
            input_truncated: false,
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

    fn source_response() -> Value {
        json!({"queueItem":{"id":"q1","kind":"followUp","status":"queued","input":"private body"}})
    }

    fn response(input: &str) -> Value {
        json!({"queueItem":{"id":"q1","kind":"steering","status":"queued","input":input,"expectedTurnId":"turn-1"}})
    }

    #[test]
    fn params_and_targets_are_queued_followups() {
        assert_eq!(
            queue_steer_params("t1", "q1", "turn-1"),
            json!({"threadId":"t1","queueId":"q1","expectedTurnId":"turn-1"})
        );
        let snapshot = snapshot(vec![
            item("q1", QueueStatus::Queued),
            item("q2", QueueStatus::Delivering),
        ]);
        let target = queue_steer_target_for(&snapshot, "q1").expect("queued");
        assert_eq!(target.id, "q1");
        assert!(target.expected_turn_id.is_none());
        assert!(queue_steer_target_for(&snapshot, "q2").is_none());
        let mut steering = snapshot.clone();
        steering.items[0].kind = QueueKind::Steering;
        assert!(queue_steer_target_for(&steering, "q1").is_none());
        assert!(queue_steer_turn_valid("turn-1"));
        assert!(!queue_steer_turn_valid(""));
        assert!(!queue_steer_turn_valid(&"t".repeat(129)));
        assert!(queue_steer_turn_valid(&"t".repeat(128)));
    }

    #[test]
    fn parses_source_and_redacts_body() {
        let source = parse_queue_steer_source_response(&source_response(), "q1").expect("valid");
        assert!(queue_steer_source_eligible(&source));
        assert!(!format!("{source:?}").contains("private body"));
        assert!(parse_queue_steer_source_response(&source_response(), "q2").is_err());
        for (field, value) in [("kind", json!("bogus")), ("status", json!("bogus"))] {
            let mut bad = source_response();
            bad["queueItem"][field] = value;
            assert!(parse_queue_steer_source_response(&bad, "q1").is_err());
        }
        let mut truncated = source_response();
        truncated["queueItem"]["inputTruncated"] = json!(true);
        assert!(!queue_steer_source_eligible(
            &parse_queue_steer_source_response(&truncated, "q1").expect("shape")
        ));
        let mut skills = source_response();
        skills["queueItem"]["skillIds"] = json!(["s1"]);
        assert!(!queue_steer_source_eligible(
            &parse_queue_steer_source_response(&skills, "q1").expect("shape")
        ));
        let mut empty_skills = source_response();
        empty_skills["queueItem"]["skillIds"] = json!([]);
        assert!(queue_steer_source_eligible(
            &parse_queue_steer_source_response(&empty_skills, "q1").expect("shape")
        ));
        let mut compaction = source_response();
        compaction["queueItem"]["autoCompaction"] = json!({});
        assert!(!queue_steer_source_eligible(
            &parse_queue_steer_source_response(&compaction, "q1").expect("shape")
        ));
        let mut steering = source_response();
        steering["queueItem"]["kind"] = json!("steering");
        assert!(!queue_steer_source_eligible(
            &parse_queue_steer_source_response(&steering, "q1").expect("shape")
        ));
        let mut delivering = source_response();
        delivering["queueItem"]["status"] = json!("delivering");
        assert!(!queue_steer_source_eligible(
            &parse_queue_steer_source_response(&delivering, "q1").expect("shape")
        ));
    }

    #[test]
    fn parses_receipt_and_discards_body() {
        let receipt =
            parse_queue_steer_response(&response("private body"), "q1", "turn-1", "private body")
                .expect("valid");
        assert_eq!(receipt.id, "q1");
        assert_eq!(receipt.expected_turn_id, "turn-1");
        assert!(!format!("{receipt:?}").contains("private body"));
        for (field, value) in [
            ("id", json!("q2")),
            ("kind", json!("followUp")),
            ("status", json!("delivering")),
            ("input", json!("other")),
            ("expectedTurnId", json!("turn-2")),
        ] {
            let mut bad = response("private body");
            bad["queueItem"][field] = value;
            assert!(
                parse_queue_steer_response(&bad, "q1", "turn-1", "private body").is_err(),
                "field {field}"
            );
        }
        assert!(parse_queue_steer_response(&json!({}), "q1", "turn-1", "private body").is_err());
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
            let text = queue_steer_error_text(&error);
            assert!(!text.contains("private"));
            assert!(!queue_steer_source_error_text(&error).contains("private"));
            assert_eq!(
                queue_steer_should_refresh(&Err(error)),
                matches!(code, Some(-32602 | -32003 | -32004 | -32005))
            );
        }
        assert!(queue_steer_should_refresh(&Ok(QueueSteerReceipt {
            id: "q1".into(),
            expected_turn_id: "turn-1".into(),
        })));
    }

    #[test]
    fn sending_requires_full_known_source_and_matching_running_turn() {
        let source = QueueSteerSource {
            id: "q1".into(),
            kind: QueueKind::FollowUp,
            status: QueueStatus::Queued,
            input: "private body".into(),
            input_truncated: false,
            has_skill_ids: false,
            has_auto_compaction: false,
        };
        assert!(queue_steer_can_send(
            Some(&source),
            Some("turn-1"),
            Some("turn-1"),
            true
        ));
        assert!(!queue_steer_can_send(
            Some(&source),
            Some("turn-1"),
            Some("turn-2"),
            true
        ));
        assert!(!queue_steer_can_send(
            Some(&source),
            Some("turn-1"),
            None,
            true
        ));
        assert!(!queue_steer_can_send(
            Some(&source),
            Some("turn-1"),
            Some("turn-1"),
            false
        ));
        assert!(!queue_steer_can_send(
            None,
            Some("turn-1"),
            Some("turn-1"),
            true
        ));
    }

    #[test]
    fn binds_generation_request_thread_and_queue_id() {
        assert!(accepts_queue_steer(
            2,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_steer(
            1,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_steer(
            2,
            2,
            6,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_steer(
            2,
            2,
            7,
            7,
            "t1",
            Some("t2"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_steer(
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
