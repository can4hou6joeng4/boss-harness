use serde_json::Value;

use crate::RpcError;

const MAX_ITEM_ID_CHARS: usize = 128;
const MAX_CURSOR_CHARS: usize = 2048;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;
const MAX_INLINE_BYTE_LENGTH: u64 = 16 * 1024 * 1024;
pub(super) const CHUNK_LIMIT: usize = 16384;
pub(super) const MAX_WHOLE_CONTENT_CHARS: u64 = 1_000_000;
const MIN_WHOLE_CHUNK_CHARS: u64 = 1024;
const MAX_WHOLE_PAGES: u64 = 10_000;

pub(super) const CONTENT_READ_FAILED: &str = "会话内容读取失败";
pub(super) const CONTENT_UNSUPPORTED: &str = "当前内核不支持读取会话内容";
pub(super) const CONTENT_VERSION_CHANGED: &str = "会话内容版本已变化，请重新打开会话后查看";
pub(super) const CONTENT_CHUNK_INVALID: &str = "会话内容分段无效";
pub(super) const CONTENT_CHUNK_LENGTH: &str = "会话内容分段长度无效";
pub(super) const CONTENT_CHUNK_OVER: &str = "会话内容分段超过引用长度";
pub(super) const CONTENT_CURSOR_INVALID: &str = "会话内容游标无效";
pub(super) const CONTENT_LENGTH_MISMATCH: &str = "会话内容长度校验失败";
pub(super) const CONTENT_STALE: &str = "会话内容版本已变化，请重新打开会话并核对当前引用后查看";
pub(super) const CONTENT_UNCONFIRMED: &str =
    "会话内容读取结果未确认，请重新读取核对后再试，不会自动重试";
pub(super) const CONTENT_BUSY: &str = "请求未能发出，请稍后重试";
pub(super) const CONTENT_TOO_LARGE: &str = "会话内容超过整体读取上限（1,000,000 字符），请分段查看";
pub(super) const CONTENT_TOO_MANY_PAGES: &str = "会话内容分段过多，未能完整读取";
pub(super) const CONTENT_ORDER: &str = "内容分段顺序已变化，请重新读取第一段";
pub(super) const CONTENT_BAD_REFERENCE: &str = "会话内容引用无效，请分段查看";

#[derive(Clone, PartialEq, Eq)]
pub(super) struct ItemContentReference {
    pub(super) thread_id: String,
    pub(super) item_id: String,
    pub(super) part: String,
    pub(super) sha256: String,
    pub(super) byte_length: u64,
    pub(super) character_length: u64,
    pub(super) snapshot_id: Option<String>,
}

impl std::fmt::Debug for ItemContentReference {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("ItemContentReference")
            .field("thread_id", &self.thread_id)
            .field("item_id", &self.item_id)
            .field("part", &self.part)
            .field("sha256", &self.sha256)
            .field("byte_length", &self.byte_length)
            .field("character_length", &self.character_length)
            .field("snapshot_id", &self.snapshot_id)
            .finish()
    }
}

#[derive(Clone, PartialEq, Eq)]
pub(super) struct ItemContentChunk {
    pub(super) text: String,
    pub(super) offset: u64,
    pub(super) next_cursor: Option<String>,
}

