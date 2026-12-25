use serde_json::Value;

use crate::valid_display_text;

const MAX_APPROVALS: usize = 50;
const MAX_TOOL_NAME_CHARS: usize = 64;
const MAX_SUMMARY_CHARS: usize = 280;
const MAX_PARAMS_DIGEST_CHARS: usize = 128;

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ApprovalRow {
    pub(super) approval_id: String,
    pub(super) thread_id: String,
    pub(super) tool_name: String,
    pub(super) summary: String,
    pub(super) deadline: i64,
    pub(super) consequential: bool,
    pub(super) params_digest: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ApprovalList {
    pub(super) approvals: Vec<ApprovalRow>,
    pub(super) truncated: bool,
    pub(super) thread_counts: Vec<(String, usize)>,
}

fn bounded_text(value: &str, max_chars: usize) -> Option<String> {
    if value.is_empty() || value.chars().count() > max_chars {
        return None;
    }
    Some(value.to_owned())
}

fn projection_field(value: &Value, max_chars: usize) -> Option<String> {
    value
        .as_str()
        .and_then(|text| bounded_text(text, max_chars))
        .filter(|text| valid_display_text(text, max_chars, false))
}

pub(super) fn parse_approval_list(response: &Value) -> Result<ApprovalList, String> {
    let approvals_value = response
        .get("approvals")
        .and_then(Value::as_array)
        .ok_or_else(|| "Harness approval/list 响应缺少待审批列表".to_owned())?;
    if approvals_value.len() > MAX_APPROVALS {
        return Err("Harness approval/list 响应超过展示上限".to_owned());
    }
    let mut approvals = Vec::with_capacity(approvals_value.len());
    for item in approvals_value {
        let approval_id = projection_field(item.get("approvalId").unwrap_or(&Value::Null), 128)
            .ok_or_else(|| "Harness approval/list 审批标识无效".to_owned())?;
        let thread_id = projection_field(item.get("threadId").unwrap_or(&Value::Null), 128)
            .ok_or_else(|| "Harness approval/list 会话标识无效".to_owned())?;
        let tool_name = projection_field(
            item.get("toolName").unwrap_or(&Value::Null),
            MAX_TOOL_NAME_CHARS,
        )
        .ok_or_else(|| "Harness approval/list 工具名称无效".to_owned())?;
        let summary = projection_field(
            item.get("summary").unwrap_or(&Value::Null),
            MAX_SUMMARY_CHARS,
        )
        .unwrap_or_default();
        let deadline = item
            .get("deadline")
            .and_then(|value| {
                value
                    .as_i64()
                    .or_else(|| {
                        value
                            .as_f64()
                            .filter(|f| f.is_finite() && *f >= 0.0)
                            .map(|f| f as i64)
                    })
                    .or_else(|| value.as_u64().map(|u| i64::try_from(u).unwrap_or(i64::MAX)))
            })
            .ok_or_else(|| "Harness approval/list 截止时间无效".to_owned())?;
        let consequential = item
            .get("consequential")
            .and_then(Value::as_bool)
            .ok_or_else(|| "Harness approval/list 审批属性无效".to_owned())?;
        let params_digest = projection_field(
            item.get("paramsDigest").unwrap_or(&Value::Null),
            MAX_PARAMS_DIGEST_CHARS,
        )
        .unwrap_or_default();
        approvals.push(ApprovalRow {
            approval_id,
            thread_id,
            tool_name,
            summary,
            deadline,
            consequential,
            params_digest,
        });
    }
    let truncated = response
        .get("truncated")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let mut thread_counts = Vec::new();
    if let Some(counts) = response.get("threadCounts").and_then(Value::as_object) {
        for (key, value) in counts {
            if let (Some(thread_id), Some(count)) = (
                bounded_text(key, 128).filter(|text| valid_display_text(text, 128, false)),
                value.as_u64().and_then(|count| usize::try_from(count).ok()),
            ) {
                thread_counts.push((thread_id, count));
            }
        }
    }
    Ok(ApprovalList {
        approvals,
        truncated,
        thread_counts,
    })
}

pub(super) fn approval_list_params(thread_id: &str) -> Value {
    serde_json::json!({ "threadId": thread_id })
}

pub(super) fn deadline_label(deadline: i64, now: i64) -> String {
    if deadline <= now {
        return "已过期".to_owned();
    }
    let remaining = deadline - now;
    if remaining < 60 {
        return format!("剩余 {remaining} 秒");
    }
    format!("剩余 {} 分钟", (remaining + 59) / 60)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn valid_approval() -> Value {
        json!({
            "approvalId":"a1",
            "threadId":"t1",
            "itemId":"i1",
            "toolName":"greet_candidate",
            "summary":"向候选人打招呼",
            "deadline":1_900_000_000_i64,
            "consequential":true,
            "paramsDigest":"digest-abc"
        })
    }

    #[test]
    fn parses_valid_list_and_projects_bounded_fields() {
        let response =
            json!({"approvals":[valid_approval()],"truncated":false,"threadCounts":{"t1":1}});
        let list = parse_approval_list(&response).expect("valid list");
        assert_eq!(list.approvals.len(), 1);
        let row = &list.approvals[0];
        assert_eq!(row.approval_id, "a1");
        assert_eq!(row.tool_name, "greet_candidate");
        assert_eq!(row.summary, "向候选人打招呼");
        assert!(row.consequential);
        assert_eq!(row.params_digest, "digest-abc");
        assert!(!list.truncated);
        assert_eq!(list.thread_counts, vec![("t1".to_owned(), 1usize)]);
    }

    #[test]
    fn does_not_project_full_params() {
        let mut approval = valid_approval();
        approval["params"] = json!({"phone":"13800000000","secret":"private"});
        let response = json!({"approvals":[approval]});
        let list = parse_approval_list(&response).expect("valid list");
        let row = &list.approvals[0];
        assert_eq!(row.params_digest, "digest-abc");
        assert!(!format!("{row:?}").contains("13800000000"));
        assert!(!format!("{row:?}").contains("private"));
    }

    #[test]
    fn rejects_missing_or_malformed_fields() {
        assert!(parse_approval_list(&json!({})).is_err());
        assert!(parse_approval_list(&json!({"approvals":"nope"})).is_err());
        let mut approval = valid_approval();
        approval["approvalId"] = json!("");
        assert!(parse_approval_list(&json!({"approvals":[approval]})).is_err());
        let mut approval = valid_approval();
        approval["deadline"] = json!("not-a-number");
        assert!(parse_approval_list(&json!({"approvals":[approval]})).is_err());
        let mut approval = valid_approval();
        approval["consequential"] = json!("yes");
        assert!(parse_approval_list(&json!({"approvals":[approval]})).is_err());
    }

    #[test]
    fn rejects_oversized_list() {
        let approvals: Vec<Value> = (0..=MAX_APPROVALS)
            .map(|index| {
                let mut approval = valid_approval();
                approval["approvalId"] = json!(format!("a{index}"));
                approval
            })
            .collect();
        assert!(parse_approval_list(&json!({"approvals":approvals})).is_err());
    }

    #[test]
    fn optional_fields_default_safely() {
        let approval = json!({
            "approvalId":"a1",
            "threadId":"t1",
            "toolName":"tool",
            "deadline":1_900_000_000_i64,
            "consequential":false
        });
        let list = parse_approval_list(&json!({"approvals":[approval]})).expect("valid list");
        assert!(list.approvals[0].summary.is_empty());
        assert!(list.approvals[0].params_digest.is_empty());
        assert!(!list.truncated);
        assert!(list.thread_counts.is_empty());
    }

    #[test]
    fn deadline_label_is_human_readable() {
        assert_eq!(deadline_label(100, 100), "已过期");
        assert_eq!(deadline_label(90, 100), "已过期");
        assert_eq!(deadline_label(130, 100), "剩余 30 秒");
        assert_eq!(deadline_label(160, 100), "剩余 1 分钟");
        assert_eq!(deadline_label(400, 100), "剩余 5 分钟");
    }

    #[test]
    fn params_builder_targets_thread() {
        assert_eq!(approval_list_params("t1"), json!({"threadId":"t1"}));
    }

    #[test]
    fn accepts_float_deadline_from_kernel_time() {
        let mut approval = valid_approval();
        approval["deadline"] = json!(1_900_000_000.75_f64);
        let list = parse_approval_list(&json!({"approvals": [approval]})).expect("float deadline");
        assert_eq!(list.approvals[0].deadline, 1_900_000_000);
    }

    #[test]
    fn rejects_non_finite_or_negative_deadline() {
        let mut approval = valid_approval();
        approval["deadline"] = json!(-1.5_f64);
        assert!(parse_approval_list(&json!({"approvals": [approval]})).is_err());
        let mut approval = valid_approval();
        approval["deadline"] = Value::Null;
        assert!(parse_approval_list(&json!({"approvals": [approval]})).is_err());
        let mut approval = valid_approval();
        approval["deadline"] = json!("1900000000");
        assert!(parse_approval_list(&json!({"approvals": [approval]})).is_err());
    }
}
