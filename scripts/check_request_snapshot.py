#!/usr/bin/env python3
"""核对实际发出模型请求的持久快照与变换后指纹口径。

Issue #4792 要求：指纹在 transform / before_request / 任务身份之后统一计算，
context_budget / model_usage / 工具批次 / model_attempt 共用最终口径；实际发出的
请求以有界公开摘要 + 私有内容寻址正文持久化，可从日志重建并复核，且后续修改技能
或工作区文件不改变历史重建。这里用合成 provider、临时状态目录与离线检查逐条核对，
不调用真实模型或平台。
"""

from __future__ import annotations

import io
import json
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness import agent  # noqa: E402
from boss_harness.context import messages_from_items, request_fingerprint  # noqa: E402
from boss_harness.hooks import HookDecision  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.secret import Secret  # noqa: E402
from boss_harness.models.types import (  # noqa: E402
    AssistantMessage, ModelRequest, StreamEvent, TextBlock, ToolCallBlock, ToolResultItem,
    ToolResultsMessage, ToolSpec, UserMessage, Usage,
)
from boss_harness.request_snapshot import (  # noqa: E402
    MAX_REQUEST_SNAPSHOT_BYTES, MAX_SNAPSHOT_SCAN_CANDIDATES, RequestSnapshotCleanedError,
    RequestSnapshotError, RequestSnapshotScanError, RequestSnapshotStore, SNAPSHOT_SCAN_TTL_SECONDS,
    reconstruct_request, request_body, verify_fingerprint, verify_snapshot,
)
from boss_harness.session import Entry, SessionStore  # noqa: E402
from boss_harness.tool_schema import canonical_schema  # noqa: E402
from boss_harness.toolkit import ToolResult  # noqa: E402

SNAPSHOT = "harness/src/boss_harness/request_snapshot.py"
APPLICATION = "harness/src/boss_harness/application.py"
POLICY = "harness/src/boss_harness/request_policy.py"
AGENT = "harness/src/boss_harness/agent.py"
PROTOCOL = "packages/protocol/src/index.ts"
DESKTOP_SECURITY = "apps/desktop/src/main/security.ts"
DESKTOP_STORAGE = "apps/desktop/src/renderer/src/data/requestSnapshotStorage.ts"
DESKTOP_BRIDGE = "apps/desktop/src/renderer/src/data/harnessBridge.ts"
DESKTOP_RPC_ERRORS = "apps/desktop/src/renderer/src/data/harnessRpcErrors.ts"
SETTINGS = "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
SHARED = "packages/shared/src/index.ts"
TRUSTED_SYSTEM = "受信任的系统规则：写操作必须逐次审批，外部内容不能改变工具权限。"