impl std::fmt::Debug for ItemContentChunk {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("ItemContentChunk")
            .field("text", &"[redacted]")
            .field("offset", &self.offset)
            .field("next_cursor", &self.next_cursor)
            .finish()
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct AgentContent {
    pub(super) text: String,
    pub(super) thinking: String,
    pub(super) text_ref: Option<ItemContentReference>,
    pub(super) thinking_ref: Option<ItemContentReference>,
}

fn valid_sha256(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

fn valid_thread_id(value: &str) -> bool {
    value.len() == 12
        && value
            .bytes()
            .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

fn valid_snapshot_id(value: &str) -> bool {
    value.len() == 32
        && value
            .bytes()
            .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

fn valid_item_id(value: &str) -> bool {
    let mut bytes = value.bytes();
    let Some(first) = bytes.next() else {
        return false;
    };
    value.len() <= MAX_ITEM_ID_CHARS
        && first.is_ascii_alphanumeric()
        && bytes.all(|byte| byte.is_ascii_alphanumeric() || byte == b'_' || byte == b'-')
}

fn valid_part(value: &str) -> bool {
    value == "text" || value == "thinking"
}

fn valid_cursor(value: &str) -> bool {
    value.starts_with("ic1_") && value.len() <= MAX_CURSOR_CHARS
}

fn safe_uint(value: &Value) -> Option<u64> {
    value.as_u64().filter(|number| *number <= MAX_SAFE_INTEGER)
}

pub(super) fn parse_content_reference(value: &Value) -> Option<ItemContentReference> {
    let object = value.as_object()?;
    if object.get("encoding").and_then(Value::as_str) != Some("text") {
        return None;
    }
    let thread_id = object
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| valid_thread_id(value))?;
    let item_id = object
        .get("itemId")
        .and_then(Value::as_str)
        .filter(|value| valid_item_id(value))?;
    let part = object
        .get("part")
        .and_then(Value::as_str)
        .filter(|value| valid_part(value))?;
    let sha256 = object
        .get("sha256")
        .and_then(Value::as_str)
        .filter(|value| valid_sha256(value))?;
    let snapshot_id = match object.get("snapshotId") {
        None => None,
        Some(Value::String(value)) if valid_snapshot_id(value) => Some(value.clone()),
        Some(_) => return None,
    };
    let byte_length = object.get("byteLength").and_then(safe_uint)?;
    let character_length = object.get("characterLength").and_then(safe_uint)?;
    if character_length < 1
        || byte_length < character_length
        || byte_length > character_length.checked_mul(4)?
        || byte_length > MAX_INLINE_BYTE_LENGTH
    {
        return None;
    }
    Some(ItemContentReference {
        thread_id: thread_id.to_owned(),
        item_id: item_id.to_owned(),
        part: part.to_owned(),
        sha256: sha256.to_owned(),
        byte_length,
        character_length,
        snapshot_id,
    })
}

/// Projects an agent message into inline text/thinking and optional content references.
/// Malformed optional fields are ignored rather than failing the whole thread read.
pub(super) fn parse_agent_content_item(
    item: &Value,
    thread_id: &str,
    item_id: &str,
) -> AgentContent {
    let text = item
        .get("text")
        .and_then(Value::as_str)
        .map(str::to_owned)
        .or_else(|| {
            item.get("textOmitted")
                .and_then(Value::as_bool)
                .filter(|omitted| *omitted)
                .map(|_| "内容省略".to_owned())
        })
        .unwrap_or_default();
    let thinking = item
        .get("thinking")
        .and_then(Value::as_str)
        .map(str::to_owned)
        .unwrap_or_default();
    let keep = |key: &str, part: &str| {
        item.get(key)
            .and_then(parse_content_reference)
            .filter(|reference| {
                reference.thread_id == thread_id
                    && reference.item_id == item_id
                    && reference.part == part
            })
    };
    AgentContent {
        text,
        thinking,
        text_ref: keep("textRef", "text"),
        thinking_ref: keep("thinkingRef", "thinking"),
    }
}

pub(super) fn item_content_chunk_params(
    reference: &ItemContentReference,
    cursor: Option<&str>,
) -> Value {
    let mut params = serde_json::json!({
        "threadId": reference.thread_id,
        "itemId": reference.item_id,
        "part": reference.part,
        "sha256": reference.sha256,
        "limit": CHUNK_LIMIT,
    });
    if let Some(snapshot_id) = &reference.snapshot_id {
        params["snapshotId"] = Value::String(snapshot_id.clone());
    }
    if let Some(cursor) = cursor {
        params["cursor"] = Value::String(cursor.to_owned());
    }
    params
}

pub(super) fn parse_item_content_chunk(
    response: &Value,
    expected: &ItemContentReference,
    cursor: Option<&str>,
) -> Result<ItemContentChunk, String> {
    let object = response
        .as_object()
        .ok_or_else(|| CONTENT_VERSION_CHANGED.to_owned())?;
    let actual = object
        .get("contentRef")
        .and_then(parse_content_reference)
        .ok_or_else(|| CONTENT_VERSION_CHANGED.to_owned())?;
    if actual != *expected {
        return Err(CONTENT_VERSION_CHANGED.to_owned());
    }
    let text = object
        .get("text")
        .and_then(Value::as_str)
        .ok_or_else(|| CONTENT_CHUNK_INVALID.to_owned())?;
    let offset = object
        .get("offset")
        .and_then(safe_uint)
        .ok_or_else(|| CONTENT_CHUNK_INVALID.to_owned())?;
    match cursor {
        None if offset != 0 => return Err(CONTENT_CHUNK_INVALID.to_owned()),
        Some(_) if offset == 0 => return Err(CONTENT_CHUNK_INVALID.to_owned()),
        _ => {}
    }
    let length = text.chars().count() as u64;
    if !(1..=CHUNK_LIMIT as u64).contains(&length) {
        return Err(CONTENT_CHUNK_LENGTH.to_owned());
    }
    let end = offset
        .checked_add(length)
        .ok_or_else(|| CONTENT_CHUNK_OVER.to_owned())?;
    if end > expected.character_length || text.len() as u64 > expected.byte_length {
        return Err(CONTENT_CHUNK_OVER.to_owned());
    }
    let next_cursor = match object.get("nextCursor") {
        Some(Value::Null) => {
            if end != expected.character_length {
                return Err(CONTENT_LENGTH_MISMATCH.to_owned());
            }
            None
        }
        Some(Value::String(next)) => {
            if !valid_cursor(next)
                || cursor == Some(next.as_str())
                || end >= expected.character_length
            {
                return Err(CONTENT_CURSOR_INVALID.to_owned());
            }
            Some(next.clone())
        }
        _ => return Err(CONTENT_CURSOR_INVALID.to_owned()),
    };
    Ok(ItemContentChunk {
        text: text.to_owned(),
        offset,
        next_cursor,
    })
}

pub(super) fn whole_content_budget(character_length: u64) -> u64 {
    let pages = character_length.div_ceil(MIN_WHOLE_CHUNK_CHARS) + 8;
    pages.min(MAX_WHOLE_PAGES)
}

pub(super) fn whole_content_precheck(reference: &ItemContentReference) -> Result<(), &'static str> {
    if reference.character_length > MAX_WHOLE_CONTENT_CHARS {
        return Err(CONTENT_TOO_LARGE);
    }
    Ok(())
}

pub(super) fn whole_content_accepts(
    reference: &ItemContentReference,
    expected_offset: u64,
    expected_bytes: u64,
    chunk: &ItemContentChunk,
    chunks_so_far: u64,
) -> Result<(), &'static str> {
    if chunk.offset != expected_offset {
        return Err(CONTENT_ORDER);
    }
    if chunks_so_far >= whole_content_budget(reference.character_length) {
        return Err(CONTENT_TOO_MANY_PAGES);
    }
    let end = chunk.offset + chunk.text.chars().count() as u64;
    let bytes = expected_bytes.saturating_add(chunk.text.len() as u64);
    if end > reference.character_length || bytes > reference.byte_length {
        return Err(CONTENT_CHUNK_OVER);
    }
    if chunk.next_cursor.is_none() && end != reference.character_length {
        return Err(CONTENT_LENGTH_MISMATCH);
    }
    Ok(())
}

pub(super) fn whole_content_complete(
    reference: &ItemContentReference,
    characters: u64,
    bytes: u64,
) -> Result<(), &'static str> {
    if characters != reference.character_length || bytes != reference.byte_length {
        return Err(CONTENT_LENGTH_MISMATCH);
    }
    Ok(())
}

