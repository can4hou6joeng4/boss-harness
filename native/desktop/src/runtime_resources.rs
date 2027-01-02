use serde_json::Value;

use crate::RpcError;

const ID_LIMIT: usize = 200;
const PHASE_LIMIT: usize = 100;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;
const MAX_SAFE_INTEGER_F64: f64 = 9_007_199_254_740_991.0;

pub(super) const RESOURCES_UNSUPPORTED: &str = "当前内核不支持运行资源读取";
pub(super) const RESOURCES_FAILED: &str = "运行资源读取失败，请稍后重试或重新连接";
pub(super) const RESOURCES_BUSY: &str = "运行资源请求未能发出，请稍后重试";
pub(super) const RESOURCES_INVALID: &str = "内核运行资源响应无法识别";
pub(super) const RESOURCES_MISSING_COUNT: &str = "内核运行资源响应缺少有效计数字段";
pub(super) const RESOURCES_INVALID_ENTRY: &str = "内核运行资源条目格式无法识别";
pub(super) const RESOURCES_COUNT_MISMATCH: &str = "内核运行资源计数与明细不一致";
pub(super) const RESOURCES_OVER_CAPACITY: &str = "内核运行资源计数超过并发容量";
pub(super) const RESOURCES_OVER_RETAINED: &str = "内核运行资源计数超过保留上限";
pub(super) const RESOURCES_SHORT_RETAINED: &str = "内核运行资源计数未覆盖保留回合";
pub(super) const RESOURCES_MISSING_TRUNCATION: &str = "内核运行资源响应缺少截断标记";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct RuntimeResourceOwner {
    pub(super) kind: String,
    pub(super) id: String,
    pub(super) thread_id: String,
    pub(super) state: String,
    pub(super) age_seconds_bits: u64,
    pub(super) cancel_requested: bool,
    pub(super) abort_pending: bool,
    pub(super) phase: Option<String>,
    pub(super) phase_status: Option<String>,
}

