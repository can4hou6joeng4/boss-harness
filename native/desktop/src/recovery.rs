use serde_json::Value;

use crate::RpcError;

const ID_LIMIT: usize = 200;
const TITLE_LIMIT: usize = 500;
const WARNING_LIMIT: usize = 2048;
const CANDIDATE_LIMIT: usize = 200;

pub(super) const RECOVERY_UNSUPPORTED: &str = "当前内核不支持恢复清单";
pub(super) const RECOVERY_FAILED: &str = "恢复清单读取失败，请稍后重试或重新连接";
pub(super) const RECOVERY_BUSY: &str = "恢复清单请求未能发出，请稍后重试";
pub(super) const RECOVERY_INVALID: &str = "恢复清单回执无法识别，已停止操作。";
pub(super) const RECOVERY_INVALID_AUTO_RESUME: &str = "恢复清单声明允许自动续跑，已停止操作。";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct RecoveryCandidate {
    pub(super) thread_id: String,
    pub(super) source_turn_id: String,
    pub(super) eligible: bool,
    pub(super) title: Option<String>,
    pub(super) reason_code: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct RecoveryView {
    pub(super) unstable: bool,
    pub(super) warning: String,
    pub(super) candidates: Vec<RecoveryCandidate>,
    pub(super) truncated: bool,
    pub(super) truncated_count: u64,
}

pub(super) fn recovery_error_text(error: &RpcError) -> &'static str {
    if error.code == Some(-32601) {
        return RECOVERY_UNSUPPORTED;
    }
    RECOVERY_FAILED
}

pub(super) fn accepts_recovery_read(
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

fn valid_id(value: Option<&Value>) -> Option<String> {
    let text = value?.as_str()?;
    let length = code_point_len(text);
    if length == 0 || length > ID_LIMIT {
        return None;
    }
    Some(text.to_owned())
}

fn safe_count(value: Option<&Value>) -> Option<u64> {
    let number = value?.as_u64()?;
    (number <= 9_007_199_254_740_991).then_some(number)
}

fn slice_code_points(text: &str, limit: usize) -> String {
    text.chars().take(limit).collect()
}

fn valid_reason_code(value: &str) -> bool {
    let mut chars = value.chars();
    match chars.next() {
        Some(first) if first.is_ascii_uppercase() => {}
        _ => return false,
    }
    value.len() <= 120
        && chars.all(|character| {
            character.is_ascii_uppercase() || character.is_ascii_digit() || character == '_'
        })
}

fn parse_candidate(value: &Value) -> Result<RecoveryCandidate, &'static str> {
    let Some(raw) = value.as_object() else {
        return Err(RECOVERY_INVALID);
    };
    match raw.get("autoResumeAllowed") {
        Some(Value::Bool(true)) => return Err(RECOVERY_INVALID_AUTO_RESUME),
        Some(Value::Bool(false)) => {}
        _ => return Err(RECOVERY_INVALID),
    }
    let thread_id = valid_id(raw.get("threadId")).ok_or(RECOVERY_INVALID)?;
    let source_turn_id = valid_id(raw.get("sourceTurnId")).ok_or(RECOVERY_INVALID)?;
    let eligible = match raw.get("eligible") {
        Some(Value::Bool(value)) => *value,
        _ => return Err(RECOVERY_INVALID),
    };
    let title = match raw.get("title") {
        None | Some(Value::Null) => None,
        Some(Value::String(value)) => {
            let trimmed = value.trim();
            if trimmed.is_empty() {
                None
            } else {
                Some(slice_code_points(trimmed, TITLE_LIMIT))
            }
        }
        Some(_) => return Err(RECOVERY_INVALID),
    };
    let reason_code = match raw.get("reasonCode") {
        None | Some(Value::Null) => None,
        Some(Value::String(value)) => {
            let trimmed = value.trim();
            if trimmed.is_empty() {
                None
            } else if valid_reason_code(trimmed) {
                debug_assert!(code_point_len(trimmed) <= 120);
                Some(trimmed.to_owned())
            } else {
                return Err(RECOVERY_INVALID);
            }
        }
        Some(_) => return Err(RECOVERY_INVALID),
    };
    Ok(RecoveryCandidate {
        thread_id,
        source_turn_id,
        eligible,
        title,
        reason_code,
    })
}

