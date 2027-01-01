use serde_json::Value;

use crate::valid_display_text;

const MAX_APPROVAL_ID_CHARS: usize = 64;
const MAX_THREAD_ID_CHARS: usize = 128;
const MAX_TOOL_NAME_CHARS: usize = 64;
const MAX_SUMMARY_CHARS: usize = 280;

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ApprovalNotice {
    pub(super) approval_id: String,
    pub(super) thread_id: String,
    pub(super) tool_name: String,
    pub(super) summary: String,
    pub(super) deadline: i64,
    pub(super) consequential: bool,
}

fn projection_field(value: Option<&Value>, max_chars: usize) -> Option<String> {
    value
        .and_then(Value::as_str)
        .filter(|text| !text.is_empty() && text.chars().count() <= max_chars)
        .filter(|text| valid_display_text(text, max_chars, false))
        .map(str::to_owned)
}

fn deadline_seconds(value: Option<&Value>) -> Option<i64> {
    value.and_then(|value| {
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
}

pub(super) fn parse_approval_requested(frame: &Value) -> Option<ApprovalNotice> {
    let params = frame.get("params")?.as_object()?;
    let approval_id = projection_field(params.get("approvalId"), MAX_APPROVAL_ID_CHARS)?;
    let thread_id = projection_field(params.get("threadId"), MAX_THREAD_ID_CHARS)?;
    let tool_name = projection_field(params.get("toolName"), MAX_TOOL_NAME_CHARS)?;
    let summary = projection_field(params.get("summary"), MAX_SUMMARY_CHARS)?;
    let deadline = deadline_seconds(params.get("deadline"))?;
    let consequential = params.get("consequential").and_then(Value::as_bool)?;
    Some(ApprovalNotice {
        approval_id,
        thread_id,
        tool_name,
        summary,
        deadline,
        consequential,
    })
}

pub(super) fn parse_approval_decided(frame: &Value) -> Option<String> {
    let params = frame.get("params")?.as_object()?;
    projection_field(
        params
            .get("approval")
            .and_then(Value::as_object)?
            .get("approvalId"),
        MAX_APPROVAL_ID_CHARS,
    )
}

pub(super) fn notice_text(notice: &ApprovalNotice) -> (String, String) {
    let title = if notice.consequential {
        "重要操作等待批准".to_owned()
    } else {
        "操作等待批准".to_owned()
    };
    let body = format!("{}：{}", notice.tool_name, notice.summary);
    (title, body)
}

#[derive(Debug, Default)]
pub(super) struct ApprovalNoticeBook {
    notified: std::collections::HashSet<String>,
    key_to_thread: std::collections::HashMap<String, String>,
}

impl ApprovalNoticeBook {
    pub(super) fn should_notify(&mut self, approval_id: &str, thread_id: &str) -> bool {
        if self.notified.contains(approval_id) {
            return false;
        }
        self.notified.insert(approval_id.to_owned());
        self.key_to_thread
            .insert(approval_id.to_owned(), thread_id.to_owned());
        true
    }

    pub(super) fn decide(&mut self, approval_id: &str) {
        self.notified.remove(approval_id);
        self.key_to_thread.remove(approval_id);
    }

    pub(super) fn clear(&mut self) {
        self.notified.clear();
        self.key_to_thread.clear();
    }

    pub(super) fn thread_for(&self, approval_id: &str) -> Option<&str> {
        self.key_to_thread.get(approval_id).map(String::as_str)
    }

    pub(super) fn is_empty(&self) -> bool {
        self.notified.is_empty()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn requested_frame() -> Value {
        json!({
            "jsonrpc": "2.0",
            "method": "approval/requested",
            "params": {
                "approvalId": "a1",
                "threadId": "t1",
                "itemId": "i1",
                "toolName": "greet_candidate",
                "summary": "需要你批准后才会执行：greet_candidate",
                "params": {"phone": "13800000000"},
                "consequential": true,
                "deadline": 1_900_000_000.75
            }
        })
    }

    #[test]
    fn parses_requested_with_bounded_projection_and_float_deadline() {
        let notice = parse_approval_requested(&requested_frame()).expect("valid notice");
        assert_eq!(notice.approval_id, "a1");
        assert_eq!(notice.thread_id, "t1");
        assert_eq!(notice.tool_name, "greet_candidate");
        assert_eq!(notice.summary, "需要你批准后才会执行：greet_candidate");
        assert_eq!(notice.deadline, 1_900_000_000);
        assert!(notice.consequential);
    }

    #[test]
    fn does_not_project_full_params() {
        let notice = parse_approval_requested(&requested_frame()).expect("valid notice");
        let dumped = format!("{notice:?}");
        assert!(!dumped.contains("13800000000"));
        assert!(!dumped.contains("phone"));
    }

    #[test]
    fn rejects_malformed_requested_frames() {
        assert!(parse_approval_requested(&json!({})).is_none());
        let mut frame = requested_frame();
        frame["params"]["approvalId"] = json!("");
        assert!(parse_approval_requested(&frame).is_none());
        let mut frame = requested_frame();
        frame["params"]["toolName"] = json!("x".repeat(MAX_TOOL_NAME_CHARS + 1));
        assert!(parse_approval_requested(&frame).is_none());
        let mut frame = requested_frame();
        frame["params"]["deadline"] = json!(-1.5);
        assert!(parse_approval_requested(&frame).is_none());
        let mut frame = requested_frame();
        frame["params"]["consequential"] = json!("yes");
        assert!(parse_approval_requested(&frame).is_none());
    }

    #[test]
    fn parses_decided_nested_approval_id() {
        let frame = json!({
            "jsonrpc": "2.0",
            "method": "approval/decided",
            "params": {
                "threadId": "t1",
                "itemId": "i1",
                "approval": {"approvalId": "a1", "decision": "approved"},
                "executionState": "completed"
            }
        });
        assert_eq!(parse_approval_decided(&frame).as_deref(), Some("a1"));
    }

    #[test]
    fn rejects_malformed_decided_frames() {
        assert!(parse_approval_decided(&json!({})).is_none());
        let frame = json!({"params": {"approval": {}}});
        assert!(parse_approval_decided(&frame).is_none());
        let frame = json!({"params": {"approvalId": "a1"}});
        assert!(parse_approval_decided(&frame).is_none());
    }

    #[test]
    fn notice_text_distinguishes_consequential() {
        let mut notice = parse_approval_requested(&requested_frame()).expect("valid notice");
        let (title, body) = notice_text(&notice);
        assert_eq!(title, "重要操作等待批准");
        assert!(body.contains("greet_candidate"));
        notice.consequential = false;
        let (title, _) = notice_text(&notice);
        assert_eq!(title, "操作等待批准");
    }

    #[test]
    fn book_deduplicates_and_tracks_threads() {
        let mut book = ApprovalNoticeBook::default();
        assert!(book.should_notify("a1", "t1"));
        assert!(!book.should_notify("a1", "t1"));
        assert!(book.should_notify("a2", "t2"));
        assert_eq!(book.thread_for("a1"), Some("t1"));
        assert_eq!(book.thread_for("a2"), Some("t2"));
        assert_eq!(book.thread_for("a3"), None);
    }

    #[test]
    fn book_decide_removes_and_clear_empties() {
        let mut book = ApprovalNoticeBook::default();
        book.should_notify("a1", "t1");
        book.should_notify("a2", "t2");
        book.decide("a1");
        assert_eq!(book.thread_for("a1"), None);
        assert!(book.should_notify("a1", "t1"));
        book.clear();
        assert_eq!(book.thread_for("a1"), None);
        assert!(book.should_notify("a3", "t3"));
    }
}