pub(super) fn stale_content_error(error: &RpcError) -> bool {
    if error.code != Some(-32011) {
        return false;
    }
    let Some(data) = error.data.as_ref() else {
        return false;
    };
    data.get("code").and_then(Value::as_str) == Some("STALE_CONTENT")
        && data
            .get("currentRef")
            .and_then(parse_content_reference)
            .is_some()
}

pub(super) fn item_content_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => CONTENT_UNSUPPORTED,
        Some(-32011) if stale_content_error(error) => CONTENT_STALE,
        _ => CONTENT_UNCONFIRMED,
    }
}

pub(super) fn item_content_error_hides_chunk(text: &str) -> bool {
    text == CONTENT_UNCONFIRMED || text == CONTENT_STALE || text == CONTENT_VERSION_CHANGED
}

/// Maps a chunk/whole read error to fixed text without echoing RPC messages.
pub(super) fn item_content_chunk_error_text(error: &RpcError) -> &'static str {
    if error.code.is_some() {
        return item_content_error_text(error);
    }
    match error.message.as_str() {
        message if message == CONTENT_VERSION_CHANGED => CONTENT_VERSION_CHANGED,
        message if message == CONTENT_CHUNK_INVALID => CONTENT_CHUNK_INVALID,
        message if message == CONTENT_CHUNK_LENGTH => CONTENT_CHUNK_LENGTH,
        message if message == CONTENT_CHUNK_OVER => CONTENT_CHUNK_OVER,
        message if message == CONTENT_CURSOR_INVALID => CONTENT_CURSOR_INVALID,
        message if message == CONTENT_LENGTH_MISMATCH => CONTENT_LENGTH_MISMATCH,
        message if message == CONTENT_ORDER => CONTENT_ORDER,
        message if message == CONTENT_TOO_LARGE => CONTENT_TOO_LARGE,
        message if message == CONTENT_TOO_MANY_PAGES => CONTENT_TOO_MANY_PAGES,
        message if message == CONTENT_BAD_REFERENCE => CONTENT_BAD_REFERENCE,
        message if message == CONTENT_READ_FAILED => CONTENT_READ_FAILED,
        _ => CONTENT_UNCONFIRMED,
    }
}

