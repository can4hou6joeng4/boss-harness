use serde_json::Value;

use crate::RpcError;
use crate::instructions::WorkspaceInstructionsView;

pub(super) const MAX_INSTRUCTIONS_BYTES: usize = 8 * 1024;
const MAX_PATH_CHARS: usize = 4096;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

pub(super) const INSTRUCTIONS_WRITE_UNSUPPORTED: &str = "当前内核不支持保存工作区说明";
pub(super) const INSTRUCTIONS_WRITE_CONFLICT: &str = "工作区说明内容已变化，请刷新后重试";
pub(super) const INSTRUCTIONS_WRITE_REJECTED: &str = "保存被拒绝，请检查内容后重试";
pub(super) const INSTRUCTIONS_WRITE_UNCONFIRMED: &str =
    "保存结果未确认，请刷新核对后再试，不会自动重试";

#[derive(Clone, PartialEq, Eq)]
pub(super) struct InstructionsWriteReceipt {
    pub(super) path: String,
    pub(super) status: &'static str,
    pub(super) bytes: u64,
    pub(super) limit_bytes: u64,
    pub(super) digest: String,
}

impl std::fmt::Debug for InstructionsWriteReceipt {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("InstructionsWriteReceipt")
            .field("path", &self.path)
            .field("status", &self.status)
            .field("bytes", &self.bytes)
            .field("limit_bytes", &self.limit_bytes)
            .field("digest", &"[redacted]")
            .finish()
    }
}

pub(super) fn instructions_write_params(content: &str, expected_digest: Option<&str>) -> Value {
    match expected_digest {
        Some(digest) => serde_json::json!({"content": content, "expectedDigest": digest}),
        None => serde_json::json!({"content": content, "expectedDigest": null}),
    }
}

pub(super) fn valid_digest(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

pub(super) fn instructions_content_bytes_ok(content: &str) -> bool {
    content.len() <= MAX_INSTRUCTIONS_BYTES
}

/// 只有读取回执给出了可核对摘要，或确认文件不存在（empty 且无摘要）时才允许保存。
pub(super) fn instructions_editable(view: &WorkspaceInstructionsView) -> bool {
    view.digest.is_some() || (view.status == "empty" && view.digest.is_none())
}

pub(super) fn instructions_can_save(view: &WorkspaceInstructionsView, content: &str) -> bool {
    instructions_editable(view) && instructions_content_bytes_ok(content)
}

pub(super) fn instructions_write_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => INSTRUCTIONS_WRITE_UNSUPPORTED,
        Some(-32004) => match error
            .data
            .as_ref()
            .and_then(|data| data.get("code"))
            .and_then(Value::as_str)
        {
            Some("WORKSPACE_INSTRUCTIONS_CONFLICT") => INSTRUCTIONS_WRITE_CONFLICT,
            Some("WORKSPACE_INSTRUCTIONS_INVALID" | "WORKSPACE_INSTRUCTIONS_WRITE_FAILED") => {
                INSTRUCTIONS_WRITE_REJECTED
            }
            _ => INSTRUCTIONS_WRITE_UNCONFIRMED,
        },
        _ => INSTRUCTIONS_WRITE_UNCONFIRMED,
    }
}

pub(super) fn instructions_write_should_refresh(
    result: &Result<InstructionsWriteReceipt, RpcError>,
) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => {
            error.code == Some(-32004)
                && matches!(
                    error
                        .data
                        .as_ref()
                        .and_then(|data| data.get("code"))
                        .and_then(Value::as_str),
                    Some(
                        "WORKSPACE_INSTRUCTIONS_CONFLICT"
                            | "WORKSPACE_INSTRUCTIONS_INVALID"
                            | "WORKSPACE_INSTRUCTIONS_WRITE_FAILED"
                    )
                )
        }
    }
}

fn valid_path(value: &str) -> bool {
    let length = value.chars().count();
    length > 0
        && length <= MAX_PATH_CHARS
        && !value.chars().any(|character| {
            character.is_control()
                || matches!(
                    character,
                    '\u{061c}'
                        | '\u{200e}'
                        | '\u{200f}'
                        | '\u{202a}'..='\u{202e}'
                        | '\u{2066}'..='\u{206f}'
                )
        })
}

