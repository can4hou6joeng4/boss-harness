use serde_json::Value;

use crate::RpcError;

const JOB_ID_PATTERN_MAX: usize = 128;
const ID_LIMIT: usize = 200;
const CODE_LIMIT: usize = 120;
const MESSAGE_LIMIT: usize = 4096;
const MODEL_LIMIT: usize = 200;
const EFFORT_LIMIT: usize = 64;
const MAX_ABANDONED_TURNS: usize = 10_000;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

pub(super) const COMPACTION_JOB_UNSUPPORTED: &str = "当前内核不支持读取摘要任务";
pub(super) const COMPACTION_JOB_NOT_FOUND: &str =
    "该摘要任务不存在或已过期（COMPACTION_JOB_NOT_FOUND）";
pub(super) const COMPACTION_JOB_BRANCH_ONLY: &str =
    "该摘要任务属于分支摘要，不在手动/自动压缩核对范围内";
pub(super) const COMPACTION_JOB_FAILED: &str = "摘要任务读取失败";
pub(super) const COMPACTION_JOB_INVALID: &str = "摘要任务回执无法识别";
pub(super) const COMPACTION_JOB_INVALID_ID: &str =
    "摘要任务标识格式无效：需为 1 到 128 个字母、数字、下划线或连字符。";
pub(super) const COMPACTION_JOB_BUSY: &str = "摘要任务读取请求未能发出，请稍后重试";

#[derive(Clone, PartialEq, Eq)]
pub(super) struct CompactionJob {
    pub(super) job_id: String,
    pub(super) thread_id: String,
    pub(super) through_turn_id: String,
    pub(super) source_digest: String,
    pub(super) status: &'static str,
    pub(super) reason: Option<&'static str>,
    pub(super) code: Option<String>,
    pub(super) message: Option<String>,
    pub(super) turn_id: Option<String>,
    pub(super) summary_provider: Option<String>,
    pub(super) summary_model: Option<String>,
    pub(super) summary_effort: Option<String>,
    pub(super) model_request_count: Option<u64>,
    pub(super) processed_characters: Option<u64>,
    pub(super) total_characters: Option<u64>,
    pub(super) retained_item_count: Option<u64>,
    pub(super) estimated_retained_tokens: Option<u64>,
    pub(super) first_kept_item_id: Option<String>,
    pub(super) target_turn_id: Option<String>,
    pub(super) from_turn_id: Option<String>,
    pub(super) request_rejected: Option<bool>,
    pub(super) abandoned_turn_count: Option<usize>,
}

impl std::fmt::Debug for CompactionJob {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("CompactionJob")
            .field("job_id", &self.job_id)
            .field("thread_id", &self.thread_id)
            .field("status", &self.status)
            .field("source_digest", &"[redacted]")
            .finish_non_exhaustive()
    }
}

pub(super) fn valid_job_id(value: &str) -> bool {
    let mut bytes = value.bytes();
    match bytes.next() {
        Some(byte) if byte.is_ascii_alphanumeric() || byte == b'_' || byte == b'-' => {}
        _ => return false,
    }
    value.len() <= JOB_ID_PATTERN_MAX
        && bytes.all(|byte| byte.is_ascii_alphanumeric() || byte == b'_' || byte == b'-')
}

pub(super) fn compaction_job_read_params(job_id: &str) -> Value {
    serde_json::json!({"jobId": job_id})
}

pub(super) fn compaction_job_error_text(error: &RpcError) -> &'static str {
    if error.code == Some(-32601) {
        return COMPACTION_JOB_UNSUPPORTED;
    }
    if error.code == Some(-32011)
        && compaction_job_error_code(error) == Some("COMPACTION_JOB_NOT_FOUND")
    {
        return COMPACTION_JOB_NOT_FOUND;
    }
    COMPACTION_JOB_FAILED
}

fn compaction_job_error_code(error: &RpcError) -> Option<&str> {
    error.data.as_ref()?.get("code")?.as_str()
}

