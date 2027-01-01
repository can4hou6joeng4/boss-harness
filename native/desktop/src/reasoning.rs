use serde_json::Value;

use crate::RpcError;

const MAX_ID_CHARS: usize = 200;
const MAX_LABEL_CHARS: usize = 200;
const MAX_EFFORTS: usize = 64;

pub(super) const REASONING_READ_FAILED: &str = "会话推理设置读取失败";
pub(super) const REASONING_READ_INVALID: &str = "会话推理设置回执无法识别";
pub(super) const REASONING_UNSUPPORTED: &str = "当前内核不支持设置会话推理档位";
pub(super) const REASONING_EFFORT_UNSUPPORTED: &str = "当前模型未声明支持该推理档位";
pub(super) const REASONING_REJECTED: &str = "保存推理档位被拒绝，请刷新后重试";
pub(super) const REASONING_UNCONFIRMED: &str =
    "推理档位保存结果未确认，请刷新核对后再试，不会自动重试";
pub(super) const REASONING_BUSY: &str = "请求未能发出，请稍后重试";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ReasoningSettings {
    pub(super) thread_id: String,
    pub(super) model: String,
    pub(super) effort: Option<String>,
    pub(super) configured_effort: Option<String>,
    pub(super) supported: bool,
    pub(super) summary_active: bool,
    pub(super) available_efforts: Vec<String>,
    pub(super) capability_source: String,
    pub(super) capability_is_estimate: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ReasoningReceipt {
    pub(super) thread_id: String,
}

pub(super) fn reasoning_read_params(thread_id: &str) -> Value {
    serde_json::json!({"threadId": thread_id})
}

pub(super) fn reasoning_set_params(thread_id: &str, effort: Option<&str>) -> Value {
    serde_json::json!({"threadId": thread_id, "effort": effort})
}

fn bounded_label(value: &str) -> bool {
    let length = value.chars().count();
    length > 0 && length <= MAX_LABEL_CHARS && !value.chars().any(char::is_control)
}

fn optional_effort(
    object: &serde_json::Map<String, Value>,
    field: &str,
) -> Result<Option<String>, String> {
    match object.get(field) {
        None | Some(Value::Null) => Ok(None),
        Some(value) => value
            .as_str()
            .filter(|value| bounded_label(value))
            .map(|value| Some(value.to_owned()))
            .ok_or_else(|| REASONING_READ_INVALID.to_owned()),
    }
}

pub(super) fn parse_reasoning_read(
    response: &Value,
    expected_thread_id: &str,
) -> Result<ReasoningSettings, String> {
    let invalid = || REASONING_READ_INVALID.to_owned();
    let object = response.as_object().ok_or_else(invalid)?;
    let thread_id = object
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| value.chars().count() <= MAX_ID_CHARS && *value == expected_thread_id)
        .ok_or_else(invalid)?;
    let model = object
        .get("model")
        .and_then(Value::as_str)
        .filter(|value| bounded_label(value))
        .ok_or_else(invalid)?;
    let effort = optional_effort(object, "effort")?;
    let configured_effort = optional_effort(object, "configuredEffort")?;
    let supported = object
        .get("supported")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    let summary_active = object
        .get("summaryActive")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    let available = object
        .get("availableEfforts")
        .and_then(Value::as_array)
        .ok_or_else(invalid)?;
    if available.len() > MAX_EFFORTS {
        return Err(invalid());
    }
    let mut available_efforts = Vec::with_capacity(available.len());
    for value in available {
        let effort = value
            .as_str()
            .filter(|value| bounded_label(value))
            .ok_or_else(invalid)?;
        if available_efforts.iter().any(|existing| existing == effort) {
            return Err(invalid());
        }
        available_efforts.push(effort.to_owned());
    }
    let capability_source = object
        .get("capabilitySource")
        .and_then(Value::as_str)
        .filter(|value| bounded_label(value))
        .ok_or_else(invalid)?;
    let capability_is_estimate = object
        .get("capabilityIsEstimate")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    Ok(ReasoningSettings {
        thread_id: thread_id.to_owned(),
        model: model.to_owned(),
        effort,
        configured_effort,
        supported,
        summary_active,
        available_efforts,
        capability_source: capability_source.to_owned(),
        capability_is_estimate,
    })
}

pub(super) fn parse_reasoning_set_response(
    response: &Value,
    expected_thread_id: &str,
    expected_effort: Option<&str>,
) -> Result<ReasoningReceipt, String> {
    let invalid = || "会话推理档位回执无法识别".to_owned();
    let thread = response
        .get("thread")
        .and_then(Value::as_object)
        .ok_or_else(invalid)?;
    let thread_id = thread
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_thread_id)
        .ok_or_else(invalid)?;
    let effort = match thread.get("reasoningEffort") {
        None | Some(Value::Null) => None,
        Some(Value::String(value)) => Some(value.as_str()),
        Some(_) => return Err(invalid()),
    };
    if effort != expected_effort {
        return Err(invalid());
    }
    Ok(ReasoningReceipt {
        thread_id: thread_id.to_owned(),
    })
}

pub(super) fn reasoning_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => REASONING_UNSUPPORTED,
        Some(-32012) => REASONING_EFFORT_UNSUPPORTED,
        Some(-32602 | -32003 | -32004) => REASONING_REJECTED,
        _ => REASONING_UNCONFIRMED,
    }
}

pub(super) fn reasoning_should_refresh(result: &Result<ReasoningReceipt, RpcError>) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => matches!(error.code, Some(-32602 | -32003 | -32004 | -32012)),
    }
}

