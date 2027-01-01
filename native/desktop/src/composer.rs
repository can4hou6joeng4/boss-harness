use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use serde_json::Value;

use crate::auto_compaction::CompactionOverride;

const MAX_CLIENT_MESSAGE_ID_CHARS: usize = 128;

static CLIENT_MESSAGE_COUNTER: AtomicU64 = AtomicU64::new(0);

pub(super) fn next_client_user_message_id() -> String {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|since| since.as_nanos())
        .unwrap_or(0);
    let counter = CLIENT_MESSAGE_COUNTER.fetch_add(1, Ordering::Relaxed);
    let id = format!("n{nanos:x}-{counter:x}");
    id.chars().take(MAX_CLIENT_MESSAGE_ID_CHARS).collect()
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum TurnStartErrorKind {
    Rejected,
    Uncertain,
    Unsupported,
}

pub(super) fn classify_turn_start_error(message: &str) -> TurnStartErrorKind {
    if message.contains("-32601") {
        return TurnStartErrorKind::Unsupported;
    }
    if message.contains("-32003")
        || message.contains("-32004")
        || message.contains("-32005")
        || message.contains("参数无效")
        || message.contains("无效")
    {
        return TurnStartErrorKind::Rejected;
    }
    TurnStartErrorKind::Uncertain
}

pub(super) fn turn_start_error_text(kind: TurnStartErrorKind) -> &'static str {
    match kind {
        TurnStartErrorKind::Rejected => "发送被拒绝：当前会话暂时不能发送新消息",
        TurnStartErrorKind::Uncertain => "发送结果未确认，请核对会话后再试",
        TurnStartErrorKind::Unsupported => "当前内核不支持发送消息",
    }
}

pub(super) fn parse_turn_start_response(result: &Value) -> Result<(String, bool), String> {
    let turn_id = result
        .get("turnId")
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty());
    let Some(turn_id) = turn_id else {
        return Err("回合响应无法识别".into());
    };
    let deduplicated = result
        .get("deduplicated")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    Ok((turn_id.to_owned(), deduplicated))
}

pub(super) fn turn_start_params(
    thread_id: &str,
    input: &str,
    client_user_message_id: &str,
    skill_ids: &[String],
    auto_compaction: Option<CompactionOverride>,
) -> Value {
    let mut params = serde_json::json!({
        "threadId": thread_id,
        "input": input,
        "clientUserMessageId": client_user_message_id,
    });
    if !skill_ids.is_empty() {
        params["skillIds"] = serde_json::json!(skill_ids);
    }
    if let Some(policy) = auto_compaction {
        params["autoCompaction"] = policy.to_json();
    }
    params
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum TurnInterruptErrorKind {
    StaleTurn,
    Uncertain,
    Unsupported,
}

pub(super) fn classify_turn_interrupt_error(message: &str) -> TurnInterruptErrorKind {
    if message.contains("-32601") {
        return TurnInterruptErrorKind::Unsupported;
    }
    if message.contains("-32004") {
        return TurnInterruptErrorKind::StaleTurn;
    }
    TurnInterruptErrorKind::Uncertain
}

pub(super) fn turn_interrupt_error_text(kind: TurnInterruptErrorKind) -> &'static str {
    match kind {
        TurnInterruptErrorKind::StaleTurn => "该回合已结束或已被替代",
        TurnInterruptErrorKind::Uncertain => "停止结果未确认，请核对会话后再试",
        TurnInterruptErrorKind::Unsupported => "当前内核不支持停止回合",
    }
}

pub(super) fn interrupt_outcome_text(interrupted: bool) -> &'static str {
    if interrupted {
        "已请求停止"
    } else {
        "没有正在运行的回合"
    }
}

pub(super) fn parse_turn_interrupt_response(result: &Value) -> Result<bool, String> {
    match result.get("interrupted").and_then(Value::as_bool) {
        Some(interrupted) => Ok(interrupted),
        None => Err("停止响应无法识别".into()),
    }
}