pub(super) fn accepts_compaction_job(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: Option<&str>,
    selected_thread: Option<&str>,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && event_thread.is_none_or(|thread| selected_thread == Some(thread))
}

fn safe_integer(value: &Value) -> Option<u64> {
    let number = value.as_u64()?;
    (number <= MAX_SAFE_INTEGER).then_some(number)
}

fn valid_id(value: &str) -> bool {
    let count = value.chars().count();
    count > 0
        && count <= ID_LIMIT
        && !value.chars().any(|character| {
            character.is_control()
                || ('\u{202a}'..='\u{202e}').contains(&character)
                || ('\u{2066}'..='\u{2069}').contains(&character)
        })
}

fn bounded_text(value: &Value, limit: usize) -> Option<String> {
    let text = value.as_str()?;
    Some(text.chars().take(limit).collect())
}

fn optional_id(object: &serde_json::Map<String, Value>, key: &str) -> Result<Option<String>, ()> {
    match object.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(value) => {
            let text = value.as_str().ok_or(())?;
            if !valid_id(text) {
                return Err(());
            }
            Ok(Some(text.to_owned()))
        }
    }
}

fn optional_text(
    object: &serde_json::Map<String, Value>,
    key: &str,
    limit: usize,
) -> Result<Option<String>, ()> {
    match object.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(value) => Ok(Some(bounded_text(value, limit).ok_or(())?)),
    }
}

fn optional_count(object: &serde_json::Map<String, Value>, key: &str) -> Result<Option<u64>, ()> {
    match object.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(value) => Ok(Some(safe_integer(value).ok_or(())?)),
    }
}