pub(super) fn reasoning_should_reload(result: &Result<ReasoningReceipt, RpcError>) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => matches!(error.code, Some(-32012)),
    }
}

pub(super) fn accepts_reasoning(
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

    fn read_response() -> Value {
        json!({
            "threadId": "thread-1",
            "model": "gpt-5",
            "effort": "high",
            "configuredEffort": "medium",
            "supported": true,
            "summaryActive": false,
            "availableEfforts": ["low", "medium", "high"],
            "capabilitySource": "catalog",
            "capabilityIsEstimate": false
        })
    }

    #[test]
    fn params_carry_only_safe_fields() {
        assert_eq!(
            reasoning_read_params("thread-1"),
            json!({"threadId": "thread-1"})
        );
        assert_eq!(
            reasoning_set_params("thread-1", Some("high")),
            json!({"threadId": "thread-1", "effort": "high"})
        );
        assert_eq!(
            reasoning_set_params("thread-1", None),
            json!({"threadId": "thread-1", "effort": null})
        );
    }

    #[test]
    fn parses_valid_read_response() {
        let settings = parse_reasoning_read(&read_response(), "thread-1").expect("valid read");
        assert_eq!(settings.effort.as_deref(), Some("high"));
        assert_eq!(settings.available_efforts, vec!["low", "medium", "high"]);
        let mut default = read_response();
        default["effort"] = json!(null);
        default["configuredEffort"] = json!(null);
        let settings = parse_reasoning_read(&default, "thread-1").expect("default effort");
        assert_eq!(settings.effort, None);
        assert_eq!(settings.configured_effort, None);
    }

    #[test]
    fn rejects_malformed_read_responses_as_a_whole() {
        let mut cases = Vec::new();
        for (field, value) in [
            ("threadId", json!("thread-2")),
            ("model", json!(1)),
            ("effort", json!(2)),
            ("configuredEffort", json!(["high"])),
            ("supported", json!("true")),
            ("summaryActive", json!(1)),
            ("availableEfforts", json!("high")),
            ("availableEfforts", json!(["high", "high"])),
            ("capabilitySource", json!(null)),
            ("capabilityIsEstimate", json!("false")),
        ] {
            let mut item = read_response();
            item[field] = value;
            cases.push(item);
        }
        for case in cases {
            assert!(parse_reasoning_read(&case, "thread-1").is_err());
        }
        assert!(parse_reasoning_read(&json!({}), "thread-1").is_err());
        let mut too_long = read_response();
        too_long["availableEfforts"] = json!(vec!["x".repeat(201)]);
        assert!(parse_reasoning_read(&too_long, "thread-1").is_err());
        let mut control = read_response();
        control["model"] = json!("gpt\n5");
        assert!(parse_reasoning_read(&control, "thread-1").is_err());
    }

    #[test]
    fn set_response_must_match_thread_and_effort() {
        let response = json!({"thread": {"id": "thread-1", "reasoningEffort": "high"}});
        let receipt =
            parse_reasoning_set_response(&response, "thread-1", Some("high")).expect("valid set");
        assert_eq!(receipt.thread_id, "thread-1");
        assert!(parse_reasoning_set_response(&response, "thread-1", None).is_err());
        assert!(parse_reasoning_set_response(&response, "thread-2", Some("high")).is_err());
        assert!(parse_reasoning_set_response(&json!({}), "thread-1", Some("high")).is_err());
        let cleared = json!({"thread": {"id": "thread-1", "reasoningEffort": null}});
        assert!(parse_reasoning_set_response(&cleared, "thread-1", None).is_ok());
        let wrong_type = json!({"thread": {"id": "thread-1", "reasoningEffort": 1}});
        assert!(parse_reasoning_set_response(&wrong_type, "thread-1", Some("1")).is_err());
    }

    #[test]
    fn maps_errors_to_fixed_text_and_gates_refresh() {
        let error = |code: Option<i64>| RpcError {
            message: "rpc error with private effort".to_owned(),
            code,
            data: None,
        };
        assert_eq!(
            reasoning_error_text(&error(Some(-32601))),
            REASONING_UNSUPPORTED
        );
        assert_eq!(
            reasoning_error_text(&error(Some(-32012))),
            REASONING_EFFORT_UNSUPPORTED
        );
        assert_eq!(
            reasoning_error_text(&error(Some(-32602))),
            REASONING_REJECTED
        );
        assert_eq!(reasoning_error_text(&error(None)), REASONING_UNCONFIRMED);
        for code in [Some(-32601), Some(-32012), Some(-32602), Some(-32004), None] {
            let text = reasoning_error_text(&error(code));
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
            assert_eq!(
                reasoning_should_refresh(&Err(error(code))),
                matches!(code, Some(-32602 | -32003 | -32004 | -32012))
            );
            assert_eq!(
                reasoning_should_reload(&Err(error(code))),
                code == Some(-32012)
            );
        }
        assert!(reasoning_should_refresh(&Ok(ReasoningReceipt {
            thread_id: "thread-1".to_owned(),
        })));
    }

    #[test]
    fn binds_generation_request_and_thread() {
        assert!(accepts_reasoning(2, 2, 7, 7, "t1", Some("t1")));
        assert!(!accepts_reasoning(1, 2, 7, 7, "t1", Some("t1")));
        assert!(!accepts_reasoning(2, 2, 6, 7, "t1", Some("t1")));
        assert!(!accepts_reasoning(2, 2, 7, 7, "t2", Some("t1")));
        assert!(!accepts_reasoning(2, 2, 7, 7, "t1", None));
    }
}