pub(super) fn parse_recovery_list(response: &Value) -> Result<RecoveryView, String> {
    let Some(raw) = response.as_object() else {
        return Err(RECOVERY_INVALID.to_owned());
    };
    match raw.get("autoResumeAllowed") {
        Some(Value::Bool(true)) => return Err(RECOVERY_INVALID_AUTO_RESUME.to_owned()),
        Some(Value::Bool(false)) => {}
        _ => return Err(RECOVERY_INVALID.to_owned()),
    }
    let unstable = match raw.get("unstable") {
        Some(Value::Bool(value)) => *value,
        _ => return Err(RECOVERY_INVALID.to_owned()),
    };
    let truncated = match raw.get("truncated") {
        Some(Value::Bool(value)) => *value,
        _ => return Err(RECOVERY_INVALID.to_owned()),
    };
    let warning = match raw.get("warning") {
        Some(Value::String(value)) => slice_code_points(value, WARNING_LIMIT),
        _ => return Err(RECOVERY_INVALID.to_owned()),
    };
    let truncated_count =
        safe_count(raw.get("truncatedCount")).ok_or(RECOVERY_INVALID.to_owned())?;
    let Some(candidates_value) = raw.get("candidates") else {
        return Err(RECOVERY_INVALID.to_owned());
    };
    let Some(candidates_array) = candidates_value.as_array() else {
        return Err(RECOVERY_INVALID.to_owned());
    };
    if candidates_array.len() > CANDIDATE_LIMIT {
        return Err(RECOVERY_INVALID.to_owned());
    }
    let mut candidates = Vec::with_capacity(candidates_array.len());
    for value in candidates_array {
        candidates.push(parse_candidate(value).map_err(str::to_owned)?);
    }
    Ok(RecoveryView {
        unstable,
        warning,
        candidates,
        truncated,
        truncated_count,
    })
}

pub(super) fn candidate_display_title(candidate: &RecoveryCandidate) -> &str {
    candidate.title.as_deref().unwrap_or(&candidate.thread_id)
}

