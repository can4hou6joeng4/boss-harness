use serde_json::Value;

use crate::RpcError;

const MAX_THREAD_ID_CHARS: usize = 200;
const MAX_SOURCE_TURN_ID_CHARS: usize = 128;
pub(super) const WARNING_LIMIT: usize = 2_048;
pub(super) const REASON_LIMIT: usize = 2_048;
pub(super) const REASON_CODE_LIMIT: usize = 120;

pub(super) const CONTINUATION_UNSUPPORTED: &str = "当前内核不支持续接预检";
pub(super) const CONTINUATION_REJECTED: &str =
    "该会话或来源回合无法预检（会话不存在、正在删除或来源回合无效）";
pub(super) const CONTINUATION_FAILED: &str = "续接预检失败，请稍后重试或重新连接";
pub(super) const CONTINUATION_BUSY: &str = "续接预检请求未能发出，请稍后重试";
pub(super) const CONTINUATION_INVALID: &str = "续接预检回执无法识别";
pub(super) const CONTINUATION_INVALID_ID: &str =
    "来源回合标识格式无效：需以字母或数字开头，仅含字母、数字、下划线和连字符，最长 128 个字符。";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ContinuationPrecheckView {
    pub(super) thread_id: String,
    pub(super) source_turn_id: String,
    pub(super) eligible: bool,
    pub(super) warning: String,
    pub(super) boundary: Option<&'static str>,
    pub(super) completed_tool_calls: Option<u64>,
    pub(super) reason: Option<String>,
    pub(super) reason_code: Option<String>,
}

pub(super) fn continuation_read_params(thread_id: &str, source_turn_id: &str) -> Value {
    serde_json::json!({"threadId": thread_id, "sourceTurnId": source_turn_id})
}

pub(super) fn continuation_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => CONTINUATION_UNSUPPORTED,
        Some(-32602) => CONTINUATION_REJECTED,
        _ => CONTINUATION_FAILED,
    }
}

pub(super) fn accepts_continuation_read(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_source_turn: &str,
    current_source_turn: &str,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && event_source_turn == current_source_turn
}

/// 与内核 `_identifier` 一致：字母或数字开头，仅含字母、数字、下划线和连字符，
/// 最长 128 个字符。
pub(super) fn valid_source_turn_id(value: &str) -> bool {
    let mut bytes = value.bytes();
    match bytes.next() {
        Some(first) if first.is_ascii_alphanumeric() => {}
        _ => return false,
    }
    value.len() <= MAX_SOURCE_TURN_ID_CHARS
        && bytes.all(|byte| byte.is_ascii_alphanumeric() || byte == b'_' || byte == b'-')
}

fn slice_code_points(text: &str, limit: usize) -> String {
    text.chars().take(limit).collect()
}

fn optional_trimmed_text(
    raw: &serde_json::Map<String, Value>,
    key: &str,
    limit: usize,
) -> Result<Option<String>, String> {
    let invalid = || CONTINUATION_INVALID.to_owned();
    match raw.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(value)) => {
            let trimmed = value.trim();
            if trimmed.is_empty() {
                Ok(None)
            } else {
                Ok(Some(slice_code_points(trimmed, limit)))
            }
        }
        Some(_) => Err(invalid()),
    }
}

fn boundary_label(value: &str) -> Option<&'static str> {
    match value {
        "user_input" => Some("用户输入"),
        "completed_tool_batch" => Some("已完成的工具批次"),
        _ => None,
    }
}

