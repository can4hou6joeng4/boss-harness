use serde_json::Value;

use crate::RpcError;

const MAX_ID_CHARS: usize = 200;
const MAX_TEXT_CHARS: usize = 2_000_000;
const MAX_REASON_CHARS: usize = 4096;
pub(super) const MAX_REPLACEMENT_CHARS: usize = 32_000;
pub(super) const MAX_REPLACEMENT_BYTES: usize = 128 * 1024;

pub(super) const CONTEXT_EDIT_READ_FAILED: &str = "上下文编辑状态读取失败";
pub(super) const CONTEXT_EDIT_READ_INVALID: &str = "上下文编辑回执无法识别";
pub(super) const CONTEXT_EDIT_REJECTED: &str = "编辑被拒绝，请重新读取后再试";
pub(super) const CONTEXT_EDIT_UNCONFIRMED: &str =
    "编辑结果未确认，请重新读取核对后再试，不会自动重试";
pub(super) const CONTEXT_EDIT_UNSUPPORTED: &str = "当前内核不支持编辑上下文消息";
pub(super) const CONTEXT_EDIT_BUSY: &str = "请求未能发出，请稍后重试";

#[derive(Clone, PartialEq, Eq)]
pub(super) struct ContextEditView {
    pub(super) thread_id: String,
    pub(super) item_id: String,
    pub(super) source_digest: String,
    pub(super) original_text: String,
    pub(super) current_text: Option<String>,
    pub(super) can_edit: bool,
    pub(super) excluded: bool,
    pub(super) reason: Option<String>,
}

impl std::fmt::Debug for ContextEditView {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("ContextEditView")
            .field("thread_id", &self.thread_id)
            .field("item_id", &self.item_id)
            .field("source_digest", &"[redacted]")
            .field("original_text", &"[redacted]")
            .field(
                "current_text",
                &self.current_text.as_ref().map(|_| "[redacted]"),
            )
            .field("can_edit", &self.can_edit)
            .field("excluded", &self.excluded)
            .finish()
    }
}

pub(super) fn valid_item_id(value: &str) -> bool {
    let length = value.len();
    (1..=MAX_ID_CHARS).contains(&length)
        && value
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || byte == b'_' || byte == b'-')
}

pub(super) fn context_edit_read_params(thread_id: &str, item_id: &str) -> Value {
    serde_json::json!({"threadId": thread_id, "itemId": item_id})
}

pub(super) fn context_edit_params(
    thread_id: &str,
    item_id: &str,
    source_digest: &str,
    replacement_text: Option<&str>,
) -> Value {
    serde_json::json!({
        "threadId": thread_id,
        "itemId": item_id,
        "sourceDigest": source_digest,
        "replacementText": replacement_text,
    })
}

pub(super) fn replacement_text_ok(text: &str) -> bool {
    let chars = text.chars().count();
    (1..=MAX_REPLACEMENT_CHARS).contains(&chars)
        && !text.trim().is_empty()
        && text.len() <= MAX_REPLACEMENT_BYTES
}

pub(super) fn context_edit_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => CONTEXT_EDIT_UNSUPPORTED,
        Some(-32602 | -32004) => CONTEXT_EDIT_REJECTED,
        _ => CONTEXT_EDIT_UNCONFIRMED,
    }
}

pub(super) fn context_edit_should_refresh(result: &Result<ContextEditView, RpcError>) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => matches!(error.code, Some(-32602 | -32004)),
    }
}

fn controlled_text(value: &str, limit: usize) -> Option<String> {
    if value.chars().count() > limit {
        return None;
    }
    Some(
        value
            .chars()
            .filter(|character| {
                !character.is_control()
                    && !matches!(
                        *character,
                        '\u{061c}' | '\u{200e}' | '\u{200f}'
                            | '\u{202a}'..='\u{202e}'
                            | '\u{2066}'..='\u{206f}'
                    )
            })
            .collect(),
    )
}

fn valid_digest(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

pub(super) fn parse_context_edit_response(
    response: &Value,
    expected_thread_id: &str,
    expected_item_id: &str,
) -> Result<ContextEditView, String> {
    let invalid = || CONTEXT_EDIT_READ_INVALID.to_owned();
    let object = response.as_object().ok_or_else(invalid)?;
    let thread_id = object
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| valid_item_id(value) && *value == expected_thread_id)
        .ok_or_else(invalid)?;
    let item_id = object
        .get("itemId")
        .and_then(Value::as_str)
        .filter(|value| valid_item_id(value) && *value == expected_item_id)
        .ok_or_else(invalid)?;
    let source_digest = object
        .get("sourceDigest")
        .and_then(Value::as_str)
        .filter(|value| valid_digest(value))
        .ok_or_else(invalid)?;
    let original_text = object
        .get("originalText")
        .and_then(Value::as_str)
        .filter(|value| value.chars().count() <= MAX_TEXT_CHARS)
        .ok_or_else(invalid)?;
    let current_text = match object.get("currentText") {
        Some(Value::Null) => None,
        Some(Value::String(value)) if value.chars().count() <= MAX_TEXT_CHARS => {
            Some(value.clone())
        }
        _ => return Err(invalid()),
    };
    let can_edit = object
        .get("canEdit")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    let excluded = object
        .get("excluded")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    let reason = match object.get("reason") {
        None | Some(Value::Null) => None,
        Some(Value::String(value)) => {
            let trimmed = value.trim();
            if trimmed.is_empty() {
                None
            } else {
                Some(controlled_text(trimmed, MAX_REASON_CHARS).ok_or_else(invalid)?)
            }
        }
        Some(_) => return Err(invalid()),
    };
    Ok(ContextEditView {
        thread_id: thread_id.to_owned(),
        item_id: item_id.to_owned(),
        source_digest: source_digest.to_owned(),
        original_text: original_text.to_owned(),
        current_text,
        can_edit,
        excluded,
        reason,
    })
}

