use serde_json::Value;

use crate::RpcError;
use crate::compaction_job::{CompactionJob, parse_compaction_job, valid_job_id};

pub(super) const COMPACT_START_UNSUPPORTED: &str = "当前内核不支持启动摘要";
pub(super) const COMPACT_START_REJECTED: &str = "开始整理被拒绝，请重新预览压缩计划后再试";
pub(super) const COMPACT_START_UNCONFIRMED: &str =
    "开始整理结果未确认，请核对摘要任务后再试，不会自动重试";
pub(super) const COMPACT_START_INVALID: &str = "开始整理回执无法识别";
pub(super) const COMPACT_ABORT_UNSUPPORTED: &str = "当前内核不支持取消摘要";
pub(super) const COMPACT_ABORT_NOT_FOUND: &str =
    "该摘要任务不存在或已过期（COMPACTION_JOB_NOT_FOUND）";
pub(super) const COMPACT_ABORT_REJECTED: &str = "取消摘要被拒绝，请重新读取任务后再试";
pub(super) const COMPACT_ABORT_UNCONFIRMED: &str =
    "取消摘要结果未确认，请核对摘要任务后再试，不会自动重试";
pub(super) const COMPACT_ABORT_INVALID: &str = "取消摘要回执无法识别";
pub(super) const COMPACT_START_BUSY: &str = "开始整理请求未能发出，请稍后重试";
pub(super) const COMPACT_ABORT_BUSY: &str = "取消摘要请求未能发出，请稍后重试";
pub(super) const COMPACT_BUSY: &str = "摘要请求未能发出，请稍后重试";

#[derive(Clone, PartialEq, Eq)]
pub(super) struct CompactionStart {
    pub(super) job: CompactionJob,
}

impl std::fmt::Debug for CompactionStart {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("CompactionStart")
            .field("job", &self.job)
            .finish()
    }
}

#[derive(Clone, PartialEq, Eq)]
pub(super) struct CompactionAbort {
    pub(super) aborted: bool,
    pub(super) job: CompactionJob,
}

impl std::fmt::Debug for CompactionAbort {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("CompactionAbort")
            .field("aborted", &self.aborted)
            .field("job", &self.job)
            .finish()
    }
}

pub(super) fn compaction_start_params(
    thread_id: &str,
    through_turn_id: &str,
    source_digest: &str,
) -> Value {
    serde_json::json!({
        "threadId": thread_id,
        "throughTurnId": through_turn_id,
        "sourceDigest": source_digest,
    })
}

pub(super) fn compaction_abort_params(job_id: &str) -> Value {
    serde_json::json!({"jobId": job_id})
}

pub(super) fn compaction_start_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => COMPACT_START_UNSUPPORTED,
        Some(-32602 | -32003 | -32004 | -32005) => COMPACT_START_REJECTED,
        _ => COMPACT_START_UNCONFIRMED,
    }
}

pub(super) fn compaction_abort_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => COMPACT_ABORT_UNSUPPORTED,
        Some(-32011) if error_code(error) == Some("COMPACTION_JOB_NOT_FOUND") => {
            COMPACT_ABORT_NOT_FOUND
        }
        Some(-32602 | -32003 | -32004 | -32005) => COMPACT_ABORT_REJECTED,
        _ => COMPACT_ABORT_UNCONFIRMED,
    }
}

fn error_code(error: &RpcError) -> Option<&str> {
    error.data.as_ref()?.get("code")?.as_str()
}

pub(super) fn compaction_start_should_refresh(result: &Result<CompactionStart, RpcError>) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => matches!(error.code, Some(-32602 | -32003 | -32004 | -32005)),
    }
}

pub(super) fn compaction_abort_should_refresh(result: &Result<CompactionAbort, RpcError>) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => {
            matches!(error.code, Some(-32602 | -32003 | -32004 | -32005))
                || (error.code == Some(-32011)
                    && error_code(error) == Some("COMPACTION_JOB_NOT_FOUND"))
        }
    }
}