pub(super) fn parse_instructions_write_response(
    response: &Value,
    expected_content: &str,
) -> Result<InstructionsWriteReceipt, RpcError> {
    let invalid = || RpcError::message("Harness context/instructions/write 响应无效");
    let object = response.as_object().ok_or_else(invalid)?;
    let path = object
        .get("path")
        .and_then(Value::as_str)
        .filter(|value| valid_path(value))
        .ok_or_else(invalid)?
        .to_owned();
    let status = match object.get("status").and_then(Value::as_str) {
        Some("loaded") => "loaded",
        Some("empty") => "empty",
        _ => return Err(invalid()),
    };
    let bytes = object
        .get("bytes")
        .and_then(Value::as_u64)
        .filter(|value| *value <= MAX_SAFE_INTEGER && *value == expected_content.len() as u64)
        .ok_or_else(invalid)?;
    if bytes > MAX_INSTRUCTIONS_BYTES as u64 {
        return Err(invalid());
    }
    let limit_bytes = object
        .get("limitBytes")
        .and_then(Value::as_u64)
        .filter(|value| {
            *value > 0 && *value <= MAX_SAFE_INTEGER && *value <= MAX_INSTRUCTIONS_BYTES as u64
        })
        .ok_or_else(invalid)?;
    if bytes > limit_bytes {
        return Err(invalid());
    }
    let digest = object
        .get("digest")
        .and_then(Value::as_str)
        .filter(|value| valid_digest(value))
        .ok_or_else(invalid)?
        .to_owned();
    Ok(InstructionsWriteReceipt {
        path,
        status,
        bytes,
        limit_bytes,
        digest,
    })
}

