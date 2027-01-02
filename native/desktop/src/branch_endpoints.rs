use serde_json::Value;

use crate::RpcError;

pub(super) const PAGE_LIMIT: u64 = 200;
pub(super) const MAX_PAGES: usize = 10;
const MAX_ID_CHARS: usize = 200;
const MAX_TEXT_CHARS: usize = 4096;
const MAX_DEPTH: u64 = 1_000_000;
const MAX_CURSOR_CHARS: usize = 2048;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

pub(super) const BRANCHES_UNSUPPORTED: &str = "当前内核不支持分支端点读取";
pub(super) const BRANCHES_FAILED: &str = "分支端点读取失败，请稍后重试或重新连接";
pub(super) const BRANCHES_BUSY: &str = "分支端点请求未能发出，请稍后重试";
pub(super) const BRANCHES_INVALID: &str = "分支列表不属于当前会话或格式无法识别";
pub(super) const BRANCHES_ENDPOINT_INVALID: &str = "分支列表包含无法识别的端点";
pub(super) const BRANCHES_DUPLICATE: &str = "分支列表包含重复端点";
pub(super) const BRANCHES_CURSOR_INVALID: &str = "分支列表分页游标无效";
pub(super) const BRANCHES_LEAF_DRIFT: &str = "分支在读取期间持续变化：已重读一次，当前位置仍在改变（正在切换分支或有回合开始），本次列表可能混用两个位置的结果，已放弃；请稍后刷新。";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct BranchEndpoint {
    pub(super) turn_id: String,
    pub(super) status: Option<String>,
    pub(super) started_at: Option<String>,
    pub(super) updated_at: Option<String>,
    pub(super) completed_at: Option<String>,
    pub(super) depth: u64,
    pub(super) fork_turn_id: Option<String>,
    pub(super) branch_turn_id: String,
    pub(super) branch_input_preview: Option<String>,
    pub(super) input_preview: Option<String>,
    pub(super) contains_leaf: bool,
    pub(super) is_leaf: bool,
    pub(super) selectable: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct BranchEndpointPage {
    pub(super) branched: bool,
    pub(super) leaf_turn_id: Option<String>,
    pub(super) turn_count: u64,
    pub(super) endpoints: Vec<BranchEndpoint>,
    pub(super) next_cursor: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct BranchEndpointsView {
    pub(super) branched: bool,
    pub(super) leaf_turn_id: Option<String>,
    pub(super) turn_count: u64,
    pub(super) endpoints: Vec<BranchEndpoint>,
    pub(super) truncated: bool,
}

pub(super) fn branches_error_text(error: &RpcError) -> &'static str {
    if error.code == Some(-32601) {
        return BRANCHES_UNSUPPORTED;
    }
    BRANCHES_FAILED
}

pub(super) fn accepts_branches_read(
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

pub(super) fn branch_endpoint_params(thread_id: &str, cursor: Option<&str>) -> Value {
    let mut params = serde_json::Map::new();
    params.insert("threadId".to_owned(), Value::String(thread_id.to_owned()));
    params.insert("limit".to_owned(), Value::from(PAGE_LIMIT));
    if let Some(cursor) = cursor {
        params.insert("cursor".to_owned(), Value::String(cursor.to_owned()));
    }
    Value::Object(params)
}

fn bounded_text(value: &Value, limit: usize) -> Option<String> {
    let text = value.as_str()?;
    (text.chars().count() <= limit).then(|| text.to_owned())
}

fn optional_text(
    raw: &serde_json::Map<String, Value>,
    key: &str,
    limit: usize,
) -> Option<Option<String>> {
    match raw.get(key) {
        None | Some(Value::Null) => Some(None),
        Some(value) => bounded_text(value, limit).map(Some),
    }
}

fn required_id(value: Option<&Value>, limit: usize) -> Option<String> {
    let text = value?.as_str()?;
    let length = text.chars().count();
    (length > 0 && length <= limit).then(|| text.to_owned())
}

fn safe_uint(value: &Value) -> Option<u64> {
    let number = value.as_u64()?;
    (number <= MAX_SAFE_INTEGER).then_some(number)
}

fn parse_status(value: Option<&Value>) -> Option<Option<String>> {
    match value {
        Some(Value::Null) => Some(None),
        Some(Value::String(status)) => matches!(
            status.as_str(),
            "running" | "completed" | "interrupted" | "blocked" | "error"
        )
        .then(|| Some(status.clone())),
        _ => None,
    }
}

fn parse_endpoint(value: &Value) -> Option<BranchEndpoint> {
    let raw = value.as_object()?;
    let turn_id = required_id(raw.get("turnId"), MAX_ID_CHARS)?;
    let branch_turn_id = required_id(raw.get("branchTurnId"), MAX_ID_CHARS)?;
    let status = parse_status(raw.get("status"))?;
    let started_at = optional_text(raw, "startedAt", MAX_TEXT_CHARS)?;
    let updated_at = optional_text(raw, "updatedAt", MAX_TEXT_CHARS)?;
    let completed_at = optional_text(raw, "completedAt", MAX_TEXT_CHARS)?;
    let fork_turn_id = optional_text(raw, "forkTurnId", MAX_ID_CHARS)?;
    let branch_input_preview = optional_text(raw, "branchInputPreview", MAX_TEXT_CHARS)?;
    let input_preview = optional_text(raw, "inputPreview", MAX_TEXT_CHARS)?;
    let depth = safe_uint(raw.get("depth")?)?;
    if depth > MAX_DEPTH {
        return None;
    }
    let contains_leaf = raw.get("containsLeaf")?.as_bool()?;
    let is_leaf = raw.get("isLeaf")?.as_bool()?;
    let selectable = raw.get("selectable")?.as_bool()?;
    Some(BranchEndpoint {
        turn_id,
        status,
        started_at,
        updated_at,
        completed_at,
        depth,
        fork_turn_id,
        branch_turn_id,
        branch_input_preview,
        input_preview,
        contains_leaf,
        is_leaf,
        selectable,
    })
}

/// 整体校验 `thread/branches/list` 单页回执，口径对齐 Electron `branchPages.ts` 与
/// `useSessionBranches.ts`：归属与顶层类型不符按 `BRANCHES_INVALID` 拒绝，单个端点
/// 损坏按 `BRANCHES_ENDPOINT_INVALID` 拒绝，游标非法按 `BRANCHES_CURSOR_INVALID` 拒绝。
pub(super) fn parse_branch_endpoint_page(
    response: &Value,
    expected_thread_id: &str,
) -> Result<BranchEndpointPage, &'static str> {
    let Some(raw) = response.as_object() else {
        return Err(BRANCHES_INVALID);
    };
    if raw.get("threadId").and_then(Value::as_str) != Some(expected_thread_id) {
        return Err(BRANCHES_INVALID);
    }
    let Some(branched) = raw.get("branched").and_then(Value::as_bool) else {
        return Err(BRANCHES_INVALID);
    };
    let leaf_turn_id = match raw.get("leafTurnId") {
        Some(Value::Null) => None,
        Some(value) => match required_id(Some(value), MAX_ID_CHARS) {
            Some(id) => Some(id),
            None => return Err(BRANCHES_INVALID),
        },
        None => return Err(BRANCHES_INVALID),
    };
    let Some(turn_count) = raw.get("turnCount").and_then(safe_uint) else {
        return Err(BRANCHES_INVALID);
    };
    let Some(items) = raw.get("endpoints").and_then(Value::as_array) else {
        return Err(BRANCHES_INVALID);
    };
    let next_cursor = match raw.get("nextCursor") {
        None | Some(Value::Null) => None,
        Some(Value::String(cursor)) => {
            let length = cursor.chars().count();
            if length == 0 || length > MAX_CURSOR_CHARS {
                return Err(BRANCHES_CURSOR_INVALID);
            }
            Some(cursor.clone())
        }
        Some(_) => return Err(BRANCHES_CURSOR_INVALID),
    };
    let mut endpoints = Vec::with_capacity(items.len());
    for item in items {
        let Some(endpoint) = parse_endpoint(item) else {
            return Err(BRANCHES_ENDPOINT_INVALID);
        };
        endpoints.push(endpoint);
    }
    Ok(BranchEndpointPage {
        branched,
        leaf_turn_id,
        turn_count,
        endpoints,
        next_cursor,
    })
}

pub(super) fn branch_cursor_accepts(next: &str, previous: Option<&str>, seen: &[String]) -> bool {
    !next.is_empty()
        && next.chars().count() <= MAX_CURSOR_CHARS
        && previous != Some(next)
        && !seen.iter().any(|cursor| cursor == next)
}

/// 跨页累积分支端点：逐页核对 `leafTurnId` 是否一致（各页按各自时刻的位置计算，
/// 不一致说明读取期间位置发生了变化），并拒绝跨页重复的端点。
#[derive(Debug)]
pub(super) struct BranchEndpointAccumulator {
    leaf_turn_id: Option<String>,
    branched: bool,
    turn_count: u64,
    endpoints: Vec<BranchEndpoint>,
    pages: usize,
}

impl BranchEndpointAccumulator {
    pub(super) fn new() -> Self {
        Self {
            leaf_turn_id: None,
            branched: false,
            turn_count: 0,
            endpoints: Vec::new(),
            pages: 0,
        }
    }

    pub(super) fn push_page(&mut self, page: BranchEndpointPage) -> Result<(), &'static str> {
        if self.pages == 0 {
            self.leaf_turn_id = page.leaf_turn_id.clone();
            self.branched = page.branched;
            self.turn_count = page.turn_count;
        } else if page.leaf_turn_id != self.leaf_turn_id {
            return Err(BRANCHES_LEAF_DRIFT);
        }
        for endpoint in page.endpoints {
            if self
                .endpoints
                .iter()
                .any(|existing| existing.turn_id == endpoint.turn_id)
            {
                return Err(BRANCHES_DUPLICATE);
            }
            self.endpoints.push(endpoint);
        }
        self.pages += 1;
        Ok(())
    }

    pub(super) fn pages(&self) -> usize {
        self.pages
    }

    pub(super) fn finish(self, truncated: bool) -> BranchEndpointsView {
        BranchEndpointsView {
            branched: self.branched,
            leaf_turn_id: self.leaf_turn_id,
            turn_count: self.turn_count,
            endpoints: self.endpoints,
            truncated,
        }
    }
}

