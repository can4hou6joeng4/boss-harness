use serde_json::Value;

use crate::RpcError;

const MAX_ID_CHARS: usize = 200;
const MAX_RETAINED_TURNS: usize = 10_000;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

pub(super) const COMPACT_PLAN_UNSUPPORTED: &str = "当前内核不支持预览压缩计划";
pub(super) const COMPACT_PLAN_FAILED: &str = "压缩计划读取失败";
pub(super) const COMPACT_PLAN_BUSY: &str = "压缩计划请求未能发出，请稍后重试";
pub(super) const COMPACT_PLAN_INVALID: &str = "压缩计划回执无法识别";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum PlanSelection {
    Explicit,
    KeepRecentTokens,
}

#[derive(Clone, PartialEq, Eq)]
pub(super) struct CompactionPlan {
    pub(super) thread_id: String,
    pub(super) through_turn_id: String,
    pub(super) source_digest: String,
    pub(super) source_item_count: u64,
    pub(super) first_item_id: String,
    pub(super) last_item_id: String,
    pub(super) retained_item_count: u64,
    pub(super) retained_turn_ids: Vec<String>,
    pub(super) first_kept_item_id: Option<String>,
    pub(super) estimated_retained_tokens: u64,
    pub(super) selection: Option<PlanSelection>,
    pub(super) keep_recent_tokens: Option<u64>,
    pub(super) retention_usage_applied: bool,
    pub(super) retention_usage_anchor_count: u64,
}

impl std::fmt::Debug for CompactionPlan {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("CompactionPlan")
            .field("thread_id", &self.thread_id)
            .field("through_turn_id", &self.through_turn_id)
            .field("source_digest", &"[redacted]")
            .field("source_item_count", &self.source_item_count)
            .field("retained_item_count", &self.retained_item_count)
            .field("retained_turn_count", &self.retained_turn_ids.len())
            .field("estimated_retained_tokens", &self.estimated_retained_tokens)
            .finish()
    }
}

pub(super) fn compact_plan_params(thread_id: &str) -> Value {
    serde_json::json!({"threadId": thread_id})
}

pub(super) fn compact_plan_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => COMPACT_PLAN_UNSUPPORTED,
        _ => COMPACT_PLAN_FAILED,
    }
}

fn is_id(value: &str) -> bool {
    let length = value.chars().count();
    length > 0 && length <= MAX_ID_CHARS
}

