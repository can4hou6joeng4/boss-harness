use std::collections::HashSet;

use serde_json::Value;

use crate::RpcError;
use crate::item_content::parse_agent_content_item;
use crate::tool_result::parse_tool_call_item;

const MAX_TURN_ID_CHARS: usize = 128;
const MAX_THREAD_ID_CHARS: usize = 200;
const MAX_ITEM_ID_CHARS: usize = 200;
const MAX_MODEL_CHARS: usize = 128;
const MAX_TIMESTAMP_CHARS: usize = 64;
const MAX_ITEMS: usize = 2_000;
const MAX_ITEM_TEXT_CHARS: usize = 1_200;

pub(super) const TURN_READ_UNSUPPORTED: &str = "当前内核不支持回合读取";
pub(super) const TURN_READ_TOO_LARGE: &str = "该回合响应过大，请改用会话分页读取；不会自动重试";
pub(super) const TURN_READ_NOT_FOUND: &str =
    "该会话中未找到此回合（回合标识无效、记录已清理或不属于此会话）";
pub(super) const TURN_READ_FAILED: &str = "回合读取失败，请稍后重试或重新连接";
pub(super) const TURN_READ_BUSY: &str = "回合读取请求未能发出，请稍后重试";
pub(super) const TURN_READ_INVALID: &str = "回合读取响应无法识别";
pub(super) const TURN_READ_INVALID_ID: &str =
    "回合标识格式无效：需以字母或数字开头，仅含字母、数字、下划线和连字符，最长 128 个字符。";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct TurnReadItem {
    pub(super) id: String,
    pub(super) label: &'static str,
    pub(super) text: String,
    pub(super) thinking: String,
    pub(super) text_truncated: bool,
    pub(super) thinking_truncated: bool,
    pub(super) text_ref_chars: Option<u64>,
    pub(super) thinking_ref_chars: Option<u64>,
    pub(super) result_ref_chars: Option<u64>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct TurnReadView {
    pub(super) turn_id: String,
    pub(super) thread_id: String,
    pub(super) status: &'static str,
    pub(super) model: Option<String>,
    pub(super) started_at: String,
    pub(super) updated_at: String,
    pub(super) completed_at: Option<String>,
    pub(super) items: Vec<TurnReadItem>,
    pub(super) item_count: u64,
}

pub(super) fn turn_read_params(thread_id: &str, turn_id: &str) -> Value {
    serde_json::json!({"threadId": thread_id, "turnId": turn_id})
}

pub(super) fn turn_read_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => TURN_READ_UNSUPPORTED,
        Some(-32010) => TURN_READ_TOO_LARGE,
        Some(-32602) => TURN_READ_NOT_FOUND,
        _ => TURN_READ_FAILED,
    }
}

pub(super) fn accepts_turn_read(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_turn: &str,
    current_turn: &str,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && event_turn == current_turn
}

/// 与内核 `_identifier` 一致：字母或数字开头，仅含字母、数字、下划线和连字符，
/// 最长 128 个字符。
pub(super) fn valid_turn_id(value: &str) -> bool {
    let mut characters = value.chars();
    let Some(first) = characters.next() else {
        return false;
    };
    if value.chars().count() > MAX_TURN_ID_CHARS {
        return false;
    }
    first.is_ascii_alphanumeric()
        && characters.all(|character| {
            character.is_ascii_alphanumeric() || character == '_' || character == '-'
        })
}

fn valid_display_char(character: char) -> bool {
    !character.is_control()
        && !matches!(
            character,
            '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{206f}'
        )
}

fn valid_display_text(value: &str, max_chars: usize, allow_empty: bool) -> bool {
    let length = value.chars().count();
    (allow_empty || length > 0) && length <= max_chars && value.chars().all(valid_display_char)
}