pub(super) fn parse_compaction_start(
    response: &Value,
    expected_thread_id: &str,
    expected_through_turn_id: &str,
    expected_source_digest: &str,
    prior_job_id: Option<&str>,
) -> Result<CompactionStart, String> {
    let invalid = || COMPACT_START_INVALID.to_owned();
    let job_id = response
        .get("jobId")
        .and_then(Value::as_str)
        .filter(|value| valid_job_id(value))
        .ok_or_else(invalid)?;
    if prior_job_id == Some(job_id) {
        return Err(invalid());
    }
    let job = parse_compaction_job(response, job_id)?;
    if job.thread_id != expected_thread_id
        || job.through_turn_id != expected_through_turn_id
        || job.source_digest != expected_source_digest
    {
        return Err(invalid());
    }
    Ok(CompactionStart { job })
}

pub(super) fn parse_compaction_abort(
    response: &Value,
    expected_job_id: &str,
    expected_thread_id: &str,
    expected_source_digest: &str,
) -> Result<CompactionAbort, String> {
    let invalid = || COMPACT_ABORT_INVALID.to_owned();
    let aborted = response
        .get("aborted")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    let job = parse_compaction_job(response, expected_job_id).map_err(|_| invalid())?;
    if job.thread_id != expected_thread_id || job.source_digest != expected_source_digest {
        return Err(invalid());
    }
    Ok(CompactionAbort { aborted, job })
}

pub(super) fn accepts_compaction_start(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_digest: &str,
    current_digest: Option<&str>,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && current_digest == Some(event_digest)
}

