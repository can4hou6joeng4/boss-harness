"""Bounded transport projections and content-addressed reads of durable results.

Pi reference: 5ba1cbaf3d96d204d847c84ce235c62dae23e0fd, coding-agent rpc.md,
session-format.md, SessionManager and agent-loop toolResult messages. Adopt the
separation of canonical messages, model context and RPC presentation. Chunked
result references are this project's independent transport contract, not Pi RPC.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from typing import Any

from boss_harness.item_content import decode_cursor_base64, project_item_content, wire_text, wire_value
from boss_harness.models.types import (
    DEFAULT_MODEL_TOOL_RESULT_BYTES, MAX_MODEL_TOOL_RESULT_BYTES, MIN_MODEL_TOOL_RESULT_BYTES,
)
from boss_harness.rpc import RpcError

MAX_INLINE_TOOL_RESULT_BYTES = 64 * 1024
MAX_PAGE_BYTES = 1024 * 1024
DEFAULT_RESULT_CHARS = 16_384
MAX_RESULT_CHARS = 32_768
MODEL_RESULT_READ_CHARS = 8_192
TOOL_EXECUTION_STATES = frozenset({
    "queued", "pending_approval", "approved", "not_approved", "executing",
    "completed", "failed", "not_executed", "outcome_unknown",
})
TOOL_DELIVERY_STATES = frozenset({"not_delivered", "delivery_uncertain", "unknown"})
TOOL_RETRY_STATES = frozenset({"safe", "unsafe", "unknown"})


def tool_execution_state(value: Any) -> str | None:
    return value if isinstance(value, str) and value in TOOL_EXECUTION_STATES else None


def tool_disposition(value: Any) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    delivery, retry = value.get("delivery"), value.get("retry")
    if (not isinstance(delivery, str) or not isinstance(retry, str)
            or delivery not in TOOL_DELIVERY_STATES or retry not in TOOL_RETRY_STATES):
        return None
    return {"delivery": delivery, "retry": retry}


def disposition_for_state(execution_state: str | None, *, write: bool) -> dict[str, str] | None:
    """Expose retry safety from the execution fact; never infer ``safe`` from an error code."""
    if execution_state in {"not_executed", "not_approved"}:
        return {"delivery": "not_delivered", "retry": "safe"}
    if execution_state == "outcome_unknown":
        return {"delivery": "delivery_uncertain", "retry": "unsafe"}
    if execution_state == "failed":
        if write:
            return {"delivery": "unknown", "retry": "unknown"}
        return {"delivery": "not_delivered", "retry": "safe"}
    return None


def result_text(result: Any) -> str:
    """Stable JSON spelling; character offsets are Unicode code points, not bytes."""
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def result_reference(thread_id: str, item_id: str, text: str) -> dict:
    # 持久记录可能含孤立代理项；surrogatepass 让摘要与读取路径对同一文本给出相同结果。
    encoded = text.encode("utf-8", "surrogatepass")
    return {"threadId": thread_id, "itemId": item_id, "encoding": "json",
            "sha256": hashlib.sha256(encoded).hexdigest(), "byteLength": len(encoded),
            "characterLength": len(text)}


def _json_size(value: Any, *, ensure_ascii: bool = False) -> int | None:
    """JSON 拼写的 UTF-8 字节数；无法编码的值返回 None，由调用方按超限处理。"""
    try:
        return len(json.dumps(value, ensure_ascii=ensure_ascii, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError, UnicodeEncodeError):
        return None


def _fits(projected: dict[str, Any], max_bytes: int) -> bool:
    """正常路径按 ensure_ascii=False 输出，兜底路径按 True；两种拼写都必须落在预算内。"""
    plain = _json_size(projected)
    escaped = _json_size(projected, ensure_ascii=True)
    return plain is not None and escaped is not None and plain <= max_bytes and escaped <= max_bytes


def _command_text(value: Any) -> str:
    """命令来自模型输入或持久记录；非字符串按 JSON 拼写投影。"""
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError):
            text = ""
    return wire_text(text)


def _fit_projection(projected: dict[str, Any], max_bytes: int) -> dict[str, Any]:
    """固定字段同样受预算约束：超长 command 保留前缀并标注，可选 source 在必要时让位。"""
    if _fits(projected, max_bytes):
        return projected
    # 截断标记也要计入预算；在加入标记前判断 source 是否放得下，避免标记本身
    # 把恰好合格的投影顶出预算。不可信的持久记录里其他固定字段也可能无界，
    # 因此返回前必须再次核对，而不是由调用方的最终兜底兜住超长内容。
    flagged = {**projected, "commandTruncated": True}
    if not _fits({**flagged, "command": ""}, max_bytes):
        without_source = {key: value for key, value in flagged.items() if key != "source"}
        if _fits(without_source, max_bytes):
            return without_source
        flagged = {**without_source, "commandTruncated": True}
    projected = flagged
    # 留一半预算给结果预览；二分查找 JSON 转义后仍能放下的最长前缀。
    text = _command_text(projected.get("command"))
    low, high = 0, min(len(text), max_bytes // 2)
    while low < high:
        middle = (low + high + 1) // 2
        if _fits({**projected, "command": text[:middle]}, max_bytes):
            low = middle
        else:
            high = middle - 1
    projected["command"] = text[:low]
    return projected


def model_result_content(result: dict, item_id: str | None, *, source: dict | None,
                         max_bytes: int, preview: str,
                         execution_state: str | None = None,
                         disposition: dict[str, str] | None = None,
                         reference_text: str | None = None) -> str:
    """Keep small results structured; replace oversized model payloads with a verifiable reference.

    ``reference_text`` is the canonical durable spelling used by the chunk readers.
    Model projections may sanitize their inline copy, but the reference must identify
    the bytes those readers return; never derive it from the sanitized copy.
    """
    if (type(max_bytes) is not int
            or not MIN_MODEL_TOOL_RESULT_BYTES <= max_bytes <= MAX_MODEL_TOOL_RESULT_BYTES):
        max_bytes = DEFAULT_MODEL_TOOL_RESULT_BYTES
    outcome: dict[str, Any] = {}
    if execution_state is not None:
        outcome["executionState"] = execution_state
    if disposition is not None:
        outcome["disposition"] = disposition
    payload = {**result, **outcome, **({"source": source} if source is not None else {})}
    size = _json_size(payload)
    if size is not None and size <= max_bytes:
        return json.dumps(payload, ensure_ascii=False, allow_nan=False)

    ok = result.get("ok")
    projected: dict[str, Any] = {
        "ok": ok if type(ok) is bool else None,
        "command": result.get("command"),
        "resultOmitted": True,
        **outcome,
    }
    if source is not None:
        projected["source"] = source
    if item_id is not None and 0 < len(item_id) <= 128 and not any(
            "\ud800" <= char <= "\udfff" for char in item_id):
        text = reference_text if reference_text is not None else result_text(wire_value(result))
        reference = result_reference("", item_id, text)
        projected["resultRef"] = {key: reference[key] for key in
                                  ("itemId", "sha256", "byteLength", "characterLength")}
    else:
        # 超出 read_session_tool_result 可接受的 itemId 无法形成有效引用；
        # 不给模型一个必然失败的读取入口。
        projected["resultUnavailable"] = True
    projected = _fit_projection(projected, max_bytes)
    if not _fits(projected, max_bytes):
        # 极端损坏记录仍须守住硬预算；预览与来源都是可丢弃的展示细节。
        minimal = {"ok": projected["ok"], "resultOmitted": True, **outcome,
                   "resultUnavailable": True}
        projected = {key: value for key, value in minimal.items()
                     if value is not None or key == "ok"}

    preview = preview if isinstance(preview, str) else ""
    keep = min(len(preview), max_bytes // 2)
    while True:
        if keep:
            # 摘要本身已经按头尾保留裁过（见 agent.summarize_result）；这里再次裁剪时也得保留尾部，
            # 否则两层预算只要不巧重叠，尾部的 recovery 与 total 会静默消失。
            projected["resultPreview"] = _clip_preview_tail(preview, keep)
        candidate = json.dumps(projected, ensure_ascii=False, allow_nan=False)
        try:
            if len(candidate.encode("utf-8")) <= max_bytes:
                return candidate
        except UnicodeEncodeError:
            pass
        projected.pop("resultPreview", None)
        if keep <= 1:
            escaped = json.dumps(projected, ensure_ascii=True, allow_nan=False)
            if len(escaped.encode("ascii")) <= max_bytes:
                return escaped
            return json.dumps({"ok": projected["ok"], "resultOmitted": True,
                               "resultUnavailable": True}, ensure_ascii=True, allow_nan=False)
        keep //= 2


PREVIEW_TAIL_CHARS = 512
"""二次裁剪时留给预览尾部的字符预算。