fn is_digest(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

fn count(value: Option<&Value>) -> Option<u64> {
    value
        .and_then(Value::as_u64)
        .filter(|value| *value <= MAX_SAFE_INTEGER)
}

pub(super) fn parse_compact_plan(
    response: &Value,
    expected_thread_id: &str,
) -> Result<CompactionPlan, String> {
    let invalid = || COMPACT_PLAN_INVALID.to_owned();
    let object = response.as_object().ok_or_else(invalid)?;
    let thread_id = object
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| is_id(value) && *value == expected_thread_id)
        .ok_or_else(invalid)?;
    let through_turn_id = object
        .get("throughTurnId")
        .and_then(Value::as_str)
        .filter(|value| is_id(value))
        .ok_or_else(invalid)?;
    let source_digest = object
        .get("sourceDigest")
        .and_then(Value::as_str)
        .filter(|value| is_digest(value))
        .ok_or_else(invalid)?;
    let source_item_count = count(object.get("sourceItemCount"))
        .filter(|value| *value >= 1)
        .ok_or_else(invalid)?;
    let first_item_id = object
        .get("firstItemId")
        .and_then(Value::as_str)
        .filter(|value| is_id(value))
        .ok_or_else(invalid)?;
    let last_item_id = object
        .get("lastItemId")
        .and_then(Value::as_str)
        .filter(|value| is_id(value))
        .ok_or_else(invalid)?;
    let retained_item_count = count(object.get("retainedItemCount")).ok_or_else(invalid)?;
    let estimated_retained_tokens =
        count(object.get("estimatedRetainedTokens")).ok_or_else(invalid)?;
    let retained = object
        .get("retainedTurnIds")
        .and_then(Value::as_array)
        .ok_or_else(invalid)?;
    if retained.len() > MAX_RETAINED_TURNS {
        return Err(invalid());
    }
    let mut retained_turn_ids: Vec<String> = Vec::with_capacity(retained.len());
    for value in retained {
        let id = value
            .as_str()
            .filter(|value| is_id(value))
            .ok_or_else(invalid)?;
        if retained_turn_ids.iter().any(|existing| existing == id) {
            return Err(invalid());
        }
        retained_turn_ids.push(id.to_owned());
    }
    let first_kept_item_id = match object.get("firstKeptItemId") {
        None | Some(Value::Null) => None,
        Some(value) => Some(
            value
                .as_str()
                .filter(|value| is_id(value))
                .ok_or_else(invalid)?
                .to_owned(),
        ),
    };
    if (retained_item_count > 0) != first_kept_item_id.is_some() {
        return Err(invalid());
    }
    let selection = match object.get("selection") {
        None => None,
        Some(value) => Some(match value.as_str() {
            Some("explicit") => PlanSelection::Explicit,
            Some("keepRecentTokens") => PlanSelection::KeepRecentTokens,
            _ => return Err(invalid()),
        }),
    };
    if selection == Some(PlanSelection::KeepRecentTokens)
        && object.get("keepRecentTokens").and_then(Value::as_u64) != Some(20_000)
    {
        return Err(invalid());
    }
    let keep_recent_tokens = match object.get("keepRecentTokens") {
        None | Some(Value::Null) => None,
        Some(value) => Some(count(Some(value)).ok_or_else(invalid)?),
    };
    if let Some(source_item_ids) = object.get("sourceItemIds") {
        let ids = source_item_ids.as_array().ok_or_else(invalid)?;
        if ids.len() as u64 != source_item_count {
            return Err(invalid());
        }
        if ids
            .iter()
            .any(|value| value.as_str().filter(|value| is_id(value)).is_none())
        {
            return Err(invalid());
        }
    }
    if let Some(version) = object.get("digestVersion")
        && version.as_u64() != Some(2)
    {
        return Err(invalid());
    }
    if let Some(checkpoint) = object.get("checkpointDigest")
        && !checkpoint.is_null()
        && !checkpoint
            .as_str()
            .filter(|value| is_digest(value))
            .is_some()
    {
        return Err(invalid());
    }
    let retention_usage_applied = match object.get("retentionUsageApplied") {
        None => false,
        Some(value) => value.as_bool().ok_or_else(invalid)?,
    };
    let retention_usage_anchor_count = match object.get("retentionUsageAnchorCount") {
        None => 0,
        Some(value) => count(Some(value)).ok_or_else(invalid)?,
    };
    if retention_usage_applied && retention_usage_anchor_count < 1 {
        return Err(invalid());
    }
    Ok(CompactionPlan {
        thread_id: thread_id.to_owned(),
        through_turn_id: through_turn_id.to_owned(),
        source_digest: source_digest.to_owned(),
        source_item_count,
        first_item_id: first_item_id.to_owned(),
        last_item_id: last_item_id.to_owned(),
        retained_item_count,
        retained_turn_ids,
        first_kept_item_id,
        estimated_retained_tokens,
        selection,
        keep_recent_tokens,
        retention_usage_applied,
        retention_usage_anchor_count,
    })
}