/// 整体校验 `turn/continuation/read` 回执，口径与 Electron `continuation.ts` 一致：
/// 身份须与请求一致，`eligible` 为严格布尔，`warning` 为字符串并截断至 2048 码点，
/// 可选 `boundary` 仅接受 `user_input|completed_tool_batch`，可选 `completedToolCalls`
/// 为非负安全整数，可选 `reason`/`reasonCode` 为字符串并在 trim 后为空时按缺失处理。
pub(super) fn parse_continuation_read(
    response: &Value,
    expected_thread_id: &str,
    expected_source_turn_id: &str,
) -> Result<ContinuationPrecheckView, String> {
    let invalid = || CONTINUATION_INVALID.to_owned();
    let raw = response.as_object().ok_or_else(invalid)?;
    let thread_id = raw
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_thread_id)
        .ok_or_else(invalid)?;
    let source_turn_id = raw
        .get("sourceTurnId")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_source_turn_id)
        .ok_or_else(invalid)?;
    if thread_id.is_empty() || thread_id.chars().count() > MAX_THREAD_ID_CHARS {
        return Err(invalid());
    }
    if !valid_source_turn_id(source_turn_id) {
        return Err(invalid());
    }
    let eligible = raw
        .get("eligible")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    let warning = raw
        .get("warning")
        .and_then(Value::as_str)
        .ok_or_else(invalid)?;
    let warning = slice_code_points(warning, WARNING_LIMIT);
    let boundary = match raw.get("boundary") {
        None | Some(Value::Null) => None,
        Some(Value::String(value)) => Some(boundary_label(value).ok_or_else(invalid)?),
        Some(_) => return Err(invalid()),
    };
    let completed_tool_calls = match raw.get("completedToolCalls") {
        None | Some(Value::Null) => None,
        Some(Value::Number(value)) => Some(value.as_u64().ok_or_else(invalid)?),
        Some(_) => return Err(invalid()),
    };
    let reason = optional_trimmed_text(raw, "reason", REASON_LIMIT)?;
    let reason_code = optional_trimmed_text(raw, "reasonCode", REASON_CODE_LIMIT)?;
    Ok(ContinuationPrecheckView {
        thread_id: thread_id.to_owned(),
        source_turn_id: source_turn_id.to_owned(),
        eligible,
        warning,
        boundary,
        completed_tool_calls,
        reason,
        reason_code,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn error(code: Option<i64>) -> RpcError {
        RpcError {
            message: "rpc error with private text".to_owned(),
            code,
            data: None,
        }
    }

    fn response() -> Value {
        json!({
            "threadId": "thread-1",
            "sourceTurnId": "turn-1",
            "eligible": true,
            "warning": "续接会发起新的模型请求",
            "boundary": "user_input",
            "completedToolCalls": 2,
            "reason": "  可以续接  ",
            "reasonCode": "CONTINUATION_READY"
        })
    }

    #[test]
    fn parses_eligible_and_ineligible_receipts() {
        let parsed = parse_continuation_read(&response(), "thread-1", "turn-1").expect("valid");
        assert!(parsed.eligible);
        assert_eq!(parsed.warning, "续接会发起新的模型请求");
        assert_eq!(parsed.boundary, Some("用户输入"));
        assert_eq!(parsed.completed_tool_calls, Some(2));
        assert_eq!(parsed.reason.as_deref(), Some("可以续接"));
        assert_eq!(parsed.reason_code.as_deref(), Some("CONTINUATION_READY"));

        let minimal = json!({
            "threadId": "thread-1",
            "sourceTurnId": "turn-1",
            "eligible": false,
            "warning": "警告",
            "reason": "   ",
            "reasonCode": null,
            "boundary": null,
            "completedToolCalls": null
        });
        let parsed = parse_continuation_read(&minimal, "thread-1", "turn-1").expect("minimal");
        assert!(!parsed.eligible);
        assert!(parsed.boundary.is_none());
        assert!(parsed.completed_tool_calls.is_none());
        assert!(parsed.reason.is_none());
        assert!(parsed.reason_code.is_none());
    }

    #[test]
    fn rejects_invalid_receipts() {
        let mut cases = vec![json!([]), json!({})];

        let mut value = response();
        value["threadId"] = json!("thread-2");
        cases.push(value);

        let mut value = response();
        value["sourceTurnId"] = json!("turn-2");
        cases.push(value);

        let mut value = response();
        value["eligible"] = json!("true");
        cases.push(value);

        let mut value = response();
        value["warning"] = json!(1);
        cases.push(value);

        let mut value = response();
        value["boundary"] = json!("unknown_boundary");
        cases.push(value);

        let mut value = response();
        value["completedToolCalls"] = json!(-1);
        cases.push(value);

        let mut value = response();
        value["completedToolCalls"] = json!(1.5);
        cases.push(value);

        let mut value = response();
        value["reason"] = json!(["x"]);
        cases.push(value);

        let mut value = response();
        value["reasonCode"] = json!({});
        cases.push(value);

        for value in cases {
            assert_eq!(
                parse_continuation_read(&value, "thread-1", "turn-1").expect_err("invalid"),
                CONTINUATION_INVALID,
                "{value}"
            );
        }
    }

    #[test]
    fn truncates_long_warning_reason_and_reason_code() {
        let mut value = response();
        value["warning"] = json!("警".repeat(WARNING_LIMIT + 10));
        value["reason"] = json!("因".repeat(REASON_LIMIT + 10));
        value["reasonCode"] = json!("C".repeat(REASON_CODE_LIMIT + 10));
        let parsed = parse_continuation_read(&value, "thread-1", "turn-1").expect("valid");
        assert_eq!(parsed.warning.chars().count(), WARNING_LIMIT);
        assert_eq!(
            parsed.reason.as_deref().map(|text| text.chars().count()),
            Some(REASON_LIMIT)
        );
        assert_eq!(
            parsed
                .reason_code
                .as_deref()
                .map(|text| text.chars().count()),
            Some(REASON_CODE_LIMIT)
        );
    }

    #[test]
    fn formats_ids_and_params() {
        assert!(valid_source_turn_id("turn-1"));
        assert!(valid_source_turn_id("A_1-b"));
        assert!(!valid_source_turn_id(""));
        assert!(!valid_source_turn_id("-turn"));
        assert!(!valid_source_turn_id("turn 1"));
        assert!(!valid_source_turn_id(
            &"a".repeat(MAX_SOURCE_TURN_ID_CHARS + 1)
        ));
        assert_eq!(
            continuation_read_params("thread-1", "turn-1"),
            json!({"threadId": "thread-1", "sourceTurnId": "turn-1"})
        );
    }

    #[test]
    fn maps_errors_without_echo() {
        assert_eq!(
            continuation_error_text(&error(Some(-32601))),
            CONTINUATION_UNSUPPORTED
        );
        assert_eq!(
            continuation_error_text(&error(Some(-32602))),
            CONTINUATION_REJECTED
        );
        assert_eq!(
            continuation_error_text(&error(Some(-32000))),
            CONTINUATION_FAILED
        );
        assert_eq!(continuation_error_text(&error(None)), CONTINUATION_FAILED);
        for text in [
            CONTINUATION_UNSUPPORTED,
            CONTINUATION_REJECTED,
            CONTINUATION_FAILED,
            CONTINUATION_BUSY,
            CONTINUATION_INVALID,
        ] {
            assert!(!text.contains("private"));
        }
    }

    #[test]
    fn binds_generation_request_thread_and_source_turn() {
        assert!(accepts_continuation_read(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "turn-1",
            "turn-1"
        ));
        assert!(!accepts_continuation_read(
            1,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "turn-1",
            "turn-1"
        ));
        assert!(!accepts_continuation_read(
            2,
            2,
            4,
            5,
            "thread-1",
            Some("thread-1"),
            "turn-1",
            "turn-1"
        ));
        assert!(!accepts_continuation_read(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-2"),
            "turn-1",
            "turn-1"
        ));
        assert!(!accepts_continuation_read(
            2, 2, 5, 5, "thread-1", None, "turn-1", "turn-1"
        ));
        assert!(!accepts_continuation_read(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "turn-1",
            "turn-2"
        ));
    }
}