摘要里最有价值的是尾部的 ``recovery=``、最后几条记录与 ``total``，只保留头部会把它们切掉。
"""


def _clip_preview_tail(preview: str, keep: int) -> str:
    """预览裁剪同样保留头尾。

    ``keep`` 过小时尾部最多分到一半，不会把头部预算整个让给尾部：头部通常只有
    ``ok=true command=...``，结尾的错误原因与总数更重要，但也要留得下开头。
    """
    # 零或负预算不能落到切片语法：`preview[-0:]` 是整个字符串，裁剪会反而变长。
    if keep <= 0:
        return ""
    if len(preview) <= keep:
        return preview
    tail = min(PREVIEW_TAIL_CHARS, keep // 2)
    if tail <= 0:
        return preview[:keep]
    return preview[:keep - tail] + preview[-tail:]


def _merge_outcome(existing: str, execution_state: str | None,
                   disposition: dict[str, str] | None, limit: int) -> str | None:
    """Add outcome fields to a legacy projection; None means re-project from the source."""
    if execution_state is None and disposition is None:
        return existing
    try:
        parsed = json.loads(existing)
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(parsed, dict):
        return None
    changed = False
    if execution_state is not None and parsed.get("executionState") != execution_state:
        parsed["executionState"] = execution_state
        changed = True
    if disposition is not None and parsed.get("disposition") != disposition:
        parsed["disposition"] = disposition
        changed = True
    if not changed:
        return existing
    try:
        candidate = json.dumps(parsed, ensure_ascii=False, allow_nan=False)
        if len(candidate.encode("utf-8")) <= limit:
            return candidate
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError):
        pass
    return None


LEGACY_WRITE_TOOLS = frozenset({"boss_hr_greet", "boss_hr_resume"})


def model_result_for_item(item: dict, write_tools: frozenset[str] = LEGACY_WRITE_TOOLS) -> str:
    """Bound legacy history projections without changing their durable source records.

    持久记录可能含孤立代理项（损坏记录、``surrogateescape`` 路径或旧版本写入）。
    ``_json_size`` 对不可编码值返回 None，坏字符会让本可内联的小结果被误判为超限；
    兜底转义则把非法 ``\\uD800`` 送进模型请求。这里与 RPC 展示、导出和压缩材料
    统一按 ``wire_text`` 约定降级：长度不变，干净记录逐字节不变。
    """
    limit = item.get("modelResultLimitBytes", DEFAULT_MODEL_TOOL_RESULT_BYTES)
    if type(limit) is not int or not MIN_MODEL_TOOL_RESULT_BYTES <= limit <= MAX_MODEL_TOOL_RESULT_BYTES:
        limit = DEFAULT_MODEL_TOOL_RESULT_BYTES
    execution_state = tool_execution_state(item.get("executionState"))
    disposition = tool_disposition(item.get("disposition"))
    # 旧版失败条目没有 disposition；工具名是最强证据，不能从审批对象形态猜测重试安全。
    if disposition is None and execution_state == "failed":
        tool_name = item.get("toolName")
        if isinstance(tool_name, str) and tool_name:
            disposition = ({"delivery": "unknown", "retry": "unknown"}
                           if tool_name in write_tools
                           else disposition_for_state("failed", write=False))
    if disposition is None and execution_state in {"not_executed", "not_approved", "outcome_unknown"}:
        disposition = disposition_for_state(execution_state, write=False)
    existing = item.get("modelResult")
    if isinstance(existing, str):
        existing = wire_text(existing)
        try:
            if len(existing.encode("utf-8")) <= limit:
                merged = _merge_outcome(existing, execution_state, disposition, limit)
                if merged is not None:
                    return merged
        except UnicodeEncodeError:
            pass
    summary = item.get("resultSummary")
    preview = wire_text(summary) if isinstance(summary, str) else summary
    result = item.get("result")
    if isinstance(result, dict) and isinstance(item.get("id"), str):
        source = item.get("source")
        return model_result_content(wire_value(result), item["id"],
                                    source=wire_value(source) if isinstance(source, dict) else source,
                                    max_bytes=limit, preview=preview,
                                    execution_state=execution_state, disposition=disposition,
                                    reference_text=canonical_result_text(result))
    # 缺失 result 的结算记录（进程中断后的启动恢复、恢复会话里的审批拒绝/失效）
    # 只有 resultSummary 与 errorCode。沿用 model_result_content({}) 会在预算内
    # 直接返回 "{}"，模型看不到「未执行」「被拒绝」或「结果不确定」，可能把
    # 写操作当成空结果重试。
    text = preview if isinstance(preview, str) and preview else (existing or "")
    return _unavailable_result(item, limit, text,
                               execution_state=execution_state, disposition=disposition)


def _unavailable_result(item: dict, limit: int, preview: str, *,
                        execution_state: str | None = None,
                        disposition: dict[str, str] | None = None) -> str:
    """缺失结果的预算内投影：保留状态、错误码与持久摘要。"""
    content: dict[str, Any] = {
        "ok": False if item.get("status") == "failed" else None,
        "resultUnavailable": True,
    }
    if execution_state is not None:
        content["executionState"] = execution_state
    if disposition is not None:
        content["disposition"] = disposition
    code = item.get("errorCode")
    if isinstance(code, str) and code:
        # 与 project_item 同限：持久记录可能携带上游整段文本，未截断会让
        # 单条缺失结果的投影超出模型预算，进而卡住整个上下文检查。
        content["errorCode"] = wire_text(code[:128])
    preview = preview if isinstance(preview, str) else ""
    if preview:
        content["resultPreview"] = preview
    if _fits(content, limit):
        return json.dumps(content, ensure_ascii=False, allow_nan=False)
    # 摘要本身可能接近预算：减半重试，仍放不下就只保留结构字段。
    keep = min(len(preview), max(1, limit // 2))
    while keep > 1:
        content["resultPreview"] = preview[:keep]
        if _fits(content, limit):
            return json.dumps(content, ensure_ascii=False, allow_nan=False)
        keep //= 2
    content.pop("resultPreview", None)
    if not _fits(content, limit):
        # 截断后的结构字段在最小预算内总能放下；仍按同一判据兜底，避免将来
        # 新增字段悄悄突破预算。
        content.pop("errorCode", None)
    return json.dumps(content, ensure_ascii=True, allow_nan=False)



def project_error(error: dict | None) -> dict | None:
    """An error preview must not reintroduce an omitted result's large body."""
    if error is None:
        return None
    if wire_size(error) <= 4096:
        return wire_value(error)
    preview = {key: str(error.get(key) or "")[:maximum]
               for key, maximum in (("code", 128), ("message", 2000), ("recovery_action", 1000))}
    return wire_value({**preview, "detailsOmitted": True})