fn valid_iso_datetime(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    if trimmed.chars().count() > MAX_TIMESTAMP_CHARS {
        return None;
    }
    let bytes = trimmed.as_bytes();
    if bytes.len() < 20 || !trimmed.is_ascii() {
        return None;
    }
    let digits = |start: usize, len: usize| -> Option<u32> {
        let slice = bytes.get(start..start + len)?;
        if !slice.iter().all(u8::is_ascii_digit) {
            return None;
        }
        std::str::from_utf8(slice).ok()?.parse().ok()
    };
    if bytes[4] != b'-' || bytes[7] != b'-' || bytes[10] != b'T' {
        return None;
    }
    if bytes[13] != b':' || bytes[16] != b':' {
        return None;
    }
    let year = digits(0, 4)?;
    let month = digits(5, 2)?;
    let day = digits(8, 2)?;
    let hour = digits(11, 2)?;
    let minute = digits(14, 2)?;
    let second = digits(17, 2)?;
    if month == 0 || month > 12 || day == 0 || hour > 23 || minute > 59 || second > 59 {
        return None;
    }
    let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
    let month_days = [
        31,
        if leap { 29 } else { 28 },
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ][(month - 1) as usize];
    if day > month_days {
        return None;
    }
    let mut index = 19;
    if bytes.get(index) == Some(&b'.') {
        index += 1;
        let start = index;
        while bytes.get(index).is_some_and(u8::is_ascii_digit) {
            index += 1;
        }
        if index == start {
            return None;
        }
    }
    match bytes.get(index) {
        Some(b'Z') if index + 1 == bytes.len() => {}
        Some(b'+' | b'-') if index + 1 == bytes.len() => return None,
        Some(b'+' | b'-') => {
            let offset = &trimmed[index + 1..];
            let offset_bytes = offset.as_bytes();
            let (offset_hour, offset_minute) = if offset_bytes.len() == 5 && offset_bytes[2] == b':'
            {
                (digits(index + 1, 2)?, digits(index + 4, 2)?)
            } else if offset_bytes.len() == 4 {
                (digits(index + 1, 2)?, digits(index + 3, 2)?)
            } else {
                return None;
            };
            if offset_hour > 23 || offset_minute > 59 {
                return None;
            }
        }
        _ => return None,
    }
    Some(trimmed.to_owned())
}

fn status_label(status: &str) -> Option<&'static str> {
    match status {
        "running" => Some("运行中"),
        "completed" => Some("已完成"),
        "interrupted" => Some("已中断"),
        "blocked" => Some("已阻塞"),
        "error" => Some("异常"),
        _ => None,
    }
}

fn truncate_chars(text: String, limit: usize) -> (String, bool) {
    if text.chars().count() <= limit {
        return (text, false);
    }
    (text.chars().take(limit).collect(), true)
}

fn parse_item(
    item: &Value,
    expected_thread_id: &str,
    expected_turn_id: &str,
) -> Result<TurnReadItem, String> {
    let invalid = || TURN_READ_INVALID.to_owned();
    let object = item.as_object().ok_or_else(invalid)?;
    if object.get("threadId").and_then(Value::as_str) != Some(expected_thread_id) {
        return Err(invalid());
    }
    match object.get("turnId") {
        None | Some(Value::Null) => {}
        Some(Value::String(turn_id)) if turn_id == expected_turn_id && valid_turn_id(turn_id) => {}
        Some(_) => return Err(invalid()),
    }
    let id = object
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_ITEM_ID_CHARS, false))
        .ok_or_else(invalid)?;
    let kind = object
        .get("kind")
        .and_then(Value::as_str)
        .ok_or_else(invalid)?;
    let (label, text, thinking, text_ref, thinking_ref, result_ref) = match kind {
        "userMessage" => (
            "用户",
            object
                .get("text")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_owned(),
            String::new(),
            None,
            None,
            None,
        ),
        "agentMessage" => {
            let content = parse_agent_content_item(item, expected_thread_id, id);
            (
                "助手",
                content.text,
                content.thinking,
                content.text_ref.map(|reference| reference.character_length),
                content
                    .thinking_ref
                    .map(|reference| reference.character_length),
                None,
            )
        }
        "system" => (
            "系统",
            object
                .get("text")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_owned(),
            String::new(),
            None,
            None,
            None,
        ),
        "toolCall" => {
            let (summary, reference) = parse_tool_call_item(item, expected_thread_id, id);
            (
                "工具",
                summary,
                String::new(),
                None,
                None,
                reference.map(|reference| reference.character_length),
            )
        }
        _ => return Err(invalid()),
    };
    let (text, text_truncated) = truncate_chars(text, MAX_ITEM_TEXT_CHARS);
    let (thinking, thinking_truncated) = truncate_chars(thinking, MAX_ITEM_TEXT_CHARS);
    Ok(TurnReadItem {
        id: id.to_owned(),
        label,
        text,
        thinking,
        text_truncated,
        thinking_truncated,
        text_ref_chars: text_ref,
        thinking_ref_chars: thinking_ref,
        result_ref_chars: result_ref,
    })
}

