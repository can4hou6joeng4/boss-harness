use serde_json::{Map, Value};

use crate::branch_summary::{BranchSummaries, branch_summaries};

const MAX_RESPONSE_BYTES: usize = 256 * 1024;
const MAX_ID_CHARS: usize = 200;
const MAX_TEXT_CHARS: usize = 4096;
const MAX_SECTIONS: usize = 64;
const MAX_ISSUES: usize = 20;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

pub(super) const CONTEXT_UNSUPPORTED: &str = "当前内核不支持读取上下文预算";
pub(super) const CONTEXT_READ_FAILED: &str = "上下文预算读取失败";
pub(super) const CONTEXT_BUSY: &str = "上下文预算读取繁忙，请稍后重试";
pub(super) const CONTEXT_INVALID: &str = "上下文预算回执无法识别";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct WorkspaceInstructionsSummary {
    pub(super) path: String,
    pub(super) status: &'static str,
    pub(super) bytes: Option<u64>,
    pub(super) limit_bytes: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct SystemPromptSummary {
    pub(super) bytes: u64,
    pub(super) section_count: Option<usize>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ContextSnapshot {
    pub(super) request_source: &'static str,
    pub(super) summary_available: Option<bool>,
    pub(super) estimated_input_tokens: u64,
    pub(super) context_window: u64,
    pub(super) output_reserve: u64,
    pub(super) message_count: u64,
    pub(super) input_budget: i64,
    pub(super) requested_output_tokens: u64,
    pub(super) model_max_output_tokens: u64,
    pub(super) estimate_method: String,
    pub(super) capability_source: String,
    pub(super) model: String,
    pub(super) provider: String,
    pub(super) capacity_is_estimate: bool,
    pub(super) within_budget: bool,
    pub(super) usage_applied: bool,
    pub(super) has_checkpoint: bool,
    pub(super) has_usage: bool,
    pub(super) checkpoint_issue: Option<String>,
    pub(super) branch_summary_issues: Option<(usize, usize)>,
    pub(super) branch_summaries: Option<BranchSummaries>,
    pub(super) system_prompt: Option<SystemPromptSummary>,
    pub(super) workspace_instructions: Option<WorkspaceInstructionsSummary>,
}

fn plain_record(value: &Value) -> Option<&Map<String, Value>> {
    value.as_object()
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
    if !allow_empty && cleaned.is_empty() {
        None
    } else {
        Some(cleaned)
    }
}

fn required_count(object: &Map<String, Value>, key: &str) -> Result<u64, String> {
    object
        .get(key)
        .and_then(Value::as_u64)
        .filter(|value| *value <= MAX_SAFE_INTEGER)
        .ok_or_else(|| CONTEXT_INVALID.to_owned())
}

fn required_bool(object: &Map<String, Value>, key: &str) -> Result<bool, String> {
    object
        .get(key)
        .and_then(Value::as_bool)
        .ok_or_else(|| CONTEXT_INVALID.to_owned())
}

fn required_signed(object: &Map<String, Value>, key: &str) -> Result<i64, String> {
    object
        .get(key)
        .and_then(Value::as_i64)
        .ok_or_else(|| CONTEXT_INVALID.to_owned())
}

fn required_text(object: &Map<String, Value>, key: &str) -> Result<String, String> {
    object
        .get(key)
        .and_then(Value::as_str)
        .filter(|value| value.chars().count() <= MAX_TEXT_CHARS)
        .map(|value| safe_text(value, MAX_TEXT_CHARS, true).unwrap_or_default())
        .ok_or_else(|| CONTEXT_INVALID.to_owned())
}

fn optional_string(value: Option<&Value>) -> Option<String> {
    value
        .and_then(Value::as_str)
        .and_then(|value| safe_text(value, MAX_TEXT_CHARS, false))
}

fn workspace_instructions(value: Option<&Value>) -> Option<WorkspaceInstructionsSummary> {
    let raw = value?.as_object()?;
    let path = safe_text(raw.get("path")?.as_str()?, MAX_TEXT_CHARS, false)?;
    let status = match raw.get("status")?.as_str()? {
        "loaded" => "loaded",
        "empty" => "empty",
        "too_large" => "too_large",
        "unreadable" => "unreadable",
        _ => return None,
    };
    let bytes = match raw.get("bytes")? {
        Value::Null => None,
        value => Some(value.as_u64().filter(|value| *value <= MAX_SAFE_INTEGER)?),
    };
    let limit_bytes = raw
        .get("limitBytes")?
        .as_u64()
        .filter(|value| *value <= MAX_SAFE_INTEGER)?;
    Some(WorkspaceInstructionsSummary {
        path,
        status,
        bytes,
        limit_bytes,
    })
}

fn system_prompt(value: Option<&Value>) -> Option<SystemPromptSummary> {
    let raw = value?.as_object()?;
    let bytes = raw
        .get("bytes")?
        .as_u64()
        .filter(|value| *value <= MAX_SAFE_INTEGER)?;
    let section_count = match raw.get("sections") {
        None => None,
        Some(Value::Array(items)) if items.len() <= MAX_SECTIONS => {
            let valid = items
                .iter()
                .filter(|item| {
                    let Some(section) = item.as_object() else {
                        return false;
                    };
                    let id_ok = section
                        .get("id")
                        .and_then(Value::as_str)
                        .is_some_and(|value| {
                            let length = value.chars().count();
                            length > 0 && length <= MAX_ID_CHARS
                        });
                    let title_ok = section
                        .get("title")
                        .and_then(Value::as_str)
                        .is_some_and(|value| value.chars().count() <= MAX_TEXT_CHARS);
                    let bytes_ok = section
                        .get("bytes")
                        .and_then(Value::as_u64)
                        .is_some_and(|value| value <= MAX_SAFE_INTEGER);
                    id_ok && title_ok && bytes_ok
                })
                .count();
            Some(valid)
        }
        Some(_) => return None,
    };
    Some(SystemPromptSummary {
        bytes,
        section_count,
    })
}

fn branch_summary_issues(raw: &Map<String, Value>) -> Option<(usize, usize)> {
    let issues = match raw.get("branchSummaryIssues") {
        None => None,
        Some(Value::Array(items)) => {
            let visible = items
                .iter()
                .filter(|item| {
                    let Some(issue) = item.as_object() else {
                        return false;
                    };
                    let entry_ok = issue
                        .get("entryId")
                        .and_then(Value::as_str)
                        .is_some_and(|value| value.chars().count() <= MAX_ID_CHARS);
                    let reason_ok =
                        issue
                            .get("reason")
                            .and_then(Value::as_str)
                            .is_some_and(|value| {
                                let length = value.chars().count();
                                length > 0 && length <= MAX_TEXT_CHARS
                            });
                    entry_ok && reason_ok
                })
                .count()
                .min(MAX_ISSUES);
            Some(visible)
        }
        Some(_) => None,
    };
    let total = raw
        .get("branchSummaryIssueCount")
        .and_then(Value::as_u64)
        .filter(|value| *value <= MAX_SAFE_INTEGER)
        .map(|value| value as usize);
    match (issues, total) {
        (Some(visible), Some(total)) if total >= visible => Some((visible, total)),
        (Some(visible), None) => Some((visible, visible)),
        (None, Some(total)) => Some((0, total)),
        _ => None,
    }
}

pub(super) fn context_unavailable_text(code: Option<i64>) -> &'static str {
    if code == Some(-32601) {
        CONTEXT_UNSUPPORTED
    } else {
        CONTEXT_READ_FAILED
    }
}

pub(super) fn parse_context_read(
    response: &Value,
    expected_thread_id: &str,
) -> Result<ContextSnapshot, String> {
    let encoded = serde_json::to_vec(response).map_err(|_| CONTEXT_INVALID.to_owned())?;
    if encoded.len() > MAX_RESPONSE_BYTES {
        return Err(CONTEXT_INVALID.to_owned());
    }
    let object = plain_record(response).ok_or_else(|| CONTEXT_INVALID.to_owned())?;
    let thread_id = object
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| {
            let length = value.chars().count();
            length > 0 && length <= MAX_ID_CHARS && *value == expected_thread_id
        })
        .ok_or_else(|| CONTEXT_INVALID.to_owned())?;
    let _ = thread_id;
    let request_source = match object.get("requestSource").and_then(Value::as_str) {
        Some("active") => "active",
        Some("preview") => "preview",
        Some("default") => "default",
        _ => return Err(CONTEXT_INVALID.to_owned()),
    };
    let estimated_input_tokens = required_count(object, "estimatedInputTokens")?;
    let context_window = required_count(object, "contextWindow")?;
    let output_reserve = required_count(object, "outputReserve")?;
    let message_count = required_count(object, "messageCount")?;
    let input_budget = required_signed(object, "inputBudget")?;
    let requested_output_tokens = required_count(object, "requestedOutputTokens")?;
    let model_max_output_tokens = required_count(object, "modelMaxOutputTokens")?;
    let estimate_method = required_text(object, "estimateMethod")?;
    let capability_source = required_text(object, "capabilitySource")?;
    let model = required_text(object, "model")?;
    let provider = required_text(object, "provider")?;
    let capacity_is_estimate = required_bool(object, "capacityIsEstimate")?;
    let within_budget = required_bool(object, "withinBudget")?;
    let usage_applied = required_bool(object, "usageApplied")?;
    let usage = object
        .get("usage")
        .ok_or_else(|| CONTEXT_INVALID.to_owned())?;
    let has_usage = match usage {
        Value::Null => false,
        Value::Object(_) => true,
        _ => return Err(CONTEXT_INVALID.to_owned()),
    };
    let checkpoint = object
        .get("checkpoint")
        .ok_or_else(|| CONTEXT_INVALID.to_owned())?;
    let has_checkpoint = match checkpoint {
        Value::Null => false,
        Value::Object(_) => true,
        _ => return Err(CONTEXT_INVALID.to_owned()),
    };
    let summary_available = object.get("summaryAvailable").and_then(Value::as_bool);
    let checkpoint_issue = optional_string(object.get("checkpointIssue"));
    let branch_summary_issues = branch_summary_issues(object);
    let branch_summaries = branch_summaries(object.get("branchSummaries"));
    let system_prompt = system_prompt(object.get("systemPromptInfo"));
    let workspace_instructions = workspace_instructions(object.get("workspaceInstructions"));
    Ok(ContextSnapshot {
        request_source,
        summary_available,
        estimated_input_tokens,
        context_window,
        output_reserve,
        message_count,
        input_budget,
        requested_output_tokens,
        model_max_output_tokens,
        estimate_method,
        capability_source,
        model,
        provider,
        capacity_is_estimate,
        within_budget,
        usage_applied,
        has_checkpoint,
        has_usage,
        checkpoint_issue,
        branch_summary_issues,
        branch_summaries,
        system_prompt,
        workspace_instructions,
    })
}