pub(super) fn accepts_context_edit(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_item: &str,
    current_item: Option<&str>,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && current_item == Some(event_item)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn response() -> Value {
        json!({
            "threadId": "thread-1",
            "itemId": "item-1",
            "sourceDigest": "a".repeat(64),
            "originalText": "private original text",
            "currentText": "private current text",
            "canEdit": true,
            "excluded": false,
            "reason": "  "
        })
    }

    #[test]
    fn params_and_id_rules() {
        assert_eq!(
            context_edit_read_params("thread-1", "item-1"),
            json!({"threadId": "thread-1", "itemId": "item-1"})
        );
        assert_eq!(
            context_edit_params("thread-1", "item-1", &"a".repeat(64), None),
            json!({"threadId": "thread-1", "itemId": "item-1", "sourceDigest": "a".repeat(64), "replacementText": null})
        );
        assert!(valid_item_id("Ab_9-z"));
        assert!(!valid_item_id(""));
        assert!(!valid_item_id("item 1"));
        assert!(!valid_item_id("item/1"));
        assert!(!valid_item_id(&"x".repeat(201)));
        assert!(valid_item_id(&"x".repeat(200)));
    }

    #[test]
    fn replacement_limits_use_code_points_and_bytes() {
        assert!(replacement_text_ok("hello"));
        assert!(!replacement_text_ok("   "));
        assert!(replacement_text_ok(&"😀".repeat(32_000)));
        assert!(!replacement_text_ok(&"😀".repeat(32_001)));
        assert!(!replacement_text_ok(&"a".repeat(128 * 1024 + 1)));
        assert!(!replacement_text_ok(
            &"😀".repeat(32_000).replace("", "x").repeat(1)
        ));
    }

    #[test]
    fn parses_valid_response_and_redacts_text() {
        let view = parse_context_edit_response(&response(), "thread-1", "item-1").expect("valid");
        assert_eq!(view.original_text, "private original text");
        assert!(view.current_text.is_some());
        assert!(view.reason.is_none());
        let rendered = format!("{view:?}");
        assert!(!rendered.contains("private original"));
        assert!(!rendered.contains("private current"));
        assert!(!rendered.contains(&"a".repeat(64)));
    }

    #[test]
    fn rejects_malformed_or_mismatched_responses() {
        let mut cases = Vec::new();
        for (field, value) in [
            ("threadId", json!("thread-2")),
            ("itemId", json!("item-2")),
            ("itemId", json!("bad id")),
            ("sourceDigest", json!("bad")),
            ("originalText", json!(1)),
            ("currentText", json!(2)),
            ("canEdit", json!("true")),
            ("excluded", json!(0)),
            ("reason", json!({"text": "x"})),
            ("reason", json!("x".repeat(4097))),
        ] {
            let mut item = response();
            item[field] = value;
            cases.push(item);
        }
        for case in cases {
            assert!(parse_context_edit_response(&case, "thread-1", "item-1").is_err());
        }
        let mut excluded = response();
        excluded["currentText"] = json!(null);
        excluded["excluded"] = json!(true);
        excluded["reason"] = json!("该消息已排除");
        let view = parse_context_edit_response(&excluded, "thread-1", "item-1").expect("excluded");
        assert!(view.current_text.is_none());
        assert_eq!(view.reason.as_deref(), Some("该消息已排除"));
        assert!(parse_context_edit_response(&json!({}), "thread-1", "item-1").is_err());
    }

    #[test]
    fn maps_errors_and_gates_refresh() {
        let error = |code: Option<i64>| RpcError {
            message: "rpc error with private body".to_owned(),
            code,
            data: None,
        };
        assert_eq!(
            context_edit_error_text(&error(Some(-32601))),
            CONTEXT_EDIT_UNSUPPORTED
        );
        assert_eq!(
            context_edit_error_text(&error(Some(-32602))),
            CONTEXT_EDIT_REJECTED
        );
        assert_eq!(
            context_edit_error_text(&error(Some(-32004))),
            CONTEXT_EDIT_REJECTED
        );
        assert_eq!(
            context_edit_error_text(&error(None)),
            CONTEXT_EDIT_UNCONFIRMED
        );
        for code in [Some(-32601), Some(-32602), Some(-32004), Some(-32003), None] {
            let text = context_edit_error_text(&error(code));
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
            assert_eq!(
                context_edit_should_refresh(&Err(error(code))),
                matches!(code, Some(-32602 | -32004))
            );
        }
    }

    #[test]
    fn binds_generation_request_thread_and_item() {
        assert!(accepts_context_edit(
            2,
            2,
            5,
            5,
            "t1",
            Some("t1"),
            "i1",
            Some("i1")
        ));
        assert!(!accepts_context_edit(
            1,
            2,
            5,
            5,
            "t1",
            Some("t1"),
            "i1",
            Some("i1")
        ));
        assert!(!accepts_context_edit(
            2,
            2,
            4,
            5,
            "t1",
            Some("t1"),
            "i1",
            Some("i1")
        ));
        assert!(!accepts_context_edit(
            2,
            2,
            5,
            5,
            "t2",
            Some("t1"),
            "i1",
            Some("i1")
        ));
        assert!(!accepts_context_edit(
            2,
            2,
            5,
            5,
            "t1",
            Some("t1"),
            "i2",
            Some("i1")
        ));
        assert!(!accepts_context_edit(
            2,
            2,
            5,
            5,
            "t1",
            None,
            "i1",
            Some("i1")
        ));
    }
}
