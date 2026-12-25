use serde_json::Value;

use crate::{RpcError, ThreadRow, valid_display_text};

const MAX_THREAD_ID_CHARS: usize = 200;
const MAX_THREAD_TITLE_CHARS: usize = 500;

const RENAME_UNSUPPORTED: &str = "当前内核不支持重命名会话";
const RENAME_REJECTED: &str = "重命名被拒绝，请检查会话标题后再试";
const RENAME_UNCONFIRMED: &str = "重命名结果未确认，请刷新会话列表后再试";

pub(super) fn thread_rename_params(thread_id: &str, name: &str) -> Value {
    serde_json::json!({"threadId": thread_id, "name": name})
}

pub(super) fn rename_name_valid(name: &str) -> bool {
    !name.trim().is_empty()
        && name.trim().chars().count() <= MAX_THREAD_TITLE_CHARS
        && name.chars().all(|character| !character.is_control())
}

pub(super) fn rename_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => RENAME_UNSUPPORTED,
        Some(_) => RENAME_REJECTED,
        None => RENAME_UNCONFIRMED,
    }
}

pub(super) fn parse_thread_rename_response(response: &Value) -> Result<ThreadRow, RpcError> {
    parse_thread_rename(response).map_err(RpcError::from)
}

fn parse_thread_rename(response: &Value) -> Result<ThreadRow, String> {
    let thread = response
        .get("thread")
        .ok_or_else(|| "Harness 重命名响应缺少会话".to_owned())?;
    let id = thread
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_THREAD_ID_CHARS, false))
        .ok_or_else(|| "Harness 重命名响应返回无效会话标识".to_owned())?;
    let title = thread
        .get("title")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_THREAD_TITLE_CHARS, true))
        .ok_or_else(|| "Harness 重命名响应返回无效会话标题".to_owned())?;
    Ok(ThreadRow {
        id: id.to_owned(),
        title: title.to_owned(),
    })
}

pub(super) fn update_thread_title(rows: &mut [ThreadRow], thread_id: &str, title: &str) -> bool {
    let mut updated = false;
    for row in rows.iter_mut() {
        if row.id == thread_id {
            row.title = title.to_owned();
            updated = true;
        }
    }
    updated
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

    fn rpc_error(code: Option<i64>) -> RpcError {
        RpcError {
            message: format!("rpc error: {}", code.unwrap_or(0)),
            code,
            data: None,
        }
    }

    #[test]
    fn parses_valid_rename_response() {
        let response = json!({"thread": {"id": "t1", "title": "新标题"}});
        let row = parse_thread_rename_response(&response).expect("valid");
        assert_eq!(row.id, "t1");
        assert_eq!(row.title, "新标题");
    }

    #[test]
    fn accepts_empty_title_like_the_kernel() {
        let response = json!({"thread": {"id": "t1", "title": ""}});
        let row = parse_thread_rename_response(&response).expect("empty title valid");
        assert_eq!(row.title, "");
    }

    #[test]
    fn rejects_malformed_responses() {
        for response in [
            json!({}),
            json!({"thread": null}),
            json!({"thread": {"title": "x"}}),
            json!({"thread": {"id": "", "title": "x"}}),
            json!({"thread": {"id": "x".repeat(201), "title": "x"}}),
            json!({"thread": {"id": "t", "title": "x".repeat(501)}}),
            json!({"thread": {"id": "t", "title": "x\ny"}}),
            json!({"thread": {"id": "t", "title": 1}}),
        ] {
            assert!(parse_thread_rename_response(&response).is_err());
        }
    }

    #[test]
    fn rename_error_text_maps_codes() {
        assert_eq!(
            rename_error_text(&rpc_error(Some(-32601))),
            "当前内核不支持重命名会话"
        );
        assert_eq!(
            rename_error_text(&rpc_error(Some(-32602))),
            "重命名被拒绝，请检查会话标题后再试"
        );
        assert_eq!(
            rename_error_text(&rpc_error(None)),
            "重命名结果未确认，请刷新会话列表后再试"
        );
    }

    #[test]
    fn rename_params_carry_thread_id_and_name() {
        let params = thread_rename_params("t1", "新标题");
        assert_eq!(params, json!({"threadId": "t1", "name": "新标题"}));
    }

    #[test]
    fn rename_name_validation() {
        assert!(rename_name_valid("新标题"));
        assert!(rename_name_valid("  新标题  "));
        assert!(!rename_name_valid(""));
        assert!(!rename_name_valid("   "));
        assert!(!rename_name_valid(&"x".repeat(501)));
        assert!(rename_name_valid(&"x".repeat(500)));
        assert!(!rename_name_valid("新\n标题"));
    }

    #[test]
    fn updates_matching_thread_title() {
        let mut rows = vec![thread_row("a", "旧"), thread_row("b", "其他")];
        assert!(update_thread_title(&mut rows, "a", "新"));
        assert_eq!(rows[0].title, "新");
        assert_eq!(rows[1].title, "其他");
        assert!(!update_thread_title(&mut rows, "missing", "新"));
    }
}
