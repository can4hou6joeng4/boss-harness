use serde_json::Value;

use crate::RpcError;

const MAX_ID_CHARS: usize = 200;
const MAX_SUMMARY_CHARS: usize = 4000;
const MAX_CURSOR_CHARS: usize = 2048;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;
pub(super) const CHUNK_LIMIT: usize = 16384;
pub(super) const MAX_WHOLE_RESULT_CHARS: u64 = 1_000_000;
const MIN_WHOLE_CHUNK_CHARS: u64 = 1024;

pub(super) const TOOL_RESULT_READ_FAILED: &str = "工具结果读取失败";
pub(super) const TOOL_RESULT_VERSION_CHANGED: &str = "结果版本已变化，请重新打开聊天后查看";
pub(super) const TOOL_RESULT_CHUNK_INVALID: &str = "结果分段无效";
pub(super) const TOOL_RESULT_CHUNK_INCOMPLETE: &str = "结果分段不完整，请重试";
pub(super) const TOOL_RESULT_CHUNK_ORDER: &str = "结果分段顺序已变化，请重新读取第一段";
pub(super) const TOOL_RESULT_STALE: &str = "结果版本已变化，请重新打开聊天并核对当前引用后查看";
pub(super) const TOOL_RESULT_HISTORY_LIMIT: &str = "工具结果历史已超出可读取范围";
pub(super) const TOOL_RESULT_UNCONFIRMED: &str =
    "工具结果读取结果未确认，请重新读取核对后再试，不会自动重试";
pub(super) const TOOL_RESULT_BUSY: &str = "请求未能发出，请稍后重试";
pub(super) const TOOL_RESULT_TOO_LARGE: &str = "结果超过整体复制上限（1,000,000 字符），请分段查看";
pub(super) const TOOL_RESULT_BAD_REFERENCE: &str = "结果引用无效，请分段查看";
pub(super) const TOOL_RESULT_EARLY_END: &str = "结果分段提前结束，请分段查看";
pub(super) const TOOL_RESULT_BUDGET: &str = "结果分段数量异常，请分段查看";

#[derive(Clone, PartialEq, Eq)]
pub(super) struct ToolResultReference {
    pub(super) thread_id: String,
    pub(super) item_id: String,
    pub(super) sha256: String,
    pub(super) byte_length: u64,
    pub(super) character_length: u64,
}

impl std::fmt::Debug for ToolResultReference {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("ToolResultReference")
            .field("thread_id", &self.thread_id)
            .field("item_id", &self.item_id)
            .field("sha256", &self.sha256)
            .field("byte_length", &self.byte_length)
            .field("character_length", &self.character_length)
            .finish()
    }
}

#[derive(Clone, PartialEq, Eq)]
pub(super) struct ToolResultChunk {
    pub(super) text: String,
    pub(super) offset: u64,
    pub(super) next_cursor: Option<String>,
}

impl std::fmt::Debug for ToolResultChunk {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("ToolResultChunk")
            .field("text", &"[redacted]")
            .field("offset", &self.offset)
            .field("next_cursor", &self.next_cursor)
            .finish()
    }
}

fn valid_item_id(value: &str) -> bool {
    let length = value.len();
    (1..=MAX_ID_CHARS).contains(&length)
        && value
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || byte == b'_' || byte == b'-')
}

fn valid_sha256(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

fn valid_cursor(value: &str) -> bool {
    value.starts_with("tr1_") && value.len() <= MAX_CURSOR_CHARS
}

fn safe_uint(value: &Value) -> Option<u64> {
    value.as_u64().filter(|number| *number <= MAX_SAFE_INTEGER)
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

pub(super) fn parse_tool_result_reference(value: &Value) -> Option<ToolResultReference> {
    let object = value.as_object()?;
    if object.get("encoding").and_then(Value::as_str) != Some("json") {
        return None;
    }
    let thread_id = object
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| valid_item_id(value))?;
    let item_id = object
        .get("itemId")
        .and_then(Value::as_str)
        .filter(|value| valid_item_id(value))?;
    let sha256 = object
        .get("sha256")
        .and_then(Value::as_str)
        .filter(|value| valid_sha256(value))?;
    let byte_length = object.get("byteLength").and_then(safe_uint)?;
    let character_length = object.get("characterLength").and_then(safe_uint)?;
    if character_length < 1 || byte_length < character_length {
        return None;
    }
    Some(ToolResultReference {
        thread_id: thread_id.to_owned(),
        item_id: item_id.to_owned(),
        sha256: sha256.to_owned(),
        byte_length,
        character_length,
    })
}

/// Projects a toolCall item into its bounded summary text and optional result reference.
/// Malformed optional fields are ignored rather than failing the whole thread read.
pub(super) fn parse_tool_call_item(
    item: &Value,
    thread_id: &str,
    item_id: &str,
) -> (String, Option<ToolResultReference>) {
    let summary = item
        .get("resultSummary")
        .and_then(Value::as_str)
        .and_then(|value| controlled_text(value.trim(), MAX_SUMMARY_CHARS))
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| "工具调用记录".to_owned());
    let reference = item
        .get("resultRef")
        .and_then(parse_tool_result_reference)
        .filter(|reference| reference.thread_id == thread_id && reference.item_id == item_id);
    (summary, reference)
}