def project_item(thread_id: str, item: dict, *, snapshot_id: str | None = None) -> dict:
    """Never mutate durable/model history while preparing renderer-facing items."""
    projected = {key: value for key, value in item.items()
                 if key not in {"modelResult", "modelResultLimitBytes", "resultOmitted", "resultRef",
                                "_anthropicContinuation"}}
    projected = project_item_content(thread_id, projected, snapshot_id=snapshot_id)
    result = item.get("result")
    if isinstance(result, dict):
        text = canonical_result_text(result)
        if len(text.encode("utf-8", "surrogatepass")) > MAX_INLINE_TOOL_RESULT_BYTES:
            projected.pop("result", None)
            projected.update(resultOmitted=True, resultRef=result_reference(thread_id, str(item["id"]), text))
            for key, maximum in (("errorCode", 128), ("recoveryAction", 1000), ("resultSummary", 4000)):
                if key in projected:
                    projected[key] = wire_text(str(projected[key])[:maximum]) if projected[key] is not None else None
    return wire_value(projected)


def wire_size(value: Any) -> int:
    """Match the transport JSON spelling, leaving room for response ID and framing."""
    try:
        return len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")) + 512
    except UnicodeEncodeError:
        # 含孤立代理项的值无法写成 JSON-RPC 帧：按超过任何预算处理，由调用方省略或分页。
        return MAX_PAGE_BYTES + 1


