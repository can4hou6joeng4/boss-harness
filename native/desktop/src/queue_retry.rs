use serde_json::Value;

use crate::queue::{QueueKind, QueueSnapshot, QueueStatus};
use crate::{RpcError, valid_display_text};

const MAX_QUEUE_ID_CHARS: usize = 200;
const MAX_CLIENT_MESSAGE_ID_CHARS: usize = 128;
const MAX_QUEUE_INPUT_CHARS: usize = 100_000;
const MAX_SKILL_IDS: usize = 10;

const QUEUE_RETRY_UNSUPPORTED: &str = "当前内核不支持重试暂停消息";
const QUEUE_RETRY_REJECTED: &str = "重试被拒绝，请刷新队列后再试";
const QUEUE_RETRY_UNCONFIRMED: &str = "重试结果未确认，请刷新队列核对，不会自动重试";
pub(super) const QUEUE_RETRY_SOURCE_UNAVAILABLE: &str =
    "队列消息不存在或状态未确认，请刷新队列后再试";
pub(super) const QUEUE_RETRY_SOURCE_INELIGIBLE: &str = "这条暂停消息当前不能重试，请刷新队列后再试";
pub(super) const QUEUE_RETRY_ADD_DUPLICATE_ID: &str =
    "新条目复用了原暂停消息的标识，未撤回原消息，请刷新队列核对";
pub(super) const QUEUE_RETRY_PARTIAL_REJECTED: &str =
    "新条目已入队，原暂停消息撤回被拒绝，请刷新队列核对";
pub(super) const QUEUE_RETRY_PARTIAL_UNCONFIRMED: &str =
    "新条目已入队，原暂停消息撤回结果未确认，请刷新队列核对，不会自动重试";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueRetryTarget {
    pub(super) id: String,
}

#[derive(Clone, PartialEq)]
pub(super) struct QueueRetrySource {
    pub(super) id: String,
    pub(super) input: String,
    pub(super) input_truncated: bool,
    pub(super) failure_code: Option<String>,
    pub(super) paused_reason: Option<String>,
    pub(super) input_persisted: Option<bool>,
    pub(super) deduplicated: Option<bool>,
    pub(super) client_user_message_id: Option<String>,
    pub(super) skill_ids: Vec<String>,
    pub(super) auto_compaction: Option<Value>,
}

impl std::fmt::Debug for QueueRetrySource {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("QueueRetrySource")
            .field("id", &self.id)
            .field("input", &"[redacted]")
            .field("input_truncated", &self.input_truncated)
            .field("failure_code", &self.failure_code)
            .field("paused_reason", &self.paused_reason)
            .field("input_persisted", &self.input_persisted)
            .field("deduplicated", &self.deduplicated)
            .field("client_user_message_id", &self.client_user_message_id)
            .field("skill_ids", &self.skill_ids)
            .field("auto_compaction", &self.auto_compaction.is_some())
            .finish()
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueRetryAddition {
    pub(super) id: String,
    pub(super) deduplicated: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) enum QueueRetryOutcome {
    Retried,
    DuplicateId,
    PartialRejected,
    PartialUnconfirmed,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueRetryResult {
    pub(super) addition_id: String,
    pub(super) deduplicated: bool,
    pub(super) outcome: QueueRetryOutcome,
}

pub(super) fn queue_retry_target_for(
    snapshot: &QueueSnapshot,
    queue_id: &str,
) -> Option<QueueRetryTarget> {
    snapshot
        .items
        .iter()
        .find(|item| {
            item.id == queue_id
                && item.kind == QueueKind::FollowUp
                && item.status == QueueStatus::Paused
        })
        .map(|item| QueueRetryTarget {
            id: item.id.clone(),
        })
}

pub(super) fn queue_retry_source_eligible(source: &QueueRetrySource) -> bool {
    if source.id.is_empty()
        || source.input_truncated
        || source.input.trim().is_empty()
        || source.input.chars().count() > MAX_QUEUE_INPUT_CHARS
        || source.deduplicated == Some(true)
    {
        return false;
    }
    match source.failure_code.as_deref() {
        Some("TURN_START_FAILED") => {
            return source.input_persisted == Some(false);
        }
        Some(_) => return false,
        None => {}
    }
    matches!(
        source.paused_reason.as_deref(),
        Some("COMPACTION_FAILED" | "THREAD_ARCHIVED" | "TURN_NOT_COMPLETED")
    ) && source.input_persisted != Some(true)
}

pub(super) fn queue_retry_add_params(
    thread_id: &str,
    input: &str,
    client_user_message_id: &str,
    skill_ids: &[String],
    auto_compaction: Option<&Value>,
) -> Value {
    let mut params = serde_json::json!({
        "threadId": thread_id,
        "input": input,
        "clientUserMessageId": client_user_message_id,
        "skillIds": skill_ids,
    });
    if let Some(auto_compaction) = auto_compaction {
        params["autoCompaction"] = auto_compaction.clone();
    }
    params
}

fn is_queue_retry_rejection(code: Option<i64>) -> bool {
    matches!(code, Some(-32602 | -32003 | -32004 | -32005))
}

pub(super) fn queue_retry_add_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => QUEUE_RETRY_UNSUPPORTED,
        code if is_queue_retry_rejection(code) => QUEUE_RETRY_REJECTED,
        _ => QUEUE_RETRY_UNCONFIRMED,
    }
}

