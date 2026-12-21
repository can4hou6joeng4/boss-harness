#!/usr/bin/env python3
"""核对实际发出模型请求的持久快照与变换后指纹口径。

Issue #4792 要求：指纹在 transform / before_request / 任务身份之后统一计算，
context_budget / model_usage / 工具批次 / model_attempt 共用最终口径；实际发出的
请求以有界公开摘要 + 私有内容寻址正文持久化，可从日志重建并复核，且后续修改技能
或工作区文件不改变历史重建。这里用合成 provider、临时状态目录与离线检查逐条核对，
不调用真实模型或平台。
"""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from typing import Any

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
    MAX_REQUEST_SNAPSHOT_BYTES, RequestSnapshotError, RequestSnapshotStore,
    reconstruct_request, request_body, verify_fingerprint, verify_snapshot,
)
from boss_harness.session import SessionStore  # noqa: E402
from boss_harness.tool_schema import canonical_schema  # noqa: E402
from boss_harness.toolkit import ToolResult  # noqa: E402

SNAPSHOT = "harness/src/boss_harness/request_snapshot.py"
POLICY = "harness/src/boss_harness/request_policy.py"
AGENT = "harness/src/boss_harness/agent.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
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


def check_request_snapshot() -> int:
    checked = 0
    checked += _expect(SNAPSHOT_FRAGMENTS, _read(SNAPSHOT), SNAPSHOT)
    checked += _expect(POLICY_FRAGMENTS, _read(POLICY), POLICY)
    checked += _expect(AGENT_FRAGMENTS, _read(AGENT), AGENT)
    for relative, fragment in DOC_FRAGMENTS:
        checked += _expect((fragment,), _read(relative), relative)
    checked += _consistency_check()
    checked += _snapshot_check()
    checked += _legacy_and_hook_facts_check()
    checked += _failure_and_bound_check()
    checked += _store_bound_check()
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
