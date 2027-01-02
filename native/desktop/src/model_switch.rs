use serde_json::Value;

use crate::RpcError;

const MAX_ID_CHARS: usize = 200;
const MAX_PROVIDER_CHARS: usize = 100;
const MAX_SOURCE_CHARS: usize = 100;
const MAX_MODELS: usize = 200;
const MAX_EFFORTS: usize = 16;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

pub(super) const MODEL_READ_FAILED: &str = "模型线路读取失败";
pub(super) const MODEL_LIST_INVALID: &str = "模型目录无法识别";
pub(super) const MODEL_INVALID: &str = "模型线路回执无法识别";
pub(super) const THREAD_MODEL_INVALID: &str = "Harness thread/read 返回无效会话模型线路";
pub(super) const MODEL_UNSUPPORTED: &str = "当前内核不支持切换会话模型线路";
pub(super) const MODEL_UNAVAILABLE: &str = "该模型线路当前不可用";
pub(super) const MODEL_QUEUE_PENDING: &str = "会话仍有排队消息，请先处理队列再切换模型线路";
pub(super) const MODEL_REJECTED: &str = "切换模型线路被拒绝，请刷新后重试";
pub(super) const MODEL_UNCONFIRMED: &str = "切换模型线路结果未确认，请刷新核对后再试，不会自动重试";
pub(super) const MODEL_BUSY: &str = "请求未能发出，请稍后重试";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ModelCapabilities {
    pub(super) context_window: u64,
    pub(super) max_output_tokens: u64,
    pub(super) capability_source: String,
    pub(super) capacity_is_estimate: bool,
    pub(super) reasoning_efforts: Option<Vec<String>>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ModelDescriptor {
    pub(super) id: String,
    pub(super) provider: String,
    pub(super) configured: bool,
    pub(super) available: bool,
    pub(super) capabilities: Option<ModelCapabilities>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ModelCatalog {
    pub(super) models: Vec<ModelDescriptor>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ModelSwitchReceipt {
    pub(super) thread_id: String,
    pub(super) provider: String,
    pub(super) model: String,
}

pub(super) fn model_list_params() -> Value {
    serde_json::json!({})
}

pub(super) fn thread_model_set_params(thread_id: &str, provider: &str, model: &str) -> Value {
    serde_json::json!({"threadId": thread_id, "provider": provider, "model": model})
}

pub(super) fn thread_model_set_params_valid(thread_id: &str, provider: &str, model: &str) -> bool {
    bounded_label(thread_id, MAX_ID_CHARS) && valid_provider(provider) && valid_model_id(model)
}

pub(super) fn valid_provider(value: &str) -> bool {
    let mut chars = value.chars();
    let Some(first) = chars.next() else {
        return false;
    };
    first.is_ascii_alphabetic()
        && chars
            .all(|character| character.is_ascii_alphanumeric() || matches!(character, '_' | '-'))
        && value.len() <= 64
}

pub(super) fn valid_model_id(value: &str) -> bool {
    let length = value.chars().count();
    length > 0 && length <= MAX_ID_CHARS && !value.chars().any(char::is_whitespace)
}

fn bounded_label(value: &str, limit: usize) -> bool {
    let length = value.chars().count();
    length > 0 && length <= limit && !value.chars().any(char::is_control)
}

fn safe_uint(value: &Value) -> Option<u64> {
    value.as_u64().filter(|number| *number <= MAX_SAFE_INTEGER)
}

fn parse_capabilities(value: &Value) -> Result<Option<ModelCapabilities>, String> {
    let invalid = || MODEL_LIST_INVALID.to_owned();
    if value.is_null() {
        return Ok(None);
    }
    let object = value.as_object().ok_or_else(invalid)?;
    let context_window = object
        .get("contextWindow")
        .and_then(safe_uint)
        .ok_or_else(invalid)?;
    let max_output_tokens = object
        .get("maxOutputTokens")
        .and_then(safe_uint)
        .ok_or_else(invalid)?;
    let capability_source = object
        .get("capabilitySource")
        .and_then(Value::as_str)
        .filter(|value| bounded_label(value, MAX_SOURCE_CHARS))
        .ok_or_else(invalid)?;
    let capacity_is_estimate = object
        .get("capacityIsEstimate")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    let reasoning_efforts = match object.get("reasoningEfforts") {
        None => None,
        Some(value) => {
            let list = value.as_array().ok_or_else(invalid)?;
            if list.len() > MAX_EFFORTS {
                return Err(invalid());
            }
            let mut efforts = Vec::with_capacity(list.len());
            for effort in list {
                let effort = effort
                    .as_str()
                    .filter(|value| bounded_label(value, MAX_ID_CHARS))
                    .ok_or_else(invalid)?;
                efforts.push(effort.to_owned());
            }
            Some(efforts)
        }
    };
    Ok(Some(ModelCapabilities {
        context_window,
        max_output_tokens,
        capability_source: capability_source.to_owned(),
        capacity_is_estimate,
        reasoning_efforts,
    }))
}

fn parse_descriptor(value: &Value) -> Result<ModelDescriptor, String> {
    let invalid = || MODEL_LIST_INVALID.to_owned();
    let object = value.as_object().ok_or_else(invalid)?;
    let id = object
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| bounded_label(value, MAX_ID_CHARS) && valid_model_id(value))
        .ok_or_else(invalid)?;
    let provider = object
        .get("provider")
        .and_then(Value::as_str)
        .filter(|value| bounded_label(value, MAX_PROVIDER_CHARS) && valid_provider(value))
        .ok_or_else(invalid)?;
    let configured = object
        .get("configured")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    let available = object
        .get("available")
        .and_then(Value::as_bool)
        .ok_or_else(invalid)?;
    let capabilities = match object.get("capabilities") {
        None => None,
        Some(value) => parse_capabilities(value)?,
    };
    Ok(ModelDescriptor {
        id: id.to_owned(),
        provider: provider.to_owned(),
        configured,
        available,
        capabilities,
    })
}

pub(super) fn parse_model_list(response: &Value) -> Result<ModelCatalog, String> {
    let invalid = || MODEL_LIST_INVALID.to_owned();
    let object = response.as_object().ok_or_else(invalid)?;
    if object.get("source").and_then(Value::as_str) != Some("local-config") {
        return Err(invalid());
    }
    let models = object
        .get("models")
        .and_then(Value::as_array)
        .ok_or_else(invalid)?;
    if models.len() > MAX_MODELS {
        return Err(invalid());
    }
    let mut parsed: Vec<ModelDescriptor> = Vec::with_capacity(models.len());
    for value in models {
        let descriptor = parse_descriptor(value)?;
        if parsed.iter().any(|existing| {
            existing.provider == descriptor.provider && existing.id == descriptor.id
        }) {
            return Err(invalid());
        }
        parsed.push(descriptor);
    }
    Ok(ModelCatalog { models: parsed })
}

pub(super) fn parse_current_thread_model(
    response: &Value,
    expected_thread_id: &str,
) -> Result<(Option<String>, Option<String>), String> {
    let invalid = || THREAD_MODEL_INVALID.to_owned();
    let thread = response
        .get("thread")
        .and_then(Value::as_object)
        .ok_or_else(invalid)?;
    let id = thread
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_thread_id)
        .ok_or_else(invalid)?;
    let _ = id;
    let provider = match thread.get("provider") {
        None | Some(Value::Null) => None,
        Some(Value::String(value))
            if bounded_label(value, MAX_PROVIDER_CHARS) && valid_provider(value) =>
        {
            Some(value.clone())
        }
        Some(_) => return Err(invalid()),
    };
    let model = match thread.get("model") {
        None | Some(Value::Null) => None,
        Some(Value::String(value))
            if bounded_label(value, MAX_ID_CHARS) && valid_model_id(value) =>
        {
            Some(value.clone())
        }
        Some(_) => return Err(invalid()),
    };
    Ok((provider, model))
}

pub(super) fn parse_thread_model_set_response(
    response: &Value,
    expected_thread_id: &str,
    expected_provider: &str,
    expected_model: &str,
) -> Result<ModelSwitchReceipt, String> {
    let invalid = || MODEL_INVALID.to_owned();
    let thread = response
        .get("thread")
        .and_then(Value::as_object)
        .ok_or_else(invalid)?;
    let id = thread
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_thread_id)
        .ok_or_else(invalid)?;
    let provider = thread
        .get("provider")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_provider)
        .ok_or_else(invalid)?;
    let model = thread
        .get("model")
        .and_then(Value::as_str)
        .filter(|value| *value == expected_model)
        .ok_or_else(invalid)?;
    match thread.get("reasoningEffort") {
        None | Some(Value::Null) => {}
        Some(Value::String(value)) if bounded_label(value, MAX_ID_CHARS) => {}
        Some(_) => return Err(invalid()),
    }
    Ok(ModelSwitchReceipt {
        thread_id: id.to_owned(),
        provider: provider.to_owned(),
        model: model.to_owned(),
    })
}

