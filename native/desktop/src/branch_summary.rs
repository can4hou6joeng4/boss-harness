use serde_json::Value;

const MAX_ID_CHARS: usize = 200;
const MAX_ABANDONED_TURNS: usize = 1000;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;
const MAX_SUMMARIES: usize = 200;
const MAX_SUMMARY_CHARS: usize = 32_000;

pub(super) const BRANCH_SUMMARY_UNSUPPORTED: &str = "当前内核不支持读取被放弃分支摘要";
pub(super) const BRANCH_SUMMARY_NOT_FOUND: &str = "该被放弃分支摘要不存在或不在当前分支上";
pub(super) const BRANCH_SUMMARY_FAILED: &str = "被放弃分支摘要读取失败";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct BranchSummary {
    pub(super) entry_id: String,
    pub(super) target_turn_id: Option<String>,
    pub(super) from_turn_id: Option<String>,
    pub(super) summary_job_id: Option<String>,
    pub(super) abandoned_turns: usize,
    pub(super) characters: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct BranchSummaries {
    pub(super) summaries: Vec<BranchSummary>,
    pub(super) dropped: usize,
}

#[derive(Clone, PartialEq, Eq)]
pub(super) struct BranchSummaryBody {
    pub(super) thread_id: String,
    pub(super) entry_id: String,
    pub(super) summary: String,
}

impl std::fmt::Debug for BranchSummaryBody {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter
            .debug_struct("BranchSummaryBody")
            .field("thread_id", &self.thread_id)
            .field("entry_id", &self.entry_id)
            .field("summary", &"[redacted]")
            .finish()
    }
}

fn has_bidi_or_control(value: &str, allow_newline: bool) -> bool {
    value.chars().any(|character| {
        if allow_newline && matches!(character, '\n' | '\t') {
            return false;
        }
        character.is_control()
            || matches!(
                character,
                '\u{061c}'
                    | '\u{200e}'
                    | '\u{200f}'
                    | '\u{202a}'..='\u{202e}'
                    | '\u{2066}'..='\u{206f}'
            )
    })
}

fn bounded_text(value: Option<&Value>, limit: usize) -> bool {
    value.and_then(Value::as_str).is_some_and(|value| {
        let length = value.chars().count();
        length > 0 && length <= limit
    })
}

fn optional_ref(value: Option<&Value>) -> Result<Option<String>, ()> {
    match value {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(text))
            if bounded_text(Some(&Value::String(text.clone())), MAX_ID_CHARS) =>
        {
            Ok(Some(text.clone()))
        }
        _ => Err(()),
    }
}

fn parse_summary(raw: &Value) -> Result<BranchSummary, ()> {
    let object = raw.as_object().ok_or(())?;
    let entry_id = object.get("entryId").and_then(Value::as_str).ok_or(())?;
    if !bounded_text(object.get("entryId"), MAX_ID_CHARS) {
        return Err(());
    }
    let target_turn_id = optional_ref(object.get("targetTurnId"))?;
    let from_turn_id = optional_ref(object.get("fromTurnId"))?;
    let summary_job_id = optional_ref(object.get("summaryJobId"))?;
    let abandoned = object
        .get("abandonedTurnIds")
        .and_then(Value::as_array)
        .filter(|items| items.len() <= MAX_ABANDONED_TURNS)
        .ok_or(())?;
    if !abandoned
        .iter()
        .all(|item| bounded_text(Some(item), MAX_ID_CHARS))
    {
        return Err(());
    }
    let characters = object
        .get("characters")
        .and_then(Value::as_u64)
        .filter(|value| *value <= MAX_SAFE_INTEGER)
        .ok_or(())?;
    Ok(BranchSummary {
        entry_id: entry_id.to_owned(),
        target_turn_id,
        from_turn_id,
        summary_job_id,
        abandoned_turns: abandoned.len(),
        characters,
    })
}

