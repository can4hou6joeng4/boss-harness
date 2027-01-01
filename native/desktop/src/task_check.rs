use serde_json::Value;

use crate::RpcError;

const MAX_RELATIONS: usize = 256;
const MAX_STATUS: usize = 100;
const MAX_REASON: usize = 200;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

pub(super) const TASK_CHECK_UNSUPPORTED: &str = "当前内核不支持任务核对";
pub(super) const TASK_CHECK_NOT_FOUND: &str =
    "该任务不在持久记录中（可能已清理，或不属于此会话；TASK_NOT_FOUND）；核对不会恢复或重放任务。";
pub(super) const TASK_CHECK_FAILED: &str = "任务核对失败";
pub(super) const TASK_CHECK_INVALID: &str = "任务核对响应无法识别";
pub(super) const TASK_CHECK_BUSY: &str = "任务核对请求未能发出，请稍后重试";
pub(super) const TASK_CHECK_INVALID_ID: &str =
    "任务标识格式无效：需以字母或数字开头，仅含字母、数字、下划线和连字符，最长 128 个字符。";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum TaskKind {
    Turn,
    Queue,
    Compaction,
}

impl TaskKind {
    pub(super) fn as_str(self) -> &'static str {
        match self {
            TaskKind::Turn => "turn",
            TaskKind::Queue => "queue",
            TaskKind::Compaction => "compaction",
        }
    }

    fn parse(value: &str) -> Option<Self> {
        match value {
            "turn" => Some(TaskKind::Turn),
            "queue" => Some(TaskKind::Queue),
            "compaction" => Some(TaskKind::Compaction),
            _ => None,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct TaskLocator {
    pub(super) kind: TaskKind,
    pub(super) id: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct TaskRelation {
    pub(super) relation: &'static str,
    pub(super) ownership: &'static str,
    pub(super) task: Option<TaskLocator>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct TaskPhase {
    pub(super) name: &'static str,
    pub(super) status: &'static str,
    pub(super) attempt: u64,
    pub(super) restart_limit: u64,
    pub(super) recovery_reason: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct TaskCheck {
    pub(super) locator: TaskLocator,
    pub(super) thread_id: String,
    pub(super) status: String,
    pub(super) ownership: &'static str,
    pub(super) runtime_owned: bool,
    pub(super) recovery_policy: &'static str,
    pub(super) phase: Option<TaskPhase>,
    pub(super) relations: Vec<TaskRelation>,
    pub(super) relations_truncated: bool,
    pub(super) terminal_compactions: Option<u64>,
}

pub(super) fn valid_task_id(value: &str) -> bool {
    let mut bytes = value.bytes();
    match bytes.next() {
        Some(first) if first.is_ascii_alphanumeric() => {}
        _ => return false,
    }
    value.len() <= 128
        && bytes.all(|byte| byte.is_ascii_alphanumeric() || byte == b'_' || byte == b'-')
}

pub(super) fn task_read_params(thread_id: &str, kind: TaskKind, id: &str) -> Value {
    serde_json::json!({"threadId": thread_id, "kind": kind.as_str(), "id": id})
}

pub(super) fn task_check_error_text(error: &RpcError) -> &'static str {
    if error.code == Some(-32601) {
        return TASK_CHECK_UNSUPPORTED;
    }
    if error.code == Some(-32012) && task_error_code(error) == Some("TASK_NOT_FOUND") {
        return TASK_CHECK_NOT_FOUND;
    }
    TASK_CHECK_FAILED
}

fn task_error_code(error: &RpcError) -> Option<&str> {
    error.data.as_ref()?.get("code")?.as_str()
}

pub(super) fn accepts_task_check(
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

fn bounded_text(value: Option<&Value>, maximum: usize) -> Option<String> {
    let text = value?.as_str()?.trim();
    if text.is_empty() || text.chars().count() > maximum {
        return None;
    }
    Some(text.to_owned())
}

fn safe_integer(value: &Value) -> Option<u64> {
    let number = value.as_u64()?;
    (number <= MAX_SAFE_INTEGER).then_some(number)
}

fn enum_str(value: Option<&Value>, allowed: &[&'static str]) -> Option<&'static str> {
    let text = value?.as_str()?;
    allowed.iter().copied().find(|candidate| *candidate == text)
}

fn parse_locator(value: &Value) -> Option<TaskLocator> {
    let object = value.as_object()?;
    let kind = TaskKind::parse(object.get("kind")?.as_str()?)?;
    let id = object.get("id")?.as_str()?;
    if !valid_task_id(id) {
        return None;
    }
    Some(TaskLocator {
        kind,
        id: id.to_owned(),
    })
}

fn parse_relation(value: &Value) -> Option<TaskRelation> {
    let object = value.as_object()?;
    let relation = enum_str(
        object.get("relation"),
        &[
            "input_queue",
            "steering_input",
            "queue_candidate",
            "delivered_as",
            "targets",
            "turn_candidate",
            "summary_child",
            "summary_candidate",
            "owner_turn",
        ],
    )?;
    let ownership = enum_str(
        object.get("ownership"),
        &["resolved", "unresolved", "conflict"],
    )?;
    let task = match object.get("task") {
        None => None,
        Some(value) => Some(parse_locator(value)?),
    };
    Some(TaskRelation {
        relation,
        ownership,
        task,
    })
}

pub(super) fn parse_task_check(
    response: &Value,
    expected_thread_id: &str,
    expected_kind: TaskKind,
    expected_id: &str,
) -> Result<TaskCheck, String> {
    let invalid = || TASK_CHECK_INVALID.to_owned();
    let object = response.as_object().ok_or_else(invalid)?;
    let raw = object
        .get("task")
        .and_then(Value::as_object)
        .ok_or_else(invalid)?;
    let locator = parse_locator(raw.get("locator").ok_or_else(invalid)?).ok_or_else(invalid)?;
    if locator.kind != expected_kind || locator.id != expected_id {
        return Err(invalid());
    }
    if raw.get("threadId").and_then(Value::as_str) != Some(expected_thread_id) {
        return Err(invalid());
    }
    let status = bounded_text(raw.get("status"), MAX_STATUS).ok_or_else(invalid)?;
    let ownership = enum_str(
        raw.get("ownership"),
        &[
            "root",
            "resolved",
            "unassigned",
            "unresolved",
            "conflict",
            "independent",
        ],
    )
    .ok_or_else(invalid)?;
    let runtime_owned = raw
        .get("runtimeOwned")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    let recovery_policy = enum_str(
        raw.get("recoveryPolicy"),
        &["process_owned", "manual_review", "queue_pending", "closed"],
    )
    .ok_or_else(invalid)?;
    let mut phase = None;
    if let Some(raw_phase) = raw.get("phase") {
        let phase_object = raw_phase.as_object().ok_or_else(invalid)?;
        if enum_str(
            phase_object.get("name"),
            &[
                "admission",
                "prepare",
                "model_request",
                "tool_execution",
                "finish",
            ],
        )
        .is_none()
            || enum_str(
                phase_object.get("status"),
                &["running", "completed", "interrupted", "blocked", "error"],
            )
            .is_none()
            || safe_integer(phase_object.get("attempt").ok_or_else(invalid)?).is_none()
            || safe_integer(phase_object.get("restartLimit").ok_or_else(invalid)?).is_none()
        {
            return Err(invalid());
        }
        let recovery_reason = match phase_object.get("recoveryReason") {
            None => None,
            Some(reason) => Some(bounded_text(Some(reason), MAX_REASON).ok_or_else(invalid)?),
        };
        phase = Some(TaskPhase {
            name: enum_str(
                phase_object.get("name"),
                &[
                    "admission",
                    "prepare",
                    "model_request",
                    "tool_execution",
                    "finish",
                ],
            )
            .ok_or_else(invalid)?,
            status: enum_str(
                phase_object.get("status"),
                &["running", "completed", "interrupted", "blocked", "error"],
            )
            .ok_or_else(invalid)?,
            attempt: safe_integer(phase_object.get("attempt").ok_or_else(invalid)?)
                .ok_or_else(invalid)?,
            restart_limit: safe_integer(phase_object.get("restartLimit").ok_or_else(invalid)?)
                .ok_or_else(invalid)?,
            recovery_reason,
        });
    }
    let raw_relations = raw
        .get("relations")
        .and_then(Value::as_array)
        .ok_or_else(invalid)?;
    if raw_relations.len() > MAX_RELATIONS {
        return Err(invalid());
    }
    let mut relations = Vec::with_capacity(raw_relations.len());
    for entry in raw_relations {
        relations.push(parse_relation(entry).ok_or_else(invalid)?);
    }
    let relations_truncated = match raw.get("relationsTruncated") {
        None => false,
        Some(Value::Bool(value)) => *value,
        Some(_) => return Err(invalid()),
    };
    let terminal_compactions = match raw.get("historyWindow") {
        None => None,
        Some(Value::Object(window)) => {
            if window.get("checkpointRelations").and_then(Value::as_str) != Some("durable") {
                return Err(invalid());
            }
            Some(
                safe_integer(window.get("terminalCompactions").ok_or_else(invalid)?)
                    .ok_or_else(invalid)?,
            )
        }
        Some(_) => return Err(invalid()),
    };
    Ok(TaskCheck {
        locator,
        thread_id: expected_thread_id.to_owned(),
        status,
        ownership,
        runtime_owned,
        recovery_policy,
        phase,
        relations,
        relations_truncated,
        terminal_compactions,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn response() -> Value {
        json!({
            "task": {
                "locator": {"kind": "turn", "id": "turn-1"},
                "threadId": "thread-1",
                "status": "completed",
                "ownership": "root",
                "runtimeOwned": false,
                "recoveryPolicy": "closed",
                "relations": [
                    {"relation": "summary_child", "ownership": "resolved", "task": {"kind": "compaction", "id": "job-1"}}
                ],
                "relationsTruncated": false,
                "historyWindow": {"terminalCompactions": 20, "checkpointRelations": "durable"}
            }
        })
    }

    #[test]
    fn params_and_id_rules() {
        assert_eq!(
            task_read_params("thread-1", TaskKind::Compaction, "job-1"),
            json!({"threadId": "thread-1", "kind": "compaction", "id": "job-1"})
        );
        assert!(valid_task_id("A1_b-2"));
        assert!(!valid_task_id(""));
        assert!(!valid_task_id("-lead"));
        assert!(!valid_task_id("has space"));
        assert!(!valid_task_id(&"x".repeat(129)));
        assert!(valid_task_id(&"x".repeat(128)));
    }

    #[test]
    fn parses_full_receipt() {
        let task = parse_task_check(&response(), "thread-1", TaskKind::Turn, "turn-1")
            .expect("valid response");
        assert_eq!(task.locator.kind, TaskKind::Turn);
        assert_eq!(task.status, "completed");
        assert_eq!(task.relations.len(), 1);
        assert_eq!(task.relations[0].relation, "summary_child");
        assert_eq!(task.terminal_compactions, Some(20));
    }

    #[test]
    fn rejects_mismatched_or_malformed_receipts() {
        for (path, value) in [
            (vec!["task", "threadId"], json!("thread-2")),
            (vec!["task", "locator", "kind"], json!("queue")),
            (vec!["task", "locator", "id"], json!("turn-2")),
            (vec!["task", "status"], json!("  ")),
            (vec!["task", "status"], json!("x".repeat(101))),
            (vec!["task", "ownership"], json!("unknown")),
            (vec!["task", "runtimeOwned"], json!("false")),
            (vec!["task", "recoveryPolicy"], json!("auto")),
            (vec!["task", "relations"], json!({})),
            (vec!["task", "relationsTruncated"], json!(1)),
            (
                vec!["task", "historyWindow", "checkpointRelations"],
                json!("volatile"),
            ),
            (
                vec!["task", "historyWindow", "terminalCompactions"],
                json!(-1),
            ),
            (
                vec!["task", "historyWindow", "terminalCompactions"],
                json!(1.5),
            ),
        ] {
            let mut case = response();
            let mut target = &mut case;
            for key in &path[..path.len() - 1] {
                target = &mut target[*key];
            }
            target[path[path.len() - 1]] = value;
            assert!(
                parse_task_check(&case, "thread-1", TaskKind::Turn, "turn-1").is_err(),
                "{path:?}"
            );
        }
        let mut too_many = response();
        too_many["task"]["relations"] = json!(
            (0..257)
                .map(|_| json!({"relation": "targets", "ownership": "resolved"}))
                .collect::<Vec<_>>()
        );
        assert!(parse_task_check(&too_many, "thread-1", TaskKind::Turn, "turn-1").is_err());
        let mut bad_relation = response();
        bad_relation["task"]["relations"][0]["relation"] = json!("unknown");
        assert!(parse_task_check(&bad_relation, "thread-1", TaskKind::Turn, "turn-1").is_err());
        let mut bad_task = response();
        bad_task["task"]["relations"][0]["task"]["id"] = json!("bad id");
        assert!(parse_task_check(&bad_task, "thread-1", TaskKind::Turn, "turn-1").is_err());
        assert!(parse_task_check(&json!({}), "thread-1", TaskKind::Turn, "turn-1").is_err());
    }

    #[test]
    fn validates_phase_fields() {
        let mut with_phase = response();
        with_phase["task"]["phase"] = json!({
            "name": "model_request",
            "status": "running",
            "attempt": 0,
            "restartLimit": 0,
            "recoveryReason": "queue_pending"
        });
        assert!(parse_task_check(&with_phase, "thread-1", TaskKind::Turn, "turn-1").is_ok());
        for (field, value) in [
            ("name", json!("unknown")),
            ("status", json!("failed")),
            ("attempt", json!(-1)),
            ("restartLimit", json!("0")),
            ("recoveryReason", json!(" ")),
        ] {
            let mut case = with_phase.clone();
            case["task"]["phase"][field] = value;
            assert!(parse_task_check(&case, "thread-1", TaskKind::Turn, "turn-1").is_err());
        }
        let mut missing_reason = with_phase.clone();
        missing_reason["task"]["phase"]
            .as_object_mut()
            .unwrap()
            .remove("recoveryReason");
        assert!(parse_task_check(&missing_reason, "thread-1", TaskKind::Turn, "turn-1").is_ok());
    }

    #[test]
    fn maps_errors_without_echo() {
        let error = |code: Option<i64>, data: Option<Value>| RpcError {
            message: "rpc error with private body".to_owned(),
            code,
            data,
        };
        assert_eq!(
            task_check_error_text(&error(Some(-32601), None)),
            TASK_CHECK_UNSUPPORTED
        );
        assert_eq!(
            task_check_error_text(&error(
                Some(-32012),
                Some(json!({"code": "TASK_NOT_FOUND"}))
            )),
            TASK_CHECK_NOT_FOUND
        );
        for (code, data) in [
            (Some(-32012), Some(json!({"code": "OTHER"}))),
            (Some(-32012), None),
            (Some(-32602), None),
            (None, None),
        ] {
            let text = task_check_error_text(&error(code, data));
            assert_eq!(text, TASK_CHECK_FAILED);
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
        }
    }

    #[test]
    fn binds_generation_request_and_thread() {
        assert!(accepts_task_check(2, 2, 7, 7, "t1", Some("t1")));
        assert!(!accepts_task_check(1, 2, 7, 7, "t1", Some("t1")));
        assert!(!accepts_task_check(2, 2, 6, 7, "t1", Some("t1")));
        assert!(!accepts_task_check(2, 2, 7, 7, "t2", Some("t1")));
        assert!(!accepts_task_check(2, 2, 7, 7, "t1", None));
    }
}