pub(super) fn accepts_compact_plan(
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
            "threadId": "thread-1",
            "throughTurnId": "turn-3",
            "sourceItemIds": ["i1", "i2"],
            "sourceDigest": "a".repeat(64),
            "sourceItemCount": 2,
            "firstItemId": "i1",
            "lastItemId": "i2",
            "digestVersion": 2,
            "checkpointDigest": null,
            "selection": "keepRecentTokens",
            "keepRecentTokens": 20000,
            "retainedItemCount": 1,
            "retainedTurnIds": ["turn-3"],
            "firstKeptItemId": "i2",
            "estimatedRetainedTokens": 1200,
            "retentionUsageApplied": true,
            "retentionUsageAnchorCount": 1
        })
    }

    #[test]
    fn params_carry_only_thread_id() {
        assert_eq!(
            compact_plan_params("thread-1"),
            json!({"threadId": "thread-1"})
        );
    }

    #[test]
    fn parses_plan_and_redacts_digest() {
        let plan = parse_compact_plan(&response(), "thread-1").expect("valid plan");
        assert_eq!(plan.retained_turn_ids, vec!["turn-3".to_owned()]);
        assert_eq!(plan.selection, Some(PlanSelection::KeepRecentTokens));
        assert!(!format!("{plan:?}").contains(&"a".repeat(64)));
    }

    #[test]
    fn rejects_inconsistent_or_malformed_plans() {
        let mut cases = Vec::new();
        for (field, value) in [
            ("threadId", json!("thread-2")),
            ("throughTurnId", json!("")),
            ("sourceDigest", json!("xyz")),
            ("sourceItemCount", json!(0)),
            ("firstItemId", json!(1)),
            ("lastItemId", json!("")),
            ("retainedItemCount", json!(-1)),
            ("estimatedRetainedTokens", json!("12")),
            ("retainedTurnIds", json!(["turn-3", "turn-3"])),
            ("firstKeptItemId", json!(null)),
            ("selection", json!("other")),
            ("keepRecentTokens", json!(1000)),
            ("sourceItemIds", json!(["i1"])),
            ("digestVersion", json!(1)),
            ("checkpointDigest", json!("bad")),
            ("retentionUsageApplied", json!("yes")),
            ("retentionUsageAnchorCount", json!(0)),
        ] {
            let mut item = response();
            item[field] = value;
            cases.push(item);
        }
        for case in cases {
            assert!(parse_compact_plan(&case, "thread-1").is_err());
        }
        assert!(parse_compact_plan(&json!({}), "thread-1").is_err());
        let mut minimal = json!({
            "threadId": "thread-1",
            "throughTurnId": "t1",
            "sourceDigest": "b".repeat(64),
            "sourceItemCount": 1,
            "firstItemId": "i1",
            "lastItemId": "i1",
            "retainedItemCount": 0,
            "retainedTurnIds": [],
            "firstKeptItemId": null,
            "estimatedRetainedTokens": 0
        });
        assert!(parse_compact_plan(&minimal, "thread-1").is_ok());
        minimal["firstKeptItemId"] = json!("i1");
        assert!(parse_compact_plan(&minimal, "thread-1").is_err());
    }

    #[test]
    fn maps_errors_to_fixed_text_without_echo() {
        let error = |code: Option<i64>| RpcError {
            message: "rpc error with private summary".to_owned(),
            code,
            data: None,
        };
        assert_eq!(
            compact_plan_error_text(&error(Some(-32601))),
            COMPACT_PLAN_UNSUPPORTED
        );
        assert_eq!(
            compact_plan_error_text(&error(Some(-32004))),
            COMPACT_PLAN_FAILED
        );
        assert_eq!(compact_plan_error_text(&error(None)), COMPACT_PLAN_FAILED);
        for code in [Some(-32601), Some(-32004), None] {
            let text = compact_plan_error_text(&error(code));
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
        }
    }

    #[test]
    fn binds_generation_request_and_thread() {
        assert!(accepts_compact_plan(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1")
        ));
        assert!(!accepts_compact_plan(
            1,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1")
        ));
        assert!(!accepts_compact_plan(
            2,
            2,
            4,
            5,
            "thread-1",
            Some("thread-1")
        ));
        assert!(!accepts_compact_plan(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-2")
        ));
        assert!(!accepts_compact_plan(2, 2, 5, 5, "thread-1", None));
    }
}
