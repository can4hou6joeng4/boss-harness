#!/usr/bin/env python3
"""核对启动恢复的「待确认恢复」清单与反复崩溃保护。

`recovery/list` 是只读清单：只纳入上次进程退出导致 `interrupted` 的会话，逐项复用
`turn/continuation/read` 的全部前置条件得到 eligible 与固定原因码，回执只含会话标识、
标题、摘要状态与固定码，不含消息正文、工具参数、凭据或本机路径。无论上次进程是否稳定，
`autoResumeAllowed` 恒为 False，续接仍只能由用户经 `turn/continue` 逐次显式发起。

反复崩溃保护由 `recovery.py` 的稳定标记提供：进程启动登记 dirty，`close()` 成功收尾后
改写为 clean；下次启动读到 dirty 且离上次启动不足窗口时判为不稳定（`unstable`）。本脚本
在临时目录与合成会话上真实构造 `ApplicationService`（`provider=none` 做清单与拒绝码，受控
本地 provider 做可续接候选），覆盖：候选纳入与排除、eligible 复用续接前置、字段白名单不
泄漏正文、清单不接受参数、显式确认与拒绝写入有界决策环、重启后可核对、稳定标记的脏/净
判定与陈旧覆盖、并发状态目录所有权。不联网、不调用模型或招聘平台。
"""

from __future__ import annotations

from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness import recovery  # noqa: E402,F401  (source-coverage 锚点)
from boss_harness.application import ApplicationService  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.types import AssistantMessage, StreamEvent, TextBlock, ToolCallBlock  # noqa: E402
from boss_harness.rpc import JsonRpcServer  # noqa: E402
from boss_harness.session import Entry  # noqa: E402
from boss_harness.tool_bundle import ToolBundle, ToolDefinition  # noqa: E402
from boss_harness.toolkit import ToolResult  # noqa: E402

ENVIRONMENT_KEYS = (
    "BOSS_HARNESS_COMPACTION", "BOSS_HARNESS_PROVIDER", "BOSS_HARNESS_MODEL",
    "BOSS_HARNESS_EFFORT", "BOSS_HARNESS_MAX_MODEL_REQUESTS", "BOSS_HARNESS_STEERING",
    "BOSS_HARNESS_APPROVAL_TIMEOUT", "BOSS_HARNESS_ATTACHMENT_MAX_BYTES",
    "BOSS_HARNESS_ATTACHMENT_MAX_OBJECTS", "BOSS_CLI_BIN", "BOSS_CLI_DATA_DIR",
    "BOSS_HARNESS_BROWSER_SOURCE", "BOSS_HARNESS_MODEL_CALLS_DISABLED",
)
CHAIN_TIMEOUT = 5.0
# 候选回执允许出现的字段：白名单，任何额外字段（正文、路径、参数、凭据）都算泄漏。
CANDIDATE_KEYS = {"threadId", "sourceTurnId", "eligible", "autoResumeAllowed", "title",
                  "interruptedAt", "boundary", "completedToolCalls", "reasonCode", "reason"}
LIST_KEYS = {"bootId", "unstable", "autoResumeAllowed", "warning", "candidates",
             "truncated", "truncatedCount", "decisions"}


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"启动恢复清单行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(f"启动恢复清单行为变化 {label}：期望 {message!r}，实际 {str(error)!r}") from None
        return 1
    raise ValueError(f"启动恢复清单行为变化 {label}：期望 ValueError，实际未抛出")


@contextmanager
def _clean_environment():
    with patch.dict(os.environ, {}, clear=False):
        for name in ENVIRONMENT_KEYS:
            os.environ.pop(name, None)
        yield


def _service(state: Path, workspace: Path, *,
             config: ModelConfig | None = None, **kwargs) -> ApplicationService:
    server = JsonRpcServer()
    server._out = io.StringIO()
    service = ApplicationService(server, state, config or ModelConfig(provider="none", model="none"),
                                 None, workspace=workspace, **kwargs)
    service.on_initialize({"clientInfo": {"name": "probe", "version": "1.0"},
                           "protocolVersion": "0.2.0"})
    service.on_initialized(None)
    return service


