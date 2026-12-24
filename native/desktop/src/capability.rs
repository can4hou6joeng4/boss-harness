use serde_json::Value;

const MAX_RESPONSE_BYTES: usize = 256 * 1024;
const MAX_TOOLS: usize = 64;
const MAX_TOOL_NAME_CHARS: usize = 64;
const MAX_TOOL_DESCRIPTION_CHARS: usize = 280;
const MAX_TEXT_CHARS: usize = 200;
const MAX_REASONING_EFFORTS: usize = 16;

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ConfigSummary {
    pub(super) provider: Option<String>,
    pub(super) model: Option<String>,
    pub(super) model_calls_disabled: Option<bool>,
    pub(super) parallel_threads: Option<usize>,
    pub(super) max_retained_turns: Option<usize>,
    pub(super) max_model_requests: Option<usize>,
    pub(super) max_output_tokens: Option<usize>,
    pub(super) context_window: Option<usize>,
    pub(super) capacity_is_estimate: Option<bool>,
    pub(super) reasoning_efforts: Vec<String>,
    pub(super) compaction_enabled: Option<bool>,
    pub(super) compaction_trigger_percent: Option<usize>,
    pub(super) compaction_keep_recent_tokens: Option<usize>,
    pub(super) compaction_source: Option<String>,
    pub(super) approval_policy: Option<String>,
    pub(super) approval_timeout_seconds: Option<usize>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ToolSummary {
    pub(super) name: String,
    pub(super) description: String,
    pub(super) read_only: bool,
    pub(super) requires_approval: bool,
    pub(super) execution_mode: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct CapabilitySnapshot {
    pub(super) config: Option<ConfigSummary>,
    pub(super) config_unsupported: bool,
    pub(super) tools: Option<Vec<ToolSummary>>,
    pub(super) tools_unsupported: bool,
}

fn safe_text(value: &str, limit: usize, allow_empty: bool) -> Option<String> {
    if value.chars().count() > limit || (!allow_empty && value.is_empty()) {
        return None;
    }
    let cleaned = value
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
        .collect::<String>();
    if !allow_empty && cleaned.is_empty() {
        None
    } else {
        Some(cleaned)
    }
}

fn optional_text(
    object: &serde_json::Map<String, Value>,
    key: &str,
) -> Result<Option<String>, String> {
    match object.get(key) {
        None => Ok(None),
        Some(Value::String(value)) => {
            let value = safe_text(value, MAX_TEXT_CHARS, false)
                .ok_or_else(|| "Harness 配置字段无效".to_owned())?;
            if key == "approvalPolicy" && value != "each-consequential-call" {
                return Err("Harness 审批策略无效".into());
            }
            Ok(Some(value))
        }
        Some(_) => Err("Harness 配置字段无效".into()),
    }
}

fn optional_count(
    object: &serde_json::Map<String, Value>,
    key: &str,
    minimum: usize,
    maximum: usize,
) -> Result<Option<usize>, String> {
    match object.get(key) {
        None => Ok(None),
        Some(value) => {
            let count = value
                .as_u64()
                .and_then(|value| usize::try_from(value).ok())
                .filter(|value| *value >= minimum && *value <= maximum)
                .ok_or_else(|| "Harness 配置数值字段无效".to_owned())?;
            Ok(Some(count))
        }
    }
}

fn optional_bool(
    object: &serde_json::Map<String, Value>,
    key: &str,
) -> Result<Option<bool>, String> {
    match object.get(key) {
        None => Ok(None),
        Some(Value::Bool(value)) => Ok(Some(*value)),
        Some(_) => Err("Harness 配置布尔字段无效".into()),
    }
}

fn check_response_size(value: &Value) -> Result<(), String> {
    let encoded = serde_json::to_vec(value).map_err(|_| "Harness 能力响应无法编码".to_owned())?;
    if encoded.len() > MAX_RESPONSE_BYTES {
        return Err("Harness 能力响应超过展示上限".into());
    }
    Ok(())
}

pub(super) fn parse_config(response: &Value) -> Result<ConfigSummary, String> {
    check_response_size(response)?;
    let object = response
        .as_object()
        .ok_or_else(|| "Harness 配置响应无法识别".to_owned())?;
    let model_capabilities = match object.get("modelCapabilities") {
        None => None,
        Some(Value::Object(value)) => Some(value),
        Some(_) => return Err("Harness 模型能力响应无效".into()),
    };
    let compaction = match object.get("autoCompaction") {
        None => None,
        Some(Value::Object(value)) => Some(value),
        Some(_) => return Err("Harness 压缩策略响应无效".into()),
    };
    let reasoning_efforts = if let Some(capabilities) = model_capabilities {
        match capabilities.get("reasoningEfforts") {
            None => Vec::new(),
            Some(Value::Array(values)) if values.len() <= MAX_REASONING_EFFORTS => values
                .iter()
                .map(|value| {
                    value
                        .as_str()
                        .and_then(|value| safe_text(value, 32, false))
                        .filter(|value| {
                            matches!(
                                value.as_str(),
                                "none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max"
                            )
                        })
                        .ok_or_else(|| "Harness 推理档位响应无效".to_owned())
                })
                .collect::<Result<Vec<_>, _>>()?,
            Some(_) => return Err("Harness 推理档位响应无效".into()),
        }
    } else {
        Vec::new()
    };
    let compaction_source = match object.get("autoCompactionSource") {
        None => None,
        Some(Value::String(value))
            if matches!(
                value.as_str(),
                "environment" | "stored" | "default" | "explicit"
            ) =>
        {
            Some(value.clone())
        }
        Some(_) => return Err("Harness 压缩策略来源无效".into()),
    };
    let compaction_enabled = match compaction {
        Some(value) => optional_bool(value, "enabled")?,
        None => None,
    };
    let compaction_trigger_percent = match compaction {
        Some(value) => optional_count(value, "triggerPercent", 1, 100)?,
        None => None,
    };
    let compaction_keep_recent_tokens = match compaction {
        Some(value) => optional_count(value, "keepRecentTokens", 1, 10_000_000)?,
        None => None,
    };
    let model_calls_disabled = optional_bool(object, "modelCallsDisabled")?;
    let capacity_is_estimate = match model_capabilities {
        Some(value) => optional_bool(value, "capacityIsEstimate")?,
        None => None,
    };
    let context_window = match model_capabilities {
        Some(value) => optional_count(value, "contextWindow", 1, 100_000_000)?,
        None => None,
    };
    let max_output_tokens = optional_count(object, "maxOutputTokens", 1, 100_000_000)?;
    let model_max_output_tokens = match model_capabilities {
        Some(value) => optional_count(value, "maxOutputTokens", 1, 100_000_000)?,
        None => None,
    };
    Ok(ConfigSummary {
        provider: optional_text(object, "provider")?,
        model: optional_text(object, "model")?,
        model_calls_disabled,
        parallel_threads: optional_count(object, "parallelThreads", 1, 10_000)?,
        max_retained_turns: optional_count(object, "maxRetainedTurns", 1, 1_000_000)?,
        max_model_requests: optional_count(object, "maxModelRequests", 1, 1_000_000)?,
        max_output_tokens: max_output_tokens.or(model_max_output_tokens),
        context_window,
        capacity_is_estimate,
        reasoning_efforts,
        compaction_enabled,
        compaction_trigger_percent,
        compaction_keep_recent_tokens,
        compaction_source,
        approval_policy: optional_text(object, "approvalPolicy")?,
        approval_timeout_seconds: optional_count(object, "approvalTimeoutSeconds", 1, 86_400)?,
    })
}

pub(super) fn parse_tools(response: &Value) -> Result<Vec<ToolSummary>, String> {
    check_response_size(response)?;
    let rows = response
        .get("tools")
        .and_then(Value::as_array)
        .filter(|values| values.len() <= MAX_TOOLS)
        .ok_or_else(|| "Harness 工具清单无法识别".to_owned())?;
    let mut names = std::collections::HashSet::new();
    let mut tools = Vec::with_capacity(rows.len());
    for row in rows {
        let object = row
            .as_object()
            .ok_or_else(|| "Harness 工具条目无效".to_owned())?;
        let name = object
            .get("name")
            .and_then(Value::as_str)
            .filter(|value| {
                !value.is_empty()
                    && value.len() <= MAX_TOOL_NAME_CHARS
                    && value
                        .bytes()
                        .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'_' | b'-'))
            })
            .ok_or_else(|| "Harness 工具名称无效".to_owned())?;
        if !names.insert(name.to_owned()) {
            return Err("Harness 工具名称重复".into());
        }
        let description = object
            .get("description")
            .and_then(Value::as_str)
            .ok_or_else(|| "Harness 工具说明无效".to_owned())?;
        let read_only = object
            .get("readOnly")
            .and_then(Value::as_bool)
            .ok_or_else(|| "Harness 工具权限字段无效".to_owned())?;
        let requires_approval = object
            .get("requiresApproval")
            .and_then(Value::as_bool)
            .ok_or_else(|| "Harness 工具权限字段无效".to_owned())?;
        if read_only == requires_approval {
            return Err("Harness 工具权限字段不一致".into());
        }
        let execution_mode = match object.get("executionMode") {
            None | Some(Value::Null) => None,
            Some(Value::String(value)) if matches!(value.as_str(), "parallel" | "sequential") => {
                Some(value.clone())
            }
            Some(_) => return Err("Harness 工具执行模式无效".into()),
        };
        let description_truncated = description.chars().count() > MAX_TOOL_DESCRIPTION_CHARS;
        let visible_limit = if description_truncated {
            MAX_TOOL_DESCRIPTION_CHARS - 1
        } else {
            MAX_TOOL_DESCRIPTION_CHARS
        };
        let mut description = description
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
            .take(visible_limit)
            .collect::<String>();
        if description_truncated {
            description.push('…');
        }
        tools.push(ToolSummary {
            name: name.to_owned(),
            description,
            read_only,
            requires_approval,
            execution_mode,
        });
    }
    Ok(tools)
}