impl RuntimeResourceOwner {
    pub(super) fn age_seconds(&self) -> f64 {
        f64::from_bits(self.age_seconds_bits)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct RuntimeResourceWaiter {
    pub(super) thread_id: String,
    pub(super) position: u64,
    pub(super) waiting_seconds_bits: u64,
}

impl RuntimeResourceWaiter {
    pub(super) fn waiting_seconds(&self) -> f64 {
        f64::from_bits(self.waiting_seconds_bits)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct RuntimeResourcesView {
    pub(super) turn_capacity: u64,
    pub(super) active_turn_count: u64,
    pub(super) max_retained_turns: u64,
    pub(super) retained_turn_count: u64,
    pub(super) owner_count: u64,
    pub(super) owners: Vec<RuntimeResourceOwner>,
    pub(super) owners_truncated: bool,
    pub(super) waiter_count: u64,
    pub(super) waiters: Vec<RuntimeResourceWaiter>,
    pub(super) waiters_truncated: bool,
}

pub(super) fn resources_error_text(error: &RpcError) -> &'static str {
    if error.code == Some(-32601) {
        return RESOURCES_UNSUPPORTED;
    }
    RESOURCES_FAILED
}

pub(super) fn accepts_runtime_resources_read(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
) -> bool {
    event_generation == current_generation && event_request == current_request
}

fn code_point_len(value: &str) -> usize {
    value.chars().count()
}

fn text(value: Option<&Value>, limit: usize) -> Option<String> {
    let trimmed = value?.as_str()?.trim();
    if trimmed.is_empty() || code_point_len(trimmed) > limit {
        return None;
    }
    Some(trimmed.to_owned())
}

fn safe_integer(value: Option<&Value>, minimum: u64) -> Option<u64> {
    let value = value?;
    let number = match value.as_u64() {
        Some(number) => number,
        None => {
            let number = value.as_f64()?;
            if !number.is_finite()
                || number.fract() != 0.0
                || number < 0.0
                || number > MAX_SAFE_INTEGER_F64
            {
                return None;
            }
            number as u64
        }
    };
    (number <= MAX_SAFE_INTEGER && number >= minimum).then_some(number)
}

fn finite_seconds(value: Option<&Value>) -> Option<f64> {
    let number = value?.as_f64()?;
    (number.is_finite() && number >= 0.0).then_some(number)
}

fn boolean(value: Option<&Value>) -> Option<bool> {
    value?.as_bool()
}

fn parse_owner(value: &Value) -> Option<RuntimeResourceOwner> {
    let raw = value.as_object()?;
    let kind = match raw.get("kind")?.as_str()? {
        kind @ ("turn" | "manualCompaction" | "automaticCompaction") => kind,
        _ => return None,
    };
    let state = match raw.get("state")?.as_str()? {
        state @ ("active" | "cleanup") => state,
        _ => return None,
    };
    let id = text(raw.get("id"), ID_LIMIT)?;
    let thread_id = text(raw.get("threadId"), ID_LIMIT)?;
    let age_seconds = finite_seconds(raw.get("ageSeconds"))?;
    let cancel_requested = boolean(raw.get("cancelRequested"))?;
    let abort_pending = boolean(raw.get("abortPending"))?;
    Some(RuntimeResourceOwner {
        kind: kind.to_owned(),
        id,
        thread_id,
        state: state.to_owned(),
        age_seconds_bits: age_seconds.to_bits(),
        cancel_requested,
        abort_pending,
        phase: text(raw.get("phase"), PHASE_LIMIT),
        phase_status: text(raw.get("phaseStatus"), PHASE_LIMIT),
    })
}

fn parse_waiter(value: &Value) -> Option<RuntimeResourceWaiter> {
    let raw = value.as_object()?;
    let thread_id = text(raw.get("threadId"), ID_LIMIT)?;
    let position = safe_integer(raw.get("position"), 1)?;
    let waiting_seconds = finite_seconds(raw.get("waitingSeconds"))?;
    Some(RuntimeResourceWaiter {
        thread_id,
        position,
        waiting_seconds_bits: waiting_seconds.to_bits(),
    })
}

fn required_count(raw: &serde_json::Map<String, Value>, key: &str) -> Result<u64, &'static str> {
    safe_integer(raw.get(key), 0).ok_or(RESOURCES_MISSING_COUNT)
}

pub(super) fn parse_runtime_resources(response: &Value) -> Result<RuntimeResourcesView, String> {
    let Some(raw) = response.as_object() else {
        return Err(RESOURCES_INVALID.to_owned());
    };
    let (Some(raw_owners), Some(raw_waiters)) = (
        raw.get("owners").and_then(Value::as_array),
        raw.get("waiters").and_then(Value::as_array),
    ) else {
        return Err(RESOURCES_INVALID.to_owned());
    };
    let turn_capacity = required_count(raw, "turnCapacity").map_err(str::to_owned)?;
    let active_turn_count = required_count(raw, "activeTurnCount").map_err(str::to_owned)?;
    let max_retained_turns = required_count(raw, "maxRetainedTurns").map_err(str::to_owned)?;
    let retained_turn_count = required_count(raw, "retainedTurnCount").map_err(str::to_owned)?;
    let owner_count = required_count(raw, "ownerCount").map_err(str::to_owned)?;
    let waiter_count = required_count(raw, "waiterCount").map_err(str::to_owned)?;
    let owners = raw_owners
        .iter()
        .map(parse_owner)
        .collect::<Option<Vec<_>>>()
        .ok_or(RESOURCES_INVALID_ENTRY)?;
    let waiters = raw_waiters
        .iter()
        .map(parse_waiter)
        .collect::<Option<Vec<_>>>()
        .ok_or(RESOURCES_INVALID_ENTRY)?;
    if owner_count < owners.len() as u64 || waiter_count < waiters.len() as u64 {
        return Err(RESOURCES_COUNT_MISMATCH.to_owned());
    }
    if active_turn_count > turn_capacity {
        return Err(RESOURCES_OVER_CAPACITY.to_owned());
    }
    if retained_turn_count > max_retained_turns {
        return Err(RESOURCES_OVER_RETAINED.to_owned());
    }
    if owner_count < retained_turn_count {
        return Err(RESOURCES_SHORT_RETAINED.to_owned());
    }
    let owners_flag = boolean(raw.get("ownersTruncated")).ok_or(RESOURCES_MISSING_TRUNCATION)?;
    let waiters_flag = boolean(raw.get("waitersTruncated")).ok_or(RESOURCES_MISSING_TRUNCATION)?;
    let owner_total = owner_count.max(owners.len() as u64);
    let waiter_total = waiter_count.max(waiters.len() as u64);
    Ok(RuntimeResourcesView {
        turn_capacity,
        active_turn_count,
        max_retained_turns,
        retained_turn_count,
        owner_count,
        owners_truncated: owners_flag || owner_count > owners.len() as u64,
        owners,
        waiter_count,
        waiters_truncated: waiters_flag || waiter_count > waiters.len() as u64,
        waiters,
    })
    .map(|view| {
        debug_assert!(view.owner_count <= owner_total && view.waiter_count <= waiter_total);
        view
    })
}

pub(super) fn owner_kind_label(kind: &str) -> &'static str {
    match kind {
        "turn" => "业务回合",
        "manualCompaction" => "手动摘要",
        "automaticCompaction" => "自动摘要",
        _ => "未知",
    }
}

pub(super) fn owner_state_label(state: &str) -> &'static str {
    match state {
        "active" => "运行中",
        "cleanup" => "收尾中",
        _ => "未知",
    }
}

