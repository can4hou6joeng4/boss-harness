use serde_json::Value;

use crate::{RpcError, ThreadRow, valid_display_text};

const MAX_THREAD_ID_CHARS: usize = 200;
const MAX_THREAD_TITLE_CHARS: usize = 500;

pub(super) const NEW_THREAD_TITLE: &str = "新会话";

const THREAD_START_UNSUPPORTED: &str = "当前内核不支持新建会话";
const THREAD_START_REJECTED: &str = "新建会话被拒绝，当前内核无法创建新会话";
const THREAD_START_UNCONFIRMED: &str = "新建会话结果未确认，请刷新会话列表后再试";

pub(super) fn thread_start_params(title: &str) -> Value {
    serde_json::json!({"title": title, "toolPolicy": "readOnly"})
}

pub(super) fn thread_start_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => THREAD_START_UNSUPPORTED,
        Some(_) => THREAD_START_REJECTED,
        None => THREAD_START_UNCONFIRMED,
    }
}

pub(super) fn parse_thread_start_response(response: &Value) -> Result<ThreadRow, String> {
    parse_thread_start(response).map_err(|_| THREAD_START_UNCONFIRMED.to_owned())
}

fn parse_thread_start(response: &Value) -> Result<ThreadRow, String> {
    let thread = response
        .get("thread")
        .ok_or_else(|| "Harness thread/start 响应缺少会话".to_owned())?;
    let id = thread
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_THREAD_ID_CHARS, false))
        .ok_or_else(|| "Harness thread/start 返回无效会话标识".to_owned())?;
    let title = thread
        .get("title")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_THREAD_TITLE_CHARS, true))
        .ok_or_else(|| "Harness thread/start 返回无效会话标题".to_owned())?;
    Ok(ThreadRow {
        id: id.to_owned(),
        title: title.to_owned(),
    })
}

pub(super) fn insert_created_thread(
    rows: &mut Vec<ThreadRow>,
    row: ThreadRow,
    max_rows: usize,
) -> bool {
    if rows.iter().any(|existing| existing.id == row.id) {
        return false;
    }
    if rows.len() >= max_rows {
        rows.pop();
    }
    rows.insert(0, row);
    true
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn thread_row(id: &str, title: &str) -> ThreadRow {
        ThreadRow {
            id: id.to_owned(),
            title: title.to_owned(),
        }
    }

    fn valid_response() -> Value {
        json!({"thread": {"id": "a1b2c3d4e5f6", "title": "新会话", "createdAt": 1}})
    }

    fn rpc_error(code: Option<i64>) -> RpcError {
        RpcError {
            message: format!("rpc error: {}", code.unwrap_or(0)),
            code,
            data: None,
        }
    }

    #[test]
    fn parses_valid_thread_start_response() {
        let row = parse_thread_start(&valid_response()).expect("valid response");
        assert_eq!(row.id, "a1b2c3d4e5f6");
        assert_eq!(row.title, "新会话");
    }

    #[test]
    fn accepts_empty_title_like_the_kernel() {
        let response = json!({"thread": {"id": "t1", "title": ""}});
        let row = parse_thread_start(&response).expect("empty title is valid");
        assert_eq!(row.title, "");
    }

    #[test]
    fn rejects_missing_thread_object() {
        assert!(parse_thread_start(&json!({})).is_err());
        assert!(parse_thread_start(&json!({"thread": null})).is_err());
    }

    #[test]
    fn rejects_invalid_thread_id() {
        for thread in [
            json!({"title": "新会话"}),
            json!({"id": "", "title": "新会话"}),
            json!({"id": 1, "title": "新会话"}),
            json!({"id": "x".repeat(201), "title": "新会话"}),
            json!({"id": "x\ny", "title": "新会话"}),
            json!({"id": "x\u{202e}y", "title": "新会话"}),
        ] {
            assert!(parse_thread_start(&json!({"thread": thread})).is_err());
        }
    }

    #[test]
    fn rejects_invalid_thread_title() {
        for thread in [
            json!({"id": "t1"}),
            json!({"id": "t1", "title": 2}),
            json!({"id": "t1", "title": "x".repeat(501)}),
            json!({"id": "t1", "title": "x\u{0007}"}),
        ] {
            assert!(parse_thread_start(&json!({"thread": thread})).is_err());
        }
    }

    #[test]
    fn boundary_lengths_are_accepted() {
        let response = json!({"thread": {"id": "x".repeat(200), "title": "题".repeat(500)}});
        assert!(parse_thread_start(&response).is_ok());
    }

    #[test]
    fn maps_rpc_errors_to_fixed_text() {
        assert_eq!(
            thread_start_error_text(&rpc_error(Some(-32601))),
            "当前内核不支持新建会话"
        );
        assert_eq!(
            thread_start_error_text(&rpc_error(Some(-32602))),
            "新建会话被拒绝，当前内核无法创建新会话"
        );
        assert_eq!(
            thread_start_error_text(&rpc_error(Some(-32013))),
            "新建会话被拒绝，当前内核无法创建新会话"
        );
        assert_eq!(
            thread_start_error_text(&rpc_error(None)),
            "新建会话结果未确认，请刷新会话列表后再试"
        );
    }

    #[test]
    fn malformed_response_maps_to_unconfirmed_text() {
        let error = parse_thread_start_response(&json!({})).expect_err("malformed response");
        assert_eq!(error, "新建会话结果未确认，请刷新会话列表后再试");
        assert!(!error.contains("thread"));
    }

    #[test]
    fn thread_start_params_use_read_only_policy() {
        let params = thread_start_params("新会话");
        assert_eq!(params["title"], json!("新会话"));
        assert_eq!(params["toolPolicy"], json!("readOnly"));
        assert!(params.get("provider").is_none());
        assert!(params.get("model").is_none());
    }

    #[test]
    fn inserts_created_thread_first_and_deduplicates() {
        let mut rows = vec![thread_row("old", "旧会话")];
        assert!(insert_created_thread(
            &mut rows,
            thread_row("new", "新会话"),
            10
        ));
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0].id, "new");
        assert!(!insert_created_thread(
            &mut rows,
            thread_row("new", "重复"),
            10
        ));
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0].id, "new");
    }

    #[test]
    fn inserts_created_thread_into_empty_list() {
        let mut rows = Vec::new();
        assert!(insert_created_thread(
            &mut rows,
            thread_row("new", "新会话"),
            10
        ));
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].id, "new");
    }

    #[test]
    fn created_thread_insert_respects_row_limit() {
        let mut rows = vec![
            thread_row("a", "A"),
            thread_row("b", "B"),
            thread_row("c", "C"),
        ];
        assert!(insert_created_thread(&mut rows, thread_row("d", "D"), 3));
        assert_eq!(rows.len(), 3);
        assert_eq!(rows[0].id, "d");
        assert_eq!(rows[2].id, "b");
    }
}