pub(super) fn accepts_context_read(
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
            "requestSource": "default",
            "estimatedInputTokens": 120,
            "estimateMethod": "heuristic",
            "contextWindow": 8000,
            "outputReserve": 1000,
            "inputBudget": -5,
            "messageCount": 3,
            "requestedOutputTokens": 512,
            "modelMaxOutputTokens": 2048,
            "capabilitySource": "catalog",
            "capacityIsEstimate": true,
            "withinBudget": false,
            "model": "model-a",
            "provider": "provider-a",
            "usageApplied": false,
            "checkpoint": null,
            "usage": null,
            "summaryAvailable": true,
            "checkpointIssue": "invalid summary",
            "branchSummaryIssues": [
                {"entryId": "e1", "reason": "bad"},
                {"entryId": "", "reason": "bad2"}
            ],
            "branchSummaryIssueCount": 3,
            "systemPromptInfo": {"bytes": 500, "sections": [
                {"id": "s1", "title": "规则", "bytes": 100}
            ]},
            "workspaceInstructions": {
                "path": "AGENTS.md", "status": "loaded", "bytes": 42, "limitBytes": 8192
            }
        })
    }

    #[test]
    fn parses_valid_response_including_negative_input_budget() {
        let snapshot = parse_context_read(&response(), "thread-1").expect("valid response");
        assert_eq!(snapshot.input_budget, -5);
        assert_eq!(snapshot.request_source, "default");
        assert_eq!(snapshot.summary_available, Some(true));
        assert_eq!(snapshot.branch_summary_issues, Some((2, 3)));
        assert_eq!(
            snapshot.system_prompt,
            Some(SystemPromptSummary {
                bytes: 500,
                section_count: Some(1)
            })
        );
        let instructions = snapshot.workspace_instructions.expect("instructions");
        assert_eq!(instructions.path, "AGENTS.md");
        assert_eq!(instructions.status, "loaded");
        assert_eq!(instructions.bytes, Some(42));
        assert_eq!(instructions.limit_bytes, 8192);
    }

    #[test]
    fn rejects_missing_or_malformed_required_fields() {
        for key in [
            "estimatedInputTokens",
            "estimateMethod",
            "contextWindow",
            "outputReserve",
            "inputBudget",
            "messageCount",
            "requestedOutputTokens",
            "modelMaxOutputTokens",
            "capabilitySource",
            "capacityIsEstimate",
            "withinBudget",
            "model",
            "provider",
            "usageApplied",
            "requestSource",
            "checkpoint",
            "usage",
        ] {
            let mut case = response();
            case.as_object_mut().unwrap().remove(key);
            assert!(
                parse_context_read(&case, "thread-1").is_err(),
                "missing {key}"
            );
        }
        let mut wrong_thread = response();
        wrong_thread["threadId"] = json!("thread-2");
        assert!(parse_context_read(&wrong_thread, "thread-1").is_err());
        let mut wrong_source = response();
        wrong_source["requestSource"] = json!("other");
        assert!(parse_context_read(&wrong_source, "thread-1").is_err());
        let mut negative_count = response();
        negative_count["estimatedInputTokens"] = json!(-1);
        assert!(parse_context_read(&negative_count, "thread-1").is_err());
        let mut non_bool = response();
        non_bool["withinBudget"] = json!("yes");
        assert!(parse_context_read(&non_bool, "thread-1").is_err());
        let mut long_text = response();
        long_text["model"] = json!("m".repeat(MAX_TEXT_CHARS + 1));
        assert!(parse_context_read(&long_text, "thread-1").is_err());
        let mut unicode_text = response();
        unicode_text["model"] = json!("😀".repeat(MAX_TEXT_CHARS));
        assert!(parse_context_read(&unicode_text, "thread-1").is_ok());
        let mut too_long_usage = response();
        too_long_usage["usage"] = json!([]);
        assert!(parse_context_read(&too_long_usage, "thread-1").is_err());
        let mut oversized = response();
        oversized["pad"] = json!("x".repeat(MAX_RESPONSE_BYTES));
        assert!(parse_context_read(&oversized, "thread-1").is_err());
    }

    #[test]
    fn optional_fields_degrade_to_missing_without_rejecting() {
        let mut case = response();
        case["summaryAvailable"] = json!("yes");
        case["checkpointIssue"] = json!(5);
        case["branchSummaryIssues"] = json!("bad");
        case["branchSummaryIssueCount"] = json!("bad");
        case["systemPromptInfo"] = json!({"bytes": 5, "sections": "bad"});
        case["workspaceInstructions"] =
            json!({"path": "", "status": "loaded", "bytes": 1, "limitBytes": 1});
        let snapshot = parse_context_read(&case, "thread-1").expect("core fields valid");
        assert_eq!(snapshot.summary_available, None);
        assert_eq!(snapshot.checkpoint_issue, None);
        assert_eq!(snapshot.branch_summary_issues, None);
        assert_eq!(snapshot.system_prompt, None);
        assert_eq!(snapshot.workspace_instructions, None);
    }

    #[test]
    fn issue_count_must_be_consistent_with_visible_issues() {
        let mut case = response();
        case["branchSummaryIssueCount"] = json!(1);
        let snapshot = parse_context_read(&case, "thread-1").expect("valid");
        assert_eq!(snapshot.branch_summary_issues, None);
        let mut only_total = response();
        only_total
            .as_object_mut()
            .unwrap()
            .remove("branchSummaryIssues");
        only_total["branchSummaryIssueCount"] = json!(4);
        let snapshot = parse_context_read(&only_total, "thread-1").expect("valid");
        assert_eq!(snapshot.branch_summary_issues, Some((0, 4)));
    }

    #[test]
    fn strips_control_and_direction_characters_from_display_text() {
        let mut case = response();
        case["checkpointIssue"] = json!("bad\u{202e}text\nnext");
        let snapshot = parse_context_read(&case, "thread-1").expect("valid");
        assert_eq!(snapshot.checkpoint_issue.as_deref(), Some("badtextnext"));
    }

    #[test]
    fn maps_unsupported_and_generic_errors_to_fixed_text() {
        assert_eq!(context_unavailable_text(Some(-32601)), CONTEXT_UNSUPPORTED);
        assert_eq!(context_unavailable_text(Some(-32004)), CONTEXT_READ_FAILED);
        assert_eq!(context_unavailable_text(None), CONTEXT_READ_FAILED);
    }

    #[test]
    fn binds_generation_request_and_thread() {
        assert!(accepts_context_read(2, 2, 7, 7, "t1", Some("t1")));
        assert!(!accepts_context_read(1, 2, 7, 7, "t1", Some("t1")));
        assert!(!accepts_context_read(2, 2, 6, 7, "t1", Some("t1")));
        assert!(!accepts_context_read(2, 2, 7, 7, "t2", Some("t1")));
        assert!(!accepts_context_read(2, 2, 7, 7, "t1", None));
    }
}