pub(super) fn turn_interrupt_params(thread_id: &str, turn_id: Option<&str>) -> Value {
    let mut params = serde_json::Map::new();
    params.insert("threadId".into(), serde_json::json!(thread_id));
    if let Some(turn_id) = turn_id.filter(|value| !value.is_empty()) {
        params.insert("turnId".into(), serde_json::json!(turn_id));
    }
    Value::Object(params)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn is_valid_client_message_id(value: &str) -> bool {
        !value.is_empty()
            && value.len() <= MAX_CLIENT_MESSAGE_ID_CHARS
            && value.chars().all(|character| {
                character.is_ascii_alphanumeric() || character == '-' || character == '_'
            })
    }

    #[test]
    fn client_message_ids_are_valid_and_unique() {
        let first = next_client_user_message_id();
        let second = next_client_user_message_id();
        assert!(is_valid_client_message_id(&first));
        assert!(is_valid_client_message_id(&second));
        assert_ne!(first, second);
    }

    #[test]
    fn empty_input_is_not_a_valid_send() {
        assert!("".trim().is_empty());
        assert!("   ".trim().is_empty());
        assert!(!"内容".trim().is_empty());
    }

    #[test]
    fn turn_start_params_carry_required_fields() {
        let params = turn_start_params("t1", "你好", "n1-1", &[], None);
        assert_eq!(params["threadId"], json!("t1"));
        assert_eq!(params["input"], json!("你好"));
        assert_eq!(params["clientUserMessageId"], json!("n1-1"));
        assert!(params.get("skillIds").is_none());
        let params = turn_start_params("t1", "你好", "n1-1", &["a".to_owned()], None);
        assert_eq!(params["skillIds"], json!(["a"]));
        assert!(params.get("autoCompaction").is_none());
        let policy = CompactionOverride {
            enabled: false,
            trigger_percent: 55,
            keep_recent_tokens: 4096,
        };
        let params = turn_start_params("t1", "你好", "n1-1", &[], Some(policy));
        assert_eq!(
            params["autoCompaction"],
            json!({"enabled": false, "triggerPercent": 55, "keepRecentTokens": 4096})
        );
    }

    #[test]
    fn turn_start_response_requires_nonempty_turn_id() {
        let (turn_id, deduplicated) =
            parse_turn_start_response(&json!({"turnId":"r1","deduplicated":true}))
                .expect("valid response");
        assert_eq!(turn_id, "r1");
        assert!(deduplicated);

        let (turn_id, deduplicated) =
            parse_turn_start_response(&json!({"turnId":"r2"})).expect("valid response");
        assert_eq!(turn_id, "r2");
        assert!(!deduplicated);

        assert!(parse_turn_start_response(&json!({"turnId":""})).is_err());
        assert!(parse_turn_start_response(&json!({"turnId":1})).is_err());
        assert!(parse_turn_start_response(&json!({})).is_err());
    }

    #[test]
    fn error_classification_does_not_leak_raw_message() {
        let raw = "rpc error: -32004 会话已有回合运行（内部细节 private-path）";
        assert_eq!(classify_turn_start_error(raw), TurnStartErrorKind::Rejected);
        let text = turn_start_error_text(classify_turn_start_error(raw));
        assert!(!text.contains("private-path"));
        assert!(!text.contains("-32004"));

        assert_eq!(
            classify_turn_start_error("等待 Harness turn/start 响应超时"),
            TurnStartErrorKind::Uncertain
        );
        assert_eq!(
            classify_turn_start_error("rpc error: -32601 method not found"),
            TurnStartErrorKind::Unsupported
        );
        assert!(!turn_start_error_text(TurnStartErrorKind::Uncertain).contains("超时"));
    }

    #[test]
    fn interrupt_params_omit_empty_turn_id() {
        let params = turn_interrupt_params("t1", Some("r1"));
        assert_eq!(params["threadId"], json!("t1"));
        assert_eq!(params["turnId"], json!("r1"));

        let params = turn_interrupt_params("t1", None);
        assert_eq!(params["threadId"], json!("t1"));
        assert!(params.get("turnId").is_none());

        let params = turn_interrupt_params("t1", Some(""));
        assert!(params.get("turnId").is_none());
    }

    #[test]
    fn interrupt_response_requires_boolean_flag() {
        assert!(parse_turn_interrupt_response(&json!({"interrupted":true})) == Ok(true));
        assert!(parse_turn_interrupt_response(&json!({"interrupted":false})) == Ok(false));
        assert!(parse_turn_interrupt_response(&json!({})).is_err());
        assert!(parse_turn_interrupt_response(&json!({"interrupted":"yes"})).is_err());
    }

    #[test]
    fn interrupt_error_classification_does_not_leak_raw_message() {
        let raw = "rpc error: -32004 回合已被替代（内部细节 private-path）";
        assert_eq!(
            classify_turn_interrupt_error(raw),
            TurnInterruptErrorKind::StaleTurn
        );
        let text = turn_interrupt_error_text(classify_turn_interrupt_error(raw));
        assert!(!text.contains("private-path"));
        assert!(!text.contains("-32004"));

        assert_eq!(
            classify_turn_interrupt_error("等待 Harness turn/interrupt 响应超时"),
            TurnInterruptErrorKind::Uncertain
        );
        assert_eq!(interrupt_outcome_text(true), "已请求停止");
        assert_eq!(interrupt_outcome_text(false), "没有正在运行的回合");
    }
}
