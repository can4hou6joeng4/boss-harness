use std::collections::{BTreeSet, HashSet};

use serde_json::{Map, Value};

pub(super) const USAGE_UNSUPPORTED: &str = "当前内核不支持读取用量";
pub(super) const USAGE_TOO_LARGE: &str = "用量响应过大，请刷新后重试；不会自动重试";
pub(super) const USAGE_READ_FAILED: &str = "用量读取失败";
pub(super) const USAGE_BUSY: &str = "用量读取繁忙，请稍后重试";

const USAGE_PAGE_PATH: &str = "thread/usage/read";
const PAGE_LIMIT: u64 = 200;
const MAX_PAGES: usize = 10;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;
const MAX_TURN_ID_CHARS: usize = 128;
const MAX_LEAF_TURN_ID_CHARS: usize = 200;
const MAX_PROVENANCE_ITEMS: usize = 8;
const MAX_PROVENANCE_CHARS: usize = 200;
const MAX_SKILL_IDS: usize = 10;
const MAX_SKILL_ID_CHARS: usize = 200;
const MAX_TIMESTAMP_CHARS: usize = 64;
const MAX_CURSOR_CHARS: usize = 2048;
const MAX_REASON_KEYS: usize = 20;
const MAX_SUMMARY_JOBS: usize = 50;

const ERR_PAGE_INVALID: &str = "内核返回的用量不属于当前会话或格式无法识别";
const ERR_SUMMARY_INVALID: &str = "内核返回的用量汇总格式无法识别";
const ERR_TURN_INVALID: &str = "内核返回的回合用量格式无法识别";
const ERR_JOBS_INVALID: &str = "内核返回的摘要任务用量格式无法识别";
const ERR_JOBS_COUNT: &str = "内核返回的摘要任务计数与明细不一致";
const ERR_CACHE_WASTE_INVALID: &str = "内核返回的缓存未命中统计格式无法识别";
const ERR_CURSOR_INVALID: &str = "回合用量分页游标无效";
const ERR_CURSOR_STALLED: &str = "回合用量分页未前进";
const ERR_BRANCH_INVALID: &str = "内核返回的用量位置信息不属于当前会话或无法识别";
const ERR_BRANCH_CHANGED: &str = "当前分支在读取用量期间发生变化（切换了分支或开始了新回合），本次结果可能混用两个位置的用量，已放弃；请刷新后重试。";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum UsageView {
    Log,
    Branch,
}