/// 已知取值给中文标签，未知取值原样放在「」里，与桌面端 taskCheck 口径一致。
pub(super) fn resources_phase_label(phase: &str) -> String {
    match phase {
        "admission" => "准入".to_owned(),
        "prepare" => "准备".to_owned(),
        "model_request" => "模型请求".to_owned(),
        "tool_execution" => "工具执行".to_owned(),
        "finish" => "收尾".to_owned(),
        "compaction" => "摘要".to_owned(),
        other => format!("「{other}」"),
    }
}

pub(super) fn resources_phase_status_label(status: &str) -> String {
    match status {
        "running" => "运行中".to_owned(),
        "completed" => "已完成".to_owned(),
        "interrupted" => "已中断".to_owned(),
        "blocked" => "已阻断".to_owned(),
        "error" | "failed" => "已失败".to_owned(),
        "cancelled" => "已取消".to_owned(),
        other => format!("「{other}」"),
    }
}

/// 与桌面端 `formatDurationMs` 同口径：按秒四舍五入后给出中文时长。
pub(super) fn duration_text(seconds: f64) -> String {
    if !seconds.is_finite() || seconds < 0.0 {
        return "未知".to_owned();
    }
    let total = (seconds * 1000.0 / 1000.0).round();
    if !total.is_finite() || total < 0.0 {
        return "未知".to_owned();
    }
    let total = total as u64;
    if total < 1 {
        return "不足 1 秒".to_owned();
    }
    if total < 60 {
        return format!("{total} 秒");
    }
    let minutes = total / 60;
    let rest = total % 60;
    if minutes < 60 {
        return if rest == 0 {
            format!("{minutes} 分")
        } else {
            format!("{minutes} 分 {rest} 秒")
        };
    }
    let hours = minutes / 60;
    let tail = minutes % 60;
    if tail == 0 {
        format!("{hours} 小时")
    } else {
        format!("{hours} 小时 {tail} 分")
    }
}