/// 整体校验 `turn/read` 回执：回合标识与会话一致、状态枚举、开始/更新/完成时间、
/// 条目数量与种类。任何不合法字段都返回固定的 `TURN_READ_INVALID`。
pub(super) fn parse_turn_read(
    response: &Value,
    expected_thread_id: &str,
    expected_turn_id: &str,
) -> Result<TurnReadView, String> {
    let invalid = || TURN_READ_INVALID.to_owned();
    let raw = response
        .get("turn")
        .and_then(Value::as_object)
        .ok_or_else(invalid)?;
    let turn_id = raw
        .get("turnId")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_turn_id && valid_turn_id(value))
        .ok_or_else(invalid)?;
    let thread_id = raw
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_thread_id)
        .ok_or_else(invalid)?;
    if !valid_display_text(thread_id, MAX_THREAD_ID_CHARS, false) {
        return Err(invalid());
    }
    let status = raw
        .get("status")
        .and_then(Value::as_str)
        .and_then(status_label)
        .ok_or_else(invalid)?;
    let model = match raw.get("model") {
        None | Some(Value::Null) => None,
        Some(Value::String(value)) if valid_display_text(value, MAX_MODEL_CHARS, false) => {
            Some(value.clone())
        }
        Some(_) => return Err(invalid()),
    };
    let started_at = raw
        .get("startedAt")
        .and_then(Value::as_str)
        .and_then(valid_iso_datetime)
        .ok_or_else(invalid)?;
    let updated_at = raw
        .get("updatedAt")
        .and_then(Value::as_str)
        .and_then(valid_iso_datetime)
        .ok_or_else(invalid)?;
    let completed_at = match raw.get("completedAt") {
        None | Some(Value::Null) => None,
        Some(Value::String(_)) => Some(
            raw.get("completedAt")
                .and_then(Value::as_str)
                .and_then(valid_iso_datetime)
                .ok_or_else(invalid)?,
        ),
        Some(_) => return Err(invalid()),
    };
    let raw_items = raw
        .get("items")
        .and_then(Value::as_array)
        .ok_or_else(invalid)?;
    if raw_items.len() > MAX_ITEMS {
        return Err(invalid());
    }
    let mut seen = HashSet::with_capacity(raw_items.len());
    let mut items = Vec::with_capacity(raw_items.len());
    for item in raw_items {
        let parsed = parse_item(item, thread_id, turn_id)?;
        if !seen.insert(parsed.id.clone()) {
            return Err(invalid());
        }
        items.push(parsed);
    }
    Ok(TurnReadView {
        turn_id: turn_id.to_owned(),
        thread_id: thread_id.to_owned(),
        status,
        model,
        started_at,
        updated_at,
        completed_at,
        item_count: items.len() as u64,
        items,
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

    fn item(id: &str) -> Value {
        json!({
            "id": id,
            "threadId": "thread-1",
            "turnId": "turn-1",
            "kind": "userMessage",
            "text": "你好"
        })
    }

    fn response() -> Value {
        json!({
            "turn": {
                "turnId": "turn-1",
                "threadId": "thread-1",
                "status": "completed",
                "model": "gpt-5",
                "startedAt": "2027-01-01T00:00:00Z",
                "updatedAt": "2027-01-01T00:00:05Z",
                "completedAt": "2027-01-01T00:00:05Z",
                "items": [
                    item("item-1"),
                    {
                        "id": "item-2",
                        "threadId": "thread-1",
                        "turnId": "turn-1",
                        "kind": "agentMessage",
                        "text": "好的",
                        "thinking": "思考"
                    },
                    {
                        "id": "item-3",
                        "threadId": "thread-1",
                        "turnId": "turn-1",
                        "kind": "toolCall",
                        "toolName": "boss_hr_greet",
                        "resultSummary": "完成"
                    }
                ]
            }
        })
    }

    #[test]
    fn parses_valid_turn_read() {
        let parsed = parse_turn_read(&response(), "thread-1", "turn-1").expect("valid");
        assert_eq!(parsed.turn_id, "turn-1");
        assert_eq!(parsed.thread_id, "thread-1");
        assert_eq!(parsed.status, "已完成");
        assert_eq!(parsed.model.as_deref(), Some("gpt-5"));
        assert_eq!(parsed.started_at, "2027-01-01T00:00:00Z");
        assert_eq!(parsed.completed_at.as_deref(), Some("2027-01-01T00:00:05Z"));
        assert_eq!(parsed.item_count, 3);
        assert_eq!(parsed.items[0].label, "用户");
        assert_eq!(parsed.items[1].label, "助手");
        assert_eq!(parsed.items[1].thinking, "思考");
        assert_eq!(parsed.items[2].label, "工具");

        let mut running = response();
        running["turn"]["status"] = json!("running");
        running["turn"]["completedAt"] = Value::Null;
        running["turn"]["model"] = Value::Null;
        running["turn"]["items"] = json!([]);
        let parsed = parse_turn_read(&running, "thread-1", "turn-1").expect("running");
        assert_eq!(parsed.status, "运行中");
        assert!(parsed.model.is_none());
        assert!(parsed.completed_at.is_none());
        assert!(parsed.items.is_empty());
    }

    #[test]
    fn rejects_invalid_turn_read() {
        let mut cases = Vec::new();
        cases.push(json!([]));
        cases.push(json!({}));
        cases.push(json!({"turn": []}));

        let mut value = response();
        value["turn"]["turnId"] = json!("turn-2");
        cases.push(value);

        let mut value = response();
        value["turn"]["threadId"] = json!("thread-2");
        cases.push(value);

        let mut value = response();
        value["turn"]["status"] = json!("paused");
        cases.push(value);

        let mut value = response();
        value["turn"]["startedAt"] = json!("2027-01-01");
        cases.push(value);

        let mut value = response();
        value["turn"]["updatedAt"] = json!("");
        cases.push(value);

        let mut value = response();
        value["turn"]["completedAt"] = json!("not-a-time");
        cases.push(value);

        let mut value = response();
        value["turn"]["model"] = json!("bad\nmodel");
        cases.push(value);

        let mut value = response();
        value["turn"]["items"] = json!("none");
        cases.push(value);

        let mut value = response();
        value["turn"]["items"][0]["threadId"] = json!("thread-2");
        cases.push(value);

        let mut value = response();
        value["turn"]["items"][0]["turnId"] = json!("turn-2");
        cases.push(value);

        let mut value = response();
        value["turn"]["items"][0]["kind"] = json!("unknown");
        cases.push(value);

        let mut value = response();
        value["turn"]["items"][1]["id"] = json!("item-1");
        cases.push(value);

        let mut value = response();
        value["turn"]["items"][0]["id"] = json!("");
        cases.push(value);

        for value in cases {
            assert_eq!(
                parse_turn_read(&value, "thread-1", "turn-1").expect_err("invalid"),
                TURN_READ_INVALID,
                "{value}"
            );
        }
    }

    #[test]
    fn truncates_long_text() {
        let mut value = response();
        let long = "长".repeat(MAX_ITEM_TEXT_CHARS + 5);
        value["turn"]["items"][0]["text"] = json!(long);
        let parsed = parse_turn_read(&value, "thread-1", "turn-1").expect("valid");
        assert!(parsed.items[0].text_truncated);
        assert_eq!(parsed.items[0].text.chars().count(), MAX_ITEM_TEXT_CHARS);
    }

    #[test]
    fn formats_ids_and_params() {
        assert!(valid_turn_id("turn-1"));
        assert!(valid_turn_id("A_1-b"));
        assert!(!valid_turn_id(""));
        assert!(!valid_turn_id("-turn"));
        assert!(!valid_turn_id("turn 1"));
        assert!(!valid_turn_id(&"a".repeat(MAX_TURN_ID_CHARS + 1)));
        assert_eq!(
            turn_read_params("thread-1", "turn-1"),
            json!({"threadId": "thread-1", "turnId": "turn-1"})
        );
    }

    #[test]
    fn maps_errors_without_echo() {
        assert_eq!(
            turn_read_error_text(&error(Some(-32601))),
            TURN_READ_UNSUPPORTED
        );
        assert_eq!(
            turn_read_error_text(&error(Some(-32010))),
            TURN_READ_TOO_LARGE
        );
        assert_eq!(
            turn_read_error_text(&error(Some(-32602))),
            TURN_READ_NOT_FOUND
        );
        assert_eq!(turn_read_error_text(&error(Some(-32603))), TURN_READ_FAILED);
        assert_eq!(turn_read_error_text(&error(None)), TURN_READ_FAILED);
        for text in [
            TURN_READ_UNSUPPORTED,
            TURN_READ_TOO_LARGE,
            TURN_READ_NOT_FOUND,
            TURN_READ_FAILED,
            TURN_READ_BUSY,
            TURN_READ_INVALID,
        ] {
            assert!(!text.contains("private"));
        }
    }

    #[test]
    fn binds_generation_request_thread_and_turn() {
        assert!(accepts_turn_read(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "turn-1",
            "turn-1"
        ));
        assert!(!accepts_turn_read(
            1,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "turn-1",
            "turn-1"
        ));
        assert!(!accepts_turn_read(
            2,
            2,
            4,
            5,
            "thread-1",
            Some("thread-1"),
            "turn-1",
            "turn-1"
        ));
        assert!(!accepts_turn_read(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-2"),
            "turn-1",
            "turn-1"
        ));
        assert!(!accepts_turn_read(
            2, 2, 5, 5, "thread-1", None, "turn-1", "turn-1"
        ));
        assert!(!accepts_turn_read(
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