def _add_item(service: ApplicationService, thread_id: str, *, turn_id: str, **payload) -> None:
    service.sessions.append(thread_id, Entry(
        type="item", parent_id=service.sessions.last_entry_id(thread_id),
        payload={"turnId": turn_id, "status": "completed", **payload}))


class _ProbeBridge:
    cancel_event = None


def _probe_bundle() -> ToolBundle:
    def handler(_bridge, arguments: dict) -> ToolResult:
        return ToolResult(ok=True, command="probe_tool", data={"echo": arguments})

    tool = ToolDefinition(
        name="probe_tool", description="本地恢复探针工具",
        input_schema={"type": "object", "properties": {"n": {"type": "integer"}},
                      "additionalProperties": False},
        handler=handler, requires_approval=False)
    return ToolBundle(id="recovery-probe", tools=(tool,), system_prompt="恢复探针工具说明",
                      pause_on_result=lambda _result: False,
                      describe_bridge=lambda _bridge: {"available": True})


class _ProbeProvider:
    id = "probe"

    def __init__(self) -> None:
        self.calls = 0
        self.entered = threading.Event()
        self.release = threading.Event()
        self.aborted = threading.Event()

    def request_abort(self) -> None:
        self.aborted.set()
        self.release.set()

    def stream(self, _request):
        self.calls += 1
        self.entered.set()
        self.release.wait(CHAIN_TIMEOUT)
        if self.aborted.is_set():
            return
        yield StreamEvent(type="done", message=AssistantMessage(
            blocks=(TextBlock(text="已完成"),), stop_reason="stop"))


class _ProbeFactory:
    def __init__(self) -> None:
        self.created: list[_ProbeProvider] = []
        self._pending: list[_ProbeProvider] = []

    def add(self) -> _ProbeProvider:
        provider = _ProbeProvider()
        self.created.append(provider)
        self._pending.append(provider)
        return provider

    def __call__(self, _config: ModelConfig) -> _ProbeProvider:
        if not self._pending:
            raise RuntimeError("恢复探针缺少预留 provider")
        return self._pending.pop(0)


def _wait_idle(service: ApplicationService, thread_id: str) -> None:
    deadline = time.monotonic() + CHAIN_TIMEOUT
    while time.monotonic() < deadline:
        read = service.on_thread_read({"threadId": thread_id})
        if read["activeTurnId"] is None and thread_id not in service._turn_finalizers:
            return
        time.sleep(0.01)
    raise ValueError("恢复探针等待回合收尾超时")


def _start_and_interrupt(service: ApplicationService, factory: _ProbeFactory,
                         thread_id: str) -> tuple[str, _ProbeProvider]:
    """发起一个真实回合（含一次工具批次），在模型请求处中断，制造可续接的 interrupted 回合。"""
    provider = factory.add()
    turn_id = service.on_turn_start({"threadId": thread_id, "input": "恢复清单来源"})["turnId"]
    if not provider.entered.wait(CHAIN_TIMEOUT):
        raise ValueError("恢复探针等待来源回合模型请求超时")
    try:
        service.on_turn_interrupt({"threadId": thread_id})
    finally:
        provider.release.set()
    _wait_idle(service, thread_id)
    return turn_id, provider