pub(super) fn tool_result_chunk_params(
    reference: &ToolResultReference,
    cursor: Option<&str>,
) -> Value {
    let mut params = serde_json::json!({
        "threadId": reference.thread_id,
        "itemId": reference.item_id,
        "sha256": reference.sha256,
        "limit": CHUNK_LIMIT,
    });
    if let Some(cursor) = cursor {
        params["cursor"] = Value::String(cursor.to_owned());
    }
    params
}

pub(super) fn tool_result_cursor_valid(cursor: Option<&str>) -> bool {
    cursor.is_none_or(valid_cursor)
}

pub(super) fn parse_tool_result_chunk(
    response: &Value,
    expected: &ToolResultReference,
    cursor: Option<&str>,
) -> Result<ToolResultChunk, String> {
    let object = response
        .as_object()
        .ok_or_else(|| TOOL_RESULT_VERSION_CHANGED.to_owned())?;
    let actual = object
        .get("resultRef")
        .and_then(parse_tool_result_reference)
        .ok_or_else(|| TOOL_RESULT_VERSION_CHANGED.to_owned())?;
    if actual != *expected {
        return Err(TOOL_RESULT_VERSION_CHANGED.to_owned());
    }
    let text = object
        .get("text")
        .and_then(Value::as_str)
        .ok_or_else(|| TOOL_RESULT_CHUNK_INVALID.to_owned())?;
    let offset = object
        .get("offset")
        .and_then(safe_uint)
        .ok_or_else(|| TOOL_RESULT_CHUNK_INVALID.to_owned())?;
    match cursor {
        None if offset != 0 => return Err(TOOL_RESULT_CHUNK_INVALID.to_owned()),
        Some(_) if offset == 0 => return Err(TOOL_RESULT_CHUNK_INVALID.to_owned()),
        _ => {}
    }
    let length = text.chars().count() as u64;
    let end = offset
        .checked_add(length)
        .ok_or_else(|| TOOL_RESULT_CHUNK_INCOMPLETE.to_owned())?;
    if length < 1 || length > CHUNK_LIMIT as u64 || end > expected.character_length {
        return Err(TOOL_RESULT_CHUNK_INCOMPLETE.to_owned());
    }
    let next_cursor = match object.get("nextCursor") {
        Some(Value::Null) => {
            if end != expected.character_length {
                return Err(TOOL_RESULT_CHUNK_INCOMPLETE.to_owned());
            }
            None
        }
        Some(Value::String(next)) => {
            if !valid_cursor(next)
                || cursor == Some(next.as_str())
                || end >= expected.character_length
            {
                return Err(TOOL_RESULT_CHUNK_INCOMPLETE.to_owned());
            }
            Some(next.clone())
        }
        _ => return Err(TOOL_RESULT_CHUNK_INCOMPLETE.to_owned()),
    };
    Ok(ToolResultChunk {
        text: text.to_owned(),
        offset,
        next_cursor,
    })
}

pub(super) fn whole_result_budget(character_length: u64) -> u64 {
    character_length.div_ceil(MIN_WHOLE_CHUNK_CHARS) + 8
}

pub(super) fn whole_result_precheck(reference: &ToolResultReference) -> Result<(), &'static str> {
    if reference.character_length > MAX_WHOLE_RESULT_CHARS {
        return Err(TOOL_RESULT_TOO_LARGE);
    }
    Ok(())
}