def _cursor(reference: dict, offset: int) -> str:
    data = [reference["threadId"], reference["itemId"], reference["sha256"], offset]
    # 标识符可能来自损坏记录；ASCII 转义让孤立代理项不破坏游标生成，
    # 解码后仍与原始标识符相等，绑定校验无需放宽。
    encoded = json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return "tr1_" + base64.urlsafe_b64encode(encoded.encode("ascii")).decode().rstrip("=")


def canonical_result_text(result: dict) -> str:
    """Durable JSON spelling shared by references and both chunk-read routes.

    Damaged legacy records may contain values the strict JSON writer rejects; use
    the transport-safe projection so every reference is readable by the same rules.
    """
    return result_text(wire_value(result))


def read_result_chunk(thread_id: str, item: dict, *, sha256: str, cursor: str | None = None,
                      limit: int = DEFAULT_RESULT_CHARS) -> dict:
    if type(limit) is not int or not 1 <= limit <= MAX_RESULT_CHARS:
        raise ValueError(f"limit 必须是 1 到 {MAX_RESULT_CHARS} 的整数")
    if item.get("kind") != "toolCall" or not isinstance(item.get("result"), dict):
        raise ValueError("该条目没有可读取的完整工具结果")
    if not isinstance(sha256, str) or re.fullmatch(r"[a-f0-9]{64}", sha256) is None:
        raise ValueError("sha256 必须是结果引用中的 64 位小写十六进制摘要")
    text = canonical_result_text(item["result"])
    reference = result_reference(thread_id, str(item["id"]), text)
    if sha256 != reference["sha256"]:
        raise RpcError(-32011, "工具结果已变化，请重新读取条目并确认新结果引用",
                       {"code": "STALE_RESULT", "currentRef": reference})
    # 引用已按全文校验过：分块函数复用同一份摘要，不再把整段文本哈希第二遍。
    return read_result_text_chunk(thread_id, str(item["id"]), text, sha256=sha256,
                                  cursor=cursor, limit=limit, reference=reference)