def _candidate_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        state = Path(directory) / "state"
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        # 第一进程：写入已完成 / 失败 / 用户取消 / 阻断 / 损坏 各终态会话，以及一个运行中会话。
        seed = _service(state, workspace)
        completed = seed.on_thread_start({"title": "已完成会话"})["thread"]["id"]
        seed.sessions.record_turn(completed, "turn-c", "completed")
        failed = seed.on_thread_start({"title": "失败会话"})["thread"]["id"]
        seed.sessions.record_turn(failed, "turn-f", "error", failureCode="TURN_FAILED")
        cancelled = seed.on_thread_start({"title": "取消会话"})["thread"]["id"]
        seed.sessions.record_turn(cancelled, "turn-x", "interrupted")  # 无 processExit 原因
        blocked = seed.on_thread_start({"title": "阻断会话"})["thread"]["id"]
        seed.sessions.record_turn(blocked, "turn-b", "blocked")
        running = seed.on_thread_start({"title": "运行中会话"})["thread"]["id"]
        seed.sessions.record_turn(running, "turn-r", "running")
        # 损坏会话：写入非字符串状态，recover 后落为 error（不进候选）。
        broken = seed.on_thread_start({"title": "损坏会话"})["thread"]["id"]
        seed.sessions.append(broken, Entry(type="turn", parent_id=seed.sessions.last_entry_id(broken),
                                           payload={"turnId": "turn-dmg", "status": {"bad": True}}))
        seed.close()
        # 干净关闭后重启：running 会话被 recover 为 interrupted/processExit，进入候选；
        # 其余终态会话不进候选。稳定标记应为 clean，unstable=False。
        service = _service(state, workspace)
        try:
            listing = service.on_recovery_list(None)
            checked += _expect_value(set(listing), LIST_KEYS, "清单顶层键")
            checked += _expect_value(listing["unstable"], False, "干净重启非不稳定")
            checked += _expect_value(listing["autoResumeAllowed"], False, "清单永不自动续跑")
            checked += _expect_value(isinstance(listing["warning"], str) and "费用" in listing["warning"],
                                     True, "清单带风险提示")
            checked += _expect_value((listing["truncated"], listing["truncatedCount"],
                                      listing["decisions"]), (False, 0, []), "空清单初始投影")
            by_thread = {item["threadId"]: item for item in listing["candidates"]}
            checked += _expect_value(set(by_thread), {running}, "只有进程退出中断的会话进候选")
            candidate = by_thread[running]
            checked += _expect_value(set(candidate) <= CANDIDATE_KEYS, True, "候选字段在白名单内")
            checked += _expect_value((candidate["sourceTurnId"], candidate["autoResumeAllowed"],
                                      candidate["title"]), ("turn-r", False, "运行中会话"),
                                     "候选来源与标题")
            checked += _expect_value(candidate["eligible"], False, "无完整请求边界的候选不可续接")
            checked += _expect_value(isinstance(candidate.get("reasonCode"), str)
                                     and candidate["reasonCode"].startswith("CONTINUATION_"),
                                     True, "候选带固定原因码")
            # 字段白名单：整份回执序列化后不含会话正文关键词、工具参数或本机路径。
            blob = json.dumps(listing, ensure_ascii=False)
            for secret in (str(state), str(workspace), "input", "toolArguments"):
                checked += _expect_value(secret in blob, False, f"回执不泄漏 {secret!r}")
            checked += _expect_value(service.on_turn_continuation_read(
                {"threadId": running, "sourceTurnId": "turn-r"}),
                service.on_turn_continuation_read({"threadId": running, "sourceTurnId": "turn-r"}),
                "续接读取确定性")
        finally:
            service.close()
    return checked


def _parameter_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        state = Path(directory) / "state"
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        service = _service(state, workspace)
        try:
            checked += _expect_value(service.on_recovery_list(None)["candidates"], [], "空状态无候选")
            for params in ({"threadId": "x"}, {"limit": 10}, {"anything": 1}):
                checked += _expect_error(lambda params=params: service.on_recovery_list(params),
                                         "recovery/list 不接受参数", f"拒绝参数 {params!r}")
        finally:
            service.close()
    return checked