pub(super) fn accepts_compaction_abort(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_job: &str,
    current_job: Option<&str>,
    event_thread: &str,
    selected_thread: Option<&str>,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && current_job == Some(event_job)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn digest() -> String {
        "b".repeat(64)
    }

    fn job_response(job_id: &str) -> Value {
        json!({
            "jobId": job_id,
            "threadId": "thread-1",
            "throughTurnId": "turn-3",
            "sourceDigest": digest(),
            "status": "running",
            "summaryModel": "gpt-5",
            "modelRequestCount": 0
        })
    }

    fn rpc_error(code: Option<i64>, data: Option<Value>) -> RpcError {
        RpcError {
            message: "rpc error with private body".to_owned(),
            code,
            data,
        }
    }

    #[test]
    fn params_carry_only_plan_precondition_or_job_id() {
        assert_eq!(
            compaction_start_params("thread-1", "turn-3", &digest()),
            json!({"threadId": "thread-1", "throughTurnId": "turn-3", "sourceDigest": digest()})
        );
        assert_eq!(compaction_abort_params("job-1"), json!({"jobId": "job-1"}));
    }

    #[test]
    fn parses_start_and_binds_plan_preconditions() {
        let start = parse_compaction_start(
            &job_response("job-1"),
            "thread-1",
            "turn-3",
            &digest(),
            None,
        )
        .expect("valid start");
        assert_eq!(start.job.job_id, "job-1");
        assert!(!format!("{start:?}").contains(&digest()));
        assert!(
            parse_compaction_start(
                &job_response("job-1"),
                "thread-2",
                "turn-3",
                &digest(),
                None
            )
            .is_err()
        );
        assert!(
            parse_compaction_start(
                &job_response("job-1"),
                "thread-1",
                "turn-4",
                &digest(),
                None
            )
            .is_err()
        );
        assert!(
            parse_compaction_start(
                &job_response("job-1"),
                "thread-1",
                "turn-3",
                &"c".repeat(64),
                None
            )
            .is_err()
        );
        assert!(
            parse_compaction_start(
                &job_response("job-1"),
                "thread-1",
                "turn-3",
                &digest(),
                Some("job-1")
            )
            .is_err()
        );
        let mut branch = job_response("job-1");
        branch["kind"] = json!("branchSummary");
        assert!(parse_compaction_start(&branch, "thread-1", "turn-3", &digest(), None).is_err());
        let mut malformed = job_response("job-1");
        malformed["sourceDigest"] = json!("B".repeat(64));
        assert!(parse_compaction_start(&malformed, "thread-1", "turn-3", &digest(), None).is_err());
    }

    #[test]
    fn parses_abort_requiring_strict_boolean_and_matching_job() {
        let mut response = job_response("job-1");
        response["aborted"] = json!(true);
        let abort =
            parse_compaction_abort(&response, "job-1", "thread-1", &digest()).expect("valid abort");
        assert!(abort.aborted);
        assert!(!format!("{abort:?}").contains(&digest()));
        for (key, value) in [
            ("aborted", json!("true")),
            ("aborted", json!(null)),
            ("jobId", json!("job-2")),
            ("threadId", json!("thread-2")),
            ("sourceDigest", json!("c".repeat(64))),
            ("status", json!("unknown")),
        ] {
            let mut case = response.clone();
            case[key] = value;
            assert!(
                parse_compaction_abort(&case, "job-1", "thread-1", &digest()).is_err(),
                "{key}"
            );
        }
        let mut missing = response.clone();
        missing.as_object_mut().unwrap().remove("aborted");
        assert!(parse_compaction_abort(&missing, "job-1", "thread-1", &digest()).is_err());
    }

    #[test]
    fn maps_errors_without_echo_and_gates_refresh() {
        for code in [
            Some(-32601),
            Some(-32602),
            Some(-32003),
            Some(-32004),
            Some(-32005),
            Some(-32011),
            None,
        ] {
            let error = rpc_error(code, None);
            let start_text = compaction_start_error_text(&error);
            let abort_text = compaction_abort_error_text(&error);
            assert!(!start_text.contains("private"));
            assert!(!abort_text.contains("private"));
            assert_eq!(
                compaction_start_should_refresh(&Err(error)),
                matches!(code, Some(-32602 | -32003 | -32004 | -32005))
            );
        }
        let not_found = rpc_error(
            Some(-32011),
            Some(json!({"code": "COMPACTION_JOB_NOT_FOUND"})),
        );
        assert_eq!(
            compaction_abort_error_text(&not_found),
            COMPACT_ABORT_NOT_FOUND
        );
        assert!(compaction_abort_should_refresh(&Err(not_found)));
        assert!(!compaction_abort_should_refresh(&Err(rpc_error(
            Some(-32011),
            Some(json!({"code": "OTHER"}))
        ))));
        assert!(!compaction_abort_should_refresh(&Err(rpc_error(
            None, None
        ))));
    }

    #[test]
    fn guards_bind_generation_request_thread_and_precondition() {
        assert!(accepts_compaction_start(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "digest",
            Some("digest")
        ));
        assert!(!accepts_compaction_start(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "digest",
            Some("other")
        ));
        assert!(!accepts_compaction_start(
            1,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "digest",
            Some("digest")
        ));
        assert!(!accepts_compaction_start(
            2,
            2,
            4,
            5,
            "thread-1",
            Some("thread-1"),
            "digest",
            Some("digest")
        ));
        assert!(accepts_compaction_abort(
            2,
            2,
            5,
            5,
            "job-1",
            Some("job-1"),
            "thread-1",
            Some("thread-1")
        ));
        assert!(!accepts_compaction_abort(
            2,
            2,
            5,
            5,
            "job-1",
            Some("job-2"),
            "thread-1",
            Some("thread-1")
        ));
        assert!(!accepts_compaction_abort(
            2,
            2,
            5,
            5,
            "job-1",
            Some("job-1"),
            "thread-2",
            Some("thread-1")
        ));
        assert!(!accepts_compaction_abort(
            2,
            2,
            4,
            5,
            "job-1",
            Some("job-1"),
            "thread-1",
            Some("thread-1")
        ));
    }
}