def read_result_text_chunk(thread_id: str, item_id: str, text: str, *, sha256: str,
                           cursor: str | None = None, limit: int = DEFAULT_RESULT_CHARS,
                           reference: dict[str, Any] | None = None) -> dict:
    if type(limit) is not int or not 1 <= limit <= MAX_RESULT_CHARS:
        raise ValueError(f"limit 必须是 1 到 {MAX_RESULT_CHARS} 的整数")
    if reference is None:
        reference = result_reference(thread_id, item_id, text)
    if not isinstance(sha256, str) or sha256 != reference["sha256"]:
        raise RpcError(-32011, "工具结果已变化，请重新读取条目并确认新结果引用",
                       {"code": "STALE_RESULT", "currentRef": reference})
    offset = 0
    if cursor is not None:
        try:
            if not isinstance(cursor, str) or not cursor.startswith("tr1_") or len(cursor) > 2048:
                raise ValueError()
            encoded = cursor[4:]
            value = json.loads(decode_cursor_base64(encoded))
            if (not isinstance(value, list) or len(value) != 4
                    or value[:3] != [thread_id, item_id, reference["sha256"]]
                    or type(value[3]) is not int or not 0 <= value[3] < len(text)):
                raise ValueError()
            offset = value[3]
        except (ValueError, TypeError, UnicodeDecodeError, binascii.Error, RecursionError):
            raise ValueError("工具结果游标无效、归属不匹配或结果已变化") from None
    end = min(offset + limit, len(text))
    return {"text": wire_text(text[offset:end]), "offset": offset, "resultRef": reference,
            "nextCursor": _cursor(reference, end) if end < len(text) else None}