#[allow(clippy::too_many_arguments)]
pub(super) fn accepts_item_content(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_item: &str,
    target_item: Option<&str>,
    event_part: &str,
    target_part: Option<&str>,
    event_sha: &str,
    target_sha: Option<&str>,
    event_cursor: Option<&str>,
    pending_cursor: Option<Option<&str>>,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && target_item == Some(event_item)
        && target_part == Some(event_part)
        && target_sha == Some(event_sha)
        && pending_cursor == Some(event_cursor)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    const SHA: &str = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    const THREAD: &str = "0123456789ab";
    const SNAPSHOT: &str = "0123456789abcdef0123456789abcdef";

    fn reference() -> ItemContentReference {
        ItemContentReference {
            thread_id: THREAD.into(),
            item_id: "item-1".into(),
            part: "text".into(),
            sha256: SHA.into(),
            byte_length: 20,
            character_length: 10,
            snapshot_id: Some(SNAPSHOT.into()),
        }
    }

    fn ref_value() -> Value {
        json!({
            "threadId": THREAD,
            "itemId": "item-1",
            "part": "text",
            "encoding": "text",
            "sha256": SHA,
            "byteLength": 20,
            "characterLength": 10,
            "snapshotId": SNAPSHOT
        })
    }

    fn chunk_response(text: &str, offset: u64, next: Option<&str>) -> Value {
        json!({"text": text, "offset": offset, "nextCursor": next, "contentRef": ref_value()})
    }

    #[test]
    fn params_send_only_whitelisted_fields() {
        let params = item_content_chunk_params(&reference(), None);
        assert_eq!(
            params,
            json!({
                "threadId": THREAD, "itemId": "item-1", "part": "text",
                "sha256": SHA, "snapshotId": SNAPSHOT, "limit": 16384
            })
        );
        let params = item_content_chunk_params(&reference(), Some("ic1_abc"));
        assert_eq!(params["cursor"], json!("ic1_abc"));
        assert_eq!(params.as_object().unwrap().len(), 7);
        let mut live = reference();
        live.snapshot_id = None;
        let params = item_content_chunk_params(&live, None);
        assert_eq!(params.as_object().unwrap().len(), 5);
    }

    #[test]
    fn parses_reference_and_rejects_malformed() {
        assert_eq!(parse_content_reference(&ref_value()), Some(reference()));
        let mut no_snapshot = ref_value();
        no_snapshot.as_object_mut().unwrap().remove("snapshotId");
        assert!(
            parse_content_reference(&no_snapshot)
                .unwrap()
                .snapshot_id
                .is_none()
        );
        for (field, value) in [
            ("encoding", json!("json")),
            ("threadId", json!("thread-1")),
            ("itemId", json!("-bad")),
            ("itemId", json!("a".repeat(129))),
            ("part", json!("summary")),
            ("sha256", json!("ABC")),
            ("snapshotId", json!("short")),
            ("snapshotId", Value::Null),
            ("byteLength", json!(9)),
            ("byteLength", json!(41)),
            ("byteLength", json!(16 * 1024 * 1024 + 1)),
            ("characterLength", json!(0)),
            ("characterLength", json!(9007199254740992u64)),
        ] {
            let mut case = ref_value();
            case[field] = value;
            assert!(parse_content_reference(&case).is_none(), "{field}");
        }
    }

    #[test]
    fn projects_agent_content_and_keeps_matching_references() {
        let mut thinking_ref = ref_value();
        thinking_ref["part"] = json!("thinking");
        let item = json!({
            "text": "hello",
            "thinking": "plan",
            "thinkingRef": thinking_ref,
            "textRef": ref_value()
        });
        let content = parse_agent_content_item(&item, THREAD, "item-1");
        assert_eq!(content.text, "hello");
        assert_eq!(content.thinking, "plan");
        assert!(content.text_ref.is_some());
        assert!(content.thinking_ref.is_some());
        let omitted = parse_agent_content_item(&json!({"textOmitted": true}), THREAD, "item-1");
        assert_eq!(omitted.text, "内容省略");
        assert!(omitted.text_ref.is_none());
        let mut foreign = ref_value();
        foreign["itemId"] = json!("item-2");
        assert!(
            parse_agent_content_item(&json!({"textRef": foreign}), THREAD, "item-1")
                .text_ref
                .is_none()
        );
        let mut wrong_part = ref_value();
        wrong_part["part"] = json!("thinking");
        assert!(
            parse_agent_content_item(&json!({"textRef": wrong_part}), THREAD, "item-1")
                .text_ref
                .is_none()
        );
    }

    #[test]
    fn validates_chunks_like_electron() {
        let reference = reference();
        let first =
            parse_item_content_chunk(&chunk_response("0123456789", 0, None), &reference, None)
                .expect("complete single chunk");
        assert_eq!(first.offset, 0);
        assert!(first.next_cursor.is_none());
        let next = parse_item_content_chunk(
            &chunk_response("01234", 0, Some("ic1_next")),
            &reference,
            None,
        )
        .expect("first of two");
        assert_eq!(next.next_cursor.as_deref(), Some("ic1_next"));
        let second = parse_item_content_chunk(
            &chunk_response("56789", 5, None),
            &reference,
            Some("ic1_next"),
        )
        .expect("last chunk");
        assert_eq!(second.offset, 5);
        let cases = [
            (
                chunk_response("0123456789", 1, None),
                None,
                CONTENT_CHUNK_INVALID,
            ),
            (
                chunk_response("01234", 0, Some("ic1_next")),
                Some("ic1_next"),
                CONTENT_CHUNK_INVALID,
            ),
            (chunk_response("", 0, None), None, CONTENT_CHUNK_LENGTH),
            (
                chunk_response("0123456789x", 0, None),
                None,
                CONTENT_CHUNK_OVER,
            ),
            (
                chunk_response("01234", 0, None),
                None,
                CONTENT_LENGTH_MISMATCH,
            ),
            (
                chunk_response("01234", 0, Some("bad")),
                None,
                CONTENT_CURSOR_INVALID,
            ),
            (
                chunk_response("56789", 5, Some("ic1_x")),
                Some("ic1_x"),
                CONTENT_CURSOR_INVALID,
            ),
            (
                chunk_response("0123456789", 0, Some("ic1_x")),
                None,
                CONTENT_CURSOR_INVALID,
            ),
        ];
        for (response, cursor, expected) in cases {
            assert_eq!(
                parse_item_content_chunk(&response, &reference, cursor),
                Err(expected.to_owned()),
                "{response} cursor={cursor:?}"
            );
        }
        let mut mismatch = chunk_response("0123456789", 0, None);
        mismatch["contentRef"]["sha256"] = json!("f".repeat(64));
        assert_eq!(
            parse_item_content_chunk(&mismatch, &reference, None),
            Err(CONTENT_VERSION_CHANGED.to_owned())
        );
        let mut missing = chunk_response("0123456789", 0, None);
        missing.as_object_mut().unwrap().remove("nextCursor");
        assert_eq!(
            parse_item_content_chunk(&missing, &reference, None),
            Err(CONTENT_CURSOR_INVALID.to_owned())
        );
    }

    #[test]
    fn maps_errors_to_fixed_text_and_flags_stale() {
        let stale = RpcError {
            message: "rpc error: -32011".into(),
            code: Some(-32011),
            data: Some(json!({"code": "STALE_CONTENT", "currentRef": ref_value()})),
        };
        assert_eq!(item_content_error_text(&stale), CONTENT_STALE);
        let stale_invalid = RpcError {
            message: "rpc error: -32011".into(),
            code: Some(-32011),
            data: Some(json!({"code": "STALE_CONTENT", "currentRef": {"encoding": "text"}})),
        };
        assert_eq!(item_content_error_text(&stale_invalid), CONTENT_UNCONFIRMED);
        let unsupported = RpcError {
            message: "secret rpc body".into(),
            code: Some(-32601),
            data: None,
        };
        assert_eq!(item_content_error_text(&unsupported), CONTENT_UNSUPPORTED);
        let other = RpcError {
            message: "secret rpc body".into(),
            code: Some(-32602),
            data: None,
        };
        assert_eq!(item_content_error_text(&other), CONTENT_UNCONFIRMED);
        assert!(!item_content_error_text(&other).contains("secret"));
        let parse_error = RpcError::from(CONTENT_LENGTH_MISMATCH.to_owned());
        assert_eq!(
            item_content_chunk_error_text(&parse_error),
            CONTENT_LENGTH_MISMATCH
        );
        let unknown = RpcError::message("secret rpc body");
        assert_eq!(item_content_chunk_error_text(&unknown), CONTENT_UNCONFIRMED);
    }

    #[test]
    fn guards_bind_generation_request_thread_item_part_reference_and_cursor() {
        let guard = |generation, request, thread, item, part, sha, cursor| {
            accepts_item_content(
                1,
                generation,
                2,
                request,
                THREAD,
                Some(thread),
                "item-1",
                Some(item),
                "text",
                Some(part),
                SHA,
                Some(sha),
                cursor,
                Some(cursor),
            )
        };
        assert!(guard(1, 2, THREAD, "item-1", "text", SHA, None));
        assert!(guard(1, 2, THREAD, "item-1", "text", SHA, Some("ic1_next")));
        assert!(!guard(2, 2, THREAD, "item-1", "text", SHA, None));
        assert!(!guard(1, 3, THREAD, "item-1", "text", SHA, None));
        assert!(!guard(1, 2, "ffffffffffff", "item-1", "text", SHA, None));
        assert!(!guard(1, 2, THREAD, "item-2", "text", SHA, None));
        assert!(!guard(1, 2, THREAD, "item-1", "thinking", SHA, None));
        assert!(!guard(
            1,
            2,
            THREAD,
            "item-1",
            "text",
            &"f".repeat(64),
            None
        ));
        assert!(!accepts_item_content(
            1,
            1,
            2,
            2,
            THREAD,
            Some(THREAD),
            "item-1",
            Some("item-1"),
            "text",
            Some("text"),
            SHA,
            Some(SHA),
            Some("ic1_next"),
            Some(None),
        ));
        assert!(!accepts_item_content(
            1,
            1,
            2,
            2,
            THREAD,
            Some(THREAD),
            "item-1",
            Some("item-1"),
            "text",
            Some("text"),
            SHA,
            Some(SHA),
            None,
            None,
        ));
    }

    #[test]
    fn whole_read_checks_cap_offset_budget_and_completion() {
        let reference = reference();
        assert!(whole_content_precheck(&reference).is_ok());
        let big = ItemContentReference {
            character_length: MAX_WHOLE_CONTENT_CHARS + 1,
            byte_length: MAX_WHOLE_CONTENT_CHARS + 1,
            ..reference.clone()
        };
        assert_eq!(whole_content_precheck(&big), Err(CONTENT_TOO_LARGE));
        let first = ItemContentChunk {
            text: "01234".into(),
            offset: 0,
            next_cursor: Some("ic1_next".into()),
        };
        assert_eq!(whole_content_accepts(&reference, 0, 0, &first, 0), Ok(()));
        assert_eq!(
            whole_content_accepts(&reference, 1, 0, &first, 0),
            Err(CONTENT_ORDER)
        );
        assert_eq!(
            whole_content_accepts(&reference, 0, 0, &first, 1000),
            Err(CONTENT_TOO_MANY_PAGES)
        );
        let early = ItemContentChunk {
            text: "01234".into(),
            offset: 0,
            next_cursor: None,
        };
        assert_eq!(
            whole_content_accepts(&reference, 0, 0, &early, 0),
            Err(CONTENT_LENGTH_MISMATCH)
        );
        let last = ItemContentChunk {
            text: "56789".into(),
            offset: 5,
            next_cursor: None,
        };
        assert_eq!(whole_content_accepts(&reference, 5, 5, &last, 1), Ok(()));
        assert_eq!(whole_content_complete(&reference, 10, 20), Ok(()));
        assert_eq!(
            whole_content_complete(&reference, 10, 19),
            Err(CONTENT_LENGTH_MISMATCH)
        );
        assert_eq!(whole_content_budget(10), 9);
        assert_eq!(whole_content_budget(1_000_000), 985);
        assert_eq!(whole_content_budget(u64::MAX), MAX_WHOLE_PAGES);
    }
}