pub(super) fn short_id(value: &str) -> String {
    let count = code_point_len(value);
    if count <= 12 {
        return value.to_owned();
    }
    let prefix: String = value.chars().take(8).collect();
    format!("{prefix}…")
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

    fn snapshot() -> Value {
        json!({
            "turnCapacity": 4,
            "activeTurnCount": 1,
            "maxRetainedTurns": 64,
            "retainedTurnCount": 2,
            "ownerCount": 2,
            "owners": [
                {
                    "kind": "turn",
                    "id": "turn_1",
                    "threadId": "abcdef123456",
                    "state": "active",
                    "ageSeconds": 2.5,
                    "cancelRequested": false,
                    "abortPending": false,
                    "phase": "model_request",
                    "phaseStatus": "running"
                },
                {
                    "kind": "manualCompaction",
                    "id": "compaction_1",
                    "threadId": "abcdef123456",
                    "state": "cleanup",
                    "ageSeconds": 0,
                    "cancelRequested": true,
                    "abortPending": true,
                    "phase": "compaction",
                    "phaseStatus": "completed"
                }
            ],
            "ownersTruncated": false,
            "waiterCount": 1,
            "waiters": [{ "threadId": "abcdef123456", "position": 1, "waitingSeconds": 0.2 }],
            "waitersTruncated": false
        })
    }

    #[test]
    fn parses_snapshot_and_marks_incomplete_details() {
        let view = parse_runtime_resources(&snapshot()).expect("valid snapshot");
        assert_eq!(view.turn_capacity, 4);
        assert_eq!(view.active_turn_count, 1);
        assert_eq!(view.owner_count, 2);
        assert_eq!(view.owners.len(), 2);
        assert!(!view.owners_truncated);
        assert_eq!(view.owners[0].kind, "turn");
        assert_eq!(view.owners[0].phase.as_deref(), Some("model_request"));
        assert!(view.owners[1].cancel_requested && view.owners[1].abort_pending);
        assert_eq!(view.waiters[0].position, 1);
        assert!(!view.waiters_truncated);

        let mut incomplete = snapshot();
        incomplete["ownerCount"] = json!(5);
        incomplete["ownersTruncated"] = json!(false);
        let view = parse_runtime_resources(&incomplete).expect("count covers details");
        assert!(view.owners_truncated);
    }

    #[test]
    fn rejects_invalid_and_inconsistent_snapshots() {
        let cases: Vec<(Value, &str)> = vec![
            (json!([]), RESOURCES_INVALID),
            (
                json!({ "owners": [], "waiters": [] }),
                RESOURCES_MISSING_COUNT,
            ),
            (
                {
                    let mut value = snapshot();
                    value["owners"] = json!([{ "kind": "turn" }]);
                    value["ownerCount"] = json!(1);
                    value
                },
                RESOURCES_INVALID_ENTRY,
            ),
            (
                {
                    let mut value = snapshot();
                    value["ownerCount"] = json!(1);
                    value
                },
                RESOURCES_COUNT_MISMATCH,
            ),
            (
                {
                    let mut value = snapshot();
                    value["activeTurnCount"] = json!(9);
                    value
                },
                RESOURCES_OVER_CAPACITY,
            ),
            (
                {
                    let mut value = snapshot();
                    value["retainedTurnCount"] = json!(65);
                    value
                },
                RESOURCES_OVER_RETAINED,
            ),
            (
                {
                    let mut value = snapshot();
                    value["ownerCount"] = json!(1);
                    value["owners"] = json!([]);
                    value
                },
                RESOURCES_SHORT_RETAINED,
            ),
            (
                {
                    let mut value = snapshot();
                    value["ownersTruncated"] = json!("no");
                    value
                },
                RESOURCES_MISSING_TRUNCATION,
            ),
            (
                {
                    let mut value = snapshot();
                    value["owners"][0]["id"] = json!("   ");
                    value
                },
                RESOURCES_INVALID_ENTRY,
            ),
            (
                {
                    let mut value = snapshot();
                    value["waiters"][0]["position"] = json!(0);
                    value
                },
                RESOURCES_INVALID_ENTRY,
            ),
            (
                {
                    let mut value = snapshot();
                    value["owners"][0]["ageSeconds"] = json!(-1);
                    value
                },
                RESOURCES_INVALID_ENTRY,
            ),
            (
                {
                    let mut value = snapshot();
                    value["owners"][0]["cancelRequested"] = json!(0);
                    value
                },
                RESOURCES_INVALID_ENTRY,
            ),
        ];
        for (value, expected) in cases {
            assert_eq!(
                parse_runtime_resources(&value).expect_err("invalid snapshot"),
                expected
            );
        }
    }

    #[test]
    fn labels_and_durations_match_desktop_copy() {
        assert_eq!(owner_kind_label("turn"), "业务回合");
        assert_eq!(owner_kind_label("manualCompaction"), "手动摘要");
        assert_eq!(owner_kind_label("automaticCompaction"), "自动摘要");
        assert_eq!(owner_state_label("active"), "运行中");
        assert_eq!(owner_state_label("cleanup"), "收尾中");
        assert_eq!(resources_phase_label("compaction"), "摘要");
        assert_eq!(resources_phase_label("future"), "「future」");
        assert_eq!(resources_phase_status_label("failed"), "已失败");
        assert_eq!(resources_phase_status_label("cancelled"), "已取消");
        assert_eq!(duration_text(0.2), "不足 1 秒");
        assert_eq!(duration_text(2.5), "3 秒");
        assert_eq!(duration_text(75.0), "1 分 15 秒");
        assert_eq!(duration_text(3600.0), "1 小时");
        assert_eq!(duration_text(f64::NAN), "未知");
        assert_eq!(short_id("abcdef123456"), "abcdef123456");
        assert_eq!(short_id("abcdef1234567"), "abcdef12…");
    }

    #[test]
    fn maps_errors_without_echo() {
        assert_eq!(
            resources_error_text(&error(Some(-32601))),
            RESOURCES_UNSUPPORTED
        );
        for code in [Some(-32012), Some(-32602), None] {
            let text = resources_error_text(&error(code));
            assert_eq!(text, RESOURCES_FAILED);
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
        }
    }

    #[test]
    fn binds_generation_and_request() {
        assert!(accepts_runtime_resources_read(2, 2, 7, 7));
        assert!(!accepts_runtime_resources_read(1, 2, 7, 7));
        assert!(!accepts_runtime_resources_read(2, 2, 6, 7));
    }
}