pub(super) fn candidate_reason_code(candidate: &RecoveryCandidate) -> Option<&str> {
    candidate
        .reason_code
        .as_deref()
        .or_else(|| (!candidate.eligible).then_some("CONTINUATION_REJECTED"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn response() -> Value {
        json!({
            "bootId": "boot-1",
            "unstable": true,
            "autoResumeAllowed": false,
            "warning": "续接会发起新的模型请求",
            "candidates": [
                {
                    "threadId": "thread-1",
                    "sourceTurnId": "turn-1",
                    "eligible": true,
                    "autoResumeAllowed": false,
                    "title": "  会话标题  ",
                    "interruptedAt": 123,
                    "boundary": {"turnId": "turn-0"},
                    "completedToolCalls": 2
                },
                {
                    "threadId": "thread-2",
                    "sourceTurnId": "turn-2",
                    "eligible": false,
                    "autoResumeAllowed": false,
                    "reasonCode": "CONTINUATION_REJECTED",
                    "reason": "中断回合当前不能续接。"
                }
            ],
            "truncated": true,
            "truncatedCount": 3,
            "decisions": []
        })
    }

    #[test]
    fn parses_and_converges_list() {
        let view = parse_recovery_list(&response()).expect("valid");
        assert!(view.unstable);
        assert!(view.truncated);
        assert_eq!(view.truncated_count, 3);
        assert_eq!(view.candidates.len(), 2);
        assert_eq!(view.candidates[0].title.as_deref(), Some("会话标题"));
        assert_eq!(
            view.candidates[1].reason_code.as_deref(),
            Some("CONTINUATION_REJECTED")
        );
        assert_eq!(candidate_display_title(&view.candidates[1]), "thread-2");
        assert_eq!(candidate_reason_code(&view.candidates[0]), None);
        assert_eq!(
            candidate_reason_code(&view.candidates[1]),
            Some("CONTINUATION_REJECTED")
        );
        let encoded = format!("{:?}", view);
        assert!(!encoded.contains("boot-1"));
        assert!(!encoded.contains("boundary"));
        assert!(!encoded.contains("decisions"));
    }

    fn set_path(case: &mut Value, path: &[&str], value: Value) {
        let mut target = case;
        for key in &path[..path.len() - 1] {
            target = match key.parse::<usize>() {
                Ok(index) => &mut target[index],
                Err(_) => &mut target[*key],
            };
        }
        let last = path[path.len() - 1];
        match last.parse::<usize>() {
            Ok(index) => target[index] = value,
            Err(_) => target[last] = value,
        }
    }

    #[test]
    fn rejects_invalid_and_auto_resume_receipts() {
        let mut auto = response();
        auto["autoResumeAllowed"] = json!(true);
        assert_eq!(
            parse_recovery_list(&auto).unwrap_err(),
            RECOVERY_INVALID_AUTO_RESUME
        );
        let mut missing_auto = response();
        missing_auto
            .as_object_mut()
            .unwrap()
            .remove("autoResumeAllowed");
        assert_eq!(
            parse_recovery_list(&missing_auto).unwrap_err(),
            RECOVERY_INVALID
        );
        let mut candidate_auto = response();
        candidate_auto["candidates"][0]["autoResumeAllowed"] = json!(true);
        assert_eq!(
            parse_recovery_list(&candidate_auto).unwrap_err(),
            RECOVERY_INVALID_AUTO_RESUME
        );
        for (path, value) in [
            (vec!["unstable"], json!("false")),
            (vec!["truncated"], json!(1)),
            (vec!["warning"], json!(null)),
            (vec!["truncatedCount"], json!(-1)),
            (vec!["truncatedCount"], json!(1.5)),
            (vec!["candidates"], json!({})),
            (vec!["candidates", "0"], json!("x")),
            (vec!["candidates", "0", "threadId"], json!("")),
            (vec!["candidates", "0", "threadId"], json!("x".repeat(201))),
            (vec!["candidates", "1", "sourceTurnId"], json!(1)),
            (vec!["candidates", "0", "eligible"], json!("true")),
            (vec!["candidates", "0", "title"], json!(1)),
            (vec!["candidates", "1", "reasonCode"], json!("lowercase")),
            (vec!["candidates", "1", "reasonCode"], json!("1START")),
            (
                vec!["candidates", "1", "reasonCode"],
                json!("A".repeat(121)),
            ),
        ] {
            let mut case = response();
            set_path(&mut case, &path, value);
            assert!(parse_recovery_list(&case).is_err(), "{path:?}");
        }
        assert!(parse_recovery_list(&json!({})).is_err());
        assert!(parse_recovery_list(&json!([])).is_err());
        let mut too_many = response();
        too_many["candidates"] = json!(
            (0..201)
                .map(|_| json!({"threadId": "t", "sourceTurnId": "s", "eligible": false, "autoResumeAllowed": false}))
                .collect::<Vec<_>>()
        );
        assert!(parse_recovery_list(&too_many).is_err());
    }

    #[test]
    fn slices_warning_and_title() {
        let mut case = response();
        case["warning"] = json!("x".repeat(5000));
        case["candidates"][0]["title"] = json!("y".repeat(900));
        let view = parse_recovery_list(&case).expect("valid");
        assert_eq!(view.warning.chars().count(), WARNING_LIMIT);
        assert_eq!(
            view.candidates[0].title.as_deref().unwrap().chars().count(),
            TITLE_LIMIT
        );
    }

    #[test]
    fn maps_errors_without_echo() {
        let error = |code: Option<i64>| RpcError {
            message: "rpc error with private body".to_owned(),
            code,
            data: None,
        };
        assert_eq!(
            recovery_error_text(&error(Some(-32601))),
            RECOVERY_UNSUPPORTED
        );
        for code in [Some(-32012), Some(-32602), None] {
            let text = recovery_error_text(&error(code));
            assert_eq!(text, RECOVERY_FAILED);
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
        }
    }

    #[test]
    fn binds_generation_and_request() {
        assert!(accepts_recovery_read(2, 2, 7, 7));
        assert!(!accepts_recovery_read(1, 2, 7, 7));
        assert!(!accepts_recovery_read(2, 2, 6, 7));
    }
}
