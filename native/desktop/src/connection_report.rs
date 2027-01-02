use serde_json::Value;

use crate::RpcError;

const SUMMARY_LIMIT: usize = 4096;
const CODE_LIMIT: usize = 120;
const NAME_LIMIT: usize = 200;
const TIME_LIMIT: usize = 64;

pub(super) const CONNECTION_UNSUPPORTED: &str = "当前内核不支持连接报告读取";
pub(super) const CONNECTION_FAILED: &str = "连接报告读取失败，请稍后重试或重新连接";
pub(super) const CONNECTION_BUSY: &str = "连接报告请求未能发出，请稍后重试";
pub(super) const CONNECTION_INVALID: &str = "连接检查回执无法识别";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ConnectionCheck {
    pub(super) state: String,
    pub(super) summary: String,
    pub(super) checked_at: Option<String>,
    pub(super) code: Option<String>,
    pub(super) provider: Option<String>,
    pub(super) model: Option<String>,
    pub(super) binary_source: Option<String>,
    pub(super) auth_state: Option<String>,
    pub(super) browser_source_policy: Option<String>,
    pub(super) request_rejected: Option<bool>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ConnectionReport {
    pub(super) cli: ConnectionCheck,
    pub(super) model: ConnectionCheck,
    pub(super) platform: ConnectionCheck,
}

pub(super) fn connection_error_text(error: &RpcError) -> &'static str {
    if error.code == Some(-32601) {
        return CONNECTION_UNSUPPORTED;
    }
    CONNECTION_FAILED
}

pub(super) fn accepts_connection_read(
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

fn bounded(value: &Value, limit: usize) -> Option<String> {
    let text = value.as_str()?;
    (code_point_len(text) <= limit).then(|| text.to_owned())
}

/// `checkedAt` 与 `code` 允许缺省或 `null`；出现字符串时须在码点上限内。
fn optional_nullable_text(
    raw: &serde_json::Map<String, Value>,
    key: &str,
    limit: usize,
) -> Result<Option<String>, &'static str> {
    match raw.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(value) => bounded(value, limit).map(Some).ok_or("invalid"),
    }
}

/// 其余可选字段缺省即兼容旧内核；出现 `null` 或其他非字符串值一律拒绝。
fn optional_text(
    raw: &serde_json::Map<String, Value>,
    key: &str,
    limit: usize,
) -> Result<Option<String>, &'static str> {
    match raw.get(key) {
        None => Ok(None),
        Some(value) => bounded(value, limit).map(Some).ok_or("invalid"),
    }
}

fn parse_check(value: Option<&Value>) -> Option<ConnectionCheck> {
    let raw = value?.as_object()?;
    let state = match raw.get("state")?.as_str()? {
        state @ ("unchecked" | "checking" | "ready" | "failed" | "blocked" | "disabled") => state,
        _ => return None,
    };
    let summary = bounded(raw.get("summary")?, SUMMARY_LIMIT)?;
    let checked_at = optional_nullable_text(raw, "checkedAt", TIME_LIMIT).ok()?;
    let code = optional_nullable_text(raw, "code", CODE_LIMIT).ok()?;
    let provider = optional_text(raw, "provider", NAME_LIMIT).ok()?;
    let model = optional_text(raw, "model", NAME_LIMIT).ok()?;
    let binary_source = optional_text(raw, "binarySource", NAME_LIMIT).ok()?;
    let auth_state = match optional_text(raw, "authState", NAME_LIMIT).ok()? {
        None => None,
        Some(text)
            if matches!(
                text.as_str(),
                "complete" | "partial" | "broken" | "missing" | "unknown"
            ) =>
        {
            Some(text)
        }
        Some(_) => return None,
    };
    let browser_source_policy = match optional_text(raw, "browserSourcePolicy", NAME_LIMIT).ok()? {
        None => None,
        Some(text)
            if matches!(
                text.as_str(),
                "inherit" | "auto" | "existing-browser" | "stored-cookie" | "httpx-only"
            ) =>
        {
            Some(text)
        }
        Some(_) => return None,
    };
    let request_rejected = match raw.get("requestRejected") {
        None => None,
        Some(value) => Some(value.as_bool()?),
    };
    Some(ConnectionCheck {
        state: state.to_owned(),
        summary,
        checked_at,
        code,
        provider,
        model,
        binary_source,
        auth_state,
        browser_source_policy,
        request_rejected,
    })
}

