use serde_json::Value;

use crate::valid_display_text;

const MAX_QUEUE_ITEMS: usize = 200;
const MAX_QUEUE_INPUT_CHARS: usize = 600;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum QueueKind {
    Steering,
    FollowUp,
}

impl QueueKind {
    pub(super) fn label(self) -> &'static str {
        match self {
            Self::Steering => "转向",
            Self::FollowUp => "后续",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum QueueStatus {
    Queued,
    Delivering,
    Delivered,
    Paused,
    Cancelled,
}

impl QueueStatus {
    pub(super) fn label(self) -> &'static str {
        match self {
            Self::Queued => "排队中",
            Self::Delivering => "投递中",
            Self::Delivered => "已投递",
            Self::Paused => "已暂停",
            Self::Cancelled => "已撤回",
        }
    }

    fn is_active(self) -> bool {
        matches!(self, Self::Queued | Self::Delivering | Self::Paused)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueItem {
    pub(super) id: String,
    pub(super) kind: QueueKind,
    pub(super) status: QueueStatus,
    pub(super) input: String,
    pub(super) input_truncated: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueCounts {
    pub(super) queued: usize,
    pub(super) delivering: usize,
    pub(super) paused: usize,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueSnapshot {
    pub(super) items: Vec<QueueItem>,
    pub(super) total_items: usize,
    pub(super) active_items: usize,
    pub(super) counts: QueueCounts,
    pub(super) truncated: bool,
}

pub(super) fn safe_queue_text_with_limit(value: &str, max_chars: usize) -> String {
    value
        .chars()
        .filter(|character| {
            *character == '\n'
                || *character == '\t'
                || (!character.is_control()
                    && !matches!(
                        *character,
                        '\u{061c}' | '\u{200e}' | '\u{200f}'
                            | '\u{202a}'..='\u{202e}'
                            | '\u{2066}'..='\u{206f}'
                    ))
        })
        .take(max_chars)
        .collect()
}

fn safe_queue_text(value: &str) -> String {
    safe_queue_text_with_limit(value, MAX_QUEUE_INPUT_CHARS)
}

pub(super) fn parse_queue_snapshot(response: &Value) -> Result<QueueSnapshot, String> {
    let rows = response
        .get("items")
        .and_then(Value::as_array)
        .ok_or_else(|| "Harness queue/list 响应缺少队列条目".to_owned())?;
    if rows.len() > MAX_QUEUE_ITEMS {
        return Err("Harness queue/list 响应超过展示上限".into());
    }
    let mut ids = std::collections::HashSet::new();
    let mut items = Vec::with_capacity(rows.len());
    let mut active_items = 0_usize;
    let mut derived_counts = QueueCounts {
        queued: 0,
        delivering: 0,
        paused: 0,
    };
    for row in rows {
        let id = row
            .get("id")
            .and_then(Value::as_str)
            .filter(|value| valid_display_text(value, 200, false))
            .ok_or_else(|| "Harness queue/list 返回无效队列标识".to_owned())?;
        if !ids.insert(id.to_owned()) {
            return Err("Harness queue/list 返回重复队列标识".into());
        }
        let kind = match row.get("kind").and_then(Value::as_str) {
            Some("steering") => QueueKind::Steering,
            Some("followUp") => QueueKind::FollowUp,
            _ => return Err("Harness queue/list 返回未知队列类型".into()),
        };
        let status = match row.get("status").and_then(Value::as_str) {
            Some("queued") => QueueStatus::Queued,
            Some("delivering") => QueueStatus::Delivering,
            Some("delivered") => QueueStatus::Delivered,
            Some("paused") => QueueStatus::Paused,
            Some("cancelled") => QueueStatus::Cancelled,
            _ => return Err("Harness queue/list 返回未知队列状态".into()),
        };
        let input = row
            .get("input")
            .and_then(Value::as_str)
            .ok_or_else(|| "Harness queue/list 返回无效队列正文".to_owned())?;
        let raw_truncated = row.get("inputTruncated");
        let input_truncated = match raw_truncated {
            None => false,
            Some(Value::Bool(value)) => *value,
            Some(_) => return Err("Harness queue/list 返回无效截断标记".into()),
        } || input.chars().count() > MAX_QUEUE_INPUT_CHARS;
        let safe_input = safe_queue_text(input);
        let input_truncated = input_truncated || input.chars().count() > MAX_QUEUE_INPUT_CHARS;
        if status.is_active() {
            active_items = active_items.saturating_add(1);
        }
        match status {
            QueueStatus::Queued => derived_counts.queued = derived_counts.queued.saturating_add(1),
            QueueStatus::Delivering => {
                derived_counts.delivering = derived_counts.delivering.saturating_add(1)
            }
            QueueStatus::Paused => derived_counts.paused = derived_counts.paused.saturating_add(1),
            QueueStatus::Delivered | QueueStatus::Cancelled => {}
        }
        items.push(QueueItem {
            id: id.to_owned(),
            kind,
            status,
            input: safe_input,
            input_truncated,
        });
    }
    let total_items = optional_count(response, "totalItems")?.unwrap_or(items.len());
    if total_items < items.len() {
        return Err("Harness queue/list 总数小于已返回条目".into());
    }
    let active_items = optional_count(response, "activeItems")?.unwrap_or(active_items);
    if active_items > total_items {
        return Err("Harness queue/list 活动总数超出队列总数".into());
    }
    let counts = match response.get("counts") {
        None => derived_counts,
        Some(value) => {
            let counts = value
                .as_object()
                .ok_or_else(|| "Harness queue/list 返回无效状态计数".to_owned())?;
            let queued = count_field(counts, "queued")?;
            let delivering = count_field(counts, "delivering")?;
            let paused = count_field(counts, "paused")?;
            if active_count_sum(&QueueCounts {
                queued,
                delivering,
                paused,
            }) != Some(active_items)
            {
                return Err("Harness queue/list 活动计数与分类计数不一致".into());
            }
            QueueCounts {
                queued,
                delivering,
                paused,
            }
        }
    };
    if active_count_sum(&counts) != Some(active_items) {
        return Err("Harness queue/list 活动计数与分类计数不一致".into());
    }
    let truncated = match response.get("truncated") {
        None => items.len() < total_items,
        Some(Value::Bool(value)) => *value,
        Some(_) => return Err("Harness queue/list 返回无效截断标记".into()),
    };
    if truncated != (items.len() < total_items) {
        return Err("Harness queue/list 截断标记与总数不一致".into());
    }
    Ok(QueueSnapshot {
        items,
        total_items,
        active_items,
        counts,
        truncated,
    })
}

fn count_field(counts: &serde_json::Map<String, Value>, key: &str) -> Result<usize, String> {
    let value = counts
        .get(key)
        .and_then(Value::as_u64)
        .ok_or_else(|| "Harness queue/list 返回无效状态计数".to_owned())?;
    usize::try_from(value).map_err(|_| "Harness queue/list 状态计数超出范围".to_owned())
}

fn optional_count(response: &Value, key: &str) -> Result<Option<usize>, String> {
    match response.get(key) {
        None => Ok(None),
        Some(value) => {
            let count = value
                .as_u64()
                .ok_or_else(|| "Harness queue/list 返回无效队列计数".to_owned())?;
            usize::try_from(count)
                .map(Some)
                .map_err(|_| "Harness queue/list 返回无效队列计数".to_owned())
        }
    }
}

fn active_count_sum(counts: &QueueCounts) -> Option<usize> {
    counts
        .queued
        .checked_add(counts.delivering)?
        .checked_add(counts.paused)
}

pub(super) fn parse_queue_updated_notification(frame: &Value) -> Option<String> {
    if frame.get("jsonrpc").and_then(Value::as_str) != Some("2.0")
        || frame.get("id").is_some()
        || frame.get("method").and_then(Value::as_str) != Some("queue/updated")
    {
        return None;
    }
    let params = frame.get("params").and_then(Value::as_object)?;
    let thread_id = params
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, 200, false))?;
    let queue_id = params
        .get("queueId")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, 200, false))?;
    let _ = queue_id;
    Some(thread_id.to_owned())
}

pub(super) fn accepts_queue_event(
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

    fn queue_response(items: Value) -> Value {
        json!({"items":items})
    }

    fn queue_item(id: &str, status: &str, input: &str) -> Value {
        json!({"id":id,"kind":"followUp","status":status,"input":input})
    }

    #[test]
    fn queue_snapshot_projects_counts_and_filters_bidi_controls() {
        let response = queue_response(json!([
            queue_item("q1", "queued", "hello\u{061c}\u{200e}\u{200f}\u{206a}world"),
            queue_item("q2", "delivering", "delivery"),
            queue_item("q3", "paused", "pause"),
            queue_item("q4", "delivered", "done"),
            queue_item("q5", "cancelled", "cancelled")
        ]));
        let snapshot = parse_queue_snapshot(&response).expect("queue snapshot");
        assert_eq!(snapshot.active_items, 3);
        assert_eq!(active_count_sum(&snapshot.counts), Some(3));
        assert_eq!(snapshot.items[0].input, "helloworld");
        assert!(!snapshot.items[0].input_truncated);
    }

    #[test]
    fn queue_snapshot_rejects_bad_counts_and_overflow_without_panicking() {
        for key in ["totalItems", "activeItems"] {
            let mut response = queue_response(json!([]));
            response[key] = json!("bad");
            assert!(parse_queue_snapshot(&response).is_err());
        }
        let response = json!({
            "items":[], "activeItems":u64::MAX, "totalItems":u64::MAX,
            "counts":{"queued":u64::MAX,"delivering":1,"paused":0}
        });
        assert!(parse_queue_snapshot(&response).is_err());
    }

    #[test]
    fn queue_snapshot_rejects_malformed_rows_and_inconsistent_truncation() {
        let duplicate = queue_response(json!([
            queue_item("q1", "queued", "one"),
            queue_item("q1", "paused", "two")
        ]));
        assert!(parse_queue_snapshot(&duplicate).is_err());
        let malformed = json!({"items":[{"id":"q1","kind":"other","status":"queued","input":"x"}]});
        assert!(parse_queue_snapshot(&malformed).is_err());
        let inconsistent = json!({"items":[],"totalItems":1,"truncated":false});
        assert!(parse_queue_snapshot(&inconsistent).is_err());
    }

    #[test]
    fn queue_updated_requires_well_formed_notification_and_matches_watcher() {
        let valid = json!({"jsonrpc":"2.0","method":"queue/updated","params":{"threadId":"thread-1","queueId":"queue-1"}});
        assert_eq!(
            parse_queue_updated_notification(&valid).as_deref(),
            Some("thread-1")
        );
        let malformed =
            json!({"jsonrpc":"2.0","method":"queue/updated","params":{"threadId":"thread-1"}});
        assert!(parse_queue_updated_notification(&malformed).is_none());
        assert!(accepts_queue_event(
            2,
            2,
            8,
            8,
            "thread-1",
            Some("thread-1")
        ));
        assert!(!accepts_queue_event(
            1,
            2,
            8,
            8,
            "thread-1",
            Some("thread-1")
        ));
        assert!(!accepts_queue_event(
            2,
            2,
            7,
            8,
            "thread-1",
            Some("thread-1")
        ));
        assert!(!accepts_queue_event(2, 2, 8, 8, "thread-1", None));
    }
}