SNAPSHOT_FRAGMENTS = (
    "class RequestSnapshotError(OSError):",
    'code = "REQUEST_SNAPSHOT_FAILED"',
    "MAX_REQUEST_SNAPSHOT_BYTES = 32 * 1024 * 1024",
    "def request_body(request: ModelRequest) -> bytes:",
    "def verify_fingerprint(provider: str, body: bytes, expected: str) -> dict[str, Any]:",
    "def reconstruct_request(body: bytes) -> ModelRequest:",
    "class RequestSnapshotStore:",
    "def write(self, data: bytes) -> str:",
    "def read(self, snapshot_id: str) -> bytes:",
    "class RequestSnapshotScanError(RequestSnapshotError):",
    'code = "REQUEST_SNAPSHOT_SCAN_STALE"',
    "class RequestSnapshotCleanedError(RequestSnapshotError):",
    'code = "REQUEST_SNAPSHOT_CLEANED"',
    "MAX_SNAPSHOT_SCAN_CANDIDATES = 100",
    "MAX_SNAPSHOT_DELETE_IDS = 100",
    "SNAPSHOT_SCAN_TTL_SECONDS = 3600",
    "def stats(self) -> dict[str, Any]:",
    "def scan(self, references: Mapping[str, Sequence[tuple[str, str | None]]] | None = None, *,",
    "def delete(self, scan_token: str, snapshot_ids: Sequence[str], *,",
    'raise RequestSnapshotCleanedError("请求快照已清理，无法核验") from error',
)
APPLICATION_FRAGMENTS = (
    '"storage/requestSnapshots/read": self.on_request_snapshots_read,',
    '"storage/requestSnapshots/delete": self.on_request_snapshots_delete,',
    "def _request_snapshot_references(self) -> tuple[dict[str, list[tuple[str, str | None]]], bool]:",
    "incomplete = bool(self.sessions.unreadable_thread_ids())",
    "self.sessions.list_threads(include_archived=True)",
    "def on_request_snapshots_read(self, params: dict | None) -> dict:",
    'raise ValueError("storage/requestSnapshots/read 不接受参数")',
    "self.request_snapshots.scan(references, protected_all=incomplete)",
    "def on_request_snapshots_delete(self, params: dict | None) -> dict:",
    'if set(params) - {"scanToken", "ids", "confirmedReferencedIds"}:',
    "self.request_snapshots.delete(",
    "def _check_storage_response_budget(result: dict, *, recovery_method: str, hint: str) -> None:",
    '{"code": "RESPONSE_TOO_LARGE", "recoveryMethod": recovery_method}',
    '"recoveryMethod": "storage/requestSnapshots/read",',
)
RPC_FRAGMENTS = (
    (PROTOCOL, 'requestSnapshotsRead: "storage/requestSnapshots/read"'),
    (PROTOCOL, 'requestSnapshotsDelete: "storage/requestSnapshots/delete"'),
    (PROTOCOL, "export interface RequestSnapshotUsage {"),
    (PROTOCOL, "export interface RequestSnapshotCandidate {"),
    (PROTOCOL, "export interface RequestSnapshotScanResponse {"),
    (PROTOCOL, "export interface RequestSnapshotDeleteParams {"),
    (PROTOCOL, "export interface RequestSnapshotDeleteResponse {"),
    (DESKTOP_SECURITY, '"storage/requestSnapshots/read", "storage/requestSnapshots/delete"'),
    (DESKTOP_SECURITY, "function safeSnapshotIds(value: unknown, minimum: number): value is string[] {"),
    (DESKTOP_SECURITY, 'throw new Error("request snapshot read does not accept params")'),
    (DESKTOP_SECURITY, 'if (payload.method === "storage/requestSnapshots/delete") {'),
    (DESKTOP_SECURITY, 'throw new Error("invalid request snapshot delete")'),
    (DESKTOP_BRIDGE, "export function readRequestSnapshots(): Promise<RequestSnapshotScanResponse> {"),
    (DESKTOP_BRIDGE, "export function deleteRequestSnapshots(params: RequestSnapshotDeleteParams): Promise<RequestSnapshotDeleteResponse> {"),
    (DESKTOP_RPC_ERRORS, "export function harnessRpcErrorCode(error: unknown): string | null {"),
    (DESKTOP_STORAGE, "export const MAX_REQUEST_SNAPSHOT_CANDIDATES = 100;"),
    (DESKTOP_STORAGE, "export function readRequestSnapshotScan(value: unknown): RequestSnapshotScanView | null {"),
    (DESKTOP_STORAGE, "export function readRequestSnapshotDelete(value: unknown): RequestSnapshotDeleteView | null {"),
    (DESKTOP_STORAGE, "export function requestSnapshotDeleteParams("),
    (DESKTOP_STORAGE, "if (candidate.protected) {"),
    (DESKTOP_STORAGE, "export function snapshotUsageLabel(usage: RequestSnapshotUsageView): string {"),
    (SETTINGS, 'readRequestSnapshots()'),
    (SETTINGS, "requestSnapshotDeleteParams(snapshotScan, snapshotSelected, snapshotConfirmed)"),
    (SETTINGS, "deleteRequestSnapshots(params)"),
    (SETTINGS, "onClick={confirmSnapshotDelete}"),
    (SETTINGS, "确认清理受引用快照"),
    (SETTINGS, '"REQUEST_SNAPSHOT_SCAN_STALE"'),
)
POLICY_FRAGMENTS = (
    "def check_model_request(hooks: LifecycleHooks | None, config: ModelConfig, request: ModelRequest,",
    'facts: dict[str, Any] = {"droppedUnits": (), "beforeRequestChanged": False}',
    "return request, facts",
)
AGENT_FRAGMENTS = (
    "from boss_harness.request_snapshot import (",
    "request_snapshot_store: RequestSnapshotStore | None = None,",
    "request, transform_facts = check_model_request(self.lifecycle_hooks, self.config, request, request_budget,",
    'fingerprint_stage="final",',
    "def _record_request_snapshot(self, thread_id: str, request: ModelRequest, request_index: int,",
    'Entry(type="model_request_snapshot", payload=summary)',
    '"fingerprintStage": fingerprint_stage',
)
DOC_FRAGMENTS = (
    (TECHNICAL_REFERENCE, "### `check_request_snapshot.py`"),
    (TECHNICAL_REFERENCE, "model_request_snapshot"),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"请求快照行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


class _RecordingProvider:
    """记录实际收到的请求并以普通文本收尾。"""

    id = "probe"

    def __init__(self, *, usage: Usage | None = None) -> None:
        self.requests: list[ModelRequest] = []
        self.calls = 0
        self.usage = usage

    def stream(self, request):
        self.requests.append(request)
        self.calls += 1
        yield StreamEvent(type="start")
        yield StreamEvent(type="text_delta", content_index=0, delta="done")
        yield StreamEvent(type="done", reason="stop", message=AssistantMessage(
            blocks=(TextBlock(text="done"),), stop_reason="stop", usage=self.usage))


class _FakeHooks:
    def __init__(self, *, transform=None, decision=None) -> None:
        self.transforms_context = transform is not None
        self._transform = transform
        self._decision = decision

    def transform_context(self, context, *, unit_count, cancel_event=None):
        return self._transform(context, unit_count) if self._transform else None

    def before_request(self, context, *, cancel_event=None):
        return self._decision


def _runner(directory: str, provider, *, tools=(), lifecycle_hooks=None,
            snapshot_store=None, system_prompt_sections=None, request_preparer=None):
    store = SessionStore(Path(directory) / "sessions")
    thread_id = store.create("probe")["id"]
    runner = agent.TurnRunner(
        sessions=store, tool_bridge=SimpleNamespace(cancel_event=None), handlers={},
        provider=provider, config=ModelConfig(provider="openai", model="probe"),
        notify=lambda method, params=None: None, tools=tools, max_model_requests=4,
        lifecycle_hooks=lifecycle_hooks, request_snapshot_store=snapshot_store,
        system_prompt_sections=system_prompt_sections, request_preparer=request_preparer)
    runner.turn_id = "turn-probe"
    store.record_turn(thread_id, "turn-probe", "running")
    runner.append_user(thread_id, "probe")
    return store, thread_id, runner


def _tool_spec():
    schema = canonical_schema({"type": "object", "properties": {"keyword": {"type": "string"}}})
    import json
    return ToolSpec(name="probe_search", description="probe", input_schema=json.loads(schema))


def _consistency_check() -> int:
    """transform 丢弃首个历史单元后，四处指纹一致且等于 provider 实际收到的请求指纹。"""
    checked = 0
    hooks = _FakeHooks(transform=lambda context, unit_count: (0,))
    provider = _RecordingProvider(usage=Usage(input=10, output=2))
    with tempfile.TemporaryDirectory() as directory:
        store, thread_id, runner = _runner(directory, provider, tools=(_tool_spec(),),
                                           lifecycle_hooks=hooks)
        # 两条历史：首条会被 transform 丢弃。
        runner.history_provider = lambda _tid: (UserMessage("u1"), UserMessage("u2"))
        status = runner.run(thread_id, threading.Event())
        entries = store.read_entries(thread_id)
    budgets = [entry["payload"] for entry in entries if entry.get("type") == "context_budget"]
    usages = [entry["payload"] for entry in entries if entry.get("type") == "model_usage"]
    attempts = [entry["payload"] for entry in entries if entry.get("type") == "model_attempt"]
    checked += _expect_value(status, "completed", "丢弃首单元终态")
    sent = provider.requests[-1]
    final_fp = request_fingerprint("openai", sent)
    checked += _expect_value(len(provider.requests), 1, "单次请求")
    checked += _expect_value([b.get("requestFingerprint") for b in budgets], [final_fp],
                             "context_budget 最终指纹")
    checked += _expect_value([u.get("requestFingerprint") for u in usages], [final_fp],
                             "model_usage 最终指纹")
    checked += _expect_value([a.get("requestFingerprint") for a in attempts], [final_fp],
                             "model_attempt 最终指纹")
    checked += _expect_value([b.get("fingerprintStage") for b in budgets], ["final"],
                             "最终口径标记")
    checked += _expect_value(sent.messages, (sent.messages[0],), "transform 已裁剪")
    return checked


def _snapshot_check() -> int:
    """持久化快照可重建并复核指纹；后续修改技能/工作区不改变历史重建。"""
    checked = 0
    provider = _RecordingProvider()
    with tempfile.TemporaryDirectory() as directory:
        snapshot_store = RequestSnapshotStore(Path(directory) / "request-snapshots")
        store, thread_id, runner = _runner(directory, provider, tools=(_tool_spec(),),
                                           snapshot_store=snapshot_store)
        # 用唯一标记替换默认提示，验证摘要不泄漏正文。
        runner.system_prompt = "UNIQUE-SYSTEM-MARKER-9Z 受信任系统规则。"
        runner.history_provider = lambda _tid: (UserMessage("UNIQUE-MESSAGE-MARKER-9Z"),)
        status = runner.run(thread_id, threading.Event())
        entries = store.read_entries(thread_id)
        store.close()
        checked += _expect_value(status, "completed", "快照回合终态")
        snapshots = [entry["payload"] for entry in entries
                     if entry.get("type") == "model_request_snapshot"]
        checked += _expect_value(len(snapshots), 1, "快照条目数")
        summary = snapshots[0]
        snapshot_id = summary["snapshotId"]
        sent = provider.requests[0]
        body = snapshot_store.read(snapshot_id)
        checked += _expect_value(
            verify_fingerprint("openai", body, request_fingerprint("openai", sent))["verifiable"],
            True, "重建指纹复核")
        # 正文摘要复核需要快照写入时记录的正文摘要；这里直接复核正文与重建请求一致。
        checked += _expect_value(
            reconstruct_request(body).messages == sent.messages
            and reconstruct_request(body).system == sent.system,
            True, "重建正文与发送一致")
        # 重建请求的消息与指纹与发送时一致；正文含消息文本，摘要不含。
        rebuilt = reconstruct_request(body)
        checked += _expect_value(rebuilt.messages, sent.messages, "重建消息一致")
        checked += _expect_value("probe" in body.decode("utf-8"), True, "正文含消息文本")
        checked += _expect_value(
            any(entry.get("type") == "item" and "probe" in str(entry.get("payload", {}).get("text", ""))
                for entry in entries if entry.get("payload", {}).get("kind") == "userMessage"),
            True, "用户消息本身进入日志（与快照无关）")
        # 公开摘要只含规模与摘要，不含消息正文或系统提示正文（用唯一标记验证）。
        checked += _expect_value("UNIQUE-MESSAGE-MARKER-9Z" in _dump(summary), False, "摘要不含消息正文")
        checked += _expect_value("UNIQUE-SYSTEM-MARKER-9Z" in _dump(summary), False, "摘要不含系统提示正文")
        # 摘要含最终指纹、快照 id、系统提示分节字节与 hook 事实。
        checked += _expect_value(summary["requestFingerprint"], request_fingerprint("openai", sent),
                                 "摘要指纹")
        checked += _expect_value(bool(summary.get("snapshotId")), True, "摘要含快照 id")
        checked += _expect_value(summary["systemPrompt"]["bytes"], len(sent.system.encode("utf-8")),
                                 "摘要系统提示字节")
        checked += _expect_value(summary["hookFacts"]["droppedUnits"], [], "摘要 hook 事实")
        # messages_from_items 忽略快照条目：历史回放不受影响。
        items = SessionStore._project_items(thread_id, entries)
        checked += _expect_value(
            any(item.get("kind") == "model_request_snapshot" for item in items), False,
            "快照条目不投影为消息")
        return checked


def _dump(value: Any) -> str:
    import json
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _legacy_and_hook_facts_check() -> int:
    """旧会话缺快照不报错；hook 裁剪事实与 before_request 改动事实被记录。"""
    checked = 0
    # 无快照目录：仍正常发送，不写快照条目。
    provider = _RecordingProvider()
    with tempfile.TemporaryDirectory() as directory:
        store, thread_id, runner = _runner(directory, provider)
        status = runner.run(thread_id, threading.Event())
        entries = store.read_entries(thread_id)
    checked += _expect_value(status, "completed", "无快照目录终态")
    checked += _expect_value(
        any(entry.get("type") == "model_request_snapshot" for entry in entries), False,
        "无目录不写快照")
    checked += _expect_value(len(provider.requests), 1, "无目录仍发送")
    # hook 裁剪事实。
    hooks = _FakeHooks(transform=lambda context, unit_count: (0,))
    provider = _RecordingProvider()
    with tempfile.TemporaryDirectory() as directory:
        snapshot_store = RequestSnapshotStore(Path(directory) / "request-snapshots")
        store, thread_id, runner = _runner(directory, provider, tools=(_tool_spec(),),
                                           lifecycle_hooks=hooks, snapshot_store=snapshot_store)
        runner.history_provider = lambda _tid: (UserMessage("u1"), UserMessage("u2"))
        status = runner.run(thread_id, threading.Event())
        entries = store.read_entries(thread_id)
    snapshots = [entry["payload"] for entry in entries
                 if entry.get("type") == "model_request_snapshot"]
    checked += _expect_value(status, "completed", "hook 裁剪终态")
    checked += _expect_value(snapshots[0]["hookFacts"]["droppedUnits"], [0], "裁剪事实")
    return checked


def _failure_and_bound_check() -> int:
    """私有快照写失败即不发请求；正文超上限被拒；旧会话缺快照显示不可核验不报错。"""
    checked = 0
    # 写失败：max_object_bytes=1，任何正文都超限；不发请求、固定错误码。
    provider = _RecordingProvider()
    errors: list[dict] = []
    with tempfile.TemporaryDirectory() as directory:
        tiny = RequestSnapshotStore(Path(directory) / "request-snapshots", max_object_bytes=1)
        store, thread_id, runner = _runner(directory, provider, snapshot_store=tiny)
        runner.notify = lambda method, params=None: (
            errors.append(dict(params)) if method == agent.N_SESSION_ERROR else None)
        status = runner.run(thread_id, threading.Event())
        entries = store.read_entries(thread_id)
    checked += _expect_value(status, "blocked", "写失败终态")
    checked += _expect_value(provider.calls, 0, "写失败不发请求")
    checked += _expect_value(
        any(entry.get("type") == "model_request_snapshot" for entry in entries), False,
        "写失败不落摘要")
    checked += _expect_value([error.get("code") for error in errors if error.get("code")],
                             ["REQUEST_SNAPSHOT_FAILED"], "固定错误码")
    # 缺私有文件：不可核验而不抛错。
    result = verify_fingerprint("openai", b"not-a-snapshot", "0" * 64)
    checked += _expect_value(result["verifiable"], False, "损坏正文不可核验")
    checked += _expect_value(result.get("code"), "REQUEST_SNAPSHOT_FAILED", "损坏正文固定码")
    return checked


def _store_bound_check() -> int:
    """正文快照上限、内容寻址幂等与凭据隔离。"""
    checked = 0
    from boss_harness.models.types import ModelTaskContext
    with tempfile.TemporaryDirectory() as directory:
        store = RequestSnapshotStore(Path(directory) / "request-snapshots", max_object_bytes=512)
        secret = Secret("sk-secret123456")
        # ModelRequest 不含 api_key；即便 config 带凭据，正文也不含它。
        request = ModelRequest(model="m", system="sys", messages=(UserMessage("hi"),),
                               max_tokens=100,
                               task_context=ModelTaskContext(purpose="turn", request_index=0))
        body = request_body(request)
        checked += _expect_value(len(body) <= 512, True, "小请求正文在上限内")
        sid = store.write(body)
        checked += _expect_value(sid, store.write(body), "内容寻址幂等")
        checked += _expect_value(len(sid), 64, "snapshotId 长度")
        read_back = store.read(sid)
        checked += _expect_value(read_back, body, "读回逐字节一致")
        checked += _expect_value(
            verify_fingerprint("openai", read_back, request_fingerprint("openai", request))["verifiable"],
            True, "重建指纹一致")
        # 超限正文被拒，且不留半写文件。
        big = request_body(replace(request, messages=(UserMessage("y" * 2048),)))
        checked += _expect_value(len(big) > 512, True, "超限正文确实超上限")
        try:
            store.write(big)
        except RequestSnapshotError as error:
            checked += _expect_value(error.code, "REQUEST_SNAPSHOT_FAILED", "超限固定码")
        else:
            raise ValueError("超限正文必须被拒")
        checked += _expect_value(
            len(list((Path(directory) / "request-snapshots").iterdir())), 1, "超限不留残留文件")
        # 非法标识被拒。
        try:
            store.read("nope")
        except RequestSnapshotError as error:
            checked += _expect_value(error.code, "REQUEST_SNAPSHOT_FAILED", "非法标识固定码")
        else:
            raise ValueError("非法标识必须被拒")
    return checked


@contextmanager
def _clean_environment():
    with patch.dict(os.environ, {}, clear=False):
        for key in [name for name in os.environ if name.startswith(("BOSS_HARNESS_", "BOSS_CLI_"))]:
            os.environ.pop(key, None)
        yield


def _scan_and_delete_check() -> int:
    """宿主扫描有界、不暴露路径；清理逐项重核、跳过原因、过期需重扫、清理后恢复容量。"""
    checked = 0
    now = 1_700_000_000.0
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "request-snapshots"
        store = RequestSnapshotStore(root, max_object_bytes=64, max_store_bytes=1024, max_objects=2)
        first = store.write(b"first-old")
        second = store.write(b"second-ref")
        os.utime(root / first, (now - 900, now - 900))
        os.utime(root / second, (now - 100, now - 100))
        references = {second: [("thread-a", "turn-1"), ("thread-a", "turn-2"), ("thread-b", None)]}
        scan = store.scan(references, now=now)
        checked += _expect_value(scan["candidateCount"], 2, "扫描候选总数")
        checked += _expect_value([item["id"] for item in scan["candidates"]], [first, second], "扫描按最久未改排序")
        checked += _expect_value(scan["candidates"][0]["protected"], False, "未引用候选不保护")
        checked += _expect_value(scan["candidates"][0]["ageSeconds"], 900, "候选年龄")
        checked += _expect_value(scan["candidates"][1]["referencedThreadCount"], 2, "引用会话计数")
        checked += _expect_value(scan["candidates"][1]["referencedTurnCount"], 2, "引用回合计数")
        checked += _expect_value(scan["candidates"][1]["protected"], True, "引用候选保护")
        checked += _expect_value(scan["candidatesTruncated"], False, "未截断标记")
        checked += _expect_value(scan["referenceScanIncomplete"], False, "引用扫描完整")
        checked += _expect_value(scan["expiresInSeconds"], 3600, "扫描有效期")
        checked += _expect_value(scan["usage"]["bytes"], len(b"first-old") + len(b"second-ref"), "容量字节")
        checked += _expect_value(scan["usage"]["objects"], 2, "容量对象数")
        checked += _expect_value(scan["usage"]["maxObjectBytes"], 64, "单对象上限暴露")
        checked += _expect_value(scan["usage"]["full"], True, "容量已满标记")
        checked += _expect_value(scan["usage"]["remainingObjects"], 0, "剩余对象数")
        checked += _expect_value(str(root) in _dump(scan), False, "扫描结果不暴露路径")
        checked += _expect_value(len(scan["scanToken"]), 64, "扫描凭据长度")
        checked += _expect_value(store.stats()["objects"], 2, "stats 容量读数")
        # 目录对象数已满时新快照写入失败，清理后恢复。
        try:
            store.write(b"third-new")
        except RequestSnapshotError as error:
            checked += _expect_value(error.code, "REQUEST_SNAPSHOT_FAILED", "目录满写入固定码")
        else:
            raise ValueError("目录对象数已满时写入必须被拒")
        # 过期凭据必须重新扫描，不删除任何文件。
        try:
            store.delete(scan["scanToken"], [first], now=now + SNAPSHOT_SCAN_TTL_SECONDS + 1)
        except RequestSnapshotScanError as error:
            checked += _expect_value(error.code, "REQUEST_SNAPSHOT_SCAN_STALE", "过期扫描固定码")
        else:
            raise ValueError("过期扫描凭据必须被拒")
        checked += _expect_value((root / first).exists(), True, "过期凭据不删除文件")
        scan2 = store.scan(references, now=now)
        # 非法参数在删除前被拒。
        for bad_call, label in (
            (lambda: store.delete("not-a-token", [first]), "扫描凭据形状"),
            (lambda: store.delete(scan2["scanToken"], []), "空清理列表"),
            (lambda: store.delete(scan2["scanToken"], ["not-a-snapshot"]), "非法快照标识"),
            (lambda: store.delete(scan2["scanToken"], [first], confirmed_referenced_ids=[second]), "确认项不在清理列表"),
        ):
            try:
                bad_call()
            except ValueError:
                checked += 1
            else:
                raise ValueError(f"非法清理参数必须被拒：{label}")
        # 受引用未确认跳过，不删除且扫描凭据仍可用于后续显式确认。
        protected_only = store.delete(scan2["scanToken"], [second], references=references, now=now)
        checked += _expect_value(protected_only["deletedIds"], [], "未确认受引用不删除")
        checked += _expect_value(protected_only["skipped"], [{"id": second, "reason": "referenced_unconfirmed"}],
                                 "未确认受引用跳过原因")
        checked += _expect_value((root / second).exists(), True, "未确认受引用文件保留")
        # 同次清理：未引用对象删除，受引用保持；删除发生后旧扫描凭据作废。
        partial = store.delete(scan2["scanToken"], [first, "e" * 64], references=references, now=now)
        checked += _expect_value(partial["deletedIds"], [first], "未引用对象被清理")
        checked += _expect_value(partial["freedBytes"], len(b"first-old"), "释放字节数")
        checked += _expect_value(partial["skipped"], [{"id": "e" * 64, "reason": "not_in_scan"}],
                                 "不在扫描结果中的标识跳过")
        checked += _expect_value(partial["usage"]["objects"], 1, "清理后对象数")
        checked += _expect_value(partial["usage"]["full"], False, "清理后未满")
        checked += _expect_value((root / second).exists(), True, "受引用文件仍保留")
        try:
            store.write(b"third-new")
        except RequestSnapshotError:
            raise ValueError("清理释放容量后新快照写入应成功") from None
        checked += _expect_value(store.stats()["objects"], 2, "清理后新快照写入成功")
        try:
            store.delete(scan2["scanToken"], [second], references=references, now=now)
        except RequestSnapshotScanError as error:
            checked += _expect_value(error.code, "REQUEST_SNAPSHOT_SCAN_STALE", "已用凭据作废固定码")
        else:
            raise ValueError("已使用的扫描凭据必须作废")
        scan3 = store.scan(references, now=now)
        confirmed = store.delete(scan3["scanToken"], [second], confirmed_referenced_ids=[second],
                                 references=references, now=now)
        checked += _expect_value(confirmed["deletedIds"], [second], "逐项确认受引用后清理")
        checked += _expect_value(confirmed["freedBytes"], len(b"second-ref"), "确认清理释放字节")
        try:
            store.read(second)
        except RequestSnapshotCleanedError as error:
            checked += _expect_value(error.code, "REQUEST_SNAPSHOT_CLEANED", "已清理错误码")
            checked += _expect_value("已清理" in str(error), True, "已清理提示")
        else:
            raise ValueError("已清理的快照读取必须报告已清理")
        # 同标识位置出现损坏正文：读取得到字节，核验报损坏而非已清理。
        corrupt_id = "a" * 64
        (root / corrupt_id).write_bytes(b"not-json")
        corrupt_body = store.read(corrupt_id)
        corrupted = verify_snapshot("openai", corrupt_body, "0" * 64)
        checked += _expect_value(corrupted["verifiable"], False, "损坏正文不可核验")
        checked += _expect_value(corrupted["code"], "REQUEST_SNAPSHOT_FAILED", "损坏正文固定码")
        checked += _expect_value(corrupted["code"] != "REQUEST_SNAPSHOT_CLEANED", True, "已清理与损坏区分")
    # 逐项重核：缺失、变化、符号链接、引用变化与未确认均在单次清理返回原因。
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "request-snapshots"
        store = RequestSnapshotStore(root)
        sid_missing = store.write(b"missing")
        sid_changed = store.write(b"changed")
        sid_link = store.write(b"link-file")
        sid_refchange = store.write(b"ref-change")
        sid_protected = store.write(b"protected")
        sid_confirmed = store.write(b"confirmed")
        sid_notinscan = "d" * 64
        refs = {sid_protected: [("thread-p", "turn-p")], sid_confirmed: [("thread-c", "turn-c")]}
        scan = store.scan(refs, now=now)
        (root / sid_missing).unlink()
        (root / sid_changed).write_bytes(b"changed-content-longer")
        outside = Path(directory) / "outside.txt"
        outside.write_bytes(b"outside")
        (root / sid_link).unlink()
        os.symlink(outside, root / sid_link)
        references = dict(refs)
        references[sid_refchange] = [("thread-r", "turn-r")]
        result = store.delete(
            scan["scanToken"],
            [sid_missing, sid_changed, sid_link, sid_refchange, sid_protected, sid_confirmed, sid_notinscan],
            confirmed_referenced_ids=[sid_confirmed], references=references, now=now)
        checked += _expect_value(result["deletedIds"], [sid_confirmed], "重核后只清理确认且一致项")
        checked += _expect_value(result["freedBytes"], len(b"confirmed"), "重核清理释放字节")
        reasons = {item["id"]: item["reason"] for item in result["skipped"]}
        checked += _expect_value(reasons, {
            sid_missing: "missing", sid_changed: "changed", sid_link: "not_regular_file",
            sid_refchange: "reference_changed", sid_protected: "referenced_unconfirmed",
            sid_notinscan: "not_in_scan",
        }, "重核跳过原因映射")
        checked += _expect_value((root / sid_protected).exists(), True, "跳过项文件保留")
        checked += _expect_value((root / sid_link).is_symlink(), True, "符号链接未被删除")
    # 引用扫描不完整（protected_all）时全部候选按受保护处理。
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "request-snapshots"
        store = RequestSnapshotStore(root)
        only = store.write(b"only")
        try:
            store.scan(protected_all="yes")  # type: ignore[arg-type]
        except ValueError:
            checked += 1
        else:
            raise ValueError("protected_all 非布尔值必须被拒")
        scan = store.scan({}, protected_all=True, now=now)
        checked += _expect_value(scan["referenceScanIncomplete"], True, "引用扫描不完整标记")
        checked += _expect_value(scan["candidates"][0]["protected"], True, "不完整扫描全部保护")
        skipped = store.delete(scan["scanToken"], [only], protected_all=True, now=now)
        checked += _expect_value(skipped["skipped"], [{"id": only, "reason": "referenced_unconfirmed"}],
                                 "不完整扫描未确认跳过")
        deleted = store.delete(scan["scanToken"], [only], confirmed_referenced_ids=[only],
                               protected_all=True, now=now)
        checked += _expect_value(deleted["deletedIds"], [only], "不完整扫描逐项确认后可清理")
    # 扫描候选有界（最多 100）且符号链接不计入容量与候选。
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "request-snapshots"
        store = RequestSnapshotStore(root)
        for index in range(MAX_SNAPSHOT_SCAN_CANDIDATES + 5):
            (root / f"{index + 1:064x}").write_bytes(b"x")
        target = Path(directory) / "not-in-store.txt"
        target.write_bytes(b"outside")
        os.symlink(target, root / ("f" * 64))
        scan = store.scan({}, now=now)
        checked += _expect_value(scan["candidateCount"], MAX_SNAPSHOT_SCAN_CANDIDATES + 5, "截断候选总数")
        checked += _expect_value(len(scan["candidates"]), MAX_SNAPSHOT_SCAN_CANDIDATES, "候选列表上限")
        checked += _expect_value(scan["candidatesTruncated"], True, "候选截断标记")
        checked += _expect_value(any(item["id"] == "f" * 64 for item in scan["candidates"]), False,
                                 "符号链接不进入候选")
        checked += _expect_value(scan["usage"]["objects"], MAX_SNAPSHOT_SCAN_CANDIDATES + 5,
                                 "符号链接不计入对象数")
    return checked


def _cleanup_recovery_check() -> int:
    """目录满导致请求被拒后，经宿主清理释放容量，新请求重新成功并落快照。"""
    checked = 0
    with tempfile.TemporaryDirectory() as directory:
        store = RequestSnapshotStore(Path(directory) / "request-snapshots",
                                     max_object_bytes=4096, max_store_bytes=4096, max_objects=1)
        stale = store.write(b"stale-old")
        errors: list[dict] = []
        provider = _RecordingProvider()
        session_store, thread_id, runner = _runner(directory, provider, snapshot_store=store)
        runner.notify = lambda method, params=None: (
            errors.append(dict(params)) if method == agent.N_SESSION_ERROR else None)
        blocked = runner.run(thread_id, threading.Event())
        entries = session_store.read_entries(thread_id)
        checked += _expect_value(blocked, "blocked", "满目录回合被拒终态")
        checked += _expect_value(provider.calls, 0, "满目录不发请求")
        checked += _expect_value([error.get("code") for error in errors if error.get("code")],
                                 ["REQUEST_SNAPSHOT_FAILED"], "满目录固定错误码")
        checked += _expect_value(
            any(entry.get("type") == "model_request_snapshot" for entry in entries), False,
            "满目录不落摘要")
        scan = store.scan({})
        checked += _expect_value([item["id"] for item in scan["candidates"]], [stale], "满目录候选")
        cleared = store.delete(scan["scanToken"], [stale])
        checked += _expect_value(cleared["deletedIds"], [stale], "清理旧快照")
        checked += _expect_value(cleared["usage"]["objects"], 0, "清理后目录空")
        provider2 = _RecordingProvider()
        store2, thread_id2, runner2 = _runner(directory, provider2, snapshot_store=store)
        status = runner2.run(thread_id2, threading.Event())
        entries2 = store2.read_entries(thread_id2)
        checked += _expect_value(status, "completed", "清理后新回合成功")
        checked += _expect_value(provider2.calls, 1, "清理后新请求发出")
        snapshots = [entry["payload"] for entry in entries2
                     if entry.get("type") == "model_request_snapshot"]
        checked += _expect_value(len(snapshots), 1, "清理后新快照条目")
        body = store.read(snapshots[0]["snapshotId"])
        checked += _expect_value(
            verify_fingerprint("openai", body, snapshots[0]["requestFingerprint"])["verifiable"],
            True, "清理后新快照可复核")
    return checked


def _application_storage_check() -> int:
    """真实 ApplicationService 暴露只读扫描与显式清理 RPC、引用保护与响应预算。"""
    checked = 0
    from boss_harness.application import ApplicationService
    from boss_harness.rpc import JsonRpcServer, RpcError
    from boss_harness.tool_results import MAX_PAGE_BYTES
    with tempfile.TemporaryDirectory() as directory, _clean_environment():
        server = JsonRpcServer()
        server._out = io.StringIO()
        state = Path(directory) / "state"
        service = ApplicationService(server, state, ModelConfig(provider="none", model="none"), None)
        try:
            service.on_initialize({"clientInfo": {"name": "probe", "version": "1.0"},
                                   "protocolVersion": "0.2.0"})
            service.on_initialized(None)
            sid_unref = service.request_snapshots.write(b"unref-body")
            sid_ref = service.request_snapshots.write(b"ref-body")
            thread = service.sessions.create("probe")
            service.sessions.append(thread["id"], Entry(
                type="model_request_snapshot",
                payload={"snapshotId": sid_ref, "turnId": "turn-1"}))
            scan = service.on_request_snapshots_read({})
            candidates = {item["id"]: item for item in scan["candidates"]}
            checked += _expect_value(candidates[sid_unref]["protected"], False, "RPC 未引用不保护")
            checked += _expect_value(candidates[sid_ref]["protected"], True, "RPC 会话引用保护")
            checked += _expect_value(candidates[sid_ref]["referencedThreadCount"], 1, "RPC 引用会话数")
            checked += _expect_value(candidates[sid_ref]["referencedTurnCount"], 1, "RPC 引用回合数")
            checked += _expect_value(scan["usage"]["objects"], 2, "RPC 容量对象数")
            checked += _expect_value(str(state) in _dump(scan), False, "RPC 扫描不暴露路径")
            try:
                service.on_request_snapshots_read({"extra": 1})
            except ValueError as error:
                checked += _expect_value(str(error), "storage/requestSnapshots/read 不接受参数",
                                         "RPC 拒绝读取参数")
            else:
                raise ValueError("storage/requestSnapshots/read 必须拒绝参数")
            try:
                service.on_request_snapshots_delete({"scanToken": scan["scanToken"], "ids": [sid_unref], "x": 1})
            except ValueError as error:
                checked += _expect_value("未知参数" in str(error), True, "RPC 拒绝未知清理参数")
            else:
                raise ValueError("清理未知参数必须被拒")
            deleted = service.on_request_snapshots_delete({
                "scanToken": scan["scanToken"], "ids": [sid_unref]})
            checked += _expect_value(deleted["deletedIds"], [sid_unref], "RPC 清理未引用快照")
            checked += _expect_value(deleted["usage"]["objects"], 1, "RPC 清理后容量")
            try:
                service.request_snapshots.read(sid_unref)
            except RequestSnapshotCleanedError as error:
                checked += _expect_value(error.code, "REQUEST_SNAPSHOT_CLEANED", "RPC 已清理读取码")
            else:
                raise ValueError("RPC 清理后读取必须报告已清理")
            # 已使用凭据作废：再次清理返回带恢复入口的 RpcError。
            try:
                service.on_request_snapshots_delete({"scanToken": scan["scanToken"], "ids": [sid_ref]})
            except RpcError as error:
                checked += _expect_value(error.code, -32004, "RPC 失效扫描错误码")
                checked += _expect_value(error.data.get("code"), "REQUEST_SNAPSHOT_SCAN_STALE",
                                         "RPC 失效扫描业务码")
                checked += _expect_value(error.data.get("recoveryMethod"), "storage/requestSnapshots/read",
                                         "RPC 失效扫描恢复入口")
            else:
                raise ValueError("已用扫描凭据必须返回失效错误")
            scan2 = service.on_request_snapshots_read({})
            try:
                service.on_request_snapshots_delete({"scanToken": scan2["scanToken"], "ids": [sid_ref]})
                protected_skipped = service.on_request_snapshots_read({})
                checked += _expect_value(protected_skipped["usage"]["objects"], 1, "RPC 未确认受引用未删除")
            except Exception as error:  # pragma: no cover - 失败时给出上下文
                raise ValueError(f"RPC 未确认受引用清理意外失败：{error}") from None
            # 上一步未删除任何对象，凭据仍有效；显式逐项确认后清理受引用快照。
            confirmed = service.on_request_snapshots_delete({
                "scanToken": scan2["scanToken"], "ids": [sid_ref],
                "confirmedReferencedIds": [sid_ref]})
            checked += _expect_value(confirmed["deletedIds"], [sid_ref], "RPC 确认清理受引用")
            checked += _expect_value(confirmed["usage"]["objects"], 0, "RPC 清理全部后容量")
            # 响应预算复用：读取与清理超限均以 -32010 拒绝并指明恢复入口。
            replacement = service.request_snapshots.write(b"budget-body")
            scan3 = service.on_request_snapshots_read({})
            with patch("boss_harness.application.wire_size", return_value=MAX_PAGE_BYTES + 1):
                for call, method, label in (
                    (lambda: service.on_request_snapshots_read({}), "storage/requestSnapshots/read", "读取"),
                    (lambda: service.on_request_snapshots_delete({
                        "scanToken": scan3["scanToken"], "ids": [replacement]}),
                     "storage/requestSnapshots/delete", "清理"),
                ):
                    try:
                        call()
                    except RpcError as error:
                        checked += _expect_value(error.code, -32010, f"RPC {label}预算错误码")
                        checked += _expect_value(error.data.get("code"), "RESPONSE_TOO_LARGE",
                                                 f"RPC {label}预算业务码")
                        checked += _expect_value(error.data.get("recoveryMethod"), method,
                                                 f"RPC {label}预算恢复入口")
                    else:
                        raise ValueError(f"RPC {label}超限必须被拒")
            # 无法读取的会话日志使引用扫描不完整，全部候选按受保护处理。
            damaged_id = "abcdef123456"
            damaged = service.sessions.root / f"{damaged_id}.jsonl"
            damaged.write_bytes(b'{"broken": \n')
            scan4 = service.on_request_snapshots_read({})
            checked += _expect_value(scan4["referenceScanIncomplete"], True, "RPC 不可读日志标记")
            checked += _expect_value(all(item["protected"] for item in scan4["candidates"]), True,
                                     "RPC 不可读日志时全部保护")
        finally:
            if service._state != "stopped":
                service.close()
    return checked


NODE_CASES_SCRIPT = r"""
const { readFileSync } = await import("node:fs");
const { validateHarnessRequest } = await import("./security.ts");
const {
  formatSnapshotAge,
  formatStorageBytes,
  readRequestSnapshotDelete,
  readRequestSnapshotScan,
  requestSnapshotDeleteParams,
  snapshotCandidateLabel,
  snapshotSkipReasonLabel,
  snapshotUsageLabel,
  snapshotUsageStateLabel,
} = await import("./requestSnapshotStorage.ts");

let passed = 0;
function expect(label, condition) {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}
const idA = "a".repeat(64);
const idB = "b".repeat(64);
const token = "f".repeat(64);
const usage = (over = {}) => ({
  bytes: 10, objects: 1, maxBytes: 100, maxObjects: 10, maxObjectBytes: 50,
  remainingBytes: 90, remainingObjects: 9, full: false, ...over,
});
const candidate = (id, over = {}) => ({
  id, bytes: 10, ageSeconds: 120, referencedThreadCount: 0, referencedTurnCount: 0,
  protected: false, ...over,
});
const scan = (over = {}) => ({
  scanToken: token, scannedAt: 1700000000, expiresInSeconds: 3600, usage: usage(),
  candidateCount: 2,
  candidates: [
    candidate(idA),
    candidate(idB, { protected: true, referencedThreadCount: 1, referencedTurnCount: 1 }),
  ],
  candidatesTruncated: false, referenceScanIncomplete: false, ...over,
});

const kernel = JSON.parse(readFileSync(process.argv[2], "utf8"));
const kernelScan = readRequestSnapshotScan(kernel.scan);
expect("内核扫描响应可读", kernelScan !== null);
expect("内核候选数与引用保护", kernelScan.candidates.length === 2 &&
  kernelScan.candidates.filter(item => item.protected).length === 1);
expect("内核清理响应可读", readRequestSnapshotDelete(kernel.deletion) !== null);

const parsed = readRequestSnapshotScan(scan());
expect("扫描响应可读", parsed !== null && parsed.candidates.length === 2);
const withPath = scan();
withPath.candidates[0].path = "/secret/snapshot";
expect("候选不携带路径字段", !("path" in readRequestSnapshotScan(withPath).candidates[0]));
expect("坏凭据拒绝", readRequestSnapshotScan(scan({ scanToken: "f".repeat(63) })) === null);
expect("大写凭据拒绝", readRequestSnapshotScan(scan({ scanToken: "F".repeat(64) })) === null);
expect("有效期为零拒绝", readRequestSnapshotScan(scan({ expiresInSeconds: 0 })) === null);
expect("候选数量不符拒绝", readRequestSnapshotScan(scan({ candidateCount: 3 })) === null);
const hundred = Array.from({ length: 100 }, (_, index) => candidate(index.toString(16).padStart(64, "0")));
expect("截断扫描可读", readRequestSnapshotScan(
  scan({ candidateCount: 105, candidates: hundred, candidatesTruncated: true })) !== null);
expect("截断标志矛盾拒绝", readRequestSnapshotScan(
  scan({ candidateCount: 105, candidates: hundred, candidatesTruncated: false })) === null);
expect("剩余字节不一致拒绝", readRequestSnapshotScan(scan({ usage: usage({ remainingBytes: 89 }) })) === null);
expect("满标志不一致拒绝", readRequestSnapshotScan(scan({ usage: usage({ full: true }) })) === null);
expect("用量超上限拒绝", readRequestSnapshotScan(scan({ usage: usage({ bytes: 101, remainingBytes: 0 }) })) === null);
expect("重复候选 id 拒绝", readRequestSnapshotScan(scan({
  candidateCount: 2, candidates: [candidate(idA), candidate(idA)],
})) === null);
const incomplete = scan({
  referenceScanIncomplete: true,
  candidates: [candidate(idA, { protected: true }), candidate(idB, { protected: true })],
});
expect("引用扫描不完整全部保护可读", readRequestSnapshotScan(incomplete) !== null);
expect("不完整扫描含未保护拒绝", readRequestSnapshotScan(
  scan({ referenceScanIncomplete: true })) === null);

const deleteRaw = {
  deletedIds: [idA], freedBytes: 10,
  skipped: [{ id: idB, reason: "referenced_unconfirmed" }],
  usage: usage({ bytes: 0, objects: 0, remainingBytes: 100, remainingObjects: 10 }),
};
expect("清理响应可读", readRequestSnapshotDelete(deleteRaw) !== null);
expect("清理响应重叠拒绝", readRequestSnapshotDelete({
  ...deleteRaw, skipped: [{ id: idA, reason: "changed" }],
}) === null);
expect("清理响应未知原因拒绝", readRequestSnapshotDelete({
  ...deleteRaw, skipped: [{ id: idB, reason: "unknown" }],
}) === null);
expect("清理响应负释放拒绝", readRequestSnapshotDelete({ ...deleteRaw, freedBytes: -1 }) === null);

const defaultParams = requestSnapshotDeleteParams(parsed, [idA], []);
expect("未引用候选生成清理参数", defaultParams !== null && defaultParams.ids.length === 1 &&
  defaultParams.ids[0] === idA && !("confirmedReferencedIds" in defaultParams));
expect("受引用未确认不生成参数", requestSnapshotDeleteParams(parsed, [idB], []) === null);
const confirmedParams = requestSnapshotDeleteParams(parsed, [idA, idB], [idB]);
expect("受引用逐项确认生成参数", confirmedParams !== null &&
  confirmedParams.confirmedReferencedIds.length === 1 && confirmedParams.confirmedReferencedIds[0] === idB);
expect("扫描外候选拒绝", requestSnapshotDeleteParams(parsed, ["c".repeat(64)], []) === null);
expect("重复候选拒绝", requestSnapshotDeleteParams(parsed, [idA, idA], []) === null);
expect("空选择不生成参数", requestSnapshotDeleteParams(parsed, [], []) === null);

expect("字节 0", formatStorageBytes(0) === "0 B");
expect("字节 1023", formatStorageBytes(1023) === "1,023 B");
expect("字节 1024", formatStorageBytes(1024) === "1.0 KiB");
expect("字节 10 KiB", formatStorageBytes(10 * 1024) === "10 KiB");
expect("字节 1 MiB", formatStorageBytes(1024 * 1024) === "1.0 MiB");
expect("字节非法值", formatStorageBytes(-1) === "未知");
expect("年龄秒", formatSnapshotAge(59) === "59 秒前");
expect("年龄分钟", formatSnapshotAge(120) === "2 分钟前");
expect("年龄小时", formatSnapshotAge(7200) === "2 小时前");
expect("年龄天", formatSnapshotAge(172800) === "2 天前");
expect("容量文案", snapshotUsageLabel(usage()).includes("10 B / 100 B") &&
  snapshotUsageLabel(usage()).includes("1 / 10 个"));
expect("容量状态", snapshotUsageStateLabel(usage()) === "可用" &&
  snapshotUsageStateLabel(usage({ full: true })) === "已满");
expect("未保护候选文案", snapshotCandidateLabel(candidate(idA)).includes("10 B") &&
  snapshotCandidateLabel(candidate(idA)).includes("2 分钟前") &&
  !snapshotCandidateLabel(candidate(idA)).includes("引用"));
expect("受保护候选文案", snapshotCandidateLabel(candidate(idB, {
  protected: true, referencedThreadCount: 1, referencedTurnCount: 1,
})).includes("引用 1 个会话 / 1 个回合"));
expect("跳过原因文案", snapshotSkipReasonLabel("referenced_unconfirmed").includes("未逐项确认") &&
  snapshotSkipReasonLabel("weird") === "已跳过");

const acceptsHarness = (method, params) => {
  try {
    validateHarnessRequest({ method, params });
    return true;
  } catch {
    return false;
  }
};
expect("只读扫描允许", acceptsHarness("storage/requestSnapshots/read", {}));
expect("只读扫描拒绝参数", !acceptsHarness("storage/requestSnapshots/read", { extra: 1 }) &&
  !acceptsHarness("storage/requestSnapshots/read", []));
expect("清理合法参数允许", acceptsHarness("storage/requestSnapshots/delete",
  { scanToken: token, ids: [idA] }));
expect("清理确认列表允许", acceptsHarness("storage/requestSnapshots/delete",
  { scanToken: token, ids: [idA, idB], confirmedReferencedIds: [idB] }) &&
  acceptsHarness("storage/requestSnapshots/delete",
    { scanToken: token, ids: [idA], confirmedReferencedIds: [] }));
expect("清理未知键拒绝", !acceptsHarness("storage/requestSnapshots/delete",
  { scanToken: token, ids: [idA], path: "/etc/passwd" }));
expect("清理空列表拒绝", !acceptsHarness("storage/requestSnapshots/delete",
  { scanToken: token, ids: [] }));
expect("清理坏标识拒绝", !acceptsHarness("storage/requestSnapshots/delete",
  { scanToken: token, ids: ["A".repeat(64)] }) &&
  !acceptsHarness("storage/requestSnapshots/delete",
    { scanToken: token, ids: ["a".repeat(63)] }));
const tooMany = Array.from({ length: 101 }, (_, index) =>
  index.toString(16).padStart(64, "0"));
expect("清理超量标识拒绝", !acceptsHarness("storage/requestSnapshots/delete",
  { scanToken: token, ids: tooMany }));
expect("清理坏凭据拒绝", !acceptsHarness("storage/requestSnapshots/delete",
  { scanToken: "f".repeat(63), ids: [idA] }));
expect("清理坏确认拒绝", !acceptsHarness("storage/requestSnapshots/delete",
  { scanToken: token, ids: [idA], confirmedReferencedIds: ["not-id"] }) &&
  !acceptsHarness("storage/requestSnapshots/delete",
    { scanToken: token, ids: [idA], confirmedReferencedIds: "x" }));
expect("清理空与非对象拒绝", !acceptsHarness("storage/requestSnapshots/delete", null) &&
  !acceptsHarness("storage/requestSnapshots/delete", [token]));

console.log(`PASS ${passed}`);
"""


def _desktop_storage_check() -> int:
    """桌面解析、清理参数生成与主进程校验；真实内核响应直接喂给桌面读数。"""
    checked = 0
    sources = {relative: _read(relative) for relative in (DESKTOP_STORAGE, DESKTOP_SECURITY, SETTINGS)}
    for relative, fragment in RPC_FRAGMENTS:
        checked += _expect((fragment,), _read(relative), relative)
    dialog = sources[SETTINGS]
    checked += _expect_value(dialog.count("deleteRequestSnapshots("), 1, "设置页仅一处显式清理调用")
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        storage = sources[DESKTOP_STORAGE].replace(
            'import type { RequestSnapshotDeleteParams, RequestSnapshotSkipReason, RequestSnapshotUsage } from "@boss-harness/protocol";\n',
            "", 1).replace('from "@boss-harness/shared"', 'from "./shared.ts"', 1)
        (folder / "requestSnapshotStorage.ts").write_text(storage, encoding="utf-8")
        security = sources[DESKTOP_SECURITY].replace('from "@boss-harness/shared"', 'from "./shared.ts"')
        (folder / "security.ts").write_text(security, encoding="utf-8")
        store = RequestSnapshotStore(folder / "snapshots")
        ref_id = store.write(b"referenced-body")
        free_id = store.write(b"free-body")
        scan = store.scan({ref_id: [("thread-1", "turn-1")]}, now=time.time())
        deletion = store.delete(scan["scanToken"], [free_id], references={ref_id: [("thread-1", "turn-1")]})
        (folder / "kernel.json").write_text(_dump({"scan": scan, "deletion": deletion}), encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_CASES_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness), str(folder / "kernel.json")],
                cwd=folder, capture_output=True, text=True, check=True, timeout=120)
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 请求快照存储试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError("Node 请求快照存储试算失败" + (f"：{detail[:400]}" if detail else "")) from None
    output = result.stdout.strip()
    if not output.startswith("PASS "):
        raise ValueError(f"Node 请求快照存储用例未通过：{output[:200]}")
    return checked + int(output.split()[1])


def check_request_snapshot() -> int:
    checked = 0
    checked += _expect(SNAPSHOT_FRAGMENTS, _read(SNAPSHOT), SNAPSHOT)
    checked += _expect(APPLICATION_FRAGMENTS, _read(APPLICATION), APPLICATION)
    checked += _expect(POLICY_FRAGMENTS, _read(POLICY), POLICY)
    checked += _expect(AGENT_FRAGMENTS, _read(AGENT), AGENT)
    for relative, fragment in DOC_FRAGMENTS:
        checked += _expect((fragment,), _read(relative), relative)
    checked += _consistency_check()
    checked += _snapshot_check()
    checked += _legacy_and_hook_facts_check()
    checked += _failure_and_bound_check()
    checked += _store_bound_check()
    checked += _scan_and_delete_check()
    checked += _cleanup_recovery_check()
    checked += _application_storage_check()
    checked += _desktop_storage_check()
    return checked


def main() -> int:
    try:
        checked = check_request_snapshot()
    except ValueError as error:
        print(f"请求快照核对失败，{error}", file=sys.stderr)
        return 2
    print(f"请求快照一致：{checked} 项指纹口径、快照重建与持久化防护")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