pub(super) fn whole_result_accepts(
    reference: &ToolResultReference,
    expected_offset: u64,
    chunk: &ToolResultChunk,
    chunks_so_far: u64,
) -> Result<(), &'static str> {
    if chunk.offset != expected_offset {
        return Err(TOOL_RESULT_CHUNK_ORDER);
    }
    if chunks_so_far >= whole_result_budget(reference.character_length) {
        return Err(TOOL_RESULT_BUDGET);
    }
    let end = chunk.offset + chunk.text.chars().count() as u64;
    if end > reference.character_length {
        return Err(TOOL_RESULT_CHUNK_INCOMPLETE);
    }
    if chunk.next_cursor.is_none() && end != reference.character_length {
        return Err(TOOL_RESULT_EARLY_END);
    }
    Ok(())
}

pub(super) fn stale_result_error(error: &RpcError) -> bool {
    if error.code != Some(-32011) {
        return false;
    }
    let Some(data) = error.data.as_ref() else {
        return false;
    };
    data.get("code").and_then(Value::as_str) == Some("STALE_RESULT")
        && data
            .get("currentRef")
            .and_then(parse_tool_result_reference)
            .is_some()
}

pub(super) fn tool_result_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32010) => TOOL_RESULT_HISTORY_LIMIT,
        Some(-32011) if stale_result_error(error) => TOOL_RESULT_STALE,
        _ => TOOL_RESULT_UNCONFIRMED,
    }
}

pub(super) fn tool_result_error_hides_chunk(text: &str) -> bool {
    text == TOOL_RESULT_UNCONFIRMED
        || text == TOOL_RESULT_STALE
        || text == TOOL_RESULT_VERSION_CHANGED
}

/// Maps a chunk/whole read error to fixed text without echoing RPC messages.
pub(super) fn tool_result_chunk_error_text(error: &RpcError) -> &'static str {
    if error.code.is_some() {
        return tool_result_error_text(error);
    }
    match error.message.as_str() {
        message if message == TOOL_RESULT_VERSION_CHANGED => TOOL_RESULT_VERSION_CHANGED,
        message if message == TOOL_RESULT_CHUNK_INVALID => TOOL_RESULT_CHUNK_INVALID,
        message if message == TOOL_RESULT_CHUNK_INCOMPLETE => TOOL_RESULT_CHUNK_INCOMPLETE,
        message if message == TOOL_RESULT_CHUNK_ORDER => TOOL_RESULT_CHUNK_ORDER,
        message if message == TOOL_RESULT_EARLY_END => TOOL_RESULT_EARLY_END,
        message if message == TOOL_RESULT_BUDGET => TOOL_RESULT_BUDGET,
        message if message == TOOL_RESULT_TOO_LARGE => TOOL_RESULT_TOO_LARGE,
        message if message == TOOL_RESULT_BAD_REFERENCE => TOOL_RESULT_BAD_REFERENCE,
        message if message == TOOL_RESULT_READ_FAILED => TOOL_RESULT_READ_FAILED,
        _ => TOOL_RESULT_UNCONFIRMED,
    }
}

