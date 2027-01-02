use serde_json::Value;

use crate::RpcError;

const MAX_CANDIDATES: usize = 100;
const MAX_AGE_SECONDS: u64 = 10 * 365 * 24 * 3600;
const MAX_SAFE_INTEGER: u64 = 9_007_199_254_740_991;

pub(super) const SNAPSHOT_UNSUPPORTED: &str = "当前内核不支持请求快照读取";
pub(super) const SNAPSHOT_FAILED: &str = "请求快照读取失败，请稍后重试或重新连接";
pub(super) const SNAPSHOT_BUSY: &str = "请求快照请求未能发出，请稍后重试";
pub(super) const SNAPSHOT_INVALID: &str = "请求快照扫描回执无法识别";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct SnapshotUsageView {
    pub(super) bytes: u64,
    pub(super) objects: u64,
    pub(super) max_bytes: u64,
    pub(super) max_objects: u64,
    pub(super) max_object_bytes: u64,
    pub(super) remaining_bytes: u64,
    pub(super) remaining_objects: u64,
    pub(super) full: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct SnapshotCandidateView {
    pub(super) id: String,
    pub(super) bytes: u64,
    pub(super) age_seconds: u64,
    pub(super) referenced_thread_count: u64,
    pub(super) referenced_turn_count: u64,
    pub(super) protected: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct RequestSnapshotScanView {
    pub(super) expires_in_seconds: u64,
    pub(super) usage: SnapshotUsageView,
    pub(super) candidate_count: u64,
    pub(super) candidates: Vec<SnapshotCandidateView>,
    pub(super) candidates_truncated: bool,
    pub(super) reference_scan_incomplete: bool,
}

pub(super) fn snapshot_error_text(error: &RpcError) -> &'static str {
    if error.code == Some(-32601) {
        return SNAPSHOT_UNSUPPORTED;
    }
    SNAPSHOT_FAILED
}

pub(super) fn accepts_snapshot_read(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
) -> bool {
    event_generation == current_generation && event_request == current_request
}

fn count(value: Option<&Value>, maximum: u64) -> Option<u64> {
    let number = value?.as_u64()?;
    (number <= maximum).then_some(number)
}

fn snapshot_id(value: Option<&Value>) -> Option<String> {
    let text = value?.as_str()?;
    (text.len() == 64
        && text
            .bytes()
            .all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f')))
    .then(|| text.to_owned())
}

fn read_usage(value: Option<&Value>) -> Option<SnapshotUsageView> {
    let raw = value?.as_object()?;
    let bytes = count(raw.get("bytes"), MAX_SAFE_INTEGER)?;
    let objects = count(raw.get("objects"), MAX_SAFE_INTEGER)?;
    let max_bytes = count(raw.get("maxBytes"), MAX_SAFE_INTEGER)?;
    let max_objects = count(raw.get("maxObjects"), MAX_SAFE_INTEGER)?;
    let max_object_bytes = count(raw.get("maxObjectBytes"), MAX_SAFE_INTEGER)?;
    let remaining_bytes = count(raw.get("remainingBytes"), MAX_SAFE_INTEGER)?;
    let remaining_objects = count(raw.get("remainingObjects"), MAX_SAFE_INTEGER)?;
    if max_bytes < 1 || max_objects < 1 || max_object_bytes < 1 {
        return None;
    }
    if bytes > max_bytes || objects > max_objects {
        return None;
    }
    if remaining_bytes != max_bytes - bytes || remaining_objects != max_objects - objects {
        return None;
    }
    let full = raw.get("full")?.as_bool()?;
    if full != (bytes >= max_bytes || objects >= max_objects) {
        return None;
    }
    Some(SnapshotUsageView {
        bytes,
        objects,
        max_bytes,
        max_objects,
        max_object_bytes,
        remaining_bytes,
        remaining_objects,
        full,
    })
}

fn read_candidate(value: &Value) -> Option<SnapshotCandidateView> {
    let raw = value.as_object()?;
    let id = snapshot_id(raw.get("id"))?;
    let bytes = count(raw.get("bytes"), MAX_SAFE_INTEGER)?;
    let age_seconds = count(raw.get("ageSeconds"), MAX_AGE_SECONDS)?;
    let referenced_thread_count = count(raw.get("referencedThreadCount"), MAX_SAFE_INTEGER)?;
    let referenced_turn_count = count(raw.get("referencedTurnCount"), MAX_SAFE_INTEGER)?;
    let protected = raw.get("protected")?.as_bool()?;
    Some(SnapshotCandidateView {
        id,
        bytes,
        age_seconds,
        referenced_thread_count,
        referenced_turn_count,
        protected,
    })
}

/// 整体校验 `storage/requestSnapshots/read` 回执，口径对齐 Electron
/// `requestSnapshotStorage.ts` 的 `readRequestSnapshotScan`。
pub(super) fn parse_request_snapshot_scan(
    value: &Value,
) -> Result<RequestSnapshotScanView, String> {
    let raw = value.as_object().ok_or(SNAPSHOT_INVALID)?;
    if snapshot_id(raw.get("scanToken")).is_none() {
        return Err(SNAPSHOT_INVALID.to_owned());
    }
    let scanned_at = count(raw.get("scannedAt"), MAX_SAFE_INTEGER);
    if scanned_at.is_none() {
        return Err(SNAPSHOT_INVALID.to_owned());
    }
    let expires_in_seconds = count(raw.get("expiresInSeconds"), MAX_SAFE_INTEGER)
        .filter(|seconds| *seconds >= 1)
        .ok_or(SNAPSHOT_INVALID)?;
    let usage = read_usage(raw.get("usage")).ok_or(SNAPSHOT_INVALID)?;
    let candidate_count =
        count(raw.get("candidateCount"), MAX_SAFE_INTEGER).ok_or(SNAPSHOT_INVALID)?;
    let candidates_truncated = raw
        .get("candidatesTruncated")
        .and_then(Value::as_bool)
        .ok_or(SNAPSHOT_INVALID)?;
    let reference_scan_incomplete = raw
        .get("referenceScanIncomplete")
        .and_then(Value::as_bool)
        .ok_or(SNAPSHOT_INVALID)?;
    let raw_candidates = raw
        .get("candidates")
        .and_then(Value::as_array)
        .ok_or(SNAPSHOT_INVALID)?;
    if raw_candidates.len() > MAX_CANDIDATES {
        return Err(SNAPSHOT_INVALID.to_owned());
    }
    let expected_listed = candidate_count.min(MAX_CANDIDATES as u64);
    if raw_candidates.len() as u64 != expected_listed {
        return Err(SNAPSHOT_INVALID.to_owned());
    }
    if candidates_truncated != (candidate_count > MAX_CANDIDATES as u64) {
        return Err(SNAPSHOT_INVALID.to_owned());
    }
    let mut candidates = Vec::with_capacity(raw_candidates.len());
    for raw_candidate in raw_candidates {
        let candidate = read_candidate(raw_candidate).ok_or(SNAPSHOT_INVALID)?;
        if candidates
            .iter()
            .any(|existing: &SnapshotCandidateView| existing.id == candidate.id)
        {
            return Err(SNAPSHOT_INVALID.to_owned());
        }
        if reference_scan_incomplete && !candidate.protected {
            return Err(SNAPSHOT_INVALID.to_owned());
        }
        candidates.push(candidate);
    }
    Ok(RequestSnapshotScanView {
        expires_in_seconds,
        usage,
        candidate_count,
        candidates,
        candidates_truncated,
        reference_scan_incomplete,
    })
}

pub(super) fn format_storage_bytes(bytes: u64) -> String {
    if bytes < 1024 {
        return format!("{bytes} B");
    }
    let units = ["KiB", "MiB", "GiB", "TiB"];
    let mut value = bytes as f64 / 1024.0;
    let mut unit = 0;
    while value >= 1024.0 && unit < units.len() - 1 {
        value /= 1024.0;
        unit += 1;
    }
    if value >= 10.0 {
        format!("{:.0} {}", value.round(), units[unit])
    } else {
        format!("{:.1} {}", value, units[unit])
    }
}

pub(super) fn format_snapshot_age(age_seconds: u64) -> String {
    if age_seconds < 60 {
        format!("{age_seconds} 秒前")
    } else if age_seconds < 3600 {
        format!("{} 分钟前", age_seconds / 60)
    } else if age_seconds < 86400 {
        format!("{} 小时前", age_seconds / 3600)
    } else {
        format!("{} 天前", age_seconds / 86400)
    }
}

pub(super) fn snapshot_usage_label(usage: &SnapshotUsageView) -> String {
    format!(
        "{} / {} · {} / {} 个",
        format_storage_bytes(usage.bytes),
        format_storage_bytes(usage.max_bytes),
        usage.objects,
        usage.max_objects
    )
}

pub(super) fn snapshot_usage_state_label(usage: &SnapshotUsageView) -> &'static str {
    if usage.full { "已满" } else { "可用" }
}

pub(super) fn short_snapshot_id(id: &str) -> &str {
    id.get(..12).unwrap_or(id)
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

    fn id(ch: char) -> String {
        ch.to_string().repeat(64)
    }

    fn usage() -> Value {
        json!({
            "bytes": 2048,
            "objects": 2,
            "maxBytes": 4096,
            "maxObjects": 4,
            "maxObjectBytes": 1024,
            "remainingBytes": 2048,
            "remainingObjects": 2,
            "full": false
        })
    }

    fn candidate(snapshot: &str) -> Value {
        json!({
            "id": snapshot,
            "bytes": 512,
            "ageSeconds": 120,
            "referencedThreadCount": 0,
            "referencedTurnCount": 0,
            "protected": false
        })
    }

    fn scan(candidates: Vec<Value>, candidate_count: u64) -> Value {
        json!({
            "scanToken": id('a'),
            "scannedAt": 1767300000,
            "expiresInSeconds": 600,
            "usage": usage(),
            "candidateCount": candidate_count,
            "candidates": candidates,
            "candidatesTruncated": false,
            "referenceScanIncomplete": false
        })
    }

    #[test]
    fn parses_valid_scan_and_truncated_scan() {
        let parsed =
            parse_request_snapshot_scan(&scan(vec![candidate(&id('b'))], 1)).expect("valid");
        assert_eq!(parsed.expires_in_seconds, 600);
        assert_eq!(parsed.usage.bytes, 2048);
        assert_eq!(parsed.usage.remaining_objects, 2);
        assert_eq!(parsed.candidate_count, 1);
        assert_eq!(parsed.candidates.len(), 1);
        assert_eq!(parsed.candidates[0].age_seconds, 120);
        assert!(!parsed.candidates_truncated);
        assert!(!parsed.reference_scan_incomplete);

        let mut truncated = scan(vec![candidate(&id('b'))], 101);
        truncated["candidatesTruncated"] = json!(true);
        assert_eq!(
            parse_request_snapshot_scan(&truncated).expect_err("count mismatch"),
            SNAPSHOT_INVALID
        );

        let many: Vec<Value> = (0..100)
            .map(|index| {
                let mut item = candidate(&id('b'));
                item["id"] = json!(format!("{:064x}", index));
                item
            })
            .collect();
        let mut ok = scan(many, 150);
        ok["candidatesTruncated"] = json!(true);
        let parsed = parse_request_snapshot_scan(&ok).expect("truncated valid");
        assert!(parsed.candidates_truncated);
        assert_eq!(parsed.candidates.len(), 100);

        let mut empty = scan(vec![], 0);
        empty["usage"]["full"] = json!(true);
        empty["usage"]["bytes"] = json!(4096);
        empty["usage"]["remainingBytes"] = json!(0);
        empty["usage"]["objects"] = json!(4);
        empty["usage"]["remainingObjects"] = json!(0);
        assert!(
            parse_request_snapshot_scan(&empty)
                .expect("full usage")
                .usage
                .full
        );
    }

    #[test]
    fn rejects_invalid_scans() {
        let mut cases = Vec::new();
        cases.push(json!([]));
        cases.push(json!(null));

        let mut value = scan(vec![], 0);
        value["scanToken"] = json!("abc");
        cases.push(value);

        let mut value = scan(vec![], 0);
        value["scannedAt"] = json!(-1);
        cases.push(value);

        let mut value = scan(vec![], 0);
        value["expiresInSeconds"] = json!(0);
        cases.push(value);

        let mut value = scan(vec![], 0);
        value["candidateCount"] = json!(-1);
        cases.push(value);

        let mut value = scan(vec![], 0);
        value["candidatesTruncated"] = json!("no");
        cases.push(value);

        let mut value = scan(vec![], 0);
        value["referenceScanIncomplete"] = json!(1);
        cases.push(value);

        let mut value = scan(vec![], 0);
        value["candidates"] = json!("none");
        cases.push(value);

        let mut value = scan(vec![], 0);
        value["candidates"] = json!([candidate(&id('b'))]);
        cases.push(value);

        let mut value = scan(vec![candidate(&id('b'))], 1);
        value["usage"]["maxBytes"] = json!(0);
        value["usage"]["bytes"] = json!(0);
        value["usage"]["remainingBytes"] = json!(0);
        cases.push(value);

        let mut value = scan(vec![], 0);
        value["usage"]["remainingBytes"] = json!(1);
        cases.push(value);

        let mut value = scan(vec![], 0);
        value["usage"]["bytes"] = json!(4097);
        value["usage"]["remainingBytes"] = json!(0);
        cases.push(value);

        let mut value = scan(vec![], 0);
        value["usage"]["full"] = json!(true);
        cases.push(value);

        let mut value = scan(vec![], 0);
        value["usage"]["maxObjectBytes"] = json!(0);
        cases.push(value);

        let mut value = scan(vec![candidate(&id('b'))], 1);
        value["candidates"][0]["ageSeconds"] = json!(MAX_AGE_SECONDS + 1);
        cases.push(value);

        let mut value = scan(vec![candidate(&id('b'))], 1);
        value["candidates"][0]["id"] = json!("xyz");
        cases.push(value);

        let mut value = scan(vec![candidate(&id('b')), candidate(&id('b'))], 2);
        cases.push(value);

        let mut value = scan(vec![candidate(&id('b'))], 1);
        value["candidates"][0]["protected"] = json!(1);
        cases.push(value);

        let mut value = scan(vec![candidate(&id('b'))], 1);
        value["referenceScanIncomplete"] = json!(true);
        cases.push(value);

        for value in cases {
            assert_eq!(
                parse_request_snapshot_scan(&value).expect_err("invalid scan"),
                SNAPSHOT_INVALID,
                "{value}"
            );
        }
    }

    #[test]
    fn formats_usage_age_and_ids() {
        assert_eq!(format_storage_bytes(0), "0 B");
        assert_eq!(format_storage_bytes(1023), "1023 B");
        assert_eq!(format_storage_bytes(1024), "1.0 KiB");
        assert_eq!(format_storage_bytes(1536), "1.5 KiB");
        assert_eq!(format_storage_bytes(10 * 1024), "10 KiB");
        assert_eq!(format_storage_bytes(1024 * 1024), "1.0 MiB");
        assert_eq!(format_storage_bytes(5 * 1024 * 1024 * 1024), "5.0 GiB");
        assert_eq!(format_storage_bytes(2048 * 1024 * 1024 * 1024), "2.0 TiB");

        assert_eq!(format_snapshot_age(0), "0 秒前");
        assert_eq!(format_snapshot_age(59), "59 秒前");
        assert_eq!(format_snapshot_age(60), "1 分钟前");
        assert_eq!(format_snapshot_age(3599), "59 分钟前");
        assert_eq!(format_snapshot_age(3600), "1 小时前");
        assert_eq!(format_snapshot_age(86399), "23 小时前");
        assert_eq!(format_snapshot_age(86400), "1 天前");

        let parsed =
            parse_request_snapshot_scan(&scan(vec![candidate(&id('b'))], 1)).expect("valid");
        assert_eq!(
            snapshot_usage_label(&parsed.usage),
            "2.0 KiB / 4.0 KiB · 2 / 4 个"
        );
        assert_eq!(snapshot_usage_state_label(&parsed.usage), "可用");
        assert_eq!(short_snapshot_id(&parsed.candidates[0].id), "bbbbbbbbbbbb");
    }

    #[test]
    fn maps_errors_without_echo() {
        assert_eq!(
            snapshot_error_text(&error(Some(-32601))),
            SNAPSHOT_UNSUPPORTED
        );
        assert_eq!(snapshot_error_text(&error(Some(-32004))), SNAPSHOT_FAILED);
        assert_eq!(snapshot_error_text(&error(None)), SNAPSHOT_FAILED);
        assert!(!SNAPSHOT_UNSUPPORTED.contains("private"));
        assert!(!SNAPSHOT_FAILED.contains("private"));
    }

    #[test]
    fn binds_generation_and_request() {
        assert!(accepts_snapshot_read(2, 2, 5, 5));
        assert!(!accepts_snapshot_read(1, 2, 5, 5));
        assert!(!accepts_snapshot_read(2, 2, 4, 5));
    }
}
