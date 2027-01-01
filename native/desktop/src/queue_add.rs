use serde_json::Value;

use crate::auto_compaction::CompactionOverride;
use crate::{RpcError, valid_display_text};

const MAX_QUEUE_ID_CHARS: usize = 200;
const MAX_CLIENT_MESSAGE_ID_CHARS: usize = 128;

const QUEUE_ADD_UNSUPPORTED: &str = "当前内核不支持排队发送";
const QUEUE_ADD_REJECTED: &str = "排队发送被拒绝，请修改内容后重试";
const QUEUE_ADD_UNCONFIRMED: &str = "排队发送结果未确认，请核对队列后再试，不会自动重试";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct QueueAddition {
    pub(super) id: String,
    pub(super) deduplicated: bool,
}

pub(super) fn queue_add_params(
    thread_id: &str,
    input: &str,
    client_user_message_id: &str,
    skill_ids: &[String],
    auto_compaction: Option<CompactionOverride>,
) -> Value {
    let mut params = serde_json::json!({
        "threadId": thread_id,
        "input": input,
        "clientUserMessageId": client_user_message_id,
    });
    if !skill_ids.is_empty() {
        params["skillIds"] = serde_json::json!(skill_ids);
    }
    if let Some(policy) = auto_compaction {
        params["autoCompaction"] = policy.to_json();
    }
    params
}

pub(super) fn queue_add_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => QUEUE_ADD_UNSUPPORTED,
        Some(-32602 | -32003 | -32004 | -32005) => QUEUE_ADD_REJECTED,
        _ => QUEUE_ADD_UNCONFIRMED,
    }
}

pub(super) fn queue_add_should_refresh(result: &Result<QueueAddition, RpcError>) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => matches!(error.code, Some(-32602 | -32003 | -32004 | -32005)),
    }
}

pub(super) fn parse_queue_add_response(
    response: &Value,
    expected_input: &str,
    expected_client_user_message_id: &str,
) -> Result<QueueAddition, RpcError> {
    let item = response
        .get("queueItem")
        .filter(|value| value.is_object())
        .ok_or_else(|| RpcError::message("Harness queue/add 响应缺少队列项"))?;
    let id = item
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_QUEUE_ID_CHARS, false))
        .ok_or_else(|| RpcError::message("Harness queue/add 响应返回无效队列标识"))?;
    if item.get("kind").and_then(Value::as_str) != Some("followUp") {
        return Err(RpcError::message("Harness queue/add 响应返回非后续消息"));
    }
    let status = item.get("status").and_then(Value::as_str);
    if !matches!(
        status,
        Some("queued" | "delivering" | "delivered" | "paused")
    ) {
        return Err(RpcError::message("Harness queue/add 响应返回无效状态"));
    }
    let input = item
        .get("input")
        .and_then(Value::as_str)
        .ok_or_else(|| RpcError::message("Harness queue/add 响应缺少队列正文"))?;
    if input != expected_input {
        return Err(RpcError::message("Harness queue/add 响应队列正文不匹配"));
    }
    let client_id = item
        .get("clientUserMessageId")
        .and_then(Value::as_str)
        .filter(|value| {
            valid_display_text(value, MAX_CLIENT_MESSAGE_ID_CHARS, false)
                && *value == expected_client_user_message_id
        })
        .ok_or_else(|| RpcError::message("Harness queue/add 响应客户端消息标识不匹配"))?;
    let _ = client_id;
    let deduplicated = item
        .get("deduplicated")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    Ok(QueueAddition {
        id: id.to_owned(),
        deduplicated,
    })
}

pub(super) fn accepts_queue_add(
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

    fn rpc_error(code: Option<i64>) -> RpcError {
        RpcError {
            message: "rpc error with private input".to_owned(),
            code,
            data: None,
        }
    }

    fn response() -> Value {
        json!({
            "queueItem": {
                "id": "queue-1",
                "kind": "followUp",
                "status": "queued",
                "input": "private message",
                "clientUserMessageId": "n1",
                "deduplicated": true
            }
        })
    }

    #[test]
    fn params_carry_only_safe_follow_up_fields() {
        assert_eq!(
            queue_add_params("thread-1", "hello", "n1", &[], None),
            json!({"threadId":"thread-1","input":"hello","clientUserMessageId":"n1"})
        );
        assert_eq!(
            queue_add_params("thread-1", "hello", "n1", &["a".to_owned()], None),
            json!({"threadId":"thread-1","input":"hello","clientUserMessageId":"n1","skillIds":["a"]})
        );
        let policy = CompactionOverride {
            enabled: true,
            trigger_percent: 80,
            keep_recent_tokens: 20000,
        };
        assert_eq!(
            queue_add_params("thread-1", "hello", "n1", &[], Some(policy)),
            json!({"threadId":"thread-1","input":"hello","clientUserMessageId":"n1","autoCompaction":{"enabled":true,"triggerPercent":80,"keepRecentTokens":20000}})
        );
    }

    #[test]
    fn parses_and_discards_queue_input() {
        let addition = parse_queue_add_response(&response(), "private message", "n1")
            .expect("valid queue/add response");
        assert_eq!(addition.id, "queue-1");
        assert!(addition.deduplicated);
        assert!(!format!("{addition:?}").contains("private message"));
    }

    #[test]
    fn rejects_wrong_kind_status_input_or_client_id() {
        let mut cases = Vec::new();
        for (field, value) in [
            ("kind", json!("steering")),
            ("status", json!("cancelled")),
            ("input", json!(1)),
            ("clientUserMessageId", json!("n2")),
        ] {
            let mut item = response();
            item["queueItem"][field] = value;
            cases.push(item);
        }
        for case in cases {
            assert!(parse_queue_add_response(&case, "private message", "n1").is_err());
        }
        let mut mismatched_input = response();
        mismatched_input["queueItem"]["input"] = json!("another private message");
        assert!(parse_queue_add_response(&mismatched_input, "private message", "n1").is_err());
        assert!(parse_queue_add_response(&json!({}), "x", "n1").is_err());
    }

    #[test]
    fn maps_errors_without_echo_and_gates_refresh() {
        for code in [
            Some(-32601),
            Some(-32602),
            Some(-32003),
            Some(-32004),
            Some(-32005),
            None,
        ] {
            let error = rpc_error(code);
            let text = queue_add_error_text(&error);
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
            assert_eq!(
                queue_add_should_refresh(&Err(error)),
                matches!(code, Some(-32602 | -32003 | -32004 | -32005))
            );
        }
        assert!(queue_add_should_refresh(&Ok(QueueAddition {
            id: "queue-1".to_owned(),
            deduplicated: false,
        })));
    }

    #[test]
    fn binds_generation_request_and_thread() {
        assert!(accepts_queue_add(2, 2, 7, 7, "t1", Some("t1")));
        assert!(!accepts_queue_add(1, 2, 7, 7, "t1", Some("t1")));
        assert!(!accepts_queue_add(2, 2, 6, 7, "t1", Some("t1")));
        assert!(!accepts_queue_add(2, 2, 7, 7, "t2", Some("t1")));
    }
}