TOOL_RESULT_ENVELOPE_KIND = "tool-result"
TOOL_RESULT_PROVENANCE_LIMITS = (("tool", 200), ("ref", 256), ("queriedAt", 64))


def _bounded_provenance_text(value: Any, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    text = wire_text(value[:limit])
    return text if text else None


def tool_result_provenance(source: Any = None, *, tool: Any = None) -> dict[str, str]:
    """Project durable provenance to the fixed, bounded envelope attribute set."""
    provenance: dict[str, str] = {}
    if isinstance(source, dict):
        for key, limit in TOOL_RESULT_PROVENANCE_LIMITS:
            if key == "tool" and "tool" in provenance:
                continue
            text = _bounded_provenance_text(source.get(key), limit)
            if text is not None:
                provenance[key] = text
    if "tool" not in provenance:
        text = _bounded_provenance_text(tool, 200)
        if text is not None:
            provenance["tool"] = text
    return provenance


def _envelope_attribute(value: str) -> str:
    encoded = json.dumps(value, ensure_ascii=False)
    return (encoded.replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("&", "\\u0026"))


def _tool_result_boundary(provenance: dict[str, str], body: bytes) -> str:
    metadata = json.dumps(
        {"kind": TOOL_RESULT_ENVELOPE_KIND, **provenance, "bytes": len(body)},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(metadata + b"\0" + body).hexdigest()


def untrusted_tool_result_content(content: str, *, source: Any = None, tool: Any = None) -> str:
    """Wrap raw model-visible tool result JSON as untrusted external data.

    The body stays byte-for-byte text; only bounded provenance attributes and the
    deterministic boundary are added around it. The boundary is derived from the
    exact projected metadata and UTF-8 body so tool/platform text cannot forge a
    matching closing tag.
    """
    if not isinstance(content, str):
        raise ValueError("tool-result 的 content 必须是字符串")
    content = wire_text(content)
    body = content.encode("utf-8")
    provenance = tool_result_provenance(source, tool=tool)
    boundary = _tool_result_boundary(provenance, body)
    attributes = "".join(f" {key}={_envelope_attribute(value)}" for key, value in provenance.items())
    opening = f'<tool-result{attributes} bytes="{len(body)}" boundary="{boundary}">'
    closing = f'</tool-result boundary="{boundary}">'
    return f"{opening}\n{content}\n{closing}"


def untrusted_tool_result_for_item(item: dict, write_tools: frozenset[str] = LEGACY_WRITE_TOOLS) -> str:
    """Return the model-visible tool result for a persisted item inside its envelope."""
    content = model_result_for_item(item, write_tools=write_tools)
    source = item.get("source") if isinstance(item, dict) else None
    tool = item.get("toolName") if isinstance(item, dict) else None
    return untrusted_tool_result_content(content, source=source, tool=tool)