#[derive(Clone, Debug)]
pub(super) enum CapabilityState {
    Idle,
    Loading,
    Loaded {
        snapshot: CapabilitySnapshot,
        refreshing: bool,
        error: Option<String>,
    },
    Failed(String),
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn config_projection_drops_paths_and_unlisted_fields() {
        let response = json!({
            "workspace":"/private/workspace",
            "unreadableThreadIds":["private-thread"],
            "provider":"openai",
            "model":"gpt-example",
            "modelCallsDisabled":false,
            "parallelThreads":4,
            "maxRetainedTurns":12,
            "maxModelRequests":8,
            "maxOutputTokens":4096,
            "modelCapabilities":{"contextWindow":32768,"capacityIsEstimate":true,"reasoningEfforts":["low","high"],"capabilitySource":"secret-source"},
            "autoCompaction":{"enabled":true,"triggerPercent":80,"keepRecentTokens":4096,"provider":"private-provider"},
            "autoCompactionSource":"default",
            "approvalPolicy":"each-consequential-call",
            "approvalTimeoutSeconds":30
        });
        let projection = parse_config(&response).expect("valid config");
        assert_eq!(projection.provider.as_deref(), Some("openai"));
        assert_eq!(projection.context_window, Some(32768));
        let serialized = format!("{projection:?}");
        for secret in [
            "/private/workspace",
            "private-thread",
            "secret-source",
            "private-provider",
        ] {
            assert!(!serialized.contains(secret));
        }
    }

