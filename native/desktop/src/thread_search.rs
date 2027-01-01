use serde_json::Value;

use crate::{RpcError, valid_display_text};

const MAX_QUERY_CHARS: usize = 200;
const SEARCH_RESULT_LIMIT: usize = 50;
const MAX_MATCHES: usize = 50;
const MAX_THREAD_ID_CHARS: usize = 200;
const MAX_THREAD_TITLE_CHARS: usize = 500;
const MAX_ITEM_ID_CHARS: usize = 128;
const MAX_SNIPPET_CHARS: usize = 280;
const MIN_QUERY_CHARS: usize = 2;

const SEARCH_UNSUPPORTED: &str = "当前内核不支持会话搜索";
const SEARCH_REJECTED: &str = "搜索请求无效，请调整搜索词后再试";
const SEARCH_UNCONFIRMED: &str = "搜索响应无法识别，请重试";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum SearchRole {
    User,
    Agent,
    Tool,
}

impl SearchRole {
    pub(super) fn label(self) -> &'static str {
        match self {
            Self::User => "用户消息",
            Self::Agent => "助手消息",
            Self::Tool => "工具调用",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct SearchMatch {
    pub(super) thread_id: String,
    pub(super) thread_title: String,
    pub(super) item_id: String,
    pub(super) role: SearchRole,
    pub(super) snippet: String,
    pub(super) on_branch: Option<bool>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct SearchResults {
    pub(super) query: String,
    pub(super) matches: Vec<SearchMatch>,
    pub(super) truncated: bool,
}

pub(super) fn search_query_valid(query: &str) -> bool {
    query.trim().chars().count() >= MIN_QUERY_CHARS
        && query.trim().chars().count() <= MAX_QUERY_CHARS
        && query.chars().all(|character| !character.is_control())
}

pub(super) fn thread_search_params(query: &str, include_archived: bool) -> Value {
    serde_json::json!({
        "query": query.trim(),
        "limit": SEARCH_RESULT_LIMIT,
        "includeArchived": include_archived,
    })
}

pub(super) fn search_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => SEARCH_UNSUPPORTED,
        Some(_) => SEARCH_REJECTED,
        None => SEARCH_UNCONFIRMED,
    }
}

pub(super) fn parse_thread_search(response: &Value) -> Result<SearchResults, String> {
    let query = response
        .get("query")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_QUERY_CHARS, false))
        .ok_or_else(|| "Harness thread/search 响应缺少查询词".to_owned())?;
    let matches_value = response
        .get("matches")
        .and_then(Value::as_array)
        .ok_or_else(|| "Harness thread/search 响应缺少匹配列表".to_owned())?;
    if matches_value.len() > MAX_MATCHES {
        return Err("Harness thread/search 响应超过展示上限".to_owned());
    }
    let truncated = match response.get("truncated") {
        None | Some(Value::Null) => false,
        Some(value) => value
            .as_bool()
            .ok_or_else(|| "Harness thread/search 返回无效截断标记".to_owned())?,
    };
    let mut matches = Vec::with_capacity(matches_value.len());
    for item in matches_value {
        let thread_id = projection_field(item.get("threadId"), MAX_THREAD_ID_CHARS)
            .ok_or_else(|| "Harness thread/search 返回无效会话标识".to_owned())?;
        let thread_title = item
            .get("threadTitle")
            .and_then(Value::as_str)
            .filter(|value| valid_display_text(value, MAX_THREAD_TITLE_CHARS, true))
            .ok_or_else(|| "Harness thread/search 返回无效会话标题".to_owned())?;
        let item_id = projection_field(item.get("itemId"), MAX_ITEM_ID_CHARS)
            .ok_or_else(|| "Harness thread/search 返回无效条目标识".to_owned())?;
        let role = match item.get("role").and_then(Value::as_str) {
            Some("user") => SearchRole::User,
            Some("agent") => SearchRole::Agent,
            Some("tool") => SearchRole::Tool,
            _ => return Err("Harness thread/search 返回无效消息角色".to_owned()),
        };
        let snippet = item
            .get("snippet")
            .and_then(Value::as_str)
            .filter(|value| valid_display_text(value, MAX_SNIPPET_CHARS, true))
            .ok_or_else(|| "Harness thread/search 返回无效命中片段".to_owned())?;
        let on_branch = match item.get("onBranch") {
            None | Some(Value::Null) => None,
            Some(value) => Some(
                value
                    .as_bool()
                    .ok_or_else(|| "Harness thread/search 返回无效分支标记".to_owned())?,
            ),
        };
        matches.push(SearchMatch {
            thread_id,
            thread_title: thread_title.to_owned(),
            item_id,
            role,
            snippet: snippet.to_owned(),
            on_branch,
        });
    }
    Ok(SearchResults {
        query: query.to_owned(),
        matches,
        truncated,
    })
}