/// `context/read.branchSummaries` 的逐项校验：非法或重复条目丢弃并计数，
/// 合法条目继续展示，与 Electron `branchSummariesOf` 口径一致。
pub(super) fn branch_summaries(value: Option<&Value>) -> Option<BranchSummaries> {
    let items = value?.as_array()?;
    let mut summaries = Vec::new();
    let mut dropped = 0_usize;
    for raw in items {
        match parse_summary(raw) {
            Ok(summary) => {
                if summaries.len() >= MAX_SUMMARIES
                    || summaries
                        .iter()
                        .any(|existing: &BranchSummary| existing.entry_id == summary.entry_id)
                {
                    dropped += 1;
                } else {
                    summaries.push(summary);
                }
            }
            Err(()) => dropped += 1,
        }
    }
    Some(BranchSummaries { summaries, dropped })
}

pub(super) fn branch_summary_read_params(thread_id: &str, entry_id: &str) -> Value {
    serde_json::json!({"threadId": thread_id, "entryId": entry_id})
}

pub(super) fn branch_summary_error_text(error: &crate::RpcError) -> &'static str {
    if error.code == Some(-32601) {
        return BRANCH_SUMMARY_UNSUPPORTED;
    }
    let not_found = error.code == Some(-32011)
        && error
            .data
            .as_ref()
            .and_then(|data| data.get("code"))
            .and_then(Value::as_str)
            == Some("BRANCH_SUMMARY_NOT_FOUND");
    if not_found {
        BRANCH_SUMMARY_NOT_FOUND
    } else {
        BRANCH_SUMMARY_FAILED
    }
}

pub(super) fn parse_branch_summary_read(
    response: &Value,
    expected_thread_id: &str,
    expected_entry_id: &str,
) -> Result<BranchSummaryBody, String> {
    let object = response
        .as_object()
        .ok_or_else(|| BRANCH_SUMMARY_FAILED.to_owned())?;
    let thread_id = object
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_thread_id)
        .ok_or_else(|| BRANCH_SUMMARY_FAILED.to_owned())?;
    let entry_id = object
        .get("entryId")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_entry_id)
        .ok_or_else(|| BRANCH_SUMMARY_FAILED.to_owned())?;
    let raw_summary = object
        .get("summary")
        .and_then(Value::as_str)
        .ok_or_else(|| BRANCH_SUMMARY_FAILED.to_owned())?;
    if raw_summary.chars().count() > MAX_SUMMARY_CHARS {
        return Err(BRANCH_SUMMARY_FAILED.to_owned());
    }
    let summary: String = raw_summary
        .chars()
        .filter(|character| !has_bidi_or_control(&character.to_string(), true))
        .collect();
    Ok(BranchSummaryBody {
        thread_id: thread_id.to_owned(),
        entry_id: entry_id.to_owned(),
        summary,
    })
}