impl UsageView {
    pub(super) fn as_str(self) -> &'static str {
        match self {
            UsageView::Log => "log",
            UsageView::Branch => "branch",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct UsageBucket {
    pub(super) requests: u64,
    pub(super) verified_requests: u64,
    pub(super) unverified_requests: u64,
    pub(super) unreported_requests: u64,
    pub(super) unverified_reasons: Vec<(String, u64)>,
    pub(super) prompt_tokens: u64,
    pub(super) uncached_input_tokens: u64,
    pub(super) output_tokens: u64,
    pub(super) cache_read_tokens: Option<u64>,
    pub(super) cache_write_tokens: Option<u64>,
    pub(super) reasoning_tokens: Option<u64>,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(super) struct CompactionPolicy {
    pub(super) enabled: Option<bool>,
    pub(super) trigger_percent: Option<u64>,
    pub(super) keep_recent_tokens: Option<u64>,
    pub(super) provider: Option<String>,
    pub(super) model: Option<String>,
    pub(super) effort: Option<String>,
}

impl CompactionPolicy {
    fn empty(&self) -> bool {
        self.enabled.is_none()
            && self.trigger_percent.is_none()
            && self.keep_recent_tokens.is_none()
            && self.provider.is_none()
            && self.model.is_none()
            && self.effort.is_none()
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct UsageTurn {
    pub(super) turn_id: String,
    pub(super) providers: Vec<String>,
    pub(super) models: Vec<String>,
    pub(super) bucket: UsageBucket,
    pub(super) status: Option<&'static str>,
    pub(super) started_at: Option<String>,
    pub(super) completed_at: Option<String>,
    pub(super) compaction_policy: Option<CompactionPolicy>,
    pub(super) skill_ids: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct SummaryJob {
    pub(super) job_id: String,
    pub(super) kind: Option<&'static str>,
    pub(super) turn_id: Option<String>,
    pub(super) through_turn_id: Option<String>,
    pub(super) reason: Option<&'static str>,
    pub(super) origin: Option<&'static str>,
    pub(super) active: bool,
    pub(super) providers: Vec<String>,
    pub(super) models: Vec<String>,
    pub(super) bucket: UsageBucket,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct SummaryJobs {
    pub(super) jobs: Vec<SummaryJob>,
    pub(super) count: u64,
    pub(super) truncated: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct CacheWasteCompaction {
    pub(super) count: u64,
    pub(super) before_prompt_tokens: u64,
    pub(super) before_cache_read_tokens: u64,
    pub(super) after_prompt_tokens: u64,
    pub(super) after_cache_read_tokens: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct CacheWaste {
    pub(super) missed_tokens: u64,
    pub(super) miss_count: u64,
    pub(super) compaction: Option<CacheWasteCompaction>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct UsageSnapshot {
    pub(super) view: UsageView,
    pub(super) turn_count: u64,
    pub(super) turns: Vec<UsageTurn>,
    pub(super) truncated: bool,
    pub(super) summary_tasks: UsageBucket,
    pub(super) totals: UsageBucket,
    pub(super) summary_jobs: Option<SummaryJobs>,
    pub(super) cache_waste: Option<CacheWaste>,
}

pub(super) fn usage_error_text(code: Option<i64>) -> &'static str {
    match code {
        Some(-32601) => USAGE_UNSUPPORTED,
        Some(-32010) => USAGE_TOO_LARGE,
        _ => USAGE_READ_FAILED,
    }
}

pub(super) fn accepts_usage_read(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_view: UsageView,
    current_view: UsageView,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && event_view == current_view
}

fn safe_text(value: &str, limit: usize, allow_empty: bool) -> Option<String> {
    if value.chars().count() > limit || (!allow_empty && value.is_empty()) {
        return None;
    }
    let cleaned: String = value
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
        .collect();
    if cleaned.is_empty() && !allow_empty {
        None
    } else {
        Some(cleaned)
    }
}

fn display_text(value: &str, limit: usize) -> Option<String> {
    safe_text(value, limit, true)
}

fn count_of(value: &Value) -> Option<u64> {
    value.as_u64().filter(|value| *value <= MAX_SAFE_INTEGER)
}

fn required_count(object: &Map<String, Value>, key: &str) -> Result<u64, String> {
    object
        .get(key)
        .and_then(count_of)
        .ok_or_else(|| ERR_SUMMARY_INVALID.to_owned())
}

fn nullable_count(object: &Map<String, Value>, key: &str) -> Result<Option<u64>, String> {
    match object.get(key) {
        Some(Value::Null) => Ok(None),
        Some(value) => count_of(value)
            .map(Some)
            .ok_or_else(|| ERR_SUMMARY_INVALID.to_owned()),
        None => Err(ERR_SUMMARY_INVALID.to_owned()),
    }
}

fn bounded_identifier(value: Option<&Value>, limit: usize) -> Option<String> {
    let raw = value?.as_str()?;
    let length = raw.chars().count();
    if length == 0 || length > limit {
        return None;
    }
    Some(raw.to_owned())
}

pub(super) fn usage_display_text(value: &str) -> String {
    safe_text(value, MAX_LEAF_TURN_ID_CHARS, true).unwrap_or_default()
}

fn preview(text: &str) -> String {
    let cleaned = safe_text(text, 4096, true).unwrap_or_default();
    cleaned.chars().take(40).collect()
}

fn parse_bucket(value: Option<&Value>) -> Result<UsageBucket, String> {
    let object = value
        .and_then(Value::as_object)
        .ok_or_else(|| ERR_SUMMARY_INVALID.to_owned())?;
    let requests = required_count(object, "requests")?;
    let verified_requests = required_count(object, "verifiedRequests")?;
    let unverified_requests = required_count(object, "unverifiedRequests")?;
    if verified_requests.checked_add(unverified_requests) != Some(requests) {
        return Err(ERR_SUMMARY_INVALID.to_owned());
    }
    if !object.get("costUsd").is_some_and(Value::is_null) {
        return Err(ERR_SUMMARY_INVALID.to_owned());
    }
    if object.get("costSource").and_then(Value::as_str) != Some("unavailable") {
        return Err(ERR_SUMMARY_INVALID.to_owned());
    }
    let reasons_object = object
        .get("unverifiedReasons")
        .and_then(Value::as_object)
        .ok_or_else(|| ERR_SUMMARY_INVALID.to_owned())?;
    let mut reason_total: u64 = 0;
    let mut missing_total: u64 = 0;
    let mut parsed = Vec::new();
    for (key, raw) in reasons_object {
        let count = count_of(raw).ok_or_else(|| ERR_SUMMARY_INVALID.to_owned())?;
        reason_total = reason_total
            .checked_add(count)
            .ok_or_else(|| ERR_SUMMARY_INVALID.to_owned())?;
        if key == "missing" {
            missing_total = count;
        }
        parsed.push((key.clone(), count));
    }
    if reason_total != unverified_requests {
        return Err(ERR_SUMMARY_INVALID.to_owned());
    }
    let unreported_requests = match object.get("unreportedRequests") {
        None => missing_total,
        Some(value) => {
            let raw = count_of(value).ok_or_else(|| ERR_SUMMARY_INVALID.to_owned())?;
            if raw != missing_total {
                return Err(ERR_SUMMARY_INVALID.to_owned());
            }
            raw
        }
    };
    let mut reasons: Vec<(String, u64)> = parsed
        .iter()
        .take(MAX_REASON_KEYS)
        .map(|(key, count)| {
            (
                display_text(key, MAX_PROVENANCE_CHARS).unwrap_or_else(|| "未知原因".to_owned()),
                *count,
            )
        })
        .collect();
    if parsed.len() > MAX_REASON_KEYS {
        let extra: usize = parsed.len() - MAX_REASON_KEYS;
        let extra_total: u64 = parsed[MAX_REASON_KEYS..].iter().map(|(_, c)| *c).sum();
        let mut label = format!("其他 {extra} 种原因");
        let existing: BTreeSet<&str> = reasons.iter().map(|(key, _)| key.as_str()).collect();
        while existing.contains(label.as_str()) {
            label.push(' ');
        }
        reasons.push((label, extra_total));
    }
    Ok(UsageBucket {
        requests,
        verified_requests,
        unverified_requests,
        unreported_requests,
        unverified_reasons: reasons,
        prompt_tokens: required_count(object, "promptTokens")?,
        uncached_input_tokens: required_count(object, "uncachedInputTokens")?,
        output_tokens: required_count(object, "outputTokens")?,
        cache_read_tokens: nullable_count(object, "cacheReadTokens")?,
        cache_write_tokens: nullable_count(object, "cacheWriteTokens")?,
        reasoning_tokens: nullable_count(object, "reasoningTokens")?,
    })
}

fn provenance(object: &Map<String, Value>, key: &str, error: &str) -> Result<Vec<String>, String> {
    let items = object
        .get(key)
        .and_then(Value::as_array)
        .ok_or_else(|| error.to_owned())?;
    if !items.iter().all(Value::is_string) {
        return Err(error.to_owned());
    }
    Ok(items
        .iter()
        .take(MAX_PROVENANCE_ITEMS)
        .filter_map(Value::as_str)
        .filter_map(|value| display_text(value, MAX_PROVENANCE_CHARS))
        .filter(|value| !value.is_empty())
        .collect())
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

fn valid_effort(value: &str) -> bool {
    matches!(
        value,
        "none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max"
    )
}

fn compaction_policy(value: Option<&Value>) -> Option<CompactionPolicy> {
    let object = value?.as_object()?;
    let enabled = match object.get("enabled") {
        None => None,
        Some(Value::Bool(flag)) => Some(*flag),
        Some(_) => return None,
    };
    let trigger_percent = match object.get("triggerPercent") {
        None => None,
        Some(value) => Some(count_of(value).filter(|value| (1..=100).contains(value))?),
    };
    let keep_recent_tokens = match object.get("keepRecentTokens") {
        None => None,
        Some(value) => Some(count_of(value).filter(|value| (1..=1_000_000).contains(value))?),
    };
    let provider = match object.get("provider") {
        None => None,
        Some(Value::Null) => Some("默认".to_owned()),
        Some(Value::String(value))
            if matches!(value.as_str(), "anthropic" | "openai" | "codex") =>
        {
            Some(value.clone())
        }
        Some(_) => return None,
    };
    let model = match object.get("model") {
        None => None,
        Some(Value::Null) => Some("默认".to_owned()),
        Some(Value::String(value))
            if value.chars().count() <= MAX_SKILL_ID_CHARS
                && !value.chars().any(char::is_whitespace)
                && !value.is_empty() =>
        {
            Some(display_text(value, MAX_SKILL_ID_CHARS).unwrap_or_default())
        }
        Some(_) => return None,
    };
    let effort = match object.get("effort") {
        None => None,
        Some(Value::Null) => Some("默认".to_owned()),
        Some(Value::String(value)) if valid_effort(value) => Some(value.clone()),
        Some(_) => return None,
    };
    let policy = CompactionPolicy {
        enabled,
        trigger_percent,
        keep_recent_tokens,
        provider,
        model,
        effort,
    };
    if policy.empty() { None } else { Some(policy) }
}

fn skill_ids(value: Option<&Value>) -> Vec<String> {
    let Some(items) = value.and_then(Value::as_array) else {
        return Vec::new();
    };
    let mut seen = HashSet::new();
    let mut result = Vec::new();
    for item in items {
        let Some(id) = bounded_identifier(Some(item), MAX_SKILL_ID_CHARS) else {
            continue;
        };
        if seen.insert(id.clone()) {
            result.push(id);
            if result.len() >= MAX_SKILL_IDS {
                break;
            }
        }
    }
    result
}

fn parse_turn(value: &Value) -> Result<UsageTurn, String> {
    let object = value
        .as_object()
        .ok_or_else(|| ERR_TURN_INVALID.to_owned())?;
    let turn_id = bounded_identifier(object.get("turnId"), MAX_TURN_ID_CHARS)
        .ok_or_else(|| ERR_TURN_INVALID.to_owned())?;
    let bucket = parse_bucket(Some(value)).map_err(|_| ERR_TURN_INVALID.to_owned())?;
    let providers = provenance(object, "providers", ERR_TURN_INVALID)?;
    let models = provenance(object, "models", ERR_TURN_INVALID)?;
    let status = match object.get("status").and_then(Value::as_str) {
        Some("running") => Some("running"),
        Some("completed") => Some("completed"),
        Some("interrupted") => Some("interrupted"),
        Some("blocked") => Some("blocked"),
        Some("error") => Some("error"),
        _ => None,
    };
    let started_at = object
        .get("startedAt")
        .and_then(Value::as_str)
        .and_then(valid_iso_datetime);
    let completed_at = object
        .get("completedAt")
        .and_then(Value::as_str)
        .and_then(valid_iso_datetime);
    let compaction_policy = compaction_policy(object.get("compactionPolicy"));
    let skill_ids = skill_ids(object.get("skillIds"));
    Ok(UsageTurn {
        turn_id,
        providers,
        models,
        bucket,
        status,
        started_at,
        completed_at,
        compaction_policy,
        skill_ids,
    })
}

fn summary_job(value: &Value) -> Result<SummaryJob, String> {
    let object = value
        .as_object()
        .ok_or_else(|| ERR_JOBS_INVALID.to_owned())?;
    let job_id = bounded_identifier(object.get("jobId"), MAX_TURN_ID_CHARS)
        .ok_or_else(|| ERR_JOBS_INVALID.to_owned())?;
    let bucket = parse_bucket(Some(value)).map_err(|_| ERR_JOBS_INVALID.to_owned())?;
    let providers = provenance(object, "providers", ERR_JOBS_INVALID)?;
    let models = provenance(object, "models", ERR_JOBS_INVALID)?;
    let kind = match object.get("kind") {
        None | Some(Value::Null) => None,
        Some(Value::String(value)) if matches!(value.as_str(), "compaction" | "branchSummary") => {
            Some(if value == "compaction" {
                "compaction"
            } else {
                "branchSummary"
            })
        }
        Some(_) => return Err(ERR_JOBS_INVALID.to_owned()),
    };
    let turn_id = match object.get("turnId") {
        None | Some(Value::Null) => None,
        Some(value) => Some(
            bounded_identifier(Some(value), MAX_TURN_ID_CHARS)
                .ok_or_else(|| ERR_JOBS_INVALID.to_owned())?,
        ),
    };
    let through_turn_id = match object.get("throughTurnId") {
        None | Some(Value::Null) => None,
        Some(value) => Some(
            bounded_identifier(Some(value), MAX_TURN_ID_CHARS)
                .ok_or_else(|| ERR_JOBS_INVALID.to_owned())?,
        ),
    };
    let reason = match object.get("reason") {
        None | Some(Value::Null) => None,
        Some(Value::String(value))
            if matches!(value.as_str(), "threshold" | "budget" | "overflow") =>
        {
            Some(if value == "threshold" {
                "threshold"
            } else if value == "budget" {
                "budget"
            } else {
                "overflow"
            })
        }
        Some(_) => return Err(ERR_JOBS_INVALID.to_owned()),
    };
    let origin = match object.get("origin") {
        None | Some(Value::Null) => None,
        Some(Value::String(value)) if matches!(value.as_str(), "user" | "model") => {
            Some(if value == "user" { "user" } else { "model" })
        }
        Some(_) => return Err(ERR_JOBS_INVALID.to_owned()),
    };
    let active = match object.get("active") {
        None => false,
        Some(Value::Bool(flag)) => *flag,
        Some(_) => return Err(ERR_JOBS_INVALID.to_owned()),
    };
    Ok(SummaryJob {
        job_id,
        kind,
        turn_id,
        through_turn_id,
        reason,
        origin,
        active,
        providers,
        models,
        bucket,
    })
}

fn parse_summary_jobs(page: &Map<String, Value>) -> Result<Option<SummaryJobs>, String> {
    let raw = match page.get("summaryJobs") {
        None => return Ok(None),
        Some(value) => value,
    };
    let items = raw.as_array().ok_or_else(|| ERR_JOBS_INVALID.to_owned())?;
    let count = match page.get("summaryJobCount") {
        None => items.len() as u64,
        Some(value) => count_of(value).ok_or_else(|| ERR_JOBS_INVALID.to_owned())?,
    };
    let flag = match page.get("summaryJobsTruncated") {
        None => false,
        Some(Value::Bool(flag)) => *flag,
        Some(_) => return Err(ERR_JOBS_INVALID.to_owned()),
    };
    if (items.len() as u64) > count {
        return Err(ERR_JOBS_COUNT.to_owned());
    }
    let parsed: Vec<SummaryJob> = items.iter().map(summary_job).collect::<Result<_, _>>()?;
    let mut seen = HashSet::new();
    for job in &parsed {
        if !seen.insert(job.job_id.as_str()) {
            return Err(format!(
                "摘要任务用量条目标识重复：{}",
                preview(&job.job_id)
            ));
        }
    }
    let jobs: Vec<SummaryJob> = parsed
        .into_iter()
        .rev()
        .take(MAX_SUMMARY_JOBS)
        .collect::<Vec<_>>()
        .into_iter()
        .rev()
        .collect();
    let truncated = flag || count > jobs.len() as u64;
    Ok(Some(SummaryJobs {
        jobs,
        count,
        truncated,
    }))
}

fn parse_cache_waste(page: &Map<String, Value>) -> Result<Option<CacheWaste>, String> {
    let Some(value) = page.get("cacheWaste") else {
        return Ok(None);
    };
    let object = value
        .as_object()
        .ok_or_else(|| ERR_CACHE_WASTE_INVALID.to_owned())?;
    let missed_tokens = count_of(object.get("missedTokens").unwrap_or(&Value::Null))
        .ok_or_else(|| ERR_CACHE_WASTE_INVALID.to_owned())?;
    let miss_count = count_of(object.get("missCount").unwrap_or(&Value::Null))
        .ok_or_else(|| ERR_CACHE_WASTE_INVALID.to_owned())?;
    let compaction = match object.get("compaction") {
        None => None,
        Some(Value::Null) => None,
        Some(value) => {
            let raw = value
                .as_object()
                .ok_or_else(|| ERR_CACHE_WASTE_INVALID.to_owned())?;
            let field = |key: &str| {
                raw.get(key)
                    .and_then(count_of)
                    .ok_or_else(|| ERR_CACHE_WASTE_INVALID.to_owned())
            };
            Some(CacheWasteCompaction {
                count: field("count")?,
                before_prompt_tokens: field("beforePromptTokens")?,
                before_cache_read_tokens: field("beforeCacheReadTokens")?,
                after_prompt_tokens: field("afterPromptTokens")?,
                after_cache_read_tokens: field("afterCacheReadTokens")?,
            })
        }
    };
    Ok(Some(CacheWaste {
        missed_tokens,
        miss_count,
        compaction,
    }))
}

fn parse_branch_leaf(
    page: &Map<String, Value>,
    thread_id: &str,
) -> Result<Option<Option<String>>, String> {
    let Some(branch) = page.get("branch") else {
        return Ok(None);
    };
    let object = branch
        .as_object()
        .ok_or_else(|| ERR_BRANCH_INVALID.to_owned())?;
    if object.get("threadId").and_then(Value::as_str) != Some(thread_id) {
        return Err(ERR_BRANCH_INVALID.to_owned());
    }
    match object.get("leafTurnId") {
        Some(Value::Null) => Ok(Some(None)),
        Some(value) => {
            let leaf = bounded_identifier(Some(value), MAX_LEAF_TURN_ID_CHARS)
                .ok_or_else(|| ERR_BRANCH_INVALID.to_owned())?;
            Ok(Some(Some(leaf)))
        }
        None => Err(ERR_BRANCH_INVALID.to_owned()),
    }
}

pub(super) struct UsageAccumulator {
    thread_id: String,
    view: UsageView,
    summary_tasks: Option<UsageBucket>,
    totals: Option<UsageBucket>,
    summary_jobs: Option<Option<SummaryJobs>>,
    cache_waste: Option<Option<CacheWaste>>,
    turns: Vec<UsageTurn>,
    seen_turn_ids: HashSet<String>,
    seen_cursors: HashSet<String>,
    leaf: Option<Option<String>>,
    last_turn_count: u64,
}

impl UsageAccumulator {
    pub(super) fn new(thread_id: &str, view: UsageView) -> Self {
        Self {
            thread_id: thread_id.to_owned(),
            view,
            summary_tasks: None,
            totals: None,
            summary_jobs: None,
            cache_waste: None,
            turns: Vec::new(),
            seen_turn_ids: HashSet::new(),
            seen_cursors: HashSet::new(),
            leaf: None,
            last_turn_count: 0,
        }
    }

    fn validate_page_header(&self, response: &Value) -> Result<Map<String, Value>, String> {
        let object = response
            .as_object()
            .ok_or_else(|| ERR_PAGE_INVALID.to_owned())?;
        if object.get("threadId").and_then(Value::as_str) != Some(self.thread_id.as_str()) {
            return Err(ERR_PAGE_INVALID.to_owned());
        }
        if object.get("view").and_then(Value::as_str) != Some(self.view.as_str()) {
            return Err(ERR_PAGE_INVALID.to_owned());
        }
        if object.get("source").and_then(Value::as_str) != Some("provider-usage") {
            return Err(ERR_PAGE_INVALID.to_owned());
        }
        if !object.get("turns").is_some_and(Value::is_array) {
            return Err(ERR_PAGE_INVALID.to_owned());
        }
        if count_of(object.get("turnCount").unwrap_or(&Value::Null)).is_none() {
            return Err(ERR_PAGE_INVALID.to_owned());
        }
        Ok(object.clone())
    }

    pub(super) fn push_page(&mut self, response: &Value) -> Result<Option<String>, String> {
        let object = self.validate_page_header(response)?;
        let thread_id = self.thread_id.clone();
        let first = self.totals.is_none();
        if first {
            self.summary_tasks = Some(parse_bucket(object.get("summaryTasks"))?);
            self.totals = Some(parse_bucket(object.get("totals"))?);
            self.summary_jobs = Some(parse_summary_jobs(&object)?);
        }
        let cache = parse_cache_waste(&object)?;
        if self.cache_waste.is_none() && cache.is_some() {
            self.cache_waste = Some(cache);
        }
        if self.view == UsageView::Branch {
            if let Some(leaf) = parse_branch_leaf(&object, &thread_id)? {
                match &self.leaf {
                    None => self.leaf = Some(leaf),
                    Some(previous) if previous == &leaf => {}
                    Some(_) => return Err(ERR_BRANCH_CHANGED.to_owned()),
                }
            }
        }
        let turn_count = count_of(object.get("turnCount").unwrap_or(&Value::Null))
            .ok_or_else(|| ERR_PAGE_INVALID.to_owned())?;
        self.last_turn_count = turn_count;
        let items = object
            .get("turns")
            .and_then(Value::as_array)
            .ok_or_else(|| ERR_PAGE_INVALID.to_owned())?;
        for item in items {
            let turn = parse_turn(item)?;
            if !self.seen_turn_ids.insert(turn.turn_id.clone()) {
                return Err(format!("回合用量条目标识重复：{}", preview(&turn.turn_id)));
            }
            self.turns.push(turn);
        }
        match object.get("nextCursor") {
            None | Some(Value::Null) => Ok(None),
            Some(Value::String(cursor)) => {
                let length = cursor.chars().count();
                if length == 0 || length > MAX_CURSOR_CHARS {
                    return Err(ERR_CURSOR_INVALID.to_owned());
                }
                if !self.seen_cursors.insert(cursor.clone()) {
                    return Err(ERR_CURSOR_STALLED.to_owned());
                }
                Ok(Some(cursor.clone()))
            }
            Some(_) => Err(ERR_CURSOR_INVALID.to_owned()),
        }
    }

    pub(super) fn finish(self, truncated: bool) -> Result<UsageSnapshot, String> {
        if !truncated && self.turns.len() as u64 != self.last_turn_count {
            return Err(format!(
                "回合用量条目数不一致：声明 {} 个，实际读取 {} 个",
                self.last_turn_count,
                self.turns.len()
            ));
        }
        Ok(UsageSnapshot {
            view: self.view,
            turn_count: self.last_turn_count,
            turns: self.turns,
            truncated,
            summary_tasks: self.summary_tasks.unwrap_or_else(empty_bucket),
            totals: self.totals.unwrap_or_else(empty_bucket),
            summary_jobs: self.summary_jobs.flatten(),
            cache_waste: self.cache_waste.flatten(),
        })
    }
}

fn empty_bucket() -> UsageBucket {
    UsageBucket {
        requests: 0,
        verified_requests: 0,
        unverified_requests: 0,
        unreported_requests: 0,
        unverified_reasons: Vec::new(),
        prompt_tokens: 0,
        uncached_input_tokens: 0,
        output_tokens: 0,
        cache_read_tokens: Some(0),
        cache_write_tokens: Some(0),
        reasoning_tokens: Some(0),
    }
}

pub(super) fn usage_page_params(thread_id: &str, view: UsageView, cursor: Option<&str>) -> Value {
    let mut params = serde_json::Map::new();
    params.insert("threadId".into(), Value::String(thread_id.to_owned()));
    params.insert("view".into(), Value::String(view.as_str().to_owned()));
    params.insert("limit".into(), Value::from(PAGE_LIMIT));
    if let Some(cursor) = cursor {
        params.insert("cursor".into(), Value::String(cursor.to_owned()));
    }
    Value::Object(params)
}

pub(super) const USAGE_MAX_PAGES: usize = MAX_PAGES;
pub(super) const USAGE_PAGE_METHOD: &str = USAGE_PAGE_PATH;

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn bucket() -> Value {
        json!({
            "requests": 2,
            "verifiedRequests": 1,
            "unverifiedRequests": 1,
            "unreportedRequests": 0,
            "unverifiedReasons": {"missing": 0, "other": 1},
            "promptTokens": 100,
            "uncachedInputTokens": 60,
            "outputTokens": 20,
            "cacheReadTokens": 40,
            "cacheWriteTokens": null,
            "reasoningTokens": null,
            "costUsd": null,
            "costSource": "unavailable"
        })
    }

    fn turn(id: &str) -> Value {
        let mut value = bucket();
        let object = value.as_object_mut().unwrap();
        object.insert("turnId".into(), json!(id));
        object.insert("providers".into(), json!(["openai"]));
        object.insert("models".into(), json!(["gpt"]));
        value
    }

    fn page(turns: Vec<Value>, next: Option<&str>, count: u64) -> Value {
        json!({
            "threadId": "t1",
            "view": "log",
            "source": "provider-usage",
            "turnCount": count,
            "turns": turns,
            "nextCursor": next,
            "summaryTasks": bucket(),
            "totals": bucket(),
            "summaryJobs": [],
            "summaryJobCount": 0,
            "summaryJobsTruncated": false,
            "cacheWaste": {"missedTokens": 2048, "missCount": 1}
        })
    }

    #[test]
    fn params_bind_thread_view_limit_and_cursor() {
        assert_eq!(
            usage_page_params("t1", UsageView::Log, None),
            json!({"threadId": "t1", "view": "log", "limit": 200})
        );
        assert_eq!(
            usage_page_params("t1", UsageView::Branch, Some("c1")),
            json!({"threadId": "t1", "view": "branch", "limit": 200, "cursor": "c1"})
        );
    }

    #[test]
    fn parses_and_accumulates_pages() {
        let mut acc = UsageAccumulator::new("t1", UsageView::Log);
        let next = acc
            .push_page(&page(vec![turn("a")], Some("c1"), 2))
            .unwrap();
        assert_eq!(next.as_deref(), Some("c1"));
        let next = acc.push_page(&page(vec![turn("b")], None, 2)).unwrap();
        assert_eq!(next, None);
        let snapshot = acc.finish(false).unwrap();
        assert_eq!(snapshot.turn_count, 2);
        assert_eq!(snapshot.turns.len(), 2);
        assert_eq!(snapshot.totals.requests, 2);
        assert_eq!(snapshot.cache_waste.unwrap().missed_tokens, 2048);
    }

    #[test]
    fn rejects_count_mismatch_duplicates_and_bad_cursors() {
        let mut acc = UsageAccumulator::new("t1", UsageView::Log);
        acc.push_page(&page(vec![turn("a")], None, 2)).unwrap();
        assert!(
            acc.finish(false)
                .unwrap_err()
                .contains("回合用量条目数不一致")
        );

        let mut acc = UsageAccumulator::new("t1", UsageView::Log);
        assert!(
            acc.push_page(&page(vec![turn("a"), turn("a")], None, 2))
                .unwrap_err()
                .contains("回合用量条目标识重复")
        );

        let mut acc = UsageAccumulator::new("t1", UsageView::Log);
        assert_eq!(
            acc.push_page(&page(vec![], Some("c1"), 0))
                .unwrap()
                .as_deref(),
            Some("c1")
        );
        assert_eq!(
            acc.push_page(&page(vec![], Some("c1"), 0)).unwrap_err(),
            ERR_CURSOR_STALLED
        );

        assert_eq!(
            UsageAccumulator::new("t1", UsageView::Log)
                .push_page(&page(vec![], Some(""), 0))
                .unwrap_err(),
            ERR_CURSOR_INVALID
        );
        assert_eq!(
            UsageAccumulator::new("t1", UsageView::Log)
                .push_page(&page(vec![], Some(&"x".repeat(2049)), 0))
                .unwrap_err(),
            ERR_CURSOR_INVALID
        );
    }

    #[test]
    fn rejects_wrong_page_thread_view_source_or_shape() {
        for (key, value) in [
            ("threadId", json!("other")),
            ("view", json!("branch")),
            ("source", json!("other")),
            ("turns", json!({})),
            ("turnCount", json!(-1)),
        ] {
            let mut page = page(vec![], None, 0);
            page[key] = value;
            assert_eq!(
                UsageAccumulator::new("t1", UsageView::Log)
                    .push_page(&page)
                    .unwrap_err(),
                ERR_PAGE_INVALID
            );
        }
    }

    #[test]
    fn enforces_bucket_invariants_and_reason_limit() {
        let mut bad = bucket();
        bad["verifiedRequests"] = json!(0);
        bad["requests"] = json!(5);
        assert_eq!(parse_bucket(Some(&bad)).unwrap_err(), ERR_SUMMARY_INVALID);

        let mut bad = bucket();
        bad["unverifiedReasons"] = json!({"other": 0});
        assert!(parse_bucket(Some(&bad)).is_err());

        let mut bad = bucket();
        bad["unreportedRequests"] = json!(3);
        assert!(parse_bucket(Some(&bad)).is_err());

        let mut reasons = serde_json::Map::new();
        for index in 0..22 {
            reasons.insert(format!("r{index}"), json!(1));
        }
        let mut page = bucket();
        page["unverifiedRequests"] = json!(22);
        page["requests"] = json!(23);
        page["unverifiedReasons"] = Value::Object(reasons);
        let parsed = parse_bucket(Some(&page)).unwrap();
        assert_eq!(parsed.unverified_reasons.len(), 21);
        assert_eq!(
            parsed.unverified_reasons[20],
            ("其他 2 种原因".to_owned(), 2)
        );
    }

    #[test]
    fn branch_leaf_must_match_across_pages() {
        let mut first = page(vec![], Some("c1"), 0);
        first["view"] = json!("branch");
        first["branch"] = json!({"threadId": "t1", "leafTurnId": "leaf-1"});
        let mut second = page(vec![], None, 0);
        second["view"] = json!("branch");
        second["branch"] = json!({"threadId": "t1", "leafTurnId": "leaf-2"});
        let mut acc = UsageAccumulator::new("t1", UsageView::Branch);
        acc.push_page(&first).unwrap();
        assert_eq!(acc.push_page(&second).unwrap_err(), ERR_BRANCH_CHANGED);

        let mut wrong = page(vec![], None, 0);
        wrong["view"] = json!("branch");
        wrong["branch"] = json!({"threadId": "other", "leafTurnId": null});
        assert_eq!(
            UsageAccumulator::new("t1", UsageView::Branch)
                .push_page(&wrong)
                .unwrap_err(),
            ERR_BRANCH_INVALID
        );
    }

    #[test]
    fn validates_summary_jobs_and_cache_waste() {
        let mut page_value = page(vec![], None, 0);
        page_value["summaryJobs"] = json!([
            {"jobId": "j1", "kind": "compaction", "reason": "threshold", "origin": "user", "active": true, "providers": ["openai"], "models": ["gpt"],
             "requests": 0, "verifiedRequests": 0, "unverifiedRequests": 0, "unverifiedReasons": {},
             "promptTokens": 0, "uncachedInputTokens": 0, "outputTokens": 0, "cacheReadTokens": null,
             "cacheWriteTokens": null, "reasoningTokens": null, "costUsd": null, "costSource": "unavailable"}
        ]);
        page_value["summaryJobCount"] = json!(1);
        let jobs = parse_summary_jobs(page_value.as_object().unwrap())
            .unwrap()
            .unwrap();
        assert_eq!(jobs.jobs.len(), 1);
        assert!(jobs.jobs[0].active);

        page_value["summaryJobCount"] = json!(0);
        assert_eq!(
            parse_summary_jobs(page_value.as_object().unwrap()).unwrap_err(),
            ERR_JOBS_COUNT
        );

        let duplicate = json!([
            {"jobId": "j1", "kind": null, "reason": null, "origin": null, "providers": [], "models": [], "requests": 0, "verifiedRequests": 0,
             "unverifiedRequests": 0, "unverifiedReasons": {}, "promptTokens": 0, "uncachedInputTokens": 0,
             "outputTokens": 0, "cacheReadTokens": null, "cacheWriteTokens": null, "reasoningTokens": null,
             "costUsd": null, "costSource": "unavailable"},
            {"jobId": "j1", "kind": null, "reason": null, "origin": null, "providers": [], "models": [], "requests": 0, "verifiedRequests": 0,
             "unverifiedRequests": 0, "unverifiedReasons": {}, "promptTokens": 0, "uncachedInputTokens": 0,
             "outputTokens": 0, "cacheReadTokens": null, "cacheWriteTokens": null, "reasoningTokens": null,
             "costUsd": null, "costSource": "unavailable"}
        ]);
        page_value["summaryJobs"] = duplicate;
        page_value["summaryJobCount"] = json!(2);
        assert!(
            parse_summary_jobs(page_value.as_object().unwrap())
                .unwrap_err()
                .contains("摘要任务用量条目标识重复")
        );

        let mut bad_cache = page(vec![], None, 0);
        bad_cache["cacheWaste"] = json!({"missedTokens": -1, "missCount": 0});
        assert_eq!(
            UsageAccumulator::new("t1", UsageView::Log)
                .push_page(&bad_cache)
                .unwrap_err(),
            ERR_CACHE_WASTE_INVALID
        );
    }

    #[test]
    fn validates_iso_timestamps_and_optional_turn_fields() {
        assert!(valid_iso_datetime("2026-11-05T08:00:00.123456+00:00").is_some());
        assert!(valid_iso_datetime("2024-02-29T23:59:59Z").is_some());
        assert!(valid_iso_datetime("2026-02-29T00:00:00Z").is_none());
        assert!(valid_iso_datetime("2026-11-05 08:00:00Z").is_none());
        assert!(valid_iso_datetime("2026-11-05T08:00:00+24:00").is_none());

        let mut item = turn("abc");
        item["status"] = json!("unknown");
        item["startedAt"] = json!("not-a-date");
        item["compactionPolicy"] = json!({"triggerPercent": 0});
        item["skillIds"] = json!(["s1", "s1", "", 1, "s2"]);
        let parsed = parse_turn(&item).unwrap();
        assert!(parsed.status.is_none());
        assert!(parsed.started_at.is_none());
        assert!(parsed.compaction_policy.is_none());
        assert_eq!(parsed.skill_ids, vec!["s1".to_owned(), "s2".to_owned()]);
    }

    #[test]
    fn maps_errors_and_binds_generation_request_thread_view() {
        assert_eq!(usage_error_text(Some(-32601)), USAGE_UNSUPPORTED);
        assert_eq!(usage_error_text(Some(-32010)), USAGE_TOO_LARGE);
        assert_eq!(usage_error_text(None), USAGE_READ_FAILED);
        assert!(accepts_usage_read(
            2,
            2,
            3,
            3,
            "t1",
            Some("t1"),
            UsageView::Log,
            UsageView::Log
        ));
        assert!(!accepts_usage_read(
            1,
            2,
            3,
            3,
            "t1",
            Some("t1"),
            UsageView::Log,
            UsageView::Log
        ));
        assert!(!accepts_usage_read(
            2,
            2,
            2,
            3,
            "t1",
            Some("t1"),
            UsageView::Log,
            UsageView::Log
        ));
        assert!(!accepts_usage_read(
            2,
            2,
            3,
            3,
            "t1",
            Some("t2"),
            UsageView::Log,
            UsageView::Log
        ));
        assert!(!accepts_usage_read(
            2,
            2,
            3,
            3,
            "t1",
            Some("t1"),
            UsageView::Branch,
            UsageView::Log
        ));
    }
}
