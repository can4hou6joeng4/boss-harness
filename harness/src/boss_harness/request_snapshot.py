"""实际发出模型请求的持久快照：公开有界摘要 + 私有内容寻址正文。

会话日志只保留可展示、脱敏、有界的摘要（provider/model/effort/thinking/maxTokens、
系统提示各节字节数、工具 schema 摘要、消息条数与 hook 裁剪事实、最终 ``requestFingerprint``），
真正的请求正文写入状态目录下的私有内容寻址文件，条目只以 ``snapshotId`` 关联。
这样既能从日志复核指纹口径，又不把消息正文、系统提示或凭据带进公开日志。

快照只序列化 ``ModelRequest`` 本身：它不含任何凭据或鉴权头（api key 在 ``ModelConfig``，
``recovery_budget`` 是运行期对象），因此正文快照天然与凭据隔离。写入失败时按「未记录即
不发送」处理——不发布条目，也不发起请求；由调用方转成固定的 ``REQUEST_SNAPSHOT_FAILED``。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import os
import secrets
import stat
import threading
import time
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any

from boss_harness.context import _message_fingerprint_payload, request_fingerprint
from boss_harness.item_content import wire_text
from boss_harness.models.types import (
    AssistantMessage, ChatMessage, ModelRequest, ModelTaskContext, TextBlock, ThinkingBlock,
    ToolCallBlock, ToolResultItem, ToolResultsMessage, ToolSpec, UserMessage,
)
from boss_harness.private_files import ensure_private_directory, open_private_file, restrict_private_file
from boss_harness.session import _fsync_directory
from boss_harness.tool_schema import canonical_schema


class RequestSnapshotError(OSError):
    """私有请求快照写入或读取失败；调用方按「未记录即不发送」转成固定错误码。"""

    code = "REQUEST_SNAPSHOT_FAILED"


class RequestSnapshotScanError(RequestSnapshotError):
    """扫描结果不存在、已过期或目录内容已变化；必须重新扫描后才能清理。"""

    code = "REQUEST_SNAPSHOT_SCAN_STALE"


class RequestSnapshotCleanedError(RequestSnapshotError):
    """快照已被宿主清理；与正文损坏或不可读区分，旧条目据此报告「已清理」。"""

    code = "REQUEST_SNAPSHOT_CLEANED"


# 单份正文快照的磁盘上限；超过即拒绝写入（不静默截断，避免重建出失真请求）。
MAX_REQUEST_SNAPSHOT_BYTES = 32 * 1024 * 1024
# 私有目录累计上限；超过后拒绝继续写入，磁盘增长有界。
MAX_REQUEST_SNAPSHOT_STORE_BYTES = 512 * 1024 * 1024
# 私有目录内对象数上限；超过后拒绝继续写入。
MAX_REQUEST_SNAPSHOT_OBJECTS = 4096
# 公开摘要中列举的每条消息上限；再多的只报总数。
MAX_SNAPSHOT_MESSAGE_ROWS = 256
# 公开摘要中列举的工具上限；再多的只报总数。
MAX_SNAPSHOT_TOOL_ROWS = 128
# 单次扫描最多返回的候选数；超出的只报总数，必须分批处理。
MAX_SNAPSHOT_SCAN_CANDIDATES = 100
# 单次清理最多接受的快照标识数。
MAX_SNAPSHOT_DELETE_IDS = 100
# 扫描凭据有效期（秒）；过期后必须重新扫描，不能拿旧结果直接清理。
SNAPSHOT_SCAN_TTL_SECONDS = 3600
# 内存中保留的扫描凭据上限；超出按创建顺序淘汰，避免长期占用。
MAX_SNAPSHOT_SCAN_TOKENS = 8


def _is_snapshot_id(value: Any) -> bool:
    return (isinstance(value, str) and len(value) == 64
            and all(char in "0123456789abcdef" for char in value))


def _reference_counts(references: Mapping[str, Sequence[tuple[str, str | None]]] | None,
                      snapshot_id: str) -> tuple[int, int]:
    """统计引用该快照的会话数与回合数；只把宿主汇总的条目当真，忽略异常形状。"""
    if references is None:
        return 0, 0
    entries = references.get(snapshot_id) or ()
    threads: set[str] = set()
    turns: set[str] = set()
    for item in entries:
        try:
            thread_id, turn_id = item
        except (TypeError, ValueError):
            continue
        if isinstance(thread_id, str) and thread_id:
            threads.add(thread_id)
        if isinstance(turn_id, str) and turn_id:
            turns.add(turn_id)
    return len(threads), len(turns)


def _canonical_json(value: Any) -> bytes:
    """规范 JSON 的 UTF-8 字节；孤立代理项按 U+FFFD 替换，长度不变。"""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        return wire_text(text).encode("utf-8")


def _body_payload(request: ModelRequest) -> dict[str, Any]:
    """实际发出请求的可序列化载荷；不含凭据、鉴权头或 HTTP 原文。

    ``recovery_budget`` 是运行期对象，不参与请求身份，显式排除。``task_context``
    保留全部字段（含 None），使正文快照可逐字节复核。
    """
    return {
        "model": request.model,
        "system": request.system,
        "messages": [_message_fingerprint_payload(message) for message in request.messages],
        "tools": [{"name": tool.name, "description": tool.description,
                   "inputSchema": dict(tool.input_schema),
                   "maxModelResultBytes": tool.max_model_result_bytes} for tool in request.tools],
        "maxTokens": request.max_tokens,
        "effort": request.effort,
        "thinking": dict(request.thinking) if request.thinking is not None else None,
        "taskContext": (None if request.task_context is None
                        else asdict(request.task_context)),
    }


def request_body(request: ModelRequest) -> bytes:
    """把实际发出的请求序列化为可复核正文；读取方据此逐字节复核指纹。"""
    return _canonical_json(_body_payload(request))


def _system_section_digests(prompt: str) -> dict[str, Any]:
    """按行前缀 ``<section id>=`` 拆分系统提示，给出各节字节数；无前缀则整体一节。"""
    sections: dict[str, int] = {}
    current = "system"
    total = 0
    for line in prompt.splitlines(keepends=True):
        head, sep, _ = line.partition("=")
        identifier = head.strip()
        if sep and identifier and identifier.replace("-", "").replace("_", "").isalnum() \
                and identifier.isascii() and len(identifier) <= 64 and line.startswith(identifier + "="):
            current = identifier
        sections[current] = sections.get(current, 0) + len(line.encode("utf-8"))
        total += len(line.encode("utf-8"))
    return {"bytes": total,
            "sections": [{"id": key, "bytes": size} for key, size in sections.items()]}


def _tool_digests(request: ModelRequest) -> dict[str, Any]:
    tools: list[dict[str, Any]] = []
    for tool in request.tools[:MAX_SNAPSHOT_TOOL_ROWS]:
        try:
            schema = canonical_schema(tool.input_schema)
        except (ValueError, TypeError):
            schema = _canonical_json(dict(tool.input_schema)).decode("utf-8", "replace")
        digest = hashlib.sha256(schema.encode("utf-8")).hexdigest()
        tools.append({"name": wire_text(tool.name)[:200], "schemaDigest": digest})
    return {"count": len(request.tools), "tools": tools,
            "truncated": len(request.tools) > MAX_SNAPSHOT_TOOL_ROWS}


def _message_digests(request: ModelRequest) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for message in request.messages[:MAX_SNAPSHOT_MESSAGE_ROWS]:
        if isinstance(message, UserMessage):
            kind, size = "user", len(message.text)
        elif isinstance(message, AssistantMessage):
            kind = "assistant"
            size = sum(len(block.text) for block in message.blocks if hasattr(block, "text"))
        elif isinstance(message, ToolResultsMessage):
            kind = "toolResults"
            size = sum(len(item.content) for item in message.results)
        else:  # pragma: no cover - ChatMessage 只有三类
            kind, size = "unknown", 0
        rows.append({"kind": kind, "chars": size})
    return {"count": len(request.messages), "messages": rows,
            "truncated": len(request.messages) > MAX_SNAPSHOT_MESSAGE_ROWS}


def build_public_summary(provider: str, request: ModelRequest, *, fingerprint: str,
                         thread_id: str | None, turn_id: str | None, request_index: int,
                         dropped_units: tuple[int, ...] = (), before_request_changed: bool = False,
                         steering_applied: bool = False, snapshot_id: str | None = None,
                         snapshot_bytes: int | None = None) -> dict[str, Any]:
    """构造有界、脱敏的公开摘要；只含规模与摘要，不含消息或系统提示正文。"""
    summary: dict[str, Any] = {
        "provider": wire_text(provider)[:64],
        "model": wire_text(request.model)[:200],
        "effort": request.effort,
        "thinking": dict(request.thinking) if request.thinking is not None else None,
        "maxTokens": request.max_tokens,
        "requestFingerprint": fingerprint,
        "threadId": thread_id,
        "turnId": turn_id,
        "requestIndex": request_index,
        "systemPrompt": _system_section_digests(request.system),
        "tools": _tool_digests(request),
        "messages": _message_digests(request),
        "hookFacts": {
            "droppedUnits": [int(index) for index in dropped_units],
            "beforeRequestChanged": bool(before_request_changed),
            "steeringApplied": bool(steering_applied),
        },
    }
    if snapshot_id is not None:
        summary["snapshotId"] = snapshot_id
        summary["snapshotBytes"] = snapshot_bytes
    return summary


class RequestSnapshotStore:
    """私有、有界、内容寻址的请求正文快照目录。"""

    def __init__(self, root: Path, *, max_object_bytes: int = MAX_REQUEST_SNAPSHOT_BYTES,
                 max_store_bytes: int = MAX_REQUEST_SNAPSHOT_STORE_BYTES,
                 max_objects: int = MAX_REQUEST_SNAPSHOT_OBJECTS) -> None:
        if type(max_object_bytes) is not int or max_object_bytes < 1:
            raise ValueError("请求快照单对象上限必须是正整数")
        if type(max_store_bytes) is not int or max_store_bytes < 1:
            raise ValueError("请求快照目录上限必须是正整数")
        if type(max_objects) is not int or max_objects < 1:
            raise ValueError("请求快照对象数上限必须是正整数")
        self.root = root
        self.max_object_bytes = max_object_bytes
        self.max_store_bytes = max_store_bytes
        self.max_objects = max_objects
        self._lock = threading.Lock()
        # scanToken -> 扫描时的候选核对信息与签发时间；只驻留内存。
        self._scans: dict[str, dict[str, Any]] = {}
        ensure_private_directory(self.root)

    def _usage(self) -> tuple[int, int]:
        used_bytes = used_objects = 0
        with os.scandir(self.root) as entries:
            for entry in entries:
                try:
                    observed = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISREG(observed.st_mode):
                    used_bytes += observed.st_size
                    used_objects += 1
        return used_bytes, used_objects

    def _usage_stats(self, used_bytes: int, used_objects: int) -> dict[str, Any]:
        """只暴露容量读数，不暴露目录路径；剩余值不为负。"""
        return {
            "bytes": used_bytes,
            "objects": used_objects,
            "maxBytes": self.max_store_bytes,
            "maxObjects": self.max_objects,
            "maxObjectBytes": self.max_object_bytes,
            "remainingBytes": max(0, self.max_store_bytes - used_bytes),
            "remainingObjects": max(0, self.max_objects - used_objects),
            "full": used_bytes >= self.max_store_bytes or used_objects >= self.max_objects,
        }

    def stats(self) -> dict[str, Any]:
        """读取当前容量读数；只统计常规文件，符号链接与临时文件不计入。"""
        with self._lock:
            try:
                used_bytes, used_objects = self._usage()
            except OSError as error:
                raise RequestSnapshotError("请求快照目录不可读，无法读取容量") from error
        return self._usage_stats(used_bytes, used_objects)

    def _prune_scans(self, now: float) -> None:
        expired = [token for token, record in self._scans.items()
                   if now - record["createdAt"] > SNAPSHOT_SCAN_TTL_SECONDS]
        for token in expired:
            self._scans.pop(token, None)
        while len(self._scans) > MAX_SNAPSHOT_SCAN_TOKENS:
            self._scans.pop(next(iter(self._scans)))

    def scan(self, references: Mapping[str, Sequence[tuple[str, str | None]]] | None = None, *,
             protected_all: bool = False, now: float | None = None) -> dict[str, Any]:
        """宿主持有的只读扫描：返回有界候选、容量读数与一次性清理凭据。

        只有宿主扫描过并登记的快照 id 才会出现在候选里；结果不含路径。
        ``protected_all`` 为真（例如存在无法读取的会话日志）时所有候选都按受保护处理。
        """
        if not isinstance(protected_all, bool):
            raise ValueError("protected_all 必须是布尔值")
        moment = time.time() if now is None else float(now)
        with self._lock:
            try:
                used_bytes = used_objects = 0
                rows: list[tuple[str, int, int, float]] = []
                with os.scandir(self.root) as entries:
                    for entry in entries:
                        try:
                            observed = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if not stat.S_ISREG(observed.st_mode):
                            continue
                        # 容量口径与写入上限一致，统计目录内全部常规文件（含非候选名的残留）。
                        used_bytes += observed.st_size
                        used_objects += 1
                        if _is_snapshot_id(entry.name):
                            rows.append((entry.name, observed.st_size, observed.st_mtime_ns, observed.st_mtime))
            except OSError as error:
                raise RequestSnapshotError("请求快照目录不可读，无法扫描") from error
            rows.sort(key=lambda row: (-max(0.0, moment - row[3]), row[0]))
            candidates: list[dict[str, Any]] = []
            scanned: dict[str, dict[str, Any]] = {}
            for snapshot_id, size, mtime_ns, mtime in rows[:MAX_SNAPSHOT_SCAN_CANDIDATES]:
                thread_count, turn_count = _reference_counts(references, snapshot_id)
                protected = protected_all or thread_count > 0 or turn_count > 0
                candidates.append({
                    "id": snapshot_id,
                    "bytes": size,
                    "ageSeconds": max(0, int(moment - mtime)),
                    "referencedThreadCount": thread_count,
                    "referencedTurnCount": turn_count,
                    "protected": protected,
                })
                scanned[snapshot_id] = {
                    "bytes": size, "mtimeNs": mtime_ns, "protected": protected,
                    "threadCount": thread_count, "turnCount": turn_count,
                }
            token = secrets.token_hex(32)
            self._scans[token] = {"createdAt": moment, "candidates": scanned}
            self._prune_scans(moment)
            return {
                "scanToken": token,
                "scannedAt": int(moment),
                "expiresInSeconds": SNAPSHOT_SCAN_TTL_SECONDS,
                "usage": self._usage_stats(used_bytes, used_objects),
                "candidateCount": len(rows),
                "candidates": candidates,
                "candidatesTruncated": len(rows) > MAX_SNAPSHOT_SCAN_CANDIDATES,
                "referenceScanIncomplete": protected_all,
            }

    def delete(self, scan_token: str, snapshot_ids: Sequence[str], *,
               confirmed_referenced_ids: Sequence[str] = (),
               references: Mapping[str, Sequence[tuple[str, str | None]]] | None = None,
               protected_all: bool = False, now: float | None = None) -> dict[str, Any]:
        """按扫描凭据与宿主重新核对结果清理指定快照；逐项跳过并返回原因。

        只接受扫描结果里的 id；扫描过期要求重新扫描；受保护条目必须逐项列入
        ``confirmed_referenced_ids`` 才清理；清理前逐项重新核对文件类型、大小、mtime
        与宿主引用，任何不一致都跳过并返回原因，不删除。
        """
        if not _is_snapshot_id(scan_token):
            raise ValueError("请求快照扫描凭据无效")
        if isinstance(snapshot_ids, (str, bytes)) or not isinstance(snapshot_ids, Sequence):
            raise ValueError("待清理快照标识必须是数组")
        if not 1 <= len(snapshot_ids) <= MAX_SNAPSHOT_DELETE_IDS:
            raise ValueError(f"待清理快照标识必须是 1 到 {MAX_SNAPSHOT_DELETE_IDS} 个")
        ids: list[str] = []
        for value in snapshot_ids:
            if not _is_snapshot_id(value):
                raise ValueError("请求快照标识无效")
            if value not in ids:
                ids.append(value)
        if (isinstance(confirmed_referenced_ids, (str, bytes))
                or not isinstance(confirmed_referenced_ids, Sequence)):
            raise ValueError("已确认引用的快照标识必须是数组")
        if len(confirmed_referenced_ids) > MAX_SNAPSHOT_DELETE_IDS:
            raise ValueError(f"已确认引用的快照标识不能超过 {MAX_SNAPSHOT_DELETE_IDS} 个")
        confirmed: set[str] = set()
        for value in confirmed_referenced_ids:
            if not _is_snapshot_id(value):
                raise ValueError("请求快照标识无效")
            if value not in ids:
                raise ValueError("已确认引用的快照必须在待清理列表中")
            confirmed.add(value)
        if not isinstance(protected_all, bool):
            raise ValueError("protected_all 必须是布尔值")
        moment = time.time() if now is None else float(now)
        with self._lock:
            record = self._scans.get(scan_token)
            if record is None or moment - record["createdAt"] > SNAPSHOT_SCAN_TTL_SECONDS:
                self._scans.pop(scan_token, None)
                raise RequestSnapshotScanError("请求快照扫描结果已过期或不存在，请重新扫描")
            deleted: list[str] = []
            skipped: list[dict[str, str]] = []
            freed = 0
            scanned = record["candidates"]
            for snapshot_id in ids:
                candidate = scanned.get(snapshot_id)
                if candidate is None:
                    skipped.append({"id": snapshot_id, "reason": "not_in_scan"})
                    continue
                path = self.root / snapshot_id
                try:
                    observed = path.lstat()
                except FileNotFoundError:
                    skipped.append({"id": snapshot_id, "reason": "missing"})
                    continue
                except OSError:
                    skipped.append({"id": snapshot_id, "reason": "unreadable"})
                    continue
                if not stat.S_ISREG(observed.st_mode):
                    skipped.append({"id": snapshot_id, "reason": "not_regular_file"})
                    continue
                if (observed.st_size != candidate["bytes"]
                        or observed.st_mtime_ns != candidate["mtimeNs"]):
                    skipped.append({"id": snapshot_id, "reason": "changed"})
                    continue
                thread_count, turn_count = _reference_counts(references, snapshot_id)
                protected = protected_all or thread_count > 0 or turn_count > 0
                if protected != candidate["protected"]:
                    skipped.append({"id": snapshot_id, "reason": "reference_changed"})
                    continue
                if protected and snapshot_id not in confirmed:
                    skipped.append({"id": snapshot_id, "reason": "referenced_unconfirmed"})
                    continue
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    skipped.append({"id": snapshot_id, "reason": "missing"})
                    continue
                except OSError:
                    skipped.append({"id": snapshot_id, "reason": "unlink_failed"})
                    continue
                deleted.append(snapshot_id)
                freed += observed.st_size
            if deleted:
                try:
                    _fsync_directory(self.root)
                except OSError:
                    pass
                # 目录已变化：本次扫描凭据与其余候选一起作废，需要重新扫描。
                self._scans.clear()
            try:
                used_bytes, used_objects = self._usage()
            except OSError as error:
                raise RequestSnapshotError("请求快照目录不可读，无法读取容量") from error
            return {
                "deletedIds": deleted,
                "freedBytes": freed,
                "skipped": skipped,
                "usage": self._usage_stats(used_bytes, used_objects),
            }

    def _publish(self, data: bytes) -> str:
        digest = hashlib.sha256(data).hexdigest()
        final = self.root / digest
        if final.exists():
            restrict_private_file(final)
            return digest
        with self._lock:
            if final.exists():
                restrict_private_file(final)
                return digest
            if len(data) > self.max_object_bytes:
                raise RequestSnapshotError("请求快照超过单对象磁盘上限，未记录该请求")
            used_bytes, used_objects = self._usage()
            if (used_bytes + len(data) > self.max_store_bytes
                    or used_objects + 1 > self.max_objects):
                raise RequestSnapshotError("请求快照目录已达上限，未记录该请求")
            temporary = self.root / f".tmp-{digest[:12]}-{os.getpid()}-{time.monotonic_ns()}"
            try:
                descriptor = open_private_file(temporary, os.O_WRONLY | os.O_EXCL)
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, final)
                _fsync_directory(self.root)
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
            restrict_private_file(final)
            return digest

    def write(self, data: bytes) -> str:
        """写入正文并返回内容寻址 ``snapshotId``；任何失败都抛 ``RequestSnapshotError``。"""
        if not isinstance(data, bytes) or not data:
            raise RequestSnapshotError("请求快照正文为空")
        try:
            return self._publish(data)
        except RequestSnapshotError:
            raise
        except OSError as error:
            raise RequestSnapshotError("请求快照写入失败，未记录该请求") from error

    def read(self, snapshot_id: str) -> bytes:
        if (not isinstance(snapshot_id, str) or len(snapshot_id) != 64
                or any(char not in "0123456789abcdef" for char in snapshot_id)):
            raise RequestSnapshotError("请求快照标识无效")
        path = self.root / snapshot_id
        try:
            restrict_private_file(path)
            descriptor = open_private_file(path, os.O_RDONLY)
        except FileNotFoundError as error:
            raise RequestSnapshotCleanedError("请求快照已清理，无法核验") from error
        except (OSError, ValueError) as error:
            raise RequestSnapshotError("请求快照不可用，无法核验") from error
        try:
            with os.fdopen(descriptor, "rb") as handle:
                data = handle.read(self.max_object_bytes + 1)
        except OSError as error:
            raise RequestSnapshotError("请求快照不可读，无法核验") from error
        if len(data) > self.max_object_bytes:
            raise RequestSnapshotError("请求快照超过读取上限")
        return data


def _reconstruct_message(payload: dict[str, Any]) -> ChatMessage:
    role = payload.get("role")
    if role == "user":
        return UserMessage(text=str(payload.get("text", "")))
    if role == "toolResults":
        return ToolResultsMessage(results=tuple(
            ToolResultItem(tool_call_id=str(item.get("toolCallId", "")),
                           content=str(item.get("content", "")),
                           is_error=bool(item.get("isError")))
            for item in payload.get("results", ())))
    blocks = payload.get("blocks", ())
    reconstructed: list[Any] = []
    for block in blocks:
        kind = block.get("type")
        if kind == "text":
            reconstructed.append(TextBlock(text=str(block.get("text", ""))))
        elif kind == "thinking":
            reconstructed.append(ThinkingBlock(thinking=str(block.get("thinking", ""))))
        elif kind == "toolCall":
            reconstructed.append(ToolCallBlock(id=str(block.get("id", "")),
                                               name=str(block.get("name", "")),
                                               arguments=dict(block.get("arguments", {}))))
    return AssistantMessage(blocks=tuple(reconstructed), stop_reason="stop")


def reconstruct_payload(body: bytes) -> dict[str, Any]:
    """把正文快照解码回规范载荷字典；损坏时抛 ``RequestSnapshotError``。"""
    try:
        decoded = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise RequestSnapshotError("请求快照正文已损坏，无法核验") from error
    if not isinstance(decoded, dict):
        raise RequestSnapshotError("请求快照正文已损坏，无法核验")
    return decoded


def _task_context(payload: Any) -> ModelTaskContext | None:
    if not isinstance(payload, dict):
        return None
    allowed = {field.name for field in fields(ModelTaskContext)}
    values = {key: value for key, value in payload.items() if key in allowed}
    values.setdefault("purpose", "turn")
    values.setdefault("request_index", 0)
    try:
        return ModelTaskContext(**values)
    except TypeError:
        return None


def reconstruct_request(body: bytes) -> ModelRequest:
    """从正文快照重建 ``ModelRequest``；用于复核指纹。"""
    decoded = reconstruct_payload(body)
    tools = tuple(
        ToolSpec(name=str(tool.get("name", "")), description=str(tool.get("description", "")),
                 input_schema=dict(tool.get("inputSchema", {})),
                 max_model_result_bytes=int(tool.get("maxModelResultBytes", 20 * 1024)))
        for tool in decoded.get("tools", ()))
    messages = tuple(_reconstruct_message(message) for message in decoded.get("messages", ()))
    thinking = decoded.get("thinking")
    return ModelRequest(
        model=str(decoded.get("model", "")),
        system=str(decoded.get("system", "")),
        messages=messages,
        tools=tools,
        max_tokens=int(decoded.get("maxTokens", 64000)),
        effort=decoded.get("effort"),
        thinking=dict(thinking) if isinstance(thinking, dict) else None,
        task_context=_task_context(decoded.get("taskContext")),
    )


def verify_snapshot(provider: str, body: bytes, expected: str) -> dict[str, Any]:
    """复核正文快照：指纹与摘要逐字节一致才 ``verifiable=True``。

    摘要直接对快照正文重算规范 JSON，不依赖重建 ``ModelRequest``，因此对文本型
    历史（含工具签名、续接标记等）都能精确复核；不一致时给出可读的固定码。
    """
    try:
        decoded = reconstruct_payload(body)
    except RequestSnapshotError as error:
        return {"verifiable": False, "code": error.code, "message": str(error)}
    digest = hashlib.sha256(_canonical_json(decoded)).hexdigest()
    if digest == expected:
        return {"verifiable": True, "snapshotDigest": digest}
    return {"verifiable": False, "code": "SNAPSHOT_MISMATCH", "snapshotDigest": digest,
            "message": "快照正文与记录摘要不符"}


def verify_fingerprint(provider: str, body: bytes, expected: str) -> dict[str, Any]:
    """重建请求并重算 ``requestFingerprint``；与 ``expected`` 一致则 ``verifiable=True``。"""
    try:
        request = reconstruct_request(body)
    except RequestSnapshotError as error:
        return {"verifiable": False, "code": error.code, "message": str(error)}
    fingerprint = request_fingerprint(provider, request)
    if fingerprint == expected:
        return {"verifiable": True, "fingerprint": fingerprint}
    return {"verifiable": False, "fingerprint": fingerprint, "code": "SNAPSHOT_MISMATCH",
            "message": "重建请求的指纹与记录不符"}
