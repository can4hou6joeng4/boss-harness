use serde_json::Value;

const MAX_RESPONSE_BYTES: usize = 256 * 1024;
const MAX_PATH_CHARS: usize = 4096;
const MAX_CONTENT_CHARS: usize = 8192;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

pub(super) const INSTRUCTIONS_UNSUPPORTED: &str = "当前内核不支持读取工作区说明";
pub(super) const INSTRUCTIONS_READ_FAILED: &str = "工作区说明读取失败";
pub(super) const INSTRUCTIONS_BUSY: &str = "工作区说明读取繁忙，请稍后重试";

#[derive(Clone, PartialEq, Eq)]
pub(super) struct WorkspaceInstructionsView {
    pub(super) path: String,
    pub(super) path_preferred: String,
    pub(super) content: String,
    pub(super) status: &'static str,
    pub(super) bytes: Option<u64>,
    pub(super) limit_bytes: u64,
    pub(super) digest: Option<String>,
}

impl std::fmt::Debug for WorkspaceInstructionsView {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("WorkspaceInstructionsView")
            .field("path", &self.path)
            .field("path_preferred", &self.path_preferred)
            .field("content", &"[redacted]")
            .field("status", &self.status)
            .field("bytes", &self.bytes)
            .field("limit_bytes", &self.limit_bytes)
            .field("digest", &self.digest.as_ref().map(|_| "[redacted]"))
            .finish()
    }
}