fn data_code(error: &RpcError) -> Option<&str> {
    error
        .data
        .as_ref()
        .and_then(|data| data.get("code"))
        .and_then(Value::as_str)
}

fn model_unavailable(error: &RpcError) -> bool {
    error.code == Some(-32013)
        && matches!(
            data_code(error),
            Some("MODEL_PROVIDER_UNAVAILABLE" | "MODEL_ROUTE_UNAVAILABLE")
        )
}

pub(super) fn model_result_definite(error: &RpcError) -> bool {
    matches!(error.code, Some(-32601 | -32602 | -32003 | -32004)) || model_unavailable(error)
}

pub(super) fn parse_thread_model_updated(frame: &Value) -> Option<(String, String, String)> {
    let params = frame.get("params")?.as_object()?;
    let thread_id = params
        .get("threadId")
        .and_then(Value::as_str)
        .filter(|value| bounded_label(value, MAX_ID_CHARS))?;
    let provider = params
        .get("provider")
        .and_then(Value::as_str)
        .filter(|value| bounded_label(value, MAX_PROVIDER_CHARS) && valid_provider(value))?;
    let model = params
        .get("model")
        .and_then(Value::as_str)
        .filter(|value| bounded_label(value, MAX_ID_CHARS) && valid_model_id(value))?;
    Some((thread_id.to_owned(), provider.to_owned(), model.to_owned()))
}