pub(super) fn accepts_instructions_write(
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
    use serde_json::json;

    fn view(status: &'static str, digest: Option<&str>) -> WorkspaceInstructionsView {
        WorkspaceInstructionsView {
            path: ".boss-harness/CONTEXT.md".to_owned(),
            path_preferred: ".boss-harness/CONTEXT.md".to_owned(),
            content: "private body".to_owned(),
            status,
            bytes: Some(12),
            limit_bytes: 8192,
            digest: digest.map(str::to_owned),
        }
    }

    fn receipt() -> Value {
        json!({
            "path": ".boss-harness/CONTEXT.md",
            "status": "loaded",
            "bytes": 7,
            "limitBytes": 8192,
            "digest": "b".repeat(64)
        })
    }

    #[test]
    fn params_include_null_or_digest_only() {
        assert_eq!(
            instructions_write_params("hello", None),
            json!({"content": "hello", "expectedDigest": null})
        );
        assert_eq!(
            instructions_write_params("hello", Some("abc")),
            json!({"content": "hello", "expectedDigest": "abc"})
        );
    }

    #[test]
    fn editability_requires_digest_or_confirmed_absent_file() {
        assert!(instructions_editable(&view("loaded", Some("a"))));
        assert!(instructions_editable(&view("too_large", Some("a"))));
        assert!(instructions_editable(&view("empty", None)));
        assert!(!instructions_editable(&view("unreadable", None)));
        assert!(!instructions_editable(&view("too_large", None)));
    }

    #[test]
    fn save_requires_editable_view_and_byte_limit() {
        assert!(instructions_can_save(&view("loaded", Some("a")), "hello"));
        assert!(instructions_can_save(&view("empty", None), ""));
        assert!(instructions_can_save(
            &view("loaded", Some("a")),
            &"x".repeat(8192)
        ));
        assert!(!instructions_can_save(
            &view("loaded", Some("a")),
            &"x".repeat(8193)
        ));
        assert!(!instructions_can_save(
            &view("loaded", Some("a")),
            &"汉".repeat(2731)
        ));
        assert!(instructions_can_save(
            &view("loaded", Some("a")),
            &"汉".repeat(2730)
        ));
        assert!(!instructions_can_save(&view("unreadable", None), "hello"));
    }

    #[test]
    fn parses_strict_receipt_without_exposing_digest_in_debug() {
        let parsed =
            parse_instructions_write_response(&receipt(), "content").expect("valid receipt");
        assert_eq!(parsed.status, "loaded");
        assert_eq!(parsed.bytes, 7);
        assert_eq!(parsed.limit_bytes, 8192);
        let debug = format!("{parsed:?}");
        assert!(!debug.contains(&"b".repeat(64)));
    }

    #[test]
    fn rejects_malformed_or_mismatched_receipts() {
        for response in [
            json!([]),
            json!({}),
            json!({"path":"","status":"loaded","bytes":7,"limitBytes":8192,"digest":"b".repeat(64)}),
            json!({"path":".boss-harness/CONTEXT.md\u{202e}","status":"loaded","bytes":7,"limitBytes":8192,"digest":"b".repeat(64)}),
            json!({"path":".boss-harness/CONTEXT.md","status":"unreadable","bytes":7,"limitBytes":8192,"digest":"b".repeat(64)}),
            json!({"path":".boss-harness/CONTEXT.md","status":"loaded","bytes":8,"limitBytes":8192,"digest":"b".repeat(64)}),
            json!({"path":".boss-harness/CONTEXT.md","status":"loaded","bytes":7,"limitBytes":0,"digest":"b".repeat(64)}),
            json!({"path":".boss-harness/CONTEXT.md","status":"loaded","bytes":7,"limitBytes":8193,"digest":"b".repeat(64)}),
            json!({"path":".boss-harness/CONTEXT.md","status":"loaded","bytes":7,"limitBytes":8192,"digest":"B".repeat(64)}),
            json!({"path":".boss-harness/CONTEXT.md","status":"loaded","bytes":7,"limitBytes":8192,"digest":null}),
        ] {
            assert!(parse_instructions_write_response(&response, "content").is_err());
        }
    }

    #[test]
    fn maps_errors_to_fixed_text_and_gates_refresh() {
        let error = |code: Option<i64>, data: Option<Value>| RpcError {
            message: "rpc error with private body".to_owned(),
            code,
            data,
        };
        assert_eq!(
            instructions_write_error_text(&error(Some(-32601), None)),
            INSTRUCTIONS_WRITE_UNSUPPORTED
        );
        assert_eq!(
            instructions_write_error_text(&error(
                Some(-32004),
                Some(json!({"code": "WORKSPACE_INSTRUCTIONS_CONFLICT"}))
            )),
            INSTRUCTIONS_WRITE_CONFLICT
        );
        assert_eq!(
            instructions_write_error_text(&error(
                Some(-32004),
                Some(json!({"code": "WORKSPACE_INSTRUCTIONS_INVALID"}))
            )),
            INSTRUCTIONS_WRITE_REJECTED
        );
        assert_eq!(
            instructions_write_error_text(&error(Some(-32004), Some(json!({"code": "OTHER"})))),
            INSTRUCTIONS_WRITE_UNCONFIRMED
        );
        assert_eq!(
            instructions_write_error_text(&error(None, None)),
            INSTRUCTIONS_WRITE_UNCONFIRMED
        );
        for code in [Some(-32601), Some(-32004), None] {
            let text = instructions_write_error_text(&error(code, None));
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
        }
        let ok = parse_instructions_write_response(&receipt(), "content");
        assert!(instructions_write_should_refresh(&ok));
        assert!(instructions_write_should_refresh(&Err(error(
            Some(-32004),
            Some(json!({"code": "WORKSPACE_INSTRUCTIONS_CONFLICT"}))
        ))));
        assert!(!instructions_write_should_refresh(&Err(error(
            Some(-32601),
            None
        ))));
        assert!(!instructions_write_should_refresh(&Err(error(None, None))));
        assert!(!instructions_write_should_refresh(&Err(error(
            Some(-32004),
            Some(json!({"code": "OTHER"}))
        ))));
    }

    #[test]
    fn binds_generation_request_and_thread() {
        assert!(accepts_instructions_write(2, 2, 5, 5, "t1", Some("t1")));
        assert!(!accepts_instructions_write(1, 2, 5, 5, "t1", Some("t1")));
        assert!(!accepts_instructions_write(2, 2, 4, 5, "t1", Some("t1")));
        assert!(!accepts_instructions_write(2, 2, 5, 5, "t1", None));
        assert!(!accepts_instructions_write(2, 2, 5, 5, "t1", Some("t2")));
    }
}