pub(super) fn queue_retry_source_error_text(_error: &RpcError) -> &'static str {
    QUEUE_RETRY_SOURCE_UNAVAILABLE
}

pub(super) fn queue_retry_add_should_refresh(
    result: &Result<QueueRetryAddition, RpcError>,
) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => is_queue_retry_rejection(error.code),
    }
}

fn parse_optional_bool(item: &Value, field: &str) -> Result<Option<bool>, RpcError> {
    match item.get(field) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Bool(value)) => Ok(Some(*value)),
        Some(_) => Err(RpcError::message("Harness queue/get 响应返回无效布尔标记")),
    }
}

fn parse_optional_text(
    item: &Value,
    field: &str,
    message: &'static str,
) -> Result<Option<String>, RpcError> {
    match item.get(field) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(value)) => Ok(Some(value.clone())),
        Some(_) => Err(RpcError::message(message)),
    }
}

pub(super) fn parse_queue_retry_source_response(
    response: &Value,
    expected_queue_id: &str,
) -> Result<QueueRetrySource, RpcError> {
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
    if item.get("kind").and_then(Value::as_str) != Some("followUp")
        || item.get("status").and_then(Value::as_str) != Some("paused")
    {
        return Err(RpcError::message(
            "Harness queue/get 响应不是暂停的后续消息",
        ));
    }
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
    let failure_code =
        parse_optional_text(item, "failureCode", "Harness queue/get 响应返回无效失败码")?
            .filter(|_| item.get("failureCode").and_then(Value::as_str).is_some());
    let paused_reason = parse_optional_text(
        item,
        "pausedReason",
        "Harness queue/get 响应返回无效暂停原因",
    )?;
    let input_persisted = parse_optional_bool(item, "inputPersisted")?;
    let deduplicated = parse_optional_bool(item, "deduplicated")?;
    let client_user_message_id = match item.get("clientUserMessageId") {
        None | Some(Value::Null) => None,
        Some(Value::String(value))
            if valid_display_text(value, MAX_CLIENT_MESSAGE_ID_CHARS, false) =>
        {
            Some(value.clone())
        }
        Some(_) => {
            return Err(RpcError::message(
                "Harness queue/get 响应客户端消息标识无效",
            ));
        }
    };
    let skill_ids = match item.get("skillIds") {
        None | Some(Value::Null) => Vec::new(),
        Some(Value::Array(ids)) => {
            let mut result = Vec::new();
            for value in ids {
                let Some(skill_id) = value
                    .as_str()
                    .filter(|value| valid_display_text(value, MAX_QUEUE_ID_CHARS, false))
                else {
                    return Err(RpcError::message("Harness queue/get 响应返回无效技能列表"));
                };
                if !result.iter().any(|existing| existing == skill_id) {
                    result.push(skill_id.to_owned());
                }
            }
            if result.len() > MAX_SKILL_IDS {
                return Err(RpcError::message("Harness queue/get 响应技能列表超过上限"));
            }
            result
        }
        Some(_) => return Err(RpcError::message("Harness queue/get 响应返回无效技能列表")),
    };
    let auto_compaction = match item.get("autoCompaction") {
        None | Some(Value::Null) => None,
        Some(Value::Object(map)) => Some(Value::Object(map.clone())),
        Some(_) => {
            return Err(RpcError::message(
                "Harness queue/get 响应返回无效自动压缩设置",
            ));
        }
    };
    Ok(QueueRetrySource {
        id: id.to_owned(),
        input: input.to_owned(),
        input_truncated,
        failure_code,
        paused_reason,
        input_persisted,
        deduplicated,
        client_user_message_id,
        skill_ids,
        auto_compaction,
    })
}