pub(super) fn branch_status_label(status: Option<&str>) -> &'static str {
    match status {
        Some("running") => "运行中",
        Some("completed") => "已完成",
        Some("interrupted") => "已中断",
        Some("blocked") => "已阻塞",
        Some("error") => "出错",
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

    fn endpoint(turn_id: &str) -> Value {
        json!({
            "turnId": turn_id,
            "status": "completed",
            "startedAt": "2027-01-01T00:00:00Z",
            "updatedAt": null,
            "completedAt": "2027-01-01T00:01:00Z",
            "depth": 1,
            "forkTurnId": null,
            "branchTurnId": turn_id,
            "branchInputPreview": "预览",
            "inputPreview": null,
            "containsLeaf": false,
            "isLeaf": false,
            "selectable": true
        })
    }

    fn page(endpoints: Vec<Value>, next_cursor: Value) -> Value {
        json!({
            "threadId": "abc123def456",
            "branched": true,
            "leafTurnId": "turn-1",
            "turnCount": 1,
            "endpoints": endpoints,
            "nextCursor": next_cursor
        })
    }

    #[test]
    fn parses_pages_and_accumulates_endpoints() {
        let parsed = parse_branch_endpoint_page(
            &page(vec![endpoint("turn-1")], Value::Null),
            "abc123def456",
        )
        .expect("valid page");
        assert!(parsed.branched);
        assert_eq!(parsed.leaf_turn_id.as_deref(), Some("turn-1"));
        assert_eq!(parsed.turn_count, 1);
        assert_eq!(parsed.endpoints.len(), 1);
        assert_eq!(
            parsed.endpoints[0].started_at.as_deref(),
            Some("2027-01-01T00:00:00Z")
        );
        assert_eq!(parsed.endpoints[0].updated_at, None);
        assert!(parsed.next_cursor.is_none());

        let mut accumulator = BranchEndpointAccumulator::new();
        accumulator.push_page(parsed).expect("first page");
        let second = parse_branch_endpoint_page(
            &page(vec![endpoint("turn-2")], json!("cursor-2")),
            "abc123def456",
        )
        .expect("valid second page");
        assert_eq!(second.next_cursor.as_deref(), Some("cursor-2"));
        accumulator.push_page(second).expect("second page");
        assert_eq!(accumulator.pages(), 2);
        let view = accumulator.finish(false);
        assert_eq!(view.endpoints.len(), 2);
        assert!(!view.truncated);
        assert_eq!(view.leaf_turn_id.as_deref(), Some("turn-1"));
    }

    #[test]
    fn rejects_invalid_pages_and_endpoints() {
        let mut missing_thread = page(vec![], Value::Null);
        missing_thread.as_object_mut().unwrap().remove("threadId");
        let mut other_thread = page(vec![], Value::Null);
        other_thread["threadId"] = json!("other");
        let mut bad_branched = page(vec![], Value::Null);
        bad_branched["branched"] = json!("yes");
        let mut bad_leaf = page(vec![], Value::Null);
        bad_leaf["leafTurnId"] = json!("x".repeat(MAX_ID_CHARS + 1));
        let mut bad_leaf_null_ok = page(vec![], Value::Null);
        bad_leaf_null_ok["leafTurnId"] = Value::Null;
        let mut bad_count = page(vec![], Value::Null);
        bad_count["turnCount"] = json!(-1);
        let mut bad_count_float = page(vec![], Value::Null);
        bad_count_float["turnCount"] = json!(1.5);
        let mut bad_endpoints = page(vec![], Value::Null);
        bad_endpoints["endpoints"] = json!("turn-1");
        for value in [
            json!([]),
            json!(null),
            missing_thread,
            other_thread,
            bad_branched,
            bad_leaf,
            bad_count,
            bad_count_float,
            bad_endpoints,
        ] {
            assert_eq!(
                parse_branch_endpoint_page(&value, "abc123def456").expect_err("invalid page"),
                BRANCHES_INVALID,
                "{value}"
            );
        }
        parse_branch_endpoint_page(&bad_leaf_null_ok, "abc123def456")
            .expect("null leafTurnId is valid");

        let mut bad_endpoint_cases = Vec::new();
        let mut value = endpoint("turn-1");
        value["status"] = json!("paused");
        bad_endpoint_cases.push(value);
        let mut value = endpoint("turn-1");
        value["depth"] = json!(MAX_DEPTH + 1);
        bad_endpoint_cases.push(value);
        let mut value = endpoint("turn-1");
        value["depth"] = json!(1.5);
        bad_endpoint_cases.push(value);
        let mut value = endpoint("turn-1");
        value["isLeaf"] = json!(1);
        bad_endpoint_cases.push(value);
        let mut value = endpoint("turn-1");
        value["branchTurnId"] = json!("");
        bad_endpoint_cases.push(value);
        let mut value = endpoint("turn-1");
        value["inputPreview"] = json!("x".repeat(MAX_TEXT_CHARS + 1));
        bad_endpoint_cases.push(value);
        let mut value = endpoint("turn-1");
        value.as_object_mut().unwrap().remove("selectable");
        bad_endpoint_cases.push(value);
        let mut value = endpoint("turn-1");
        value["forkTurnId"] = json!(5);
        bad_endpoint_cases.push(value);
        for value in bad_endpoint_cases {
            assert_eq!(
                parse_branch_endpoint_page(&page(vec![value], Value::Null), "abc123def456")
                    .expect_err("invalid endpoint"),
                BRANCHES_ENDPOINT_INVALID
            );
        }

        let mut bad_cursor = page(vec![], json!(""));
        assert_eq!(
            parse_branch_endpoint_page(&bad_cursor, "abc123def456").expect_err("empty cursor"),
            BRANCHES_CURSOR_INVALID
        );
        bad_cursor["nextCursor"] = json!("x".repeat(MAX_CURSOR_CHARS + 1));
        assert_eq!(
            parse_branch_endpoint_page(&bad_cursor, "abc123def456").expect_err("long cursor"),
            BRANCHES_CURSOR_INVALID
        );
        bad_cursor["nextCursor"] = json!(5);
        assert_eq!(
            parse_branch_endpoint_page(&bad_cursor, "abc123def456").expect_err("numeric cursor"),
            BRANCHES_CURSOR_INVALID
        );
    }

    #[test]
    fn detects_drift_duplicates_and_cursor_reuse() {
        let first = parse_branch_endpoint_page(
            &page(vec![endpoint("turn-1")], json!("cursor-1")),
            "abc123def456",
        )
        .expect("first page");
        let mut accumulator = BranchEndpointAccumulator::new();
        accumulator.push_page(first).expect("first page");

        let duplicate = parse_branch_endpoint_page(
            &page(vec![endpoint("turn-1")], Value::Null),
            "abc123def456",
        )
        .expect("duplicate page");
        assert_eq!(
            accumulator.push_page(duplicate).expect_err("duplicate"),
            BRANCHES_DUPLICATE
        );

        let mut drifted_value = page(vec![endpoint("turn-2")], Value::Null);
        drifted_value["leafTurnId"] = json!("turn-2");
        let drifted =
            parse_branch_endpoint_page(&drifted_value, "abc123def456").expect("drift page");
        assert_eq!(
            accumulator.push_page(drifted).expect_err("drift"),
            BRANCHES_LEAF_DRIFT
        );

        let mut seen = Vec::new();
        assert!(branch_cursor_accepts("cursor-1", None, &seen));
        seen.push("cursor-1".to_owned());
        assert!(!branch_cursor_accepts("cursor-1", Some("cursor-1"), &seen));
        assert!(!branch_cursor_accepts("cursor-1", None, &seen));
        assert!(branch_cursor_accepts("cursor-2", Some("cursor-1"), &seen));
        assert!(!branch_cursor_accepts("", None, &seen));
        assert!(!branch_cursor_accepts(
            &"x".repeat(MAX_CURSOR_CHARS + 1),
            None,
            &seen
        ));
    }

    #[test]
    fn maps_errors_without_echo() {
        assert_eq!(
            branches_error_text(&error(Some(-32601))),
            BRANCHES_UNSUPPORTED
        );
        assert_eq!(branches_error_text(&error(Some(-32000))), BRANCHES_FAILED);
        assert_eq!(branches_error_text(&error(None)), BRANCHES_FAILED);
        assert!(!BRANCHES_UNSUPPORTED.contains("private"));
        assert!(!BRANCHES_FAILED.contains("private"));
    }

    #[test]
    fn builds_params_and_guards() {
        let params = branch_endpoint_params("abc123def456", None);
        assert_eq!(params, json!({"threadId": "abc123def456", "limit": 200}));
        let params = branch_endpoint_params("abc123def456", Some("cursor-1"));
        assert_eq!(
            params,
            json!({"threadId": "abc123def456", "limit": 200, "cursor": "cursor-1"})
        );

        assert!(accepts_branches_read(3, 3, 7, 7, "t1", Some("t1")));
        assert!(!accepts_branches_read(2, 3, 7, 7, "t1", Some("t1")));
        assert!(!accepts_branches_read(3, 3, 6, 7, "t1", Some("t1")));
        assert!(!accepts_branches_read(3, 3, 7, 7, "t1", Some("t2")));
        assert!(!accepts_branches_read(3, 3, 7, 7, "t1", None));
    }

    #[test]
    fn labels_statuses() {
        assert_eq!(branch_status_label(Some("running")), "运行中");
        assert_eq!(branch_status_label(Some("completed")), "已完成");
        assert_eq!(branch_status_label(Some("interrupted")), "已中断");
        assert_eq!(branch_status_label(Some("blocked")), "已阻塞");
        assert_eq!(branch_status_label(Some("error")), "出错");
        assert_eq!(branch_status_label(None), "未知");
    }
}