pub(super) fn accepts_tool_result(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_item: &str,
    target_item: Option<&str>,
    event_sha: &str,
    target_sha: Option<&str>,
    event_cursor: Option<&str>,
    pending_cursor: Option<Option<&str>>,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && target_item == Some(event_item)
        && target_sha == Some(event_sha)
        && pending_cursor == Some(event_cursor)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    const SHA: &str = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";

    fn reference() -> ToolResultReference {
        ToolResultReference {
            thread_id: "t1".into(),
            item_id: "item-1".into(),
            sha256: SHA.into(),
            byte_length: 20,
            character_length: 10,
        }
    }

    fn ref_value() -> Value {
        json!({
            "threadId": "t1",
            "itemId": "item-1",
            "encoding": "json",
            "sha256": SHA,
            "byteLength": 20,
            "characterLength": 10
        })
    }

    fn chunk_response(text: &str, offset: u64, next: Option<&str>) -> Value {
        json!({"text": text, "offset": offset, "nextCursor": next, "resultRef": ref_value()})
    }

    #[test]
    fn params_send_only_whitelisted_fields() {
        let params = tool_result_chunk_params(&reference(), None);
        assert_eq!(
            params,
            json!({"threadId": "t1", "itemId": "item-1", "sha256": SHA, "limit": 16384})
        );
        let params = tool_result_chunk_params(&reference(), Some("tr1_abc"));
        assert_eq!(params["cursor"], json!("tr1_abc"));
        assert_eq!(params.as_object().unwrap().len(), 5);
    }

    #[test]
    fn parses_reference_and_rejects_malformed() {
        assert_eq!(parse_tool_result_reference(&ref_value()), Some(reference()));
        for (field, value) in [
            ("encoding", json!("text")),
            ("threadId", json!("bad id")),
            ("itemId", json!("")),
            ("sha256", json!("ABC")),
            ("byteLength", json!(9)),
            ("byteLength", json!(-1)),
            ("characterLength", json!(0)),
            ("characterLength", json!(9007199254740992u64)),
        ] {
            let mut case = ref_value();
            case[field] = value;
            assert!(parse_tool_result_reference(&case).is_none(), "{field}");
        }
    }

    #[test]
    fn projects_tool_call_summary_and_reference() {
        let item = json!({"resultSummary": "  ok  ", "resultRef": ref_value()});
        let (text, reference) = parse_tool_call_item(&item, "t1", "item-1");
        assert_eq!(text, "ok");
        assert!(reference.is_some());
        let (text, reference) = parse_tool_call_item(&json!({}), "t1", "item-1");
        assert_eq!(text, "工具调用记录");
        assert!(reference.is_none());
        let mut foreign = ref_value();
        foreign["threadId"] = json!("t2");
        let (_, reference) = parse_tool_call_item(&json!({"resultRef": foreign}), "t1", "item-1");
        assert!(reference.is_none());
        let long = json!({"resultSummary": "x".repeat(4001)});
        assert_eq!(
            parse_tool_call_item(&long, "t1", "item-1").0,
            "工具调用记录"
        );
    }

    #[test]
    fn validates_chunks_like_electron() {
        let reference = reference();
        let first =
            parse_tool_result_chunk(&chunk_response("0123456789", 0, None), &reference, None)
                .expect("complete single chunk");
        assert_eq!(first.offset, 0);
        assert!(first.next_cursor.is_none());
        let next = parse_tool_result_chunk(
            &chunk_response("01234", 0, Some("tr1_next")),
            &reference,
            None,
        )
        .expect("first of two");
        assert_eq!(next.next_cursor.as_deref(), Some("tr1_next"));
        let second = parse_tool_result_chunk(
            &chunk_response("56789", 5, None),
            &reference,
            Some("tr1_next"),
        )
        .expect("last chunk");
        assert_eq!(second.offset, 5);
        let cases = [
            (chunk_response("0123456789", 1, None), None),
            (
                chunk_response("01234", 0, Some("tr1_next")),
                Some("tr1_next"),
            ),
            (chunk_response("", 0, None), None),
            (chunk_response("0123456789x", 0, None), None),
            (chunk_response("01234", 0, None), None),
            (chunk_response("01234", 0, Some("bad")), None),
            (chunk_response("01234", 0, Some("tr1_x")), Some("tr1_x")),
            (chunk_response("0123456789", 0, Some("tr1_x")), None),
        ];
        for (response, cursor) in cases {
            assert!(
                parse_tool_result_chunk(&response, &reference, cursor).is_err(),
                "{response} cursor={cursor:?}"
            );
        }
        let mut mismatch = chunk_response("0123456789", 0, None);
        mismatch["resultRef"]["sha256"] = json!("f".repeat(64));
        assert_eq!(
            parse_tool_result_chunk(&mismatch, &reference, None),
            Err(TOOL_RESULT_VERSION_CHANGED.to_owned())
        );
        let mut missing = chunk_response("0123456789", 0, None);
        missing.as_object_mut().unwrap().remove("nextCursor");
        assert_eq!(
            parse_tool_result_chunk(&missing, &reference, None),
            Err(TOOL_RESULT_CHUNK_INCOMPLETE.to_owned())
        );
    }

    #[test]
    fn maps_errors_to_fixed_text_and_flags_stale() {
        let stale = RpcError {
            message: "rpc error: -32011".into(),
            code: Some(-32011),
            data: Some(json!({"code": "STALE_RESULT", "currentRef": ref_value()})),
        };
        assert_eq!(tool_result_error_text(&stale), TOOL_RESULT_STALE);
        let stale_invalid = RpcError {
            message: "rpc error: -32011".into(),
            code: Some(-32011),
            data: Some(json!({"code": "STALE_RESULT", "currentRef": {"encoding": "json"}})),
        };
        assert_eq!(
            tool_result_error_text(&stale_invalid),
            TOOL_RESULT_UNCONFIRMED
        );
        let limit = RpcError {
            message: "secret rpc body".into(),
            code: Some(-32010),
            data: None,
        };
        assert_eq!(tool_result_error_text(&limit), TOOL_RESULT_HISTORY_LIMIT);
        let other = RpcError {
            message: "secret rpc body".into(),
            code: Some(-32602),
            data: None,
        };
        assert_eq!(tool_result_error_text(&other), TOOL_RESULT_UNCONFIRMED);
        assert!(!tool_result_error_text(&other).contains("secret"));
    }

    #[test]
    fn guards_bind_generation_request_thread_item_reference_and_cursor() {
        let guard = |generation, request, thread, item, sha, cursor| {
            accepts_tool_result(
                1,
                generation,
                2,
                request,
                "t1",
                Some(thread),
                "item-1",
                Some(item),
                SHA,
                Some(sha),
                cursor,
                Some(cursor),
            )
        };
        assert!(guard(1, 2, "t1", "item-1", SHA, None));
        assert!(guard(1, 2, "t1", "item-1", SHA, Some("tr1_next")));
        assert!(!guard(2, 2, "t1", "item-1", SHA, None));
        assert!(!guard(1, 3, "t1", "item-1", SHA, None));
        assert!(!guard(1, 2, "t2", "item-1", SHA, None));
        assert!(!guard(1, 2, "t1", "item-2", SHA, None));
        assert!(!guard(1, 2, "t1", "item-1", &"f".repeat(64), None));
        assert!(!accepts_tool_result(
            1,
            1,
            2,
            2,
            "t1",
            Some("t1"),
            "item-1",
            Some("item-1"),
            SHA,
            Some(SHA),
            Some("tr1_next"),
            Some(None),
        ));
        assert!(!accepts_tool_result(
            1,
            1,
            2,
            2,
            "t1",
            Some("t1"),
            "item-1",
            Some("item-1"),
            SHA,
            Some(SHA),
            None,
            None,
        ));
    }

    #[test]
    fn whole_read_checks_cap_offset_budget_and_early_end() {
        let reference = reference();
        assert!(whole_result_precheck(&reference).is_ok());
        let big = ToolResultReference {
            character_length: MAX_WHOLE_RESULT_CHARS + 1,
            byte_length: MAX_WHOLE_RESULT_CHARS + 1,
            ..reference.clone()
        };
        assert_eq!(whole_result_precheck(&big), Err(TOOL_RESULT_TOO_LARGE));
        let first = ToolResultChunk {
            text: "01234".into(),
            offset: 0,
            next_cursor: Some("tr1_next".into()),
        };
        assert_eq!(whole_result_accepts(&reference, 0, &first, 0), Ok(()));
        assert_eq!(
            whole_result_accepts(&reference, 1, &first, 0),
            Err(TOOL_RESULT_CHUNK_ORDER)
        );
        assert_eq!(
            whole_result_accepts(&reference, 0, &first, 10),
            Err(TOOL_RESULT_BUDGET)
        );
        let early = ToolResultChunk {
            text: "01234".into(),
            offset: 0,
            next_cursor: None,
        };
        assert_eq!(
            whole_result_accepts(&reference, 0, &early, 0),
            Err(TOOL_RESULT_EARLY_END)
        );
        let last = ToolResultChunk {
            text: "56789".into(),
            offset: 5,
            next_cursor: None,
        };
        assert_eq!(whole_result_accepts(&reference, 5, &last, 1), Ok(()));
        assert_eq!(whole_result_budget(10), 9);
        assert_eq!(whole_result_budget(1_000_000), 985);
    }

    #[test]
    fn chunk_error_text_never_echoes_rpc_message() {
        let parse_error = RpcError::from(TOOL_RESULT_CHUNK_INCOMPLETE.to_owned());
        assert_eq!(
            tool_result_chunk_error_text(&parse_error),
            TOOL_RESULT_CHUNK_INCOMPLETE
        );
        let unknown = RpcError::message("secret rpc body");
        assert_eq!(
            tool_result_chunk_error_text(&unknown),
            TOOL_RESULT_UNCONFIRMED
        );
        let rpc = RpcError {
            message: "secret rpc body".into(),
            code: Some(-32602),
            data: None,
        };
        assert_eq!(tool_result_chunk_error_text(&rpc), TOOL_RESULT_UNCONFIRMED);
        let limit = RpcError {
            message: "secret rpc body".into(),
            code: Some(-32010),
            data: None,
        };
        assert_eq!(
            tool_result_chunk_error_text(&limit),
            TOOL_RESULT_HISTORY_LIMIT
        );
    }
}
