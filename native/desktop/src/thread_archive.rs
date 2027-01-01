use serde_json::Value;

use crate::{RpcError, ThreadRow, valid_display_text};

const MAX_THREAD_ID_CHARS: usize = 200;
const MAX_THREAD_TITLE_CHARS: usize = 500;

const ARCHIVE_UNSUPPORTED: &str = "当前内核不支持归档或恢复会话";
const ARCHIVE_BUSY: &str = "会话正在处理中，请稍后再归档";
const ARCHIVE_UNCONFIRMED: &str = "归档结果未确认，请刷新会话列表后再试";
const UNARCHIVE_UNSUPPORTED: &str = "当前内核不支持归档或恢复会话";
const UNARCHIVE_UNCONFIRMED: &str = "恢复结果未确认，请刷新会话列表后再试";

pub(super) fn thread_archive_params(thread_id: &str) -> Value {
    serde_json::json!({"threadId": thread_id})
}

pub(super) fn archive_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => ARCHIVE_UNSUPPORTED,
        Some(-32004) => ARCHIVE_BUSY,
        _ => ARCHIVE_UNCONFIRMED,
    }
}

pub(super) fn unarchive_error_text(error: &RpcError) -> &'static str {
    match error.code {
        Some(-32601) => UNARCHIVE_UNSUPPORTED,
        _ => UNARCHIVE_UNCONFIRMED,
    }
}

pub(super) fn parse_thread_archive_response(
    response: &Value,
    expected_archived: bool,
) -> Result<ThreadRow, RpcError> {
    parse_thread_echo(response, expected_archived).map_err(RpcError::from)
}

pub(super) fn parse_thread_unarchive_response(
    response: &Value,
    expected_archived: bool,
) -> Result<ThreadRow, RpcError> {
    parse_thread_echo(response, expected_archived).map_err(RpcError::from)
}

fn parse_thread_echo(response: &Value, expected_archived: bool) -> Result<ThreadRow, String> {
    let thread = response
        .get("thread")
        .ok_or_else(|| "Harness 归档响应缺少会话".to_owned())?;
    let archived = thread
        .get("archived")
        .and_then(Value::as_bool)
        .ok_or_else(|| "Harness 归档响应缺少归档标记".to_owned())?;
    if archived != expected_archived {
        return Err("Harness 归档响应归档状态不一致".to_owned());
    }
    let id = thread
        .get("id")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_THREAD_ID_CHARS, false))
        .ok_or_else(|| "Harness 归档响应返回无效会话标识".to_owned())?;
    let title = thread
        .get("title")
        .and_then(Value::as_str)
        .filter(|value| valid_display_text(value, MAX_THREAD_TITLE_CHARS, true))
        .ok_or_else(|| "Harness 归档响应返回无效会话标题".to_owned())?;
    Ok(ThreadRow {
        id: id.to_owned(),
        title: title.to_owned(),
    })
}

pub(super) fn remove_thread_row(rows: &mut Vec<ThreadRow>, thread_id: &str) -> bool {
    let before = rows.len();
    rows.retain(|row| row.id != thread_id);
    rows.len() != before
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
    fn parses_valid_archive_response() {
        let response = json!({"thread": {"id": "t1", "title": "会话", "archived": true}});
        let row = parse_thread_archive_response(&response, true).expect("valid");
        assert_eq!(row.id, "t1");
        assert_eq!(row.title, "会话");
    }

    #[test]
    fn parses_valid_unarchive_response() {
        let response = json!({"thread": {"id": "t2", "title": "", "archived": false}});
        let row = parse_thread_unarchive_response(&response, false).expect("valid");
        assert_eq!(row.id, "t2");
        assert_eq!(row.title, "");
    }

    #[test]
    fn rejects_malformed_responses() {
        for response in [
            json!({}),
            json!({"thread": null}),
            json!({"thread": {"title": "x", "archived": true}}),
            json!({"thread": {"id": "", "title": "x", "archived": true}}),
            json!({"thread": {"id": "x".repeat(201), "title": "x", "archived": true}}),
            json!({"thread": {"id": "t", "title": "x".repeat(501), "archived": true}}),
            json!({"thread": {"id": "t", "title": "x\ny", "archived": true}}),
        ] {
            assert!(parse_thread_archive_response(&response, true).is_err());
            assert!(parse_thread_unarchive_response(&response, false).is_err());
        }
    }

    #[test]
    fn rejects_archived_echo_mismatch() {
        let archived = json!({"thread": {"id": "t1", "title": "会话", "archived": true}});
        let unarchived = json!({"thread": {"id": "t1", "title": "会话", "archived": false}});
        // archive expects archived=true; a false echo is a mismatch
        assert!(parse_thread_archive_response(&archived, true).is_ok());
        assert!(parse_thread_archive_response(&unarchived, true).is_err());
        // unarchive expects archived=false; a true echo is a mismatch
        assert!(parse_thread_unarchive_response(&unarchived, false).is_ok());
        assert!(parse_thread_unarchive_response(&archived, false).is_err());
        // missing archived flag is rejected
        let missing = json!({"thread": {"id": "t1", "title": "会话"}});
        assert!(parse_thread_archive_response(&missing, true).is_err());
    }

    #[test]
    fn archive_error_text_maps_codes() {
        assert_eq!(
            archive_error_text(&rpc_error(Some(-32601))),
            "当前内核不支持归档或恢复会话"
        );
        assert_eq!(
            archive_error_text(&rpc_error(Some(-32004))),
            "会话正在处理中，请稍后再归档"
        );
        assert_eq!(
            archive_error_text(&rpc_error(Some(-32011))),
            "归档结果未确认，请刷新会话列表后再试"
        );
        assert_eq!(
            archive_error_text(&rpc_error(None)),
            "归档结果未确认，请刷新会话列表后再试"
        );
    }

    #[test]
    fn unarchive_error_text_maps_codes() {
        assert_eq!(
            unarchive_error_text(&rpc_error(Some(-32601))),
            "当前内核不支持归档或恢复会话"
        );
        assert_eq!(
            unarchive_error_text(&rpc_error(Some(-32004))),
            "恢复结果未确认，请刷新会话列表后再试"
        );
        assert_eq!(
            unarchive_error_text(&rpc_error(None)),
            "恢复结果未确认，请刷新会话列表后再试"
        );
    }

    #[test]
    fn error_text_never_echoes_raw_message() {
        let text = archive_error_text(&rpc_error(Some(-32004)));
        assert!(!text.contains("rpc error"));
        assert!(!text.contains("threadId"));
    }

    #[test]
    fn archive_params_carry_thread_id_only() {
        let params = thread_archive_params("t1");
        assert_eq!(params, json!({"threadId": "t1"}));
    }

    #[test]
    fn removes_thread_row_by_id() {
        let mut rows = vec![thread_row("a", "A"), thread_row("b", "B")];
        assert!(remove_thread_row(&mut rows, "a"));
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].id, "b");
        assert!(!remove_thread_row(&mut rows, "missing"));
        assert_eq!(rows.len(), 1);
    }
}
