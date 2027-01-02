use serde_json::Value;

use crate::RpcError;

const MAX_ID_CHARS: usize = 200;
const MAX_ACTIVE_TURN_IDS: u64 = 200;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

pub(super) const LEAF_UNSUPPORTED: &str = "当前内核不支持分支位置读取";
pub(super) const LEAF_FAILED: &str = "分支位置读取失败，请稍后重试或重新连接";
pub(super) const LEAF_BUSY: &str = "分支位置请求未能发出，请稍后重试";
pub(super) const LEAF_INVALID: &str = "分支位置回执无法识别";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct LeafStateView {
    pub(super) branched: bool,
    pub(super) leaf_turn_id: Option<String>,
    pub(super) active_turn_count: u64,
    pub(super) active_turn_ids: Vec<String>,
    pub(super) active_turn_ids_truncated: bool,
}

pub(super) fn leaf_error_text(error: &RpcError) -> &'static str {
    if error.code == Some(-32601) {
        return LEAF_UNSUPPORTED;
    }
    LEAF_FAILED
}

pub(super) fn accepts_leaf_read(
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

fn code_point_len(value: &str) -> usize {
    value.chars().count()
}

fn valid_display_char(character: char) -> bool {
    !character.is_control()
        && !matches!(
            character,
            '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{206f}'
        )
}

fn valid_turn_id(value: &str) -> bool {
    !value.is_empty()
        && code_point_len(value) <= MAX_ID_CHARS
        && value.chars().all(valid_display_char)
}

fn safe_uint(value: &Value) -> Option<u64> {
    let number = value.as_u64()?;
    (number <= MAX_SAFE_INTEGER).then_some(number)
}

/// 整体校验 `thread/leaf/read` 回执。内核以同一次活动回合视图生成
/// `activeTurnCount`、`activeTurnIds`、`activeTurnIdsTruncated` 与 `leafTurnId`：
/// 计数为完整回合数（可超过 200），`activeTurnIds` 为末尾最多 200 个、互不相同，
/// 截断标记仅在计数超过 200 时为真，`leafTurnId` 为末尾回合（无回合时为 `null`）。
pub(super) fn parse_leaf_state(
    response: &Value,
    expected_thread_id: &str,
) -> Result<LeafStateView, String> {
    let Some(raw) = response.as_object() else {
        return Err(LEAF_INVALID.to_owned());
    };
    let Some(thread_id) = raw.get("threadId").and_then(Value::as_str) else {
        return Err(LEAF_INVALID.to_owned());
    };
    if thread_id != expected_thread_id {
        return Err(LEAF_INVALID.to_owned());
    }
    let Some(branched) = raw.get("branched").and_then(Value::as_bool) else {
        return Err(LEAF_INVALID.to_owned());
    };
    let leaf_turn_id = match raw.get("leafTurnId") {
        Some(Value::Null) => None,
        Some(Value::String(text)) if valid_turn_id(text) => Some(text.clone()),
        _ => return Err(LEAF_INVALID.to_owned()),
    };
    let Some(active_turn_count) = raw.get("activeTurnCount").and_then(safe_uint) else {
        return Err(LEAF_INVALID.to_owned());
    };
    let Some(ids) = raw.get("activeTurnIds").and_then(Value::as_array) else {
        return Err(LEAF_INVALID.to_owned());
    };
    let mut active_turn_ids = Vec::with_capacity(ids.len());
    for item in ids {
        let Some(text) = item.as_str() else {
            return Err(LEAF_INVALID.to_owned());
        };
        if !valid_turn_id(text)
            || active_turn_ids
                .iter()
                .any(|existing: &String| existing == text)
        {
            return Err(LEAF_INVALID.to_owned());
        }
        active_turn_ids.push(text.to_owned());
    }
    let Some(active_turn_ids_truncated) =
        raw.get("activeTurnIdsTruncated").and_then(Value::as_bool)
    else {
        return Err(LEAF_INVALID.to_owned());
    };
    let visible = active_turn_count.min(MAX_ACTIVE_TURN_IDS);
    if active_turn_ids.len() as u64 != visible
        || active_turn_ids_truncated != (active_turn_count > MAX_ACTIVE_TURN_IDS)
    {
        return Err(LEAF_INVALID.to_owned());
    }
    let last_turn = active_turn_ids.last().cloned();
    if leaf_turn_id != last_turn {
        return Err(LEAF_INVALID.to_owned());
    }
    Ok(LeafStateView {
        branched,
        leaf_turn_id,
        active_turn_count,
        active_turn_ids,
        active_turn_ids_truncated,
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

    fn state() -> Value {
        json!({
            "threadId": "abc123def456",
            "branched": true,
            "leafTurnId": "turn-2",
            "activeTurnCount": 3,
            "activeTurnIds": ["turn-1", "turn-1b", "turn-2"],
            "activeTurnIdsTruncated": false
        })
    }

    #[test]
    fn parses_leaf_state_and_truncated_tail() {
        let parsed = parse_leaf_state(&state(), "abc123def456").expect("valid leaf state");
        assert!(parsed.branched);
        assert_eq!(parsed.leaf_turn_id.as_deref(), Some("turn-2"));
        assert_eq!(parsed.active_turn_count, 3);
        assert_eq!(parsed.active_turn_ids.len(), 3);
        assert!(!parsed.active_turn_ids_truncated);

        let empty = json!({
            "threadId": "abc123def456",
            "branched": false,
            "leafTurnId": null,
            "activeTurnCount": 0,
            "activeTurnIds": [],
            "activeTurnIdsTruncated": false
        });
        let parsed = parse_leaf_state(&empty, "abc123def456").expect("empty state");
        assert_eq!(parsed.leaf_turn_id, None);
        assert_eq!(parsed.active_turn_count, 0);

        let ids: Vec<String> = (0..200).map(|index| format!("turn-{index}")).collect();
        let truncated = json!({
            "threadId": "abc123def456",
            "branched": true,
            "leafTurnId": "turn-199",
            "activeTurnCount": 250,
            "activeTurnIds": ids,
            "activeTurnIdsTruncated": true
        });
        let parsed = parse_leaf_state(&truncated, "abc123def456").expect("truncated state");
        assert!(parsed.active_turn_ids_truncated);
        assert_eq!(parsed.active_turn_count, 250);
        assert_eq!(parsed.active_turn_ids.len(), 200);
        assert_eq!(parsed.leaf_turn_id.as_deref(), Some("turn-199"));
    }

    #[test]
    fn rejects_invalid_and_inconsistent_receipts() {
        let cases: Vec<Value> = vec![
            json!([]),
            json!(null),
            {
                let mut value = state();
                value["threadId"] = json!("other-thread");
                value
            },
            {
                let mut value = state();
                value["threadId"] = json!(1);
                value
            },
            {
                let mut value = state();
                value["branched"] = json!("yes");
                value
            },
            {
                let mut value = state();
                value["leafTurnId"] = json!(5);
                value
            },
            {
                let mut value = state();
                value["leafTurnId"] = json!("");
                value
            },
            {
                let mut value = state();
                value["leafTurnId"] = json!("x".repeat(MAX_ID_CHARS + 1));
                value
            },
            {
                let mut value = state();
                value["leafTurnId"] = json!("turn-1");
                value
            },
            {
                let mut value = state();
                value["leafTurnId"] = Value::Null;
                value
            },
            {
                let mut value = state();
                value["activeTurnCount"] = json!(-1);
                value
            },
            {
                let mut value = state();
                value["activeTurnCount"] = json!(1.5);
                value
            },
            {
                let mut value = state();
                value["activeTurnCount"] = json!(MAX_SAFE_INTEGER + 1);
                value
            },
            {
                let mut value = state();
                value["activeTurnIds"] = json!("turn-2");
                value
            },
            {
                let mut value = state();
                value["activeTurnIds"] = json!(["turn-1", "turn-1b", "turn-2", "turn-3"]);
                value
            },
            {
                let mut value = state();
                value["activeTurnIds"] = json!(["turn-1", "turn-1b"]);
                value
            },
            {
                let mut value = state();
                value["activeTurnIds"] = json!(["turn-1", "turn-1", "turn-2"]);
                value
            },
            {
                let mut value = state();
                value["activeTurnIds"] = json!(["turn-1", "turn-1b", ""]);
                value
            },
            {
                let mut value = state();
                value["activeTurnIds"] = json!(["turn-1", "turn-1b", 2]);
                value
            },
            {
                let mut value = state();
                value["activeTurnIdsTruncated"] = json!("no");
                value
            },
            {
                let mut value = state();
                value["activeTurnIdsTruncated"] = json!(true);
                value
            },
            {
                let mut value = state();
                value["activeTurnCount"] = json!(250);
                value
            },
            {
                let mut value = state();
                value
                    .as_object_mut()
                    .unwrap()
                    .remove("activeTurnIdsTruncated");
                value
            },
        ];
        for value in cases {
            assert_eq!(
                parse_leaf_state(&value, "abc123def456").expect_err("invalid leaf state"),
                LEAF_INVALID,
                "{value}"
            );
        }
    }

    #[test]
    fn maps_errors_without_echo() {
        assert_eq!(leaf_error_text(&error(Some(-32601))), LEAF_UNSUPPORTED);
        assert_eq!(leaf_error_text(&error(Some(-32000))), LEAF_FAILED);
        assert_eq!(leaf_error_text(&error(None)), LEAF_FAILED);
        assert!(!LEAF_UNSUPPORTED.contains("private"));
        assert!(!LEAF_FAILED.contains("private"));
    }

    #[test]
    fn binds_generation_request_and_thread() {
        assert!(accepts_leaf_read(3, 3, 7, 7, "t1", Some("t1")));
        assert!(!accepts_leaf_read(2, 3, 7, 7, "t1", Some("t1")));
        assert!(!accepts_leaf_read(3, 3, 6, 7, "t1", Some("t1")));
        assert!(!accepts_leaf_read(3, 3, 7, 7, "t1", Some("t2")));
        assert!(!accepts_leaf_read(3, 3, 7, 7, "t1", None));
    }
}
