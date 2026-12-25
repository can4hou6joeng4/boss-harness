use serde_json::{Value, json};

use crate::valid_display_text;

const MAX_APPROVAL_ID_CHARS: usize = 64;
const MAX_THREAD_ID_CHARS: usize = 128;
const MAX_ITEM_ID_CHARS: usize = 128;
const MAX_TOOL_NAME_CHARS: usize = 64;
const MAX_SUMMARY_CHARS: usize = 280;

pub(super) const DEFAULT_APPROVAL_TIMEOUT_SECONDS: f64 = 300.0;

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct ApprovalRequest {
    pub(super) approval_id: String,
    pub(super) thread_id: String,
    pub(super) item_id: String,
    pub(super) tool_name: String,
    pub(super) summary: String,
    pub(super) deadline: i64,
    pub(super) consequential: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) enum ApprovalResponse {
    Accepted {
        approved: bool,
        execution_pending: bool,
    },
    Recovered {
        approved: bool,
        executed: bool,
    },
    Expired,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) enum ApprovalRespondError {
    Rejected(ApprovalRpcRejection),
    Unrecognized,
}

impl ApprovalRespondError {
    pub(super) fn text(&self) -> String {
        match self {
            Self::Rejected(rejection) => approval_rejection_text(rejection),
            Self::Unrecognized => "审批响应无法识别，请核对会话后再试".to_owned(),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ApprovalRpcRejection {
    Expired,
    NoLongerActive,
    Decision(String),
    Other(i64),
}

fn projection_field(value: Option<&Value>, max_chars: usize) -> Option<String> {
    value
        .and_then(Value::as_str)
        .filter(|text| !text.is_empty() && text.chars().count() <= max_chars)
        .filter(|text| valid_display_text(text, max_chars, false))
        .map(str::to_owned)
}

pub(super) fn deadline_seconds(value: Option<&Value>) -> Option<i64> {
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

pub(super) fn parse_approval_timeout(initialize: &Value) -> f64 {
    let configured = initialize
        .get("approval")
        .and_then(Value::as_object)
        .and_then(|approval| approval.get("timeoutSeconds"))
        .and_then(Value::as_f64);
    match configured {
        Some(value) if value.is_finite() && value > 0.0 => value.min(u32::MAX as f64 * 1000.0),
        _ => DEFAULT_APPROVAL_TIMEOUT_SECONDS,
    }
}

pub(super) fn parse_approval_request(frame: &Value) -> Option<ApprovalRequest> {
    let params = frame.get("params")?.as_object()?;
    let approval_id = projection_field(params.get("approvalId"), MAX_APPROVAL_ID_CHARS)?;
    let thread_id = projection_field(params.get("threadId"), MAX_THREAD_ID_CHARS)?;
    let item_id = projection_field(params.get("itemId"), MAX_ITEM_ID_CHARS)?;
    let tool_name = projection_field(params.get("toolName"), MAX_TOOL_NAME_CHARS)?;
    let summary = projection_field(params.get("summary"), MAX_SUMMARY_CHARS)?;
    let deadline = deadline_seconds(params.get("deadline"))?;
    let consequential = params.get("consequential").and_then(Value::as_bool)?;
    Some(ApprovalRequest {
        approval_id,
        thread_id,
        item_id,
        tool_name,
        summary,
        deadline,
        consequential,
    })
}

pub(super) fn parse_approval_response(result: &Value) -> Result<ApprovalResponse, String> {
    let approval_id = projection_field(result.get("approvalId"), MAX_APPROVAL_ID_CHARS)
        .ok_or_else(|| "Harness approval/respond 审批标识无效".to_owned())?;
    let _ = approval_id;
    let approved = result
        .get("approved")
        .and_then(Value::as_bool)
        .ok_or_else(|| "Harness approval/respond 裁决值无效".to_owned())?;
    if result
        .get("expired")
        .and_then(Value::as_bool)
        .unwrap_or(false)
    {
        return Ok(ApprovalResponse::Expired);
    }
    if result
        .get("recovered")
        .and_then(Value::as_bool)
        .unwrap_or(false)
    {
        let executed = result
            .get("executed")
            .and_then(Value::as_bool)
            .ok_or_else(|| "Harness approval/respond 执行状态无效".to_owned())?;
        return Ok(ApprovalResponse::Recovered { approved, executed });
    }
    if result
        .get("accepted")
        .and_then(Value::as_bool)
        .unwrap_or(false)
    {
        let execution_pending = result
            .get("executionPending")
            .and_then(Value::as_bool)
            .ok_or_else(|| "Harness approval/respond 执行中状态无效".to_owned())?;
        return Ok(ApprovalResponse::Accepted {
            approved,
            execution_pending,
        });
    }
    Err("Harness approval/respond 响应无法识别".to_owned())
}

pub(super) fn approval_rejection_text(rejection: &ApprovalRpcRejection) -> String {
    match rejection {
        ApprovalRpcRejection::Expired => "审批已过期".to_owned(),
        ApprovalRpcRejection::NoLongerActive => "审批已失效，请核对会话后再试".to_owned(),
        ApprovalRpcRejection::Decision(_) => "审批决策无效，请核对会话后再试".to_owned(),
        ApprovalRpcRejection::Other(_) => "审批响应无法识别，请核对会话后再试".to_owned(),
    }
}

pub(super) fn approval_response_text(response: &ApprovalResponse) -> String {
    match response {
        ApprovalResponse::Accepted {
            approved,
            execution_pending: true,
        } => {
            if *approved {
                "已批准，执行中".to_owned()
            } else {
                "已拒绝".to_owned()
            }
        }
        ApprovalResponse::Accepted { approved, .. } => {
            if *approved {
                "已批准".to_owned()
            } else {
                "已拒绝".to_owned()
            }
        }
        ApprovalResponse::Recovered { approved, executed } => {
            if *approved {
                if *executed {
                    "已批准（恢复裁决，已执行）".to_owned()
                } else {
                    "已批准（恢复裁决）".to_owned()
                }
            } else {
                "已拒绝（恢复裁决）".to_owned()
            }
        }
        ApprovalResponse::Expired => "审批已过期".to_owned(),
    }
}

pub(super) fn approval_respond_params(approval_id: &str, approved: bool) -> Value {
    json!({"approvalId": approval_id, "approved": approved})
}

pub(super) fn classify_respond_result(
    result: Result<Value, (Option<i64>, Option<Value>)>,
) -> Result<ApprovalResponse, ApprovalRespondError> {
    match result {
        Ok(response) => {
            parse_approval_response(&response).map_err(|_| ApprovalRespondError::Unrecognized)
        }
        Err((code, data)) => Err(ApprovalRespondError::Rejected(classify_code(code, data))),
    }
}

fn classify_code(code: Option<i64>, data: Option<Value>) -> ApprovalRpcRejection {
    match code {
        Some(-32001) => ApprovalRpcRejection::Expired,
        Some(-32002) => ApprovalRpcRejection::NoLongerActive,
        Some(-32004) => {
            let inner = data
                .as_ref()
                .and_then(|data| data.get("code"))
                .and_then(Value::as_str)
                .filter(|text| !text.is_empty() && text.chars().count() <= 64)
                .map(str::to_owned);
            ApprovalRpcRejection::Decision(inner.unwrap_or_else(|| "决策无效".to_owned()))
        }
        _ => ApprovalRpcRejection::Other(code.unwrap_or(0)),
    }
}

#[derive(Debug, Default)]
pub(super) struct ApprovalDesk {
    pending: std::collections::HashMap<String, ApprovalRequest>,
    order: Vec<String>,
    in_flight: Option<String>,
}

impl ApprovalDesk {
    pub(super) fn insert(&mut self, request: ApprovalRequest) -> bool {
        if self.pending.contains_key(&request.approval_id) {
            return false;
        }
        self.order.push(request.approval_id.clone());
        self.pending.insert(request.approval_id.clone(), request);
        true
    }

    pub(super) fn decide(&mut self, approval_id: &str) -> bool {
        if self.in_flight.as_deref() == Some(approval_id) {
            self.in_flight = None;
        }
        self.order.retain(|id| id != approval_id);
        self.pending.remove(approval_id).is_some()
    }

    pub(super) fn clear(&mut self) {
        self.pending.clear();
        self.order.clear();
        self.in_flight = None;
    }

    pub(super) fn begin_respond(&mut self, approval_id: &str) -> bool {
        if self.in_flight.is_some() || !self.pending.contains_key(approval_id) {
            return false;
        }
        self.in_flight = Some(approval_id.to_owned());
        true
    }

    pub(super) fn finish_respond(&mut self, approval_id: &str) {
        if self.in_flight.as_deref() == Some(approval_id) {
            self.in_flight = None;
        }
    }

    pub(super) fn expire(&mut self, now: i64) {
        self.order.retain(|id| {
            self.pending
                .get(id)
                .is_some_and(|request| request.deadline > now)
        });
        self.pending.retain(|_, request| request.deadline > now);
        if self
            .in_flight
            .as_ref()
            .is_some_and(|id| !self.pending.contains_key(id))
        {
            self.in_flight = None;
        }
    }

    pub(super) fn pending(&self) -> impl Iterator<Item = &ApprovalRequest> {
        self.order.iter().filter_map(|id| self.pending.get(id))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn request_frame() -> Value {
        json!({
            "jsonrpc": "2.0",
            "id": 7,
            "method": "item/tool/requestApproval",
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
    fn parses_timeout_with_electron_saturation_semantics() {
        assert_eq!(
            parse_approval_timeout(&json!({})),
            DEFAULT_APPROVAL_TIMEOUT_SECONDS
        );
        assert_eq!(
            parse_approval_timeout(&json!({"approval": {"timeoutSeconds": 120}})),
            120.0
        );
        assert_eq!(
            parse_approval_timeout(&json!({"approval": {"timeoutSeconds": 0}})),
            DEFAULT_APPROVAL_TIMEOUT_SECONDS
        );
        assert_eq!(
            parse_approval_timeout(&json!({"approval": {"timeoutSeconds": -5}})),
            DEFAULT_APPROVAL_TIMEOUT_SECONDS
        );
        assert_eq!(
            parse_approval_timeout(&json!({"approval": {"timeoutSeconds": "120"}})),
            DEFAULT_APPROVAL_TIMEOUT_SECONDS
        );
        assert!(
            parse_approval_timeout(&json!({"approval": {"timeoutSeconds": 1e30}}))
                <= u32::MAX as f64 * 1000.0
        );
    }

    #[test]
    fn parses_request_with_bounded_projection_and_float_deadline() {
        let request = parse_approval_request(&request_frame()).expect("valid request");
        assert_eq!(request.approval_id, "a1");
        assert_eq!(request.thread_id, "t1");
        assert_eq!(request.item_id, "i1");
        assert_eq!(request.tool_name, "greet_candidate");
        assert_eq!(request.deadline, 1_900_000_000);
        assert!(request.consequential);
        let dumped = format!("{request:?}");
        assert!(!dumped.contains("13800000000"));
        assert!(!dumped.contains("phone"));
    }

    #[test]
    fn rejects_malformed_requests() {
        assert!(parse_approval_request(&json!({})).is_none());
        let mut frame = request_frame();
        frame["params"]["approvalId"] = json!("");
        assert!(parse_approval_request(&frame).is_none());
        let mut frame = request_frame();
        frame["params"]["deadline"] = json!(-1.0);
        assert!(parse_approval_request(&frame).is_none());
        let mut frame = request_frame();
        frame["params"]["consequential"] = json!("yes");
        assert!(parse_approval_request(&frame).is_none());
    }

    #[test]
    fn parses_response_branches() {
        assert_eq!(
            parse_approval_response(&json!({
                "approvalId": "a1", "approved": true, "accepted": true,
                "durable": true, "executionPending": true
            }))
            .unwrap(),
            ApprovalResponse::Accepted {
                approved: true,
                execution_pending: true
            }
        );
        assert_eq!(
            parse_approval_response(&json!({
                "approvalId": "a1", "approved": false, "accepted": false,
                "expired": true, "executed": false, "executionState": "not_executed"
            }))
            .unwrap(),
            ApprovalResponse::Expired
        );
        assert_eq!(
            parse_approval_response(&json!({
                "approvalId": "a1", "approved": true, "accepted": true,
                "executed": true, "recovered": true
            }))
            .unwrap(),
            ApprovalResponse::Recovered {
                approved: true,
                executed: true
            }
        );
        assert!(parse_approval_response(&json!({"approvalId": "a1"})).is_err());
        assert!(parse_approval_response(&json!({"approvalId": "a1", "approved": "yes"})).is_err());
    }

    #[test]
    fn maps_rejection_codes_to_fixed_text() {
        assert_eq!(
            approval_rejection_text(&classify_code(Some(-32001), None)),
            "审批已过期"
        );
        assert_eq!(
            approval_rejection_text(&classify_code(Some(-32002), None)),
            "审批已失效，请核对会话后再试"
        );
        let rejection = classify_code(
            Some(-32004),
            Some(json!({"code": "ALREADY_DECIDED", "approvalId": "a1"})),
        );
        assert_eq!(
            approval_rejection_text(&rejection),
            "审批决策无效，请核对会话后再试"
        );
        assert_eq!(
            approval_rejection_text(&classify_code(Some(-32000), None)),
            "审批响应无法识别，请核对会话后再试"
        );
    }

    #[test]
    fn response_text_covers_all_branches() {
        assert_eq!(
            approval_response_text(&ApprovalResponse::Accepted {
                approved: true,
                execution_pending: true
            }),
            "已批准，执行中"
        );
        assert_eq!(
            approval_response_text(&ApprovalResponse::Accepted {
                approved: false,
                execution_pending: false
            }),
            "已拒绝"
        );
        assert_eq!(
            approval_response_text(&ApprovalResponse::Recovered {
                approved: true,
                executed: true
            }),
            "已批准（恢复裁决，已执行）"
        );
        assert_eq!(
            approval_response_text(&ApprovalResponse::Expired),
            "审批已过期"
        );
    }

    #[test]
    fn desk_deduplicates_and_orders() {
        let mut desk = ApprovalDesk::default();
        let request = parse_approval_request(&request_frame()).expect("valid");
        assert!(desk.insert(request.clone()));
        assert!(!desk.insert(request));
        assert_eq!(desk.pending().count(), 1);
    }

    #[test]
    fn desk_single_in_flight_lock() {
        let mut desk = ApprovalDesk::default();
        let request = parse_approval_request(&request_frame()).expect("valid");
        desk.insert(request);
        assert!(desk.begin_respond("a1"));
        assert!(!desk.begin_respond("a1"));
        desk.finish_respond("a1");
        assert!(!desk.begin_respond("missing"));
    }

    #[test]
    fn desk_expire_removes_expired_and_frees_lock() {
        let mut desk = ApprovalDesk::default();
        let mut request = parse_approval_request(&request_frame()).expect("valid");
        request.deadline = 100;
        desk.insert(request);
        assert!(desk.begin_respond("a1"));
        desk.expire(200);
        assert_eq!(desk.pending().count(), 0);
        assert!(!desk.begin_respond("a1"));
    }

    #[test]
    fn desk_decide_and_clear() {
        let mut desk = ApprovalDesk::default();
        let mut request = parse_approval_request(&request_frame()).expect("valid");
        desk.insert(request.clone());
        request.approval_id = "a2".to_owned();
        desk.insert(request);
        assert!(desk.decide("a1"));
        assert_eq!(desk.pending().count(), 1);
        desk.clear();
        assert_eq!(desk.pending().count(), 0);
    }

    #[test]
    fn respond_params_shape() {
        assert_eq!(
            approval_respond_params("a1", true),
            json!({"approvalId": "a1", "approved": true})
        );
    }

    #[test]
    fn classify_respond_result_maps_structured_rejections() {
        assert_eq!(
            classify_respond_result(Err((Some(-32001), None)))
                .unwrap_err()
                .text(),
            "审批已过期"
        );
        assert_eq!(
            classify_respond_result(Err((Some(-32002), None)))
                .unwrap_err()
                .text(),
            "审批已失效，请核对会话后再试"
        );
        assert_eq!(
            classify_respond_result(Err((
                Some(-32004),
                Some(json!({"code": "ALREADY_DECIDED"}))
            )))
            .unwrap_err()
            .text(),
            "审批决策无效，请核对会话后再试"
        );
        assert_eq!(
            classify_respond_result(Err((Some(-32000), None)))
                .unwrap_err()
                .text(),
            "审批响应无法识别，请核对会话后再试"
        );
        assert_eq!(
            classify_respond_result(Err((None, None)))
                .unwrap_err()
                .text(),
            "审批响应无法识别，请核对会话后再试"
        );
    }

    #[test]
    fn classify_respond_result_passes_through_success_branches() {
        assert_eq!(
            classify_respond_result(Ok(json!({
                "approvalId": "a1", "approved": true, "accepted": true,
                "durable": true, "executionPending": true
            })))
            .unwrap(),
            ApprovalResponse::Accepted {
                approved: true,
                execution_pending: true
            }
        );
        assert!(classify_respond_result(Ok(json!({"approvalId": "a1"}))).is_err());
    }
}