pub(super) fn accepts_branch_summary_read(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_entry: &str,
    current_entry: Option<&str>,
) -> bool {
    event_generation == current_generation
        && event_request == current_request
        && selected_thread == Some(event_thread)
        && current_entry == Some(event_entry)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::RpcError;
    use serde_json::json;

    fn valid_summary(entry: &str) -> Value {
        json!({
            "entryId": entry,
            "targetTurnId": "t1",
            "fromTurnId": null,
            "summaryJobId": "job-1",
            "abandonedTurnIds": ["t2", "t3"],
            "characters": 120
        })
    }

    #[test]
    fn keeps_valid_summaries_and_counts_dropped_entries() {
        let mut duplicate = valid_summary("e1");
        duplicate["characters"] = json!(5);
        let parsed = branch_summaries(Some(&json!([
            valid_summary("e1"),
            duplicate,
            {"entryId": "", "abandonedTurnIds": [], "characters": 0},
            {"entryId": "e2", "abandonedTurnIds": ["t"], "characters": -1},
            {"entryId": "e3", "abandonedTurnIds": "t", "characters": 1},
            {"entryId": "e4", "targetTurnId": "", "abandonedTurnIds": [], "characters": 1},
            {"entryId": "e5", "fromTurnId": 3, "abandonedTurnIds": [], "characters": 1},
            {"entryId": "e6", "abandonedTurnIds": [""], "characters": 1},
            {"entryId": "e7", "abandonedTurnIds": [], "characters": 1.5},
            null,
            valid_summary("e8")
        ])))
        .expect("array");
        assert_eq!(parsed.summaries.len(), 2);
        assert_eq!(parsed.summaries[0].entry_id, "e1");
        assert_eq!(parsed.summaries[0].abandoned_turns, 2);
        assert_eq!(parsed.summaries[1].entry_id, "e8");
        assert_eq!(parsed.dropped, 9);
        assert!(branch_summaries(Some(&json!("x"))).is_none());
        assert!(branch_summaries(None).is_none());
        let empty = branch_summaries(Some(&json!([]))).expect("empty array");
        assert!(empty.summaries.is_empty());
        assert_eq!(empty.dropped, 0);
    }

    #[test]
    fn params_and_receipt_are_strict_and_redact_body() {
        assert_eq!(
            branch_summary_read_params("thread-1", "e1"),
            json!({"threadId": "thread-1", "entryId": "e1"})
        );
        let body = parse_branch_summary_read(
            &json!({"threadId": "thread-1", "entryId": "e1", "summary": "第一行\n第二行\u{202e}尾"}),
            "thread-1",
            "e1",
        )
        .expect("valid body");
        assert_eq!(body.summary, "第一行\n第二行尾");
        let rendered = format!("{body:?}");
        assert!(!rendered.contains("第一行"));
        assert!(
            parse_branch_summary_read(
                &json!({"threadId": "thread-2", "entryId": "e1", "summary": "x"}),
                "thread-1",
                "e1",
            )
            .is_err()
        );
        assert!(
            parse_branch_summary_read(
                &json!({"threadId": "thread-1", "entryId": "e2", "summary": "x"}),
                "thread-1",
                "e1",
            )
            .is_err()
        );
        assert!(
            parse_branch_summary_read(
                &json!({"threadId": "thread-1", "entryId": "e1", "summary": 1}),
                "thread-1",
                "e1",
            )
            .is_err()
        );
        let too_long = "x".repeat(32_001);
        assert!(
            parse_branch_summary_read(
                &json!({"threadId": "thread-1", "entryId": "e1", "summary": too_long}),
                "thread-1",
                "e1",
            )
            .is_err()
        );
        let exact = "x".repeat(32_000);
        assert!(
            parse_branch_summary_read(
                &json!({"threadId": "thread-1", "entryId": "e1", "summary": exact}),
                "thread-1",
                "e1",
            )
            .is_ok()
        );
    }

    #[test]
    fn maps_errors_without_echo() {
        let error = |code: Option<i64>, data: Option<Value>| RpcError {
            message: "rpc error with private summary".to_owned(),
            code,
            data,
        };
        assert_eq!(
            branch_summary_error_text(&error(Some(-32601), None)),
            BRANCH_SUMMARY_UNSUPPORTED
        );
        assert_eq!(
            branch_summary_error_text(&error(
                Some(-32011),
                Some(json!({"code": "BRANCH_SUMMARY_NOT_FOUND"}))
            )),
            BRANCH_SUMMARY_NOT_FOUND
        );
        assert_eq!(
            branch_summary_error_text(&error(Some(-32011), Some(json!({"code": "OTHER"})))),
            BRANCH_SUMMARY_FAILED
        );
        assert_eq!(
            branch_summary_error_text(&error(None, None)),
            BRANCH_SUMMARY_FAILED
        );
        for code in [Some(-32601), Some(-32011), None] {
            let text = branch_summary_error_text(&error(code, None));
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
        }
    }

    #[test]
    fn binds_generation_request_thread_and_entry() {
        assert!(accepts_branch_summary_read(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "e1",
            Some("e1")
        ));
        assert!(!accepts_branch_summary_read(
            1,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "e1",
            Some("e1")
        ));
        assert!(!accepts_branch_summary_read(
            2,
            2,
            4,
            5,
            "thread-1",
            Some("thread-1"),
            "e1",
            Some("e1")
        ));
        assert!(!accepts_branch_summary_read(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-2"),
            "e1",
            Some("e1")
        ));
        assert!(!accepts_branch_summary_read(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "e1",
            Some("e2")
        ));
        assert!(!accepts_branch_summary_read(
            2,
            2,
            5,
            5,
            "thread-1",
            Some("thread-1"),
            "e1",
            None
        ));
    }
}