def _eligible_candidate_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        state = Path(directory) / "state"
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        factory = _ProbeFactory()
        # 第一进程：真实跑一个回合（工具批次）后中断，模拟进程退出前遗留。
        seed = _service(state, workspace, config=ModelConfig(provider="openai", model="m1"),
                        provider_factory=factory, tool_bundle=_probe_bundle(),
                        bridge_factory=_ProbeBridge, max_model_requests=20)
        thread_id = seed.on_thread_start({"title": "可续接会话"})["thread"]["id"]
        source_turn, provider = _start_and_interrupt(seed, factory, thread_id)
        # 模拟进程在收尾前退出：turn/interrupt 只把回合写成 interrupted（recoveryReason 为空），
        # 而真正的崩溃恢复由重启后的 recover() 追加 recoveryReason=processExit。这里按 recover()
        # 的同一形状追加一条来源回合的终态记录，得到「上次进程退出中断」的可续接候选。
        seed.sessions.append(thread_id, Entry(
            type="turn", parent_id=seed.sessions.last_entry_id(thread_id),
            payload={"turnId": source_turn, "status": "interrupted",
                     "recoveryReason": "processExit"}))
        seed.close()
        # 重启后：该 interrupted 回合应进入候选，eligible 复用续接前置（有完整工具批次 → 可续接）。
        service = _service(state, workspace, config=ModelConfig(provider="openai", model="m1"),
                          provider_factory=_ProbeFactory(), tool_bundle=_probe_bundle(),
                          bridge_factory=_ProbeBridge, max_model_requests=20)
        try:
            listing = service.on_recovery_list(None)
            by_thread = {item["threadId"]: item for item in listing["candidates"]}
            checked += _expect_value(set(by_thread), {thread_id}, "真实中断回合进候选")
            candidate = by_thread[thread_id]
            checked += _expect_value(candidate["sourceTurnId"], source_turn, "候选来源为中断回合")
            checked += _expect_value(candidate["eligible"], True, "完整工具批次的中断回合可续接")
            checked += _expect_value(candidate["autoResumeAllowed"], False, "可续接候选也不自动续跑")
            checked += _expect_value("boundary" in candidate and "completedToolCalls" in candidate,
                                     True, "可续接候选带边界与计数")
            # 显式确认（拒绝路径：这里用不存在的 continuationId 触发不了，改用真实续接需网络；
            # 改为验证 turn/continue 对不可续接来源记录 rejected 决策——构造一个已续接过的场景）。
            # 这里直接验证决策环写入与读取：模拟一次用户对候选的确认结果。
            boot_id = listing["bootId"]
            recovery.record_decision(state, {"threadId": thread_id, "sourceTurnId": source_turn,
                                             "decision": "continued", "reasonCode": None},
                                     boot_id=boot_id, decided_at=time.time())
            after = service.on_recovery_list(None)
            checked += _expect_value(len(after["decisions"]), 1, "决策写入后可核对")
            decision = after["decisions"][0]
            checked += _expect_value(set(decision) <= {"bootId", "threadId", "sourceTurnId",
                                                       "decision", "reasonCode", "decidedAt"},
                                     True, "决策字段在白名单内")
            checked += _expect_value((decision["threadId"], decision["decision"]),
                                     (thread_id, "continued"), "决策投影")
        finally:
            for probe in factory.created:
                probe.release.set()
            service.close()
    return checked