pub(super) fn model_list_error_text(code: Option<i64>) -> &'static str {
    if code == Some(-32601) {
        MODEL_UNSUPPORTED
    } else {
        MODEL_READ_FAILED
    }
}

pub(super) fn model_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => MODEL_UNSUPPORTED,
        Some(-32013) if model_unavailable(error) => MODEL_UNAVAILABLE,
        Some(-32013) => MODEL_UNCONFIRMED,
        Some(-32602 | -32003 | -32004) => {
            if data_code(error) == Some("MODEL_SWITCH_QUEUE_PENDING") {
                MODEL_QUEUE_PENDING
            } else {
                MODEL_REJECTED
            }
        }
        _ => MODEL_UNCONFIRMED,
    }
}

pub(super) fn model_should_refresh(result: &Result<ModelSwitchReceipt, RpcError>) -> bool {
    match result {
        Ok(_) => true,
        Err(error) => {
            matches!(error.code, Some(-32602 | -32003 | -32004)) || model_unavailable(error)
        }
    }
}

pub(super) fn accepts_model_catalog(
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

pub(super) fn accepts_model_set(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
    event_thread: &str,
    selected_thread: Option<&str>,
    event_provider: &str,
    event_model: &str,
    expected_provider: &str,
    expected_model: &str,
) -> bool {
    accepts_model_catalog(
        event_generation,
        current_generation,
        event_request,
        current_request,
        event_thread,
        selected_thread,
    ) && event_provider == expected_provider
        && event_model == expected_model
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn capabilities() -> Value {
        json!({
            "contextWindow": 200000,
            "maxOutputTokens": 32000,
            "capabilitySource": "catalog",
            "capacityIsEstimate": false,
            "reasoningEfforts": ["low", "high"]
        })
    }

    fn list_response() -> Value {
        json!({
            "source": "local-config",
            "models": [
                {"id": "gpt-5", "provider": "openai", "configured": true, "available": true, "capabilities": capabilities()},
                {"id": "none", "provider": "none", "configured": true, "available": true}
            ]
        })
    }

    #[test]
    fn params_carry_only_safe_fields() {
        assert_eq!(model_list_params(), json!({}));
        assert_eq!(
            thread_model_set_params("t1", "openai", "gpt-5"),
            json!({"threadId": "t1", "provider": "openai", "model": "gpt-5"})
        );
    }

    #[test]
    fn parses_valid_catalog_and_optional_capabilities() {
        let catalog = parse_model_list(&list_response()).expect("valid list");
        assert_eq!(catalog.models.len(), 2);
        let first = &catalog.models[0];
        assert_eq!(first.provider, "openai");
        assert_eq!(first.id, "gpt-5");
        assert!(first.configured && first.available);
        let caps = first.capabilities.as_ref().expect("capabilities");
        assert_eq!(caps.context_window, 200000);
        assert_eq!(
            caps.reasoning_efforts.as_deref(),
            Some(&["low".to_owned(), "high".to_owned()][..])
        );
        assert!(catalog.models[1].capabilities.is_none());
        let mut null_caps = list_response();
        null_caps["models"][0]["capabilities"] = json!(null);
        assert!(
            parse_model_list(&null_caps).expect("null caps").models[0]
                .capabilities
                .is_none()
        );
        let mut no_efforts = list_response();
        no_efforts["models"][0]["capabilities"]
            .as_object_mut()
            .unwrap()
            .remove("reasoningEfforts");
        assert!(parse_model_list(&no_efforts).is_ok());
    }

    #[test]
    fn rejects_malformed_catalog_as_a_whole() {
        let mut cases = Vec::new();
        let mut case = list_response();
        case["source"] = json!("remote");
        cases.push(case);
        for (field, value) in [
            ("id", json!("")),
            ("id", json!("has space")),
            ("id", json!(1)),
            ("provider", json!("1bad")),
            ("provider", json!("bad provider")),
            ("configured", json!("true")),
            ("available", json!(1)),
            ("capabilities", json!("full")),
        ] {
            let mut case = list_response();
            case["models"][0][field] = value;
            cases.push(case);
        }
        for (field, value) in [
            ("contextWindow", json!(-1)),
            ("contextWindow", json!(9007199254740992u64)),
            ("maxOutputTokens", json!(1.5)),
            ("capabilitySource", json!("")),
            ("capacityIsEstimate", json!("false")),
            ("reasoningEfforts", json!(vec!["x".repeat(201)])),
            ("reasoningEfforts", json!(17)),
        ] {
            let mut case = list_response();
            case["models"][0]["capabilities"][field] = value;
            cases.push(case);
        }
        let mut duplicate = list_response();
        duplicate["models"][1] = duplicate["models"][0].clone();
        cases.push(duplicate);
        for case in cases {
            assert_eq!(parse_model_list(&case), Err(MODEL_LIST_INVALID.to_owned()));
        }
        assert!(parse_model_list(&json!({})).is_err());
        assert!(parse_model_list(&json!({"source": "local-config", "models": null})).is_err());
    }

    #[test]
    fn parses_current_thread_model_and_rejects_mismatch() {
        let response = json!({"thread": {"id": "t1", "provider": "openai", "model": "gpt-5"}});
        assert_eq!(
            parse_current_thread_model(&response, "t1").expect("valid"),
            (Some("openai".to_owned()), Some("gpt-5".to_owned()))
        );
        let empty = json!({"thread": {"id": "t1"}});
        assert_eq!(
            parse_current_thread_model(&empty, "t1").expect("missing fields"),
            (None, None)
        );
        assert!(parse_current_thread_model(&response, "t2").is_err());
        assert!(
            parse_current_thread_model(&json!({"thread": {"id": "t1", "provider": 1}}), "t1")
                .is_err()
        );
        assert!(
            parse_current_thread_model(
                &json!({"thread": {"id": "t1", "model": "has space"}}),
                "t1"
            )
            .is_err()
        );
    }

    #[test]
    fn set_response_must_match_thread_provider_and_model() {
        let response = json!({
            "thread": {"id": "t1", "provider": "openai", "model": "gpt-5", "reasoningEffort": null}
        });
        let receipt =
            parse_thread_model_set_response(&response, "t1", "openai", "gpt-5").expect("valid");
        assert_eq!(receipt.thread_id, "t1");
        assert_eq!(receipt.provider, "openai");
        assert_eq!(receipt.model, "gpt-5");
        assert!(parse_thread_model_set_response(&response, "t2", "openai", "gpt-5").is_err());
        assert!(parse_thread_model_set_response(&response, "t1", "anthropic", "gpt-5").is_err());
        assert!(parse_thread_model_set_response(&response, "t1", "openai", "gpt-4").is_err());
        let mut bad = response.clone();
        bad["thread"]["reasoningEffort"] = json!(1);
        assert!(parse_thread_model_set_response(&bad, "t1", "openai", "gpt-5").is_err());
        assert!(parse_thread_model_set_response(&json!({}), "t1", "openai", "gpt-5").is_err());
    }

    #[test]
    fn maps_errors_to_fixed_text_and_gates_refresh() {
        let error = |code: Option<i64>, data: Option<Value>| RpcError {
            message: "rpc error with private model".to_owned(),
            code,
            data,
        };
        assert_eq!(
            model_error_text(&error(Some(-32601), None)),
            MODEL_UNSUPPORTED
        );
        assert_eq!(
            model_error_text(&error(
                Some(-32013),
                Some(json!({"code": "MODEL_ROUTE_UNAVAILABLE"}))
            )),
            MODEL_UNAVAILABLE
        );
        assert_eq!(
            model_error_text(&error(Some(-32013), Some(json!({"code": "OTHER"})))),
            MODEL_UNCONFIRMED
        );
        assert_eq!(
            model_error_text(&error(
                Some(-32004),
                Some(json!({"code": "MODEL_SWITCH_QUEUE_PENDING"}))
            )),
            MODEL_QUEUE_PENDING
        );
        assert_eq!(model_error_text(&error(Some(-32602), None)), MODEL_REJECTED);
        assert_eq!(model_error_text(&error(None, None)), MODEL_UNCONFIRMED);
        for (code, data, refresh) in [
            (Some(-32601), None, false),
            (Some(-32602), None, true),
            (Some(-32003), None, true),
            (Some(-32004), None, true),
            (
                Some(-32013),
                Some(json!({"code": "MODEL_PROVIDER_UNAVAILABLE"})),
                true,
            ),
            (Some(-32013), Some(json!({"code": "OTHER"})), false),
            (Some(-32013), None, false),
            (None, None, false),
        ] {
            let err = error(code, data);
            let text = model_error_text(&err);
            assert!(!text.contains("private"));
            assert!(!text.contains("rpc error"));
            assert_eq!(model_should_refresh(&Err(err)), refresh);
        }
        assert!(!model_result_definite(&error(None, None)));
        assert!(!model_result_definite(&error(
            Some(-32013),
            Some(json!({"code": "OTHER"}))
        )));
        assert!(model_result_definite(&error(Some(-32601), None)));
        assert!(model_result_definite(&error(
            Some(-32013),
            Some(json!({"code": "MODEL_ROUTE_UNAVAILABLE"}))
        )));
        assert_eq!(model_list_error_text(Some(-32601)), MODEL_UNSUPPORTED);
        assert_eq!(model_list_error_text(Some(-32013)), MODEL_READ_FAILED);
        assert_eq!(model_list_error_text(None), MODEL_READ_FAILED);
        assert!(model_should_refresh(&Ok(ModelSwitchReceipt {
            thread_id: "t1".to_owned(),
            provider: "openai".to_owned(),
            model: "gpt-5".to_owned(),
        })));
    }

    #[test]
    fn parses_thread_model_updated_notification() {
        let frame = json!({
            "jsonrpc": "2.0",
            "method": "thread/model/updated",
            "params": {"threadId": "t1", "provider": "openai", "model": "gpt-5", "thread": {}}
        });
        assert_eq!(
            parse_thread_model_updated(&frame),
            Some(("t1".to_owned(), "openai".to_owned(), "gpt-5".to_owned()))
        );
        let bad = json!({
            "jsonrpc": "2.0",
            "method": "thread/model/updated",
            "params": {"threadId": "t1", "provider": "1bad", "model": "gpt-5"}
        });
        assert!(parse_thread_model_updated(&bad).is_none());
        let bad_model = json!({
            "jsonrpc": "2.0",
            "method": "thread/model/updated",
            "params": {"threadId": "t1", "provider": "openai", "model": "has space"}
        });
        assert!(parse_thread_model_updated(&bad_model).is_none());
        assert!(parse_thread_model_updated(&json!({"params": {}})).is_none());
    }

    #[test]
    fn guards_bind_generation_request_thread_and_selection() {
        assert!(accepts_model_catalog(2, 2, 7, 7, "t1", Some("t1")));
        assert!(!accepts_model_catalog(1, 2, 7, 7, "t1", Some("t1")));
        assert!(!accepts_model_catalog(2, 2, 6, 7, "t1", Some("t1")));
        assert!(!accepts_model_catalog(2, 2, 7, 7, "t2", Some("t1")));
        assert!(!accepts_model_catalog(2, 2, 7, 7, "t1", None));
        assert!(accepts_model_set(
            2,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "openai",
            "gpt-5",
            "openai",
            "gpt-5"
        ));
        assert!(!accepts_model_set(
            2,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "openai",
            "gpt-4",
            "openai",
            "gpt-5"
        ));
        assert!(!accepts_model_set(
            2,
            2,
            7,
            7,
            "t1",
            Some("t1"),
            "anthropic",
            "gpt-5",
            "openai",
            "gpt-5"
        ));
    }
}