pub(super) fn parse_queue_retry_add_response(
    response: &Value,
    expected_input: &str,
    expected_client_user_message_id: &str,
) -> Result<QueueRetryAddition, RpcError> {
    let item = response
        .get("queueItem")
        .filter(|value| value.is_object())
        .ok_or_else(|| RpcError::message("Harness queue/add 响应缺少队列项"))?;
    let id = item
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_QUEUE_ID_CHARS, false))
        .ok_or_else(|| RpcError::message("Harness queue/add 响应返回无效队列标识"))?;
    if item.get("kind").and_then(Value::as_str) != Some("followUp") {
        return Err(RpcError::message("Harness queue/add 响应返回非后续消息"));
    }
    let status = item.get("status").and_then(Value::as_str);
    if !matches!(
        status,
        Some("queued" | "delivering" | "delivered" | "paused")
    ) {
        return Err(RpcError::message("Harness queue/add 响应返回无效状态"));
    }
    let input = item
        .get("input")
        .and_then(Value::as_str)
        .ok_or_else(|| RpcError::message("Harness queue/add 响应缺少队列正文"))?;
    if input != expected_input {
        return Err(RpcError::message("Harness queue/add 响应队列正文不匹配"));
    }
    let client_id = item
        .get("clientUserMessageId")
        .and_then(Value::as_str)
        .filter(|value| {
            valid_display_text(value, MAX_CLIENT_MESSAGE_ID_CHARS, false)
                && *value == expected_client_user_message_id
        })
        .ok_or_else(|| RpcError::message("Harness queue/add 响应客户端消息标识不匹配"))?;
    let _ = client_id;
    let deduplicated = item
        .get("deduplicated")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    Ok(QueueRetryAddition {
        id: id.to_owned(),
        deduplicated,
    })
}