fn has_bidi_or_control(value: &str, allow_newline: bool) -> bool {
    value.chars().any(|character| {
        if allow_newline && matches!(character, '\n' | '\t') {
            return false;
        }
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

fn format_path(value: &str) -> Option<String> {
    let length = value.chars().count();
    (length > 0 && length <= MAX_PATH_CHARS && !has_bidi_or_control(value, false))
        .then(|| value.to_owned())
}

fn format_content(value: &str) -> Option<String> {
    if value.chars().count() > MAX_CONTENT_CHARS {
        return None;
    }
    Some(
        value
            .chars()
            .filter(|character| !has_bidi_or_control(&character.to_string(), true))
            .collect(),
    )
}

fn is_digest(value: &Value) -> bool {
    match value {
        Value::Null => true,
        Value::String(text) => {
            text.len() == 64
                && text
                    .bytes()
                    .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
        }
        _ => false,
    }
}

pub(super) fn instructions_error_text(code: Option<i64>) -> &'static str {
    if code == Some(-32601) {
        INSTRUCTIONS_UNSUPPORTED
    } else {
        INSTRUCTIONS_READ_FAILED
    }
}

pub(super) fn parse_instructions_read(
    response: &Value,
) -> Result<WorkspaceInstructionsView, String> {
    let encoded = serde_json::to_vec(response).map_err(|_| INSTRUCTIONS_READ_FAILED.to_owned())?;
    if encoded.len() > MAX_RESPONSE_BYTES {
        return Err(INSTRUCTIONS_READ_FAILED.to_owned());
    }
    let object = response
        .as_object()
        .ok_or_else(|| INSTRUCTIONS_READ_FAILED.to_owned())?;
    let path = object
        .get("path")
        .and_then(Value::as_str)
        .and_then(format_path)
        .ok_or_else(|| INSTRUCTIONS_READ_FAILED.to_owned())?;
    let path_preferred = object
        .get("pathPreferred")
        .and_then(Value::as_str)
        .and_then(format_path)
        .ok_or_else(|| INSTRUCTIONS_READ_FAILED.to_owned())?;
    let status = match object.get("status").and_then(Value::as_str) {
        Some("loaded") => "loaded",
        Some("empty") => "empty",
        Some("too_large") => "too_large",
        Some("unreadable") => "unreadable",
        _ => return Err(INSTRUCTIONS_READ_FAILED.to_owned()),
    };
    let raw_content = object
        .get("content")
        .and_then(Value::as_str)
        .ok_or_else(|| INSTRUCTIONS_READ_FAILED.to_owned())?;
    let content = format_content(raw_content).ok_or_else(|| INSTRUCTIONS_READ_FAILED.to_owned())?;
    if !matches!(status, "loaded" | "empty") && !raw_content.is_empty() {
        return Err(INSTRUCTIONS_READ_FAILED.to_owned());
    }
    let bytes = match object
        .get("bytes")
        .ok_or_else(|| INSTRUCTIONS_READ_FAILED.to_owned())?
    {
        Value::Null => None,
        value => Some(
            value
                .as_u64()
                .filter(|value| *value <= MAX_SAFE_INTEGER)
                .ok_or_else(|| INSTRUCTIONS_READ_FAILED.to_owned())?,
        ),
    };
    let limit_bytes = object
        .get("limitBytes")
        .and_then(Value::as_u64)
        .filter(|value| *value <= MAX_SAFE_INTEGER)
        .ok_or_else(|| INSTRUCTIONS_READ_FAILED.to_owned())?;
    let digest = object
        .get("digest")
        .ok_or_else(|| INSTRUCTIONS_READ_FAILED.to_owned())?;
    if !is_digest(digest) {
        return Err(INSTRUCTIONS_READ_FAILED.to_owned());
    }
    Ok(WorkspaceInstructionsView {
        path,
        path_preferred,
        content,
        status,
        bytes,
        limit_bytes,
        digest: digest.as_str().map(str::to_owned),
    })
}

pub(super) fn accepts_instructions_read(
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

    fn response() -> Value {
        json!({
            "path": ".boss-harness/AGENTS.md",
            "pathPreferred": "AGENTS.md",
            "content": "private instruction body\nline two",
            "status": "loaded",
            "digest": "a".repeat(64),
            "bytes": 42,
            "limitBytes": 8192
        })
    }

    fn parse(response: &Value) -> Result<WorkspaceInstructionsView, String> {
        parse_instructions_read(response)
    }

    #[test]
    fn parses_loaded_instructions_and_detects_legacy_path() {
        let view = parse(&response()).expect("valid receipt");
        assert_eq!(view.path, ".boss-harness/AGENTS.md");
        assert_eq!(view.path_preferred, "AGENTS.md");
        assert_ne!(view.path, view.path_preferred);
        assert_eq!(view.status, "loaded");
        assert_eq!(view.bytes, Some(42));
        assert_eq!(view.limit_bytes, 8192);
        assert_eq!(view.digest.as_deref(), Some("a".repeat(64).as_str()));
        assert!(view.content.contains("private instruction body"));
        let debug = format!("{view:?}");
        assert!(!debug.contains("private instruction body"));
        assert!(debug.contains("[redacted]"));
        assert!(!debug.contains(&"a".repeat(64)));
    }

    #[test]
    fn accepts_all_documented_statuses_and_nullable_fields() {
        for (status, content) in [
            ("loaded", "body"),
            ("empty", ""),
            ("too_large", ""),
            ("unreadable", ""),
        ] {
            let mut receipt = response();
            receipt["status"] = json!(status);
            receipt["content"] = json!(content);
            receipt["bytes"] = Value::Null;
            receipt["digest"] = Value::Null;
            assert!(parse(&receipt).is_ok(), "status {status}");
        }
    }

    #[test]
    fn rejects_malformed_receipts() {
        let cases = [
            json!([]),
            json!({}),
            {
                let mut r = response();
                r["path"] = json!("");
                r
            },
            {
                let mut r = response();
                r["path"] = json!("x".repeat(4097));
                r
            },
            {
                let mut r = response();
                r["pathPreferred"] = json!(1);
                r
            },
            {
                let mut r = response();
                r["status"] = json!("unknown");
                r
            },
            {
                let mut r = response();
                r["bytes"] = json!(-1);
                r
            },
            {
                let mut r = response();
                r["limitBytes"] = json!(null);
                r
            },
            {
                let mut r = response();
                r["digest"] = json!("A".repeat(64));
                r
            },
            {
                let mut r = response();
                r["digest"] = json!("abc");
                r
            },
            {
                let mut r = response();
                r["content"] = json!("x".repeat(8193));
                r
            },
            {
                let mut r = response();
                r["status"] = json!("too_large");
                r
            },
            {
                let mut r = response();
                r["path"] = json!("AGENTS.md\u{202e}");
                r
            },
        ];
        for receipt in cases {
            assert!(parse(&receipt).is_err());
        }
    }

    #[test]
    fn filters_controls_and_bidi_but_keeps_newlines() {
        let mut receipt = response();
        receipt["content"] = json!("line one\n\tline\u{0007} two\u{202e}\nline three");
        let view = parse(&receipt).expect("sanitized receipt");
        assert_eq!(view.content, "line one\n\tline two\nline three");
    }

    #[test]
    fn maps_errors_without_echoing_body() {
        assert_eq!(
            instructions_error_text(Some(-32601)),
            INSTRUCTIONS_UNSUPPORTED
        );
        assert_eq!(
            instructions_error_text(Some(-32000)),
            INSTRUCTIONS_READ_FAILED
        );
        assert!(!INSTRUCTIONS_READ_FAILED.contains("private"));
    }

    #[test]
    fn binds_generation_request_and_thread() {
        assert!(accepts_instructions_read(2, 2, 5, 5, "t1", Some("t1")));
        assert!(!accepts_instructions_read(1, 2, 5, 5, "t1", Some("t1")));
        assert!(!accepts_instructions_read(2, 2, 4, 5, "t1", Some("t1")));
        assert!(!accepts_instructions_read(2, 2, 5, 5, "t1", None));
        assert!(!accepts_instructions_read(2, 2, 5, 5, "t1", Some("t2")));
    }
}