def _decision_via_continue_checks() -> int:
    """经真实 turn/continue 拒绝路径写入 rejected 决策，并验证重启后可核对。"""
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        state = Path(directory) / "state"
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        seed = _service(state, workspace)
        # 一个已完成的回合：turn/continue 会以 CONTINUATION_NOT_INTERRUPTED 拒绝。
        thread_id = seed.on_thread_start({"title": "拒绝路径会话"})["thread"]["id"]
        seed.sessions.record_turn(thread_id, "turn-done", "completed")
        seed.close()
        service = _service(state, workspace)
        try:
            from boss_harness.rpc import RpcError
            try:
                service.on_turn_continue({"threadId": thread_id, "sourceTurnId": "turn-done",
                                          "continuationId": "cont-1"})
            except RpcError as error:
                checked += _expect_value(error.data.get("code"), "CONTINUATION_NOT_INTERRUPTED",
                                         "拒绝路径固定码")
            listing = service.on_recovery_list(None)
            checked += _expect_value(len(listing["decisions"]), 1, "拒绝写入决策")
            decision = listing["decisions"][0]
            checked += _expect_value((decision["threadId"], decision["decision"],
                                      decision.get("reasonCode")),
                                     (thread_id, "rejected", "CONTINUATION_NOT_INTERRUPTED"),
                                     "拒绝决策投影")
            # 重启后决策环仍可读（跨启动核对）。
        finally:
            service.close()
        restarted = _service(state, workspace)
        try:
            checked += _expect_value(len(restarted.on_recovery_list(None)["decisions"]), 1,
                                     "重启后决策仍可核对")
        finally:
            restarted.close()
    return checked


def _state_marker_checks() -> int:
    """稳定标记的脏 / 净判定、陈旧覆盖与损坏回退。"""
    checked = 0
    with TemporaryDirectory() as directory:
        state = Path(directory)
        first = recovery.begin_boot(state, boot_id="b1", now=1_000.0)
        checked += _expect_value((first["previousUnstableExit"], first["unstableRestart"]),
                                 (False, False), "首次启动无历史")
        quick = recovery.begin_boot(state, boot_id="b2", now=1_000.0 + 30.0)
        checked += _expect_value((quick["previousUnstableExit"], quick["unstableRestart"]),
                                 (True, True), "脏标记后快速重启判不稳定")
        recovery.mark_clean_exit(state, now=1_040.0)
        after_clean = recovery.begin_boot(state, boot_id="b3", now=1_050.0)
        checked += _expect_value((after_clean["previousUnstableExit"], after_clean["unstableRestart"]),
                                 (False, False), "干净退出后重启非不稳定")
        slow = (recovery.begin_boot(state, boot_id="b4", now=5_000.0),
                recovery.begin_boot(state, boot_id="b5",
                                    now=5_000.0 + recovery.UNSTABLE_WINDOW_SECONDS + 5))
        checked += _expect_value((slow[0]["previousUnstableExit"], slow[1]["unstableRestart"]),
                                 (True, False), "脏标记但慢重启不算不稳定")
        # 陈旧覆盖：写入损坏文件后回退为空历史，不抛异常。
        (state / recovery.RECOVERY_STATE_FILE).write_text("{broken", encoding="utf-8")
        checked += _expect_value(recovery.load_recovery_state(state), {}, "损坏标记回退空")
        # 版本不匹配同样回退。
        (state / recovery.RECOVERY_STATE_FILE).write_text(
            json.dumps({"version": 99, "lastExit": "dirty"}), encoding="utf-8")
        checked += _expect_value(recovery.load_recovery_state(state), {}, "未知版本回退空")
        # 决策环有界。
        for index in range(recovery.MAX_RECOVERY_DECISIONS + 10):
            recovery.record_decision(state, {"threadId": f"t{index}", "sourceTurnId": f"turn-{index}",
                                             "decision": "continued", "reasonCode": None},
                                     boot_id="bx", decided_at=1_000.0 + index)
        ring = recovery.read_decisions(state)
        checked += _expect_value(len(ring), recovery.MAX_RECOVERY_DECISIONS, "决策环有界")
        checked += _expect_value(ring[-1]["threadId"],
                                 f"t{recovery.MAX_RECOVERY_DECISIONS + 9}", "决策环保留最近")
        # 非法决策字段拒绝。
        for bad in ({"threadId": "", "sourceTurnId": "t", "decision": "continued"},
                    {"threadId": "t", "sourceTurnId": "t", "decision": "maybe"},
                    {"threadId": "t", "sourceTurnId": "t", "decision": "rejected",
                     "reasonCode": 5}):
            try:
                recovery.record_decision(state, bad, boot_id="bx", decided_at=1.0)
            except ValueError:
                checked += 1
            else:
                raise ValueError(f"启动恢复清单行为变化 决策校验：非法决策未被拒绝 {bad!r}")
    return checked


