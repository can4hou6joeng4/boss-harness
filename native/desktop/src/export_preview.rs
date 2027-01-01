use serde_json::Value;

use crate::RpcError;

const MAX_ID_CHARS: usize = 200;
const MAX_FILE_NAME_CHARS: usize = 200;
const MIN_EXPORT_BYTES: u64 = 64 * 1024;
const MAX_EXPORT_BYTES: u64 = 768 * 1024;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

pub(super) const EXPORT_UNSUPPORTED: &str = "当前内核不支持会话导出";
pub(super) const EXPORT_REJECTED: &str = "会话导出被拒绝，请调整参数后重试";
pub(super) const EXPORT_UNCONFIRMED: &str = "会话导出结果未确认，请稍后重新生成，不会自动重试";
pub(super) const EXPORT_INVALID: &str = "内核返回的会话导出格式无法识别";
pub(super) const EXPORT_TOOL_RESULTS_CONFIRM: &str = "包含工具结果明文前必须勾选确认";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum ExportView {
    Log,
    Branch,
}

impl ExportView {
    pub(super) fn wire(self) -> &'static str {
        match self {
            ExportView::Log => "log",
            ExportView::Branch => "branch",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum ExportFormat {
    Markdown,
    Json,
    Html,
}

impl ExportFormat {
    pub(super) fn wire(self) -> &'static str {
        match self {
            ExportFormat::Markdown => "markdown",
            ExportFormat::Json => "json",
            ExportFormat::Html => "html",
        }
    }

    fn media_type(self) -> &'static str {
        match self {
            ExportFormat::Markdown => "text/markdown",
            ExportFormat::Json => "application/json",
            ExportFormat::Html => "text/html",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct ExportRequest {
    pub(super) view: ExportView,
    pub(super) format: ExportFormat,
    pub(super) include_tool_results: bool,
}

impl ExportRequest {
    pub(super) fn same_options(self, other: ExportRequest) -> bool {
        self == other
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct ExportRedactions {
    pub(super) secrets: u64,
    pub(super) environment: u64,
    pub(super) paths: u64,
    pub(super) personal_info: u64,
}

#[derive(Clone, PartialEq, Eq)]
pub(super) struct ExportPreview {
    pub(super) thread_id: String,
    pub(super) view: ExportView,
    pub(super) format: ExportFormat,
    pub(super) media_type: &'static str,
    pub(super) suggested_file_name: String,
    pub(super) content: String,
    pub(super) bytes: u64,
    pub(super) max_bytes: u64,
    pub(super) truncated: bool,
    pub(super) turn_count: u64,
    pub(super) exported_turn_count: u64,
    pub(super) tool_results_included: bool,
    pub(super) redactions: ExportRedactions,
}

impl std::fmt::Debug for ExportPreview {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("ExportPreview")
            .field("thread_id", &self.thread_id)
            .field("view", &self.view)
            .field("format", &self.format)
            .field("suggested_file_name", &self.suggested_file_name)
            .field("content", &"[redacted]")
            .field("bytes", &self.bytes)
            .field("max_bytes", &self.max_bytes)
            .field("truncated", &self.truncated)
            .field("turn_count", &self.turn_count)
            .field("exported_turn_count", &self.exported_turn_count)
            .field("tool_results_included", &self.tool_results_included)
            .field("redactions", &self.redactions)
            .finish()
    }
}

pub(super) fn export_request_params(thread_id: &str, request: ExportRequest) -> Value {
    serde_json::json!({
        "threadId": thread_id,
        "view": request.view.wire(),
        "format": request.format.wire(),
        "includeToolResults": request.include_tool_results,
    })
}

pub(super) fn export_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => EXPORT_UNSUPPORTED,
        Some(-32602 | -32003 | -32004 | -32005) => EXPORT_REJECTED,
        _ => EXPORT_UNCONFIRMED,
    }
}

pub(super) fn export_can_submit(
    confirmed_tool_results: bool,
    request: ExportRequest,
    busy: bool,
) -> bool {
    !busy && (!request.include_tool_results || confirmed_tool_results)
}

fn safe_file_name(value: &str) -> Option<String> {
    let length = value.chars().count();
    if length == 0 || length > MAX_FILE_NAME_CHARS {
        return None;
    }
    let clean: String = value
        .chars()
        .filter(|character| {
            !character.is_control()
                && !matches!(
                    character,
                    '\u{061c}'
                        | '\u{200e}'
                        | '\u{200f}'
                        | '\u{202a}'..='\u{202e}'
                        | '\u{2066}'..='\u{206f}'
                )
        })
        .collect();
    if clean.is_empty() || clean == "." || clean == ".." || clean.contains(['/', '\\']) {
        return None;
    }
    Some(clean)
}

fn count(value: Option<&Value>) -> Option<u64> {
    value
        .and_then(Value::as_u64)
        .filter(|value| *value <= MAX_SAFE_INTEGER)
}

pub(super) fn parse_export_response(
    response: &Value,
    expected_thread_id: &str,
    request: ExportRequest,
) -> Result<ExportPreview, String> {
    let invalid = || EXPORT_INVALID.to_owned();
    let object = response.as_object().ok_or_else(invalid)?;
    let thread_id = object
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| {
            let length = value.chars().count();
            length > 0 && length <= MAX_ID_CHARS && *value == expected_thread_id
        })
        .ok_or_else(invalid)?;
    if object.get("view").and_then(Value::as_str) != Some(request.view.wire())
        || object.get("format").and_then(Value::as_str) != Some(request.format.wire())
    {
        return Err(invalid());
    }
    let expected_tool_results = if request.include_tool_results {
        "included"
    } else {
        "omitted"
    };
    if object.get("toolResults").and_then(Value::as_str) != Some(expected_tool_results) {
        return Err(invalid());
    }
    if object.get("mediaType").and_then(Value::as_str) != Some(request.format.media_type()) {
        return Err(invalid());
    }
    let content = object
        .get("content")
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
        .ok_or_else(invalid)?;
    let content_bytes = content.len() as u64;
    if content_bytes > MAX_EXPORT_BYTES {
        return Err(invalid());
    }
    let bytes = count(object.get("bytes")).ok_or_else(invalid)?;
    if bytes != content_bytes {
        return Err(invalid());
    }
    let max_bytes = count(object.get("maxBytes")).ok_or_else(invalid)?;
    if !(MIN_EXPORT_BYTES..=MAX_EXPORT_BYTES).contains(&max_bytes) {
        return Err(invalid());
    }
    let truncated = object
        .get("truncated")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    let turn_count = count(object.get("turnCount")).ok_or_else(invalid)?;
    let exported_turn_count = count(object.get("exportedTurnCount")).ok_or_else(invalid)?;
    if exported_turn_count > turn_count {
        return Err(invalid());
    }
    let suggested_file_name = object
        .get("suggestedFileName")
        .and_then(Value::as_str)
        .and_then(safe_file_name)
        .ok_or_else(invalid)?;
    let redactions = object
        .get("redactions")
        .and_then(Value::as_object)
        .ok_or_else(invalid)?;
    let redaction = |key: &str| count(redactions.get(key)).ok_or_else(invalid);
    let redactions = ExportRedactions {
        secrets: redaction("secrets")?,
        environment: redaction("environment")?,
        paths: redaction("paths")?,
        personal_info: redaction("personalInfo")?,
    };
    Ok(ExportPreview {
        thread_id: thread_id.to_owned(),
        view: request.view,
        format: request.format,
        media_type: request.format.media_type(),
        suggested_file_name,
        content: content.to_owned(),
        bytes,
        max_bytes,
        truncated,
        turn_count,
        exported_turn_count,
        tool_results_included: request.include_tool_results,
        redactions,
    })
}

pub(super) fn accepts_export_preview(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_options: ExportRequest,
    current_options: ExportRequest,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && event_options.same_options(current_options)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn request() -> ExportRequest {
        ExportRequest {
            view: ExportView::Log,
            format: ExportFormat::Markdown,
            include_tool_results: false,
        }
    }

    fn response() -> Value {
        json!({
            "threadId": "thread-1",
            "view": "log",
            "format": "markdown",
            "mediaType": "text/markdown",
            "suggestedFileName": "boss-harness-session-thread-1-log.md",
            "content": "private exported body",
            "bytes": 21,
            "maxBytes": 524288,
            "truncated": false,
            "turnCount": 3,
            "exportedTurnCount": 2,
            "toolResults": "omitted",
            "redactions": {"secrets": 1, "environment": 0, "paths": 2, "personalInfo": 0}
        })
    }

    #[test]
    fn params_carry_only_export_fields() {
        assert_eq!(
            export_request_params("thread-1", request()),
            json!({"threadId":"thread-1","view":"log","format":"markdown","includeToolResults":false})
        );
    }

    #[test]
    fn parses_and_redacts_export_body() {
        let preview = parse_export_response(&response(), "thread-1", request()).expect("valid");
        assert_eq!(preview.bytes, 21);
        assert_eq!(preview.redactions.paths, 2);
        assert!(!preview.truncated);
        let rendered = format!("{preview:?}");
        assert!(!rendered.contains("private exported body"));
    }

    #[test]
    fn rejects_mismatched_or_malformed_receipts() {
        let mut cases = Vec::new();
        for (field, value) in [
            ("threadId", json!("thread-2")),
            ("view", json!("branch")),
            ("format", json!("json")),
            ("mediaType", json!("application/json")),
            ("content", json!("")),
            ("bytes", json!(22)),
            ("maxBytes", json!(1024)),
            ("maxBytes", json!(786433)),
            ("truncated", json!("no")),
            ("turnCount", json!(1)),
            ("exportedTurnCount", json!(4)),
            ("toolResults", json!("included")),
            ("suggestedFileName", json!("a/b.md")),
            ("suggestedFileName", json!("")),
            ("redactions", json!({"secrets": 1})),
            (
                "redactions",
                json!({"secrets": -1, "environment": 0, "paths": 0, "personalInfo": 0}),
            ),
        ] {
            let mut item = response();
            item[field] = value;
            cases.push(item);
        }
        for case in cases {
            assert!(parse_export_response(&case, "thread-1", request()).is_err());
        }
        assert!(parse_export_response(&json!({}), "thread-1", request()).is_err());
        let mut included = response();
        included["toolResults"] = json!("included");
        let with_tools = ExportRequest {
            include_tool_results: true,
            ..request()
        };
        assert!(parse_export_response(&included, "thread-1", with_tools).is_ok());
        let mut too_long = response();
        too_long["content"] = json!("x".repeat(768 * 1024 + 1));
        too_long["bytes"] = json!(768 * 1024 + 1);
        assert!(parse_export_response(&too_long, "thread-1", request()).is_err());
    }

    #[test]
    fn maps_errors_and_requires_tool_result_confirmation() {
        let error = |code: Option<i64>| RpcError {
            message: "rpc error with private body".to_owned(),
            code,
            data: None,
        };
        assert_eq!(export_error_text(&error(Some(-32601))), EXPORT_UNSUPPORTED);
        assert_eq!(export_error_text(&error(Some(-32602))), EXPORT_REJECTED);
        assert_eq!(export_error_text(&error(None)), EXPORT_UNCONFIRMED);
        for code in [Some(-32601), Some(-32602), None] {
            let text = export_error_text(&error(code));
            assert!(!text.contains("private"));
        }
        let with_tools = ExportRequest {
            include_tool_results: true,
            ..request()
        };
        assert!(export_can_submit(false, request(), false));
        assert!(!export_can_submit(false, with_tools, false));
        assert!(export_can_submit(true, with_tools, false));
        assert!(!export_can_submit(true, request(), true));
    }

    #[test]
    fn binds_generation_request_thread_and_options() {
        let current = request();
        assert!(accepts_export_preview(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            current,
            current
        ));
        assert!(!accepts_export_preview(
            1,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            current,
            current
        ));
        assert!(!accepts_export_preview(
            2,
            2,
            4,
            5,
            "thread-1",
            Some("thread-1"),
            current,
            current
        ));
        assert!(!accepts_export_preview(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-2"),
            current,
            current
        ));
        let other = ExportRequest {
            format: ExportFormat::Json,
            ..current
        };
        assert!(!accepts_export_preview(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            current,
            other
        ));
    }
}