pub(super) fn parse_connection_report(response: &Value) -> Result<ConnectionReport, String> {
    let Some(raw) = response.as_object() else {
        return Err(CONNECTION_INVALID.to_owned());
    };
    let (Some(cli), Some(model), Some(platform)) = (
        parse_check(raw.get("cli")),
        parse_check(raw.get("model")),
        parse_check(raw.get("platform")),
    ) else {
        return Err(CONNECTION_INVALID.to_owned());
    };
    Ok(ConnectionReport {
        cli,
        model,
        platform,
    })
}

pub(super) fn connection_state_label(state: &str) -> &'static str {
    match state {
        "unchecked" => "尚未检测",
        "checking" => "检测中",
        "ready" => "检查通过",
        "failed" => "检查失败",
        "blocked" => "需要处理",
        "disabled" => "未启用",
        _ => "未知",
    }
}

pub(super) fn auth_state_label(state: &str) -> &'static str {
    match state {
        "complete" => "完整",
        "partial" => "不完整",
        "broken" => "不可用",
        "missing" => "缺失",
        _ => "未检测",
    }
}

pub(super) fn browser_source_label(policy: &str) -> &'static str {
    match policy {
        "inherit" => "继承上游 CLI 配置",
        "auto" => "auto（允许上游自动选择）",
        "existing-browser" => "existing-browser（复用已有浏览器）",
        "stored-cookie" => "stored-cookie（仅使用本地凭据和指定 CDP）",
        "httpx-only" => "httpx-only（不打开浏览器，只读走 httpx）",
        _ => "未知",
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn error(code: Option<i64>) -> RpcError {
        RpcError {
            message: "rpc error with private text".to_owned(),
            code,
            data: None,
        }
    }

    fn report() -> Value {
        json!({
            "cli": {
                "state": "ready",
                "summary": "本机 CLI 可用",
                "checkedAt": "2027-01-02T00:00:00Z",
                "provider": "openai",
                "model": "gpt-5",
                "binarySource": "BOSS_CLI_BIN",
                "browserSourcePolicy": "inherit"
            },
            "model": {
                "state": "disabled",
                "summary": "模型调用已禁用",
                "code": "MODEL_DISABLED",
                "provider": "none",
                "model": "",
                "authState": "unknown",
                "requestRejected": false
            },
            "platform": {
                "state": "unchecked",
                "summary": "尚未在线验证",
                "authState": "unknown",
                "browserSourcePolicy": "auto"
            }
        })
    }

    #[test]
    fn parses_report_and_optional_fields() {
        let parsed = parse_connection_report(&report()).expect("valid report");
        assert_eq!(parsed.cli.state, "ready");
        assert_eq!(parsed.cli.summary, "本机 CLI 可用");
        assert_eq!(
            parsed.cli.checked_at.as_deref(),
            Some("2027-01-02T00:00:00Z")
        );
        assert_eq!(parsed.cli.binary_source.as_deref(), Some("BOSS_CLI_BIN"));
        assert_eq!(parsed.cli.browser_source_policy.as_deref(), Some("inherit"));
        assert_eq!(parsed.model.code.as_deref(), Some("MODEL_DISABLED"));
        assert_eq!(parsed.model.request_rejected, Some(false));
        assert_eq!(parsed.platform.checked_at, None);
        assert_eq!(parsed.platform.code, None);
        assert_eq!(parsed.platform.request_rejected, None);
        assert_eq!(parsed.platform.auth_state.as_deref(), Some("unknown"));

        let mut nullable = report();
        nullable["cli"]["checkedAt"] = Value::Null;
        nullable["cli"]["code"] = Value::Null;
        let parsed = parse_connection_report(&nullable).expect("null checkedAt/code allowed");
        assert_eq!(parsed.cli.checked_at, None);
        assert_eq!(parsed.cli.code, None);
    }

    #[test]
    fn rejects_invalid_reports_as_a_whole() {
        let cases: Vec<Value> = vec![
            json!([]),
            json!(null),
            json!({ "cli": {}, "model": {}, "platform": {} }),
            {
                let mut value = report();
                value.as_object_mut().unwrap().remove("platform");
                value
            },
            {
                let mut value = report();
                value["cli"] = json!(null);
                value
            },
            {
                let mut value = report();
                value["cli"]["state"] = json!("unknown");
                value
            },
            {
                let mut value = report();
                value["cli"]["summary"] = json!("x".repeat(SUMMARY_LIMIT + 1));
                value
            },
            {
                let mut value = report();
                value["cli"]["summary"] = json!(12);
                value
            },
            {
                let mut value = report();
                value["cli"]["checkedAt"] = json!("x".repeat(TIME_LIMIT + 1));
                value
            },
            {
                let mut value = report();
                value["cli"]["code"] = json!(5);
                value
            },
            {
                let mut value = report();
                value["cli"]["provider"] = json!(null);
                value
            },
            {
                let mut value = report();
                value["cli"]["binarySource"] = json!("x".repeat(NAME_LIMIT + 1));
                value
            },
            {
                let mut value = report();
                value["platform"]["authState"] = json!("constructor");
                value
            },
            {
                let mut value = report();
                value["platform"]["authState"] = json!(null);
                value
            },
            {
                let mut value = report();
                value["cli"]["browserSourcePolicy"] = json!("firefox");
                value
            },
            {
                let mut value = report();
                value["model"]["requestRejected"] = json!("no");
                value
            },
            {
                let mut value = report();
                value["model"]["requestRejected"] = json!(null);
                value
            },
        ];
        for value in cases {
            assert_eq!(
                parse_connection_report(&value).expect_err("invalid report"),
                CONNECTION_INVALID,
                "{value}"
            );
        }
    }

    #[test]
    fn labels_match_desktop_copy() {
        assert_eq!(connection_state_label("unchecked"), "尚未检测");
        assert_eq!(connection_state_label("checking"), "检测中");
        assert_eq!(connection_state_label("ready"), "检查通过");
        assert_eq!(connection_state_label("failed"), "检查失败");
        assert_eq!(connection_state_label("blocked"), "需要处理");
        assert_eq!(connection_state_label("disabled"), "未启用");
        assert_eq!(connection_state_label("future"), "未知");
        assert_eq!(auth_state_label("complete"), "完整");
        assert_eq!(auth_state_label("partial"), "不完整");
        assert_eq!(auth_state_label("broken"), "不可用");
        assert_eq!(auth_state_label("missing"), "缺失");
        assert_eq!(auth_state_label("unknown"), "未检测");
        assert_eq!(browser_source_label("inherit"), "继承上游 CLI 配置");
        assert_eq!(browser_source_label("auto"), "auto（允许上游自动选择）");
        assert_eq!(
            browser_source_label("existing-browser"),
            "existing-browser（复用已有浏览器）"
        );
        assert_eq!(
            browser_source_label("stored-cookie"),
            "stored-cookie（仅使用本地凭据和指定 CDP）"
        );
        assert_eq!(
            browser_source_label("httpx-only"),
            "httpx-only（不打开浏览器，只读走 httpx）"
        );
    }

    #[test]
    fn maps_errors_without_echo() {
        assert_eq!(
            connection_error_text(&error(Some(-32601))),
            CONNECTION_UNSUPPORTED
        );
        assert_eq!(connection_error_text(&error(None)), CONNECTION_FAILED);
        assert_eq!(
            connection_error_text(&error(Some(-32000))),
            CONNECTION_FAILED
        );
        assert!(!CONNECTION_UNSUPPORTED.contains("private"));
        assert!(!CONNECTION_FAILED.contains("private"));
    }

    #[test]
    fn binds_generation_and_request() {
        assert!(accepts_connection_read(3, 3, 7, 7));
        assert!(!accepts_connection_read(2, 3, 7, 7));
        assert!(!accepts_connection_read(3, 3, 6, 7));
    }
}