def _ownership_checks() -> int:
    """并发状态目录所有权：第二个内核指向同一目录被拒。"""
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        state = Path(directory) / "state"
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        first = _service(state, workspace)
        try:
            try:
                _service(state, workspace)
            except OSError as error:
                checked += _expect_value("状态目录已由另一个内核使用" in str(error), True,
                                         "并发状态目录被拒")
            else:
                raise ValueError("启动恢复清单行为变化 所有权：第二个内核未被拒绝")
        finally:
            first.close()
    return checked


def _close_timeout_dirty_checks() -> int:
    """关闭收尾返回布尔值：只有真正完成收尾才清除稳定标记，worker 超时保持 dirty。"""
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        state = Path(directory) / "state"
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        service = _service(state, workspace)
        try:
            service.close()
            checked += _expect_value(
                recovery.load_recovery_state(state).get("lastExit"), "clean", "正常关闭写 clean")
        finally:
            service.close()
    with TemporaryDirectory() as directory, _clean_environment():
        state = Path(directory) / "state"
        workspace = Path(directory) / "workspace"
        workspace.mkdir()
        service = _service(state, workspace)
        gate = threading.Event()
        worker = threading.Thread(target=gate.wait, args=(5.0,), daemon=True,
                                  name="close-timeout-probe")
        worker.start()
        cancel = threading.Event()
        with service.connections.lock:
            service.connections.active["close-timeout"] = (worker, cancel)
        try:
            started = time.monotonic()
            service.close()
            elapsed = time.monotonic() - started
            checked += _expect_value(
                recovery.load_recovery_state(state).get("lastExit"), "dirty", "关闭超时保持 dirty")
            checked += _expect_value(service._base_bridge_close_clean, False, "关闭超时不写干净收尾")
            checked += _expect_value(service._base_bridge_close_done.is_set(), False,
                                     "关闭超时未进入资源收尾")
            checked += _expect_value(worker.is_alive(), True, "未协作 worker 仍在运行")
            checked += _expect_value(elapsed < 4.0, True, "关闭等待受预算约束")
        finally:
            gate.set()
            worker.join(3.0)
            with service.connections.lock:
                service.connections.active.pop("close-timeout", None)
        checked += _expect_value(worker.is_alive(), False, "关闭探针 worker 最终退出")
    return checked


def _check_documentation(structures: int, behaviors: int) -> None:
    reference = (ROOT / "docs/TECHNICAL_REFERENCE.md").read_text(encoding="utf-8")
    if "scripts/check_recovery_pending.py" not in reference:
        raise ValueError("TECHNICAL_REFERENCE.md 缺少 check_recovery_pending.py 的索引")
    summary = f"{structures} 项结构、{behaviors} 项行为"
    if summary not in reference:
        raise ValueError(f"TECHNICAL_REFERENCE.md 缺少恢复清单检查的计数：{summary}")