pub(super) fn parse_compaction_job(
    response: &Value,
    expected_job_id: &str,
) -> Result<CompactionJob, String> {
    let invalid = || COMPACTION_JOB_INVALID.to_owned();
    let object = response.as_object().ok_or_else(invalid)?;
    if object.get("jobId").and_then(Value::as_str) != Some(expected_job_id) {
        return Err(invalid());
    }
    let thread_id = object
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| valid_id(value))
        .ok_or_else(invalid)?;
    let source_digest = object
        .get("sourceDigest")
        .and_then(Value::as_str)
        .filter(|value| {
            value.len() == 64
                && value
                    .bytes()
                    .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
        })
        .ok_or_else(invalid)?;
    let through_turn_id = object
        .get("throughTurnId")
        .and_then(Value::as_str)
        .filter(|value| valid_id(value))
        .ok_or_else(invalid)?;
    let status = match object.get("status").and_then(Value::as_str) {
        Some("running") => "running",
        Some("completed") => "completed",
        Some("failed") => "failed",
        Some("cancelled") => "cancelled",
        _ => return Err(invalid()),
    };
    let kind = match object.get("kind") {
        None | Some(Value::Null) => None,
        Some(Value::String(value)) if value == "branchSummary" => Some("branchSummary"),
        Some(_) => return Err(invalid()),
    };
    if kind == Some("branchSummary") {
        return Err(COMPACTION_JOB_BRANCH_ONLY.to_owned());
    }
    let reason = match object.get("reason") {
        None | Some(Value::Null) => None,
        Some(Value::String(value)) if value == "threshold" => Some("threshold"),
        Some(Value::String(value)) if value == "budget" => Some("budget"),
        Some(Value::String(value)) if value == "overflow" => Some("overflow"),
        Some(_) => return Err(invalid()),
    };
    let request_rejected = match object.get("requestRejected") {
        None | Some(Value::Null) => None,
        Some(Value::Bool(value)) => Some(*value),
        Some(_) => return Err(invalid()),
    };
    let abandoned_turn_count = match object.get("abandonedTurnIds") {
        None | Some(Value::Null) => None,
        Some(Value::Array(items)) => {
            if items.len() > MAX_ABANDONED_TURNS
                || items
                    .iter()
                    .any(|item| !item.as_str().is_some_and(valid_id))
            {
                return Err(invalid());
            }
            Some(items.len())
        }
        Some(_) => return Err(invalid()),
    };
    fn checked<T>(result: Result<T, ()>) -> Result<T, String> {
        result.map_err(|_| COMPACTION_JOB_INVALID.to_owned())
    }
    Ok(CompactionJob {
        job_id: expected_job_id.to_owned(),
        thread_id: thread_id.to_owned(),
        through_turn_id: through_turn_id.to_owned(),
        source_digest: source_digest.to_owned(),
        status,
        reason,
        code: checked(optional_text(object, "code", CODE_LIMIT))?,
        message: checked(optional_text(object, "message", MESSAGE_LIMIT))?,
        turn_id: checked(optional_id(object, "turnId"))?,
        summary_provider: checked(optional_text(object, "summaryProvider", MODEL_LIMIT))?,
        summary_model: checked(optional_text(object, "summaryModel", MODEL_LIMIT))?,
        summary_effort: checked(optional_text(object, "summaryEffort", EFFORT_LIMIT))?,
        model_request_count: checked(optional_count(object, "modelRequestCount"))?,
        processed_characters: checked(optional_count(object, "processedCharacters"))?,
        total_characters: checked(optional_count(object, "totalCharacters"))?,
        retained_item_count: checked(optional_count(object, "retainedItemCount"))?,
        estimated_retained_tokens: checked(optional_count(object, "estimatedRetainedTokens"))?,
        first_kept_item_id: checked(optional_id(object, "firstKeptItemId"))?,
        target_turn_id: checked(optional_id(object, "targetTurnId"))?,
        from_turn_id: checked(optional_id(object, "fromTurnId"))?,
        request_rejected,
        abandoned_turn_count,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn digest() -> String {
        "a".repeat(64)
    }

    fn response() -> Value {
        json!({
            "jobId": "job_1",
            "threadId": "thread-1",
            "throughTurnId": "turn-9",
            "sourceDigest": digest(),
            "status": "running",
            "reason": "threshold",
            "modelRequestCount": 1,
            "processedCharacters": 120,
            "totalCharacters": 480,
            "retainedItemCount": 3,
            "estimatedRetainedTokens": 900,
            "firstKeptItemId": "item-7",
            "summaryProvider": "openai",
            "summaryModel": "gpt-5",
            "summaryEffort": "high",
            "requestRejected": false,
            "abandonedTurnIds": ["turn-1", "turn-2"],
            "result": {"ignored": true}
        })
    }

    #[test]
    fn validates_job_id_and_params() {
        assert!(valid_job_id("job_1-A"));
        assert!(valid_job_id("_lead"));
        assert!(!valid_job_id(""));
        assert!(!valid_job_id("has space"));
        assert!(!valid_job_id(&"x".repeat(129)));
        assert!(valid_job_id(&"x".repeat(128)));
        assert_eq!(
            compaction_job_read_params("job-1"),
            json!({"jobId": "job-1"})
        );
    }

    #[test]
    fn parses_job_and_redacts_digest_in_debug() {
        let job = parse_compaction_job(&response(), "job_1").expect("valid job");
        assert_eq!(job.status, "running");
        assert_eq!(job.reason, Some("threshold"));
        assert_eq!(job.model_request_count, Some(1));
        assert_eq!(job.abandoned_turn_count, Some(2));
        assert_eq!(job.request_rejected, Some(false));
        assert_eq!(job.target_turn_id, None);
        let rendered = format!("{job:?}");
        assert!(!rendered.contains(&digest()));
        assert!(rendered.contains("[redacted]"));
    }

    #[test]
    fn truncates_text_fields_by_code_points() {
        let mut case = response();
        case["message"] = json!("😀".repeat(MESSAGE_LIMIT + 5));
        case["code"] = json!("c".repeat(CODE_LIMIT + 5));
        case["summaryModel"] = json!("m".repeat(MODEL_LIMIT + 5));
        case["summaryEffort"] = json!("e".repeat(EFFORT_LIMIT + 5));
        let job = parse_compaction_job(&case, "job_1").expect("valid job");
        assert_eq!(job.message.unwrap().chars().count(), MESSAGE_LIMIT);
        assert_eq!(job.code.unwrap().chars().count(), CODE_LIMIT);
        assert_eq!(job.summary_model.unwrap().chars().count(), MODEL_LIMIT);
        assert_eq!(job.summary_effort.unwrap().chars().count(), EFFORT_LIMIT);
    }

    #[test]
    fn rejects_malformed_or_mismatched_receipts() {
        for (key, value) in [
            ("jobId", json!("job_2")),
            ("threadId", json!("")),
            ("threadId", json!("t".repeat(201))),
            ("throughTurnId", json!("turn\n")),
            ("sourceDigest", json!("A".repeat(64))),
            ("sourceDigest", json!("a".repeat(63))),
            ("status", json!("unknown")),
            ("kind", json!("other")),
            ("reason", json!("manual")),
            ("requestRejected", json!("false")),
            ("modelRequestCount", json!(-1)),
            ("totalCharacters", json!(1.5)),
            ("firstKeptItemId", json!(7)),
            ("abandonedTurnIds", json!("turn-1")),
            ("abandonedTurnIds", json!([""])),
            ("abandonedTurnIds", json!([1])),
            ("summaryModel", json!(null)),
        ] {
            let mut case = response();
            if value.is_null() {
                case.as_object_mut().unwrap().remove(key);
                case[key] = json!(null);
            } else {
                case[key] = value;
            }
            // `summaryModel: null` is a valid "old kernel" omission; skip that case.
            if key == "summaryModel" {
                assert!(parse_compaction_job(&case, "job_1").is_ok());
                continue;
            }
            assert!(parse_compaction_job(&case, "job_1").is_err(), "{key}");
        }
        assert!(parse_compaction_job(&json!({}), "job_1").is_err());
        let mut too_many = response();
        too_many["abandonedTurnIds"] = json!(
            (0..MAX_ABANDONED_TURNS + 1)
                .map(|_| "turn-1")
                .collect::<Vec<_>>()
        );
        assert!(parse_compaction_job(&too_many, "job_1").is_err());
        let mut branch = response();
        branch["kind"] = json!("branchSummary");
        assert_eq!(
            parse_compaction_job(&branch, "job_1").unwrap_err(),
            COMPACTION_JOB_BRANCH_ONLY
        );
    }

    #[test]
    fn maps_errors_without_echo() {
        let error = |code: Option<i64>, data: Option<Value>| RpcError {
            message: "rpc error with private body".to_owned(),
            code,
            data,
        };
        assert_eq!(
            compaction_job_error_text(&error(Some(-32601), None)),
            COMPACTION_JOB_UNSUPPORTED
        );
        assert_eq!(
            compaction_job_error_text(&error(
                Some(-32011),
                Some(json!({"code": "COMPACTION_JOB_NOT_FOUND"}))
            )),
            COMPACTION_JOB_NOT_FOUND
        );
        for (code, data) in [
            (Some(-32011), Some(json!({"code": "OTHER"}))),
            (Some(-32011), None),
            (Some(-32602), None),
            (None, None),
        ] {
            let text = compaction_job_error_text(&error(code, data));
            assert_eq!(text, COMPACTION_JOB_FAILED);
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
        }
    }

    #[test]
    fn binds_generation_request_and_thread() {
        assert!(accepts_compaction_job(2, 2, 7, 7, Some("t1"), Some("t1")));
        assert!(accepts_compaction_job(2, 2, 7, 7, None, Some("t1")));
        assert!(!accepts_compaction_job(2, 2, 7, 7, Some("t2"), Some("t1")));
        assert!(!accepts_compaction_job(1, 2, 7, 7, Some("t1"), Some("t1")));
        assert!(!accepts_compaction_job(2, 2, 6, 7, Some("t1"), Some("t1")));
        assert!(!accepts_compaction_job(2, 2, 7, 7, Some("t1"), None));
    }
}