    #[test]
    fn tools_projection_discards_schema_and_bounds_descriptions() {
        let response = json!({"tools":[{
            "name":"safe_tool","description":format!("{}\u{202e}tail", "x".repeat(700)),
            "readOnly":true,"requiresApproval":false,"executionMode":"parallel",
            "inputSchema":{"private_property":{"required":true}}
        }]});
        let projection = parse_tools(&response).expect("valid tools");
        assert_eq!(projection.len(), 1);
        assert_eq!(
            projection[0].description.chars().count(),
            MAX_TOOL_DESCRIPTION_CHARS
        );
        assert!(!format!("{:?}", projection).contains("private_property"));
    }

    #[test]
    fn parsers_reject_malformed_and_oversized_values() {
        assert!(parse_config(&json!([])).is_err());
        assert!(parse_config(&json!({"workspace":"x","parallelThreads":-1})).is_err());
        assert!(parse_tools(&json!({"tools":null})).is_err());
        assert!(parse_tools(&json!({"tools":[{"name":"dup","description":"x","readOnly":true,"requiresApproval":false},{"name":"dup","description":"x","readOnly":true,"requiresApproval":false}]})).is_err());
        assert!(parse_tools(&json!({"tools":[{"name":"bad","description":"x","readOnly":true,"requiresApproval":true}]})).is_err());
        assert!(parse_config(&json!({"approvalPolicy":"unknown-policy"})).is_err());
    }
}