fn projection_field(value: Option<&Value>, max_chars: usize) -> Option<String> {
    value
        .and_then(Value::as_str)
        .filter(|text| !text.is_empty() && text.chars().count() <= max_chars)
        .filter(|text| valid_display_text(text, max_chars, false))
        .map(str::to_owned)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn valid_response() -> Value {
        json!({
            "query": "薪资",
            "matches": [
                {
                    "threadId": "t1",
                    "threadTitle": "候选人沟通",
                    "itemId": "i1",
                    "role": "user",
                    "snippet": "期望薪资 30k",
                    "onBranch": true,
                },
                {
                    "threadId": "t2",
                    "threadTitle": "",
                    "itemId": "i2",
                    "role": "agent",
                    "snippet": "已记录期望薪资",
                },
                {
                    "threadId": "t3",
                    "threadTitle": "工具会话",
                    "itemId": "i3",
                    "role": "tool",
                    "snippet": "查询了薪资字段",
                },
            ],
            "truncated": false,
        })
    }

    #[test]
    fn parses_valid_search_response() {
        let results = parse_thread_search(&valid_response()).expect("valid response");
        assert_eq!(results.query, "薪资");
        assert_eq!(results.matches.len(), 3);
        assert_eq!(results.matches[0].thread_id, "t1");
        assert_eq!(results.matches[0].role, SearchRole::User);
        assert_eq!(results.matches[0].on_branch, Some(true));
        assert_eq!(results.matches[1].thread_title, "");
        assert_eq!(results.matches[1].on_branch, None);
        assert_eq!(results.matches[2].role, SearchRole::Tool);
        assert!(!results.truncated);
    }

    #[test]
    fn accepts_empty_match_list() {
        let response = json!({"query": "无结果", "matches": [], "truncated": false});
        let results = parse_thread_search(&response).expect("empty matches");
        assert!(results.matches.is_empty());
        assert!(!results.truncated);
    }

    #[test]
    fn rejects_malformed_responses() {
        for response in [
            json!({}),
            json!({"matches": []}),
            json!({"query": "", "matches": []}),
            json!({"query": 1, "matches": []}),
            json!({"query": "x", "matches": {}}),
            json!({"query": "x", "matches": [], "truncated": "yes"}),
        ] {
            assert!(parse_thread_search(&response).is_err());
        }
    }

    #[test]
    fn rejects_invalid_match_fields() {
        let base = |key: &str, value: Value| {
            json!({
                "query": "q",
                "matches": [{
                    "threadId": "t1",
                    "threadTitle": "标题",
                    "itemId": "i1",
                    "role": "user",
                    "snippet": "片段",
                    key: value,
                }],
            })
        };
        for response in [
            base("threadId", json!("")),
            base("threadId", json!("x".repeat(201))),
            base("threadId", json!("t\n1")),
            base("threadTitle", json!("x".repeat(501))),
            base("itemId", json!("")),
            base("itemId", json!("x".repeat(129))),
            base("role", json!("system")),
            base("role", json!(1)),
            base("snippet", json!("x".repeat(281))),
            base("snippet", json!("x\u{200f}")),
            base("onBranch", json!("yes")),
        ] {
            assert!(parse_thread_search(&response).is_err());
        }
    }

    #[test]
    fn rejects_oversized_match_list() {
        let matches: Vec<Value> = (0..51)
            .map(|index| {
                json!({
                    "threadId": format!("t{index}"),
                    "threadTitle": "标题",
                    "itemId": format!("i{index}"),
                    "role": "user",
                    "snippet": "片段",
                })
            })
            .collect();
        let response = json!({"query": "q", "matches": matches, "truncated": true});
        assert!(parse_thread_search(&response).is_err());
    }

    #[test]
    fn boundary_lengths_are_accepted() {
        let response = json!({
            "query": "x".repeat(200),
            "matches": [{
                "threadId": "t".repeat(200),
                "threadTitle": "题".repeat(500),
                "itemId": "i".repeat(128),
                "role": "agent",
                "snippet": "片".repeat(280),
            }],
            "truncated": true,
        });
        let results = parse_thread_search(&response).expect("boundary lengths");
        assert!(results.truncated);
    }

    #[test]
    fn query_validation_matches_kernel_rules() {
        assert!(search_query_valid("薪资"));
        assert!(search_query_valid("  薪资  "));
        assert!(!search_query_valid(""));
        assert!(!search_query_valid("   "));
        assert!(!search_query_valid("薪"));
        assert!(!search_query_valid(&"x".repeat(201)));
        assert!(search_query_valid(&"x".repeat(200)));
        assert!(!search_query_valid("薪资\n期望"));
    }

    #[test]
    fn search_params_match_kernel_contract() {
        let params = thread_search_params("  薪资  ", false);
        assert_eq!(params["query"], json!("薪资"));
        assert_eq!(params["limit"], json!(50));
        assert_eq!(params["includeArchived"], json!(false));
        let params = thread_search_params("薪资", true);
        assert_eq!(params["includeArchived"], json!(true));
    }

    #[test]
    fn error_text_is_fixed_mapping() {
        let rpc_error = |code: Option<i64>| RpcError {
            message: format!("rpc error: {}", code.unwrap_or(0)),
            code,
            data: None,
        };
        assert_eq!(
            search_error_text(&rpc_error(Some(-32601))),
            "当前内核不支持会话搜索"
        );
        assert_eq!(
            search_error_text(&rpc_error(Some(-32602))),
            "搜索请求无效，请调整搜索词后再试"
        );
        assert_eq!(
            search_error_text(&rpc_error(Some(-32010))),
            "搜索请求无效，请调整搜索词后再试"
        );
        assert_eq!(
            search_error_text(&rpc_error(None)),
            "搜索响应无法识别，请重试"
        );
    }

    #[test]
    fn rejects_title_over_kernel_limit() {
        let response = json!({
            "query": "q",
            "matches": [{
                "threadId": "t1",
                "threadTitle": "题".repeat(501),
                "itemId": "i1",
                "role": "user",
                "snippet": "片段",
            }],
        });
        assert!(parse_thread_search(&response).is_err());
    }

    #[test]
    fn accepts_empty_snippet_like_electron() {
        let response = json!({
            "query": "q",
            "matches": [{
                "threadId": "t1",
                "threadTitle": "标题",
                "itemId": "i1",
                "role": "user",
                "snippet": "",
            }],
        });
        assert!(parse_thread_search(&response).is_ok());
    }

    #[test]
    fn role_labels_are_fixed() {
        assert_eq!(SearchRole::User.label(), "用户消息");
        assert_eq!(SearchRole::Agent.label(), "助手消息");
        assert_eq!(SearchRole::Tool.label(), "工具调用");
    }
}