def _check_structures() -> int:
    """固定关键源码顺序与不变量（轻量结构断言）。"""
    application = (ROOT / "harness/src/boss_harness/application.py").read_text(encoding="utf-8")
    checked = 0
    # 启动顺序：先登记 dirty 再 recover；关闭收尾后写 clean。
    boot_index = application.find("self._recovery_boot = begin_boot(")
    recover_index = application.find("self.sessions.recover(started_at)")
    if not (0 <= boot_index < recover_index):
        raise ValueError("启动恢复清单结构变化：begin_boot 必须在 recover 之前")
    checked += 1
    clean_index = application.find("mark_clean_exit(self.state_dir)")
    if clean_index < application.find("self._close_application_resources_if_idle(deadline)"):
        raise ValueError("启动恢复清单结构变化：mark_clean_exit 必须在收尾之后")
    checked += 1
    if application.count("mark_clean_exit(self.state_dir)") != 1:
        raise ValueError("启动恢复清单结构变化：mark_clean_exit 只能有一处")
    checked += 1
    if "def _close_application_resources_if_idle(self, deadline: float | None = None) -> bool:" not in application:
        raise ValueError("启动恢复清单结构变化：idle 收尾必须返回布尔值")
    checked += 1
    for fragment in (
        "if not self.runtimes.closed:\n            return False",
        "if not self.connections.is_idle():\n            return False",
        "bridge_clean = self.bridge_lifecycle.close(self.tools, deadline=deadline)",
        "clean = bool(bridge_clean)",
        "self._base_bridge_close_clean = clean",
        "clean = self._close_application_resources_if_idle(deadline)",
        "if clean:\n            try:\n                mark_clean_exit(self.state_dir)",
        "deadline 预算耗尽 → 走 dirty 分支",
    ):
        if fragment not in application:
            raise ValueError(f"启动恢复清单结构变化：缺少收尾片段 {fragment}")
        checked += 1
    wait_branch = application[application.find("if wait_for_close:"):]
    wait_branch = wait_branch[:wait_branch.find("clean = False")]
    if "if not self._base_bridge_close_done.wait(" not in wait_branch or "return False" not in wait_branch:
        raise ValueError("启动恢复清单结构变化：等待分支超时必须返回 False")
    checked += 1
    if "return self._base_bridge_close_clean" not in wait_branch:
        raise ValueError("启动恢复清单结构变化：等待分支须返回共享收尾结果")
    checked += 1
    # recovery/list 注册且处理器存在。
    if '"recovery/list": self.on_recovery_list,' not in application:
        raise ValueError("启动恢复清单结构变化：recovery/list 未注册")
    checked += 1
    if "def on_recovery_list(self, params: dict | None) -> dict:" not in application:
        raise ValueError("启动恢复清单结构变化：缺少 on_recovery_list 处理器")
    checked += 1
    # 处理器只读、绝不发起模型请求或工具：不含 turn/start、provider、reserve 派发。
    body = application[application.find("def on_recovery_list("):]
    body = body[:body.find("\n    def ", 10)]
    for forbidden in ("on_turn_start", "self.runtimes.reserve", "provider_factory",
                      "self._runner_for"):
        if forbidden in body:
            raise ValueError(f"启动恢复清单结构变化：on_recovery_list 不得 {forbidden}")
    checked += 1
    # 候选判定只复用 recover() 产物与续接预检：出现 processExit 与 _turn_continuation_plan。
    latest = application[application.find("def _recovery_latest_interrupted_turn("):]
    latest = latest[:latest.find("\n    def ", 10)]
    if 'latest.get("recoveryReason") == "processExit"' not in latest:
        raise ValueError("启动恢复清单结构变化：候选须按 processExit 判定")
    checked += 1
    if "self._turn_continuation_plan(thread_id, source_turn_id)" not in \
            application[application.find("def on_recovery_list("):
                        application.find("def on_recovery_list(") + 4000]:
        raise ValueError("启动恢复清单结构变化：候选须复用续接预检")
    checked += 1
    # autoResumeAllowed 恒为 False：清单里不出现 True。
    if '"autoResumeAllowed": True' in application:
        raise ValueError("启动恢复清单结构变化：清单不得自动续跑")
    checked += 1
    return checked


def main() -> int:
    structures = _check_structures()
    behaviors = sum((_candidate_checks(), _parameter_checks(), _eligible_candidate_checks(),
                     _decision_via_continue_checks(), _state_marker_checks(), _ownership_checks(),
                     _close_timeout_dirty_checks()))
    _check_documentation(structures, behaviors)
    print(f"启动恢复清单一致：{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as error:
        print(f"检查失败：{error}")
        raise SystemExit(1) from None