pub(super) fn accepts_queue_retry(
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

    fn item(id: &str, kind: QueueKind, status: QueueStatus) -> QueueItem {
        QueueItem {
            id: id.to_owned(),
            kind,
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
                queued: 0,
                delivering: 0,
                paused: items
                    .iter()
                    .filter(|item| item.status == QueueStatus::Paused)
                    .count(),
            },
            truncated: false,
            items,
        }
    }

    fn source_response() -> Value {
        json!({
            "queueItem": {
                "id": "q1",
                "kind": "followUp",
                "status": "paused",
                "input": "private body",
                "pausedReason": "COMPACTION_FAILED",
                "failureCode": null,
                "inputPersisted": false,
                "deduplicated": false,
                "clientUserMessageId": "n1",
                "skillIds": ["s1"],
                "autoCompaction": {"enabled": true}
            }
        })
    }

    fn source() -> QueueRetrySource {
        parse_queue_retry_source_response(&source_response(), "q1").expect("valid source")
    }

    #[test]
    fn targets_only_paused_followups() {
        let snapshot = snapshot(vec![
            item("q1", QueueKind::FollowUp, QueueStatus::Paused),
            item("q2", QueueKind::FollowUp, QueueStatus::Queued),
            item("q3", QueueKind::Steering, QueueStatus::Paused),
        ]);
        assert_eq!(
            queue_retry_target_for(&snapshot, "q1"),
            Some(QueueRetryTarget { id: "q1".into() })
        );
        assert!(queue_retry_target_for(&snapshot, "q2").is_none());
        assert!(queue_retry_target_for(&snapshot, "q3").is_none());
    }

    #[test]
    fn eligibility_matches_electron_rules() {
        let mut eligible = source();
        assert!(queue_retry_source_eligible(&eligible));
        assert!(!format!("{eligible:?}").contains("private body"));

        eligible.deduplicated = Some(true);
        assert!(!queue_retry_source_eligible(&eligible));

        let mut turn_failed = source();
        turn_failed.paused_reason = None;
        turn_failed.failure_code = Some("TURN_START_FAILED".into());
        turn_failed.input_persisted = Some(false);
        assert!(queue_retry_source_eligible(&turn_failed));
        turn_failed.input_persisted = None;
        assert!(!queue_retry_source_eligible(&turn_failed));

        turn_failed.paused_reason = Some("COMPACTION_FAILED".into());
        assert!(!queue_retry_source_eligible(&turn_failed));

        for reason in ["COMPACTION_FAILED", "THREAD_ARCHIVED", "TURN_NOT_COMPLETED"] {
            let mut source = source();
            source.paused_reason = Some(reason.into());
            source.input_persisted = None;
            assert!(queue_retry_source_eligible(&source), "{reason}");
            source.input_persisted = Some(true);
            assert!(!queue_retry_source_eligible(&source), "{reason} persisted");
        }

        let mut other = source();
        other.paused_reason = Some("STEERING_COMMIT_FAILED".into());
        assert!(!queue_retry_source_eligible(&other));

        let mut truncated = source();
        truncated.input_truncated = true;
        assert!(!queue_retry_source_eligible(&truncated));

        let mut blank = source();
        blank.input = "   ".into();
        assert!(!queue_retry_source_eligible(&blank));
    }

    #[test]
    fn parses_source_shape_and_rejects_bad_fields() {
        let parsed = source();
        assert_eq!(parsed.id, "q1");
        assert_eq!(parsed.skill_ids, vec!["s1".to_owned()]);
        assert_eq!(parsed.client_user_message_id.as_deref(), Some("n1"));
        assert!(parsed.auto_compaction.is_some());

        assert!(parse_queue_retry_source_response(&source_response(), "q2").is_err());
        for (field, value) in [
            ("kind", json!("steering")),
            ("status", json!("queued")),
            ("input", json!(1)),
            ("inputTruncated", json!("yes")),
            ("inputPersisted", json!("no")),
            ("deduplicated", json!(1)),
            ("skillIds", json!([1])),
            ("autoCompaction", json!("on")),
            ("failureCode", json!(1)),
        ] {
            let mut bad = source_response();
            bad["queueItem"][field] = value;
            assert!(
                parse_queue_retry_source_response(&bad, "q1").is_err(),
                "field {field}"
            );
        }
        let mut too_many = source_response();
        too_many["queueItem"]["skillIds"] =
            json!((0..11).map(|i| format!("s{i}")).collect::<Vec<_>>());
        assert!(parse_queue_retry_source_response(&too_many, "q1").is_err());
        let mut no_skills = source_response();
        no_skills["queueItem"]
            .as_object_mut()
            .unwrap()
            .remove("skillIds");
        no_skills["queueItem"]
            .as_object_mut()
            .unwrap()
            .remove("autoCompaction");
        let plain = parse_queue_retry_source_response(&no_skills, "q1").expect("plain");
        assert!(plain.skill_ids.is_empty());
        assert!(plain.auto_compaction.is_none());
    }

    #[test]
    fn params_carry_original_skills_and_compaction() {
        let with = queue_retry_add_params(
            "t1",
            "hello",
            "n1",
            &["s1".to_owned()],
            Some(&json!({"enabled": true})),
        );
        assert_eq!(
            with,
            json!({
                "threadId": "t1",
                "input": "hello",
                "clientUserMessageId": "n1",
                "skillIds": ["s1"],
                "autoCompaction": {"enabled": true}
            })
        );
        let without = queue_retry_add_params("t1", "hello", "n1", &[], None);
        assert_eq!(
            without,
            json!({
                "threadId": "t1",
                "input": "hello",
                "clientUserMessageId": "n1",
                "skillIds": []
            })
        );
        assert!(without.get("autoCompaction").is_none());
    }

    #[test]
    fn parses_add_receipt_and_discards_body() {
        let response = json!({
            "queueItem": {
                "id": "q2",
                "kind": "followUp",
                "status": "queued",
                "input": "private body",
                "clientUserMessageId": "n1",
                "deduplicated": false
            }
        });
        let addition =
            parse_queue_retry_add_response(&response, "private body", "n1").expect("valid");
        assert_eq!(addition.id, "q2");
        assert!(!addition.deduplicated);
        assert!(!format!("{addition:?}").contains("private body"));
        for (field, value) in [
            ("id", json!("")),
            ("kind", json!("steering")),
            ("status", json!("cancelled")),
            ("input", json!("other")),
            ("clientUserMessageId", json!("n2")),
        ] {
            let mut bad = response.clone();
            bad["queueItem"][field] = value;
            assert!(
                parse_queue_retry_add_response(&bad, "private body", "n1").is_err(),
                "field {field}"
            );
        }
        assert!(parse_queue_retry_add_response(&json!({}), "private body", "n1").is_err());
    }

    #[test]
    fn maps_errors_without_echo_and_gates_refresh() {
        for code in [
            Some(-32601),
            Some(-32602),
            Some(-32003),
            Some(-32004),
            Some(-32005),
            Some(-32000),
            None,
        ] {
            let error = rpc_error(code);
            for text in [
                queue_retry_add_error_text(&error),
                queue_retry_source_error_text(&error),
            ] {
                assert!(!text.contains("private"));
            }
            assert_eq!(
                queue_retry_add_should_refresh(&Err(error)),
                matches!(code, Some(-32602 | -32003 | -32004 | -32005))
            );
        }
        assert!(queue_retry_add_should_refresh(&Ok(QueueRetryAddition {
            id: "q2".into(),
            deduplicated: false,
        })));
    }

    #[test]
    fn binds_generation_request_thread_and_queue_id() {
        assert!(accepts_queue_retry(
            2,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_retry(
            1,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_retry(
            2,
            2,
            6,
            7,
            "t1",
            Some("t1"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_retry(
            2,
            2,
            7,
            7,
            "t1",
            Some("t2"),
            "q1",
            Some("q1")
        ));
        assert!(!accepts_queue_retry(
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
