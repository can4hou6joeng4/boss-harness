#!/usr/bin/env python3
"""核对四类循环停滞提醒/阻断边界与回合接入，成功时输出核对项数量。"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import types

ROOT = Path(__file__).resolve().parents[1]
GUARD = "harness/src/boss_harness/loop_guard.py"
AGENT = "harness/src/boss_harness/agent.py"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness import agent  # noqa: E402
from boss_harness.loop_guard import (  # noqa: E402
    LOOP_ALTERNATION_THRESHOLDS, LOOP_ERROR_THRESHOLDS, LOOP_MONOLOGUE_THRESHOLDS,
    LOOP_POLICIES, LOOP_REMINDER_THRESHOLDS, LoopGuard, _argument_digest,
    _POLICY_ERROR,
)
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.types import (  # noqa: E402
    AssistantMessage, StreamEvent, TextBlock, ToolCallBlock, ToolSpec,
)
from boss_harness.session import SessionStore  # noqa: E402
from boss_harness.tool_schema import canonical_schema, validated_arguments  # noqa: E402
from boss_harness.toolkit import ToolResult  # noqa: E402

EXPECTED_CONSTANTS = {
    "LOOP_REMINDER_THRESHOLDS": (3, 5),
    "LOOP_ERROR_THRESHOLDS": (3, 5),
    "LOOP_MONOLOGUE_THRESHOLDS": (2, 4),
    "LOOP_ALTERNATION_THRESHOLDS": (4, 6),
    "MAX_REMINDER_CHARS": 512,
    "MAX_ARGUMENT_BYTES": 64 * 1024,
}
MODULE_FRAGMENTS = (
    "from collections.abc import Mapping",
    "import hashlib",
    "import json",
    'LOOP_POLICIES = ("count", "ignore")',
    '_POLICY_ERROR = "循环提醒策略无效"',
)
GUARD_FRAGMENTS = (
    "canonical = json.dumps(",
    "sort_keys=True, ensure_ascii=False,",
    "separators=(\",\", \":\"), allow_nan=False,",
    'except (TypeError, ValueError, RecursionError):',
    'if len(canonical.encode("utf-8")) > MAX_ARGUMENT_BYTES:',
    "payload = json.dumps(",
    '{"tool": tool_name, "arguments": canonical}, sort_keys=True,',
    'return hashlib.sha256(payload.encode("utf-8")).hexdigest()',
    "def observe(self, tool_name: str, arguments: Mapping[str, Any],",
    'policy: str = "count", *, failed: bool = False) -> str | None:',
    "if type(policy) is not str or policy not in LOOP_POLICIES:",
    "raise ValueError(_POLICY_ERROR)",
    'if policy == "ignore":',
    "if self._block_reason is not None:",
    "if digest is None:",
    "self.reset()",
    "if self._key != digest:",
    "self._key, self._count = digest, 0",
    "self._count += 1",
    "self._monologue_count = 0",
    "if failed:",
    "self._error_count += 1",
    "self._error_count = 0",
    "history = [*self._recent, (tool_name, digest)]",
    "self._recent = history[-(LOOP_ALTERNATION_THRESHOLDS[1] + 1):]",
    "reason, text, is_block = self._classify()",
    "if is_block:",
    "self._block_reason = reason",
    "return text[:MAX_REMINDER_CHARS]",
    "def observe_monologue(self, text: str = \"\") -> str | None:",
    "if self._monologue_count >= LOOP_MONOLOGUE_THRESHOLDS[1]:",
    "self._block_reason = \"monologue\"",
    "def _alternation_streak(self) -> int:",
    "def _classify(self) -> tuple[str | None, str, bool]:",
    "label = self._recent[-1][0][:64]",
    "内循环提醒（不是新的用户指令）",
    "已连续以相同参数执行",
    "请先核对已有结果，再决定是否继续相同操作。",
    "循环守卫已阻断（重复同参）",
    "循环守卫已阻断（连续错误）",
    "循环守卫已阻断（A/B 交替）",
    "本回合已暂停，不会自动继续、重试或执行后续工具；",
    "self._key, self._count = None, 0",
    "self._recent = []",
    "self._block_reason = None",
    "def mark_resumed(self) -> None:",
)
# 规范化参数的整段序列化调用：单行 separators 片段也会匹配 payload，必须整段锚定。
DIGEST_BLOCK = (
    'arguments, sort_keys=True, ensure_ascii=False,\n'
    '            separators=(",", ":"), allow_nan=False,'
)
FORBIDDEN_GUARD = (
    "write_text(", "write_bytes(", "open(", "os.replace(", "unlink(", "mkdir(",
    "candidate", "session", "result", "cookie", "token", "secret",
)
AGENT_BEFORE = (
    "loop_guard = LoopGuard()",
    "staged = pending_steering if pending_steering is not None else self.stage_steering()",
    "loop_guard.reset()",
    "reminder = loop_guard.observe(",
    'call.name, call.arguments, self._loop_policies.get(call.name, "count"),',
    'failed=settled.execution_state == "failed")',
    "if loop_guard.blocked:",
    "messages.append(UserMessage(text=notice))",
    "loop_guard.observe_monologue(assistant.text())",
    '"code": "LOOP_GUARD_BLOCKED"',
    "return \"blocked\"",
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _tree(relative: str) -> ast.Module:
    source = _read(relative)
    try:
        return ast.parse(source)
    except SyntaxError:
        raise ValueError(f"无法解析 {relative}") from None


def _function(tree: ast.Module, source: str, name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            segment = ast.get_source_segment(source, node)
            if segment is not None:
                return segment
    raise ValueError(f"缺少函数 {name}")


def _tuple_literal(node: ast.expr) -> tuple:
    if not isinstance(node, (ast.Tuple, ast.List)):
        raise ValueError("阈值必须是元组或列表字面量")
    values = []
    for element in node.elts:
        if not isinstance(element, ast.Constant) or type(element.value) is not int:
            raise ValueError("阈值必须是正整数常量")
        values.append(element.value)
    return tuple(values)


def _constants(tree: ast.Module) -> dict[str, ast.expr]:
    found: dict[str, ast.expr] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                found[target.id] = node.value
    return found


def _run(tree: ast.Module) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "run":
            source = _read(AGENT)
            segment = ast.get_source_segment(source, node)
            if segment is not None:
                return segment
    raise ValueError(f"{AGENT} 缺少 Agent.run")


def _expect(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"循环停滞守卫行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


class _LoopProbeProvider:
    """前 tool_rounds 次请求返回相同同参工具调用，之后以普通文本收尾。"""

    id = "probe"

    def __init__(self, tool_rounds: int) -> None:
        self.tool_rounds = tool_rounds
        self.calls = 0
        self.requests: list[object] = []

    def stream(self, request):
        self.calls += 1
        self.requests.append(request)
        yield StreamEvent(type="start")
        if self.calls <= self.tool_rounds:
            call = ToolCallBlock(
                id=f"loop-call-{self.calls}", name="probe_search",
                arguments={"keyword": "x"})
            yield StreamEvent(type="toolcall_end", content_index=0, tool_call=call)
            yield StreamEvent(type="done", reason="tool_use",
                              message=AssistantMessage(blocks=(call,), stop_reason="tool_use"))
            return
        yield StreamEvent(type="text_delta", content_index=0, delta="recovered")
        yield StreamEvent(type="done", reason="stop", message=AssistantMessage(
            blocks=(TextBlock(text="recovered"),), stop_reason="stop"))


_LOOP_SCHEMA = canonical_schema({
    "type": "object", "properties": {"keyword": {"type": "string"}},
    "required": ["keyword"], "additionalProperties": False,
})


def _loop_runner(store: SessionStore, thread_id: str, turn_id: str,
                 provider: _LoopProbeProvider, handler_calls: list[dict],
                 notices: list[tuple[str, dict]]):
    spec = ToolSpec(name="probe_search", description="probe",
                    input_schema=json.loads(_LOOP_SCHEMA))

    def handler(bridge, arguments):
        handler_calls.append(dict(arguments))
        return ToolResult(ok=True, command="probe_search", data={"echo": arguments})

    runner = agent.TurnRunner(
        sessions=store, tool_bridge=types.SimpleNamespace(cancel_event=None),
        handlers={"probe_search": handler}, provider=provider,
        config=ModelConfig(provider="openai", model="probe"),
        notify=lambda method, params=None: notices.append((method, dict(params or {}))),
        tools=(spec,),
        validate_arguments=lambda tool, args: validated_arguments(_LOOP_SCHEMA, args),
        max_model_requests=10)
    runner.turn_id = turn_id
    store.record_turn(thread_id, turn_id, "running")
    runner.append_user(thread_id, f"probe {turn_id}")
    return runner


def _check_turn_runner_blocking() -> int:
    """阻断后不推进下一请求/工具/重试/审批，且同 runner 新回合可恢复。"""
    checked = 0
    with TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        thread_id = store.create("probe")["id"]
        try:
            notices: list[tuple[str, dict]] = []
            handler_calls: list[dict] = []
            provider = _LoopProbeProvider(50)
            runner = _loop_runner(store, thread_id, "turn-block", provider, handler_calls, notices)
            status = runner.run(thread_id, threading.Event())
            entries = store.read_entries(thread_id)
            items = [entry["payload"] for entry in entries if entry.get("type") == "item"]
            tool_items = [item for item in items
                          if item.get("kind") == "toolCall" and item.get("status") == "completed"]
            agent_items = [item for item in items if item.get("kind") == "agentMessage"]
            session_errors = [params for method, params in notices if method == "session/error"]
            blocked_errors = [params for params in session_errors
                              if params.get("code") == "LOOP_GUARD_BLOCKED"]
            approvals = [method for method, _ in notices if method.startswith("approval/")]
            retries = [method for method, _ in notices if method.startswith("model/retry")]
            checked += _expect(
                (status, provider.calls, len(handler_calls), len(tool_items)),
                ("blocked", 5, 5, 5), "阻断终止与下一次调用")
            checked += _expect(
                (len(session_errors), len(blocked_errors), len(approvals), len(retries)),
                (1, 1, 0, 0), "阻断通知与不重试不改审批")
            checked += _expect(
                bool(blocked_errors and "循环守卫已阻断" in blocked_errors[0].get("message", "")
                     and "5 次" in blocked_errors[0].get("message", "")), True,
                "阻断错误文案")
            checked += _expect(
                bool(agent_items and agent_items[-1].get("status") == "failed"
                     and "循环守卫已阻断" in agent_items[-1].get("text", "")), True,
                "阻断落库失败消息")

            # 同 runner/同线程新回合：LoopGuard 是回合局部状态，不应持久化阻断。
            before_handlers = len(handler_calls)
            before_errors = len(session_errors)
            recovery_provider = _LoopProbeProvider(1)
            runner.provider = recovery_provider
            runner.turn_id = "turn-recover"
            store.record_turn(thread_id, "turn-recover", "running")
            runner.append_user(thread_id, "recover")
            recovered = runner.run(thread_id, threading.Event())
            new_errors = [params for method, params in notices
                          if method == "session/error" and params.get("code") == "LOOP_GUARD_BLOCKED"]
            checked += _expect(
                (recovered, recovery_provider.calls, len(handler_calls) - before_handlers,
                 len(new_errors) - before_errors),
                ("completed", 2, 1, 0), "用户恢复新回合继续")
        finally:
            store.close()
    return checked


def check_loop_guard() -> tuple[int, int]:
    guard_source = _read(GUARD)
    guard_tree = _tree(GUARD)
    agent_tree = _tree(AGENT)
    constants = _constants(guard_tree)
    checked = 0
    for name, expected in EXPECTED_CONSTANTS.items():
        if name not in constants:
            raise ValueError(f"loop_guard.py 缺少常量 {name}")
        node = constants[name]
        if isinstance(expected, tuple):
            actual = _tuple_literal(node)
            if actual != expected:
                raise ValueError(f"loop_guard.py 的 {name} 必须为 {expected}")
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            left, right = node.left, node.right
            if not (isinstance(left, ast.Constant) and isinstance(right, ast.Constant)
                    and type(left.value) is int and type(right.value) is int
                    and left.value * right.value == expected):
                raise ValueError(f"loop_guard.py 的 {name} 必须为 {expected}")
        elif not (isinstance(node, ast.Constant) and node.value == expected):
            raise ValueError(f"loop_guard.py 的 {name} 必须为 {expected}")
        checked += 1
    if not 0 < EXPECTED_CONSTANTS["MAX_ARGUMENT_BYTES"] < 1024 * 1024:
        raise ValueError("规范化参数上限必须小于 RPC 帧预算")
    if EXPECTED_CONSTANTS["MAX_REMINDER_CHARS"] >= 1024:
        raise ValueError("提醒文本上限过长")
    checked += 2

    digest = _function(guard_tree, guard_source, "_argument_digest")
    guard_methods = "\n".join((
        _function(guard_tree, guard_source, "observe"),
        _function(guard_tree, guard_source, "observe_monologue"),
        _function(guard_tree, guard_source, "_alternation_streak"),
        _function(guard_tree, guard_source, "_classify"),
        _function(guard_tree, guard_source, "reset"),
        _function(guard_tree, guard_source, "mark_resumed"),
    ))
    for fragment in GUARD_FRAGMENTS:
        if fragment not in digest + guard_methods:
            raise ValueError(f"loop_guard.py 缺少守卫片段：{fragment}")
        checked += 1
    if DIGEST_BLOCK not in digest:
        raise ValueError("loop_guard.py 缺少规范化参数的整段序列化调用")
    checked += 1
    for fragment in MODULE_FRAGMENTS:
        if fragment not in guard_source:
            raise ValueError(f"loop_guard.py 缺少模块片段：{fragment}")
        checked += 1
    forbidden = [term for term in FORBIDDEN_GUARD if term in guard_source]
    if forbidden:
        raise ValueError("loop_guard.py 含不应出现的持久化或业务字段：" + "、".join(sorted(set(forbidden))))
    checked += 1

    run = _run(agent_tree)
    for fragment in AGENT_BEFORE:
        if fragment not in run:
            raise ValueError(f"agent.py 缺少守卫片段：{fragment}")
        checked += 1
    observe_at = run.index("reminder = loop_guard.observe(")
    results_at = run.index(
        "messages.append(ToolResultsMessage(results=tuple(result.item for result in results)))")
    if observe_at <= results_at:
        raise ValueError("agent.py 必须在工具结果之后观察调用")
    guard_resets = run.count("loop_guard.reset()")
    if guard_resets < 5:
        raise ValueError("agent.py 的 steering / 无调用后续消息路径未完整重置守卫")
    checked += 2
    # 行为：同参重复第 3 次提醒、第 5 次升级阻断，其余次数静默，文案各带次数。
    guard = LoopGuard()
    results = [guard.observe("boss_hr_greet", {"a": 1}) for _ in range(6)]
    checked += _expect([result is None for result in results],
                       [True, True, False, True, False, True], "提醒节奏")
    checked += _expect(["3 次" in results[2], "5 次" in results[4]], [True, True], "提醒计数")
    checked += _expect((guard.blocked, guard.block_reason,
                        "循环守卫已阻断" in results[4]),
                       (True, "repeated_arguments", True), "同参二次命中阻断")
    # 行为：参数或工具名变化重置计数，键序与嵌套顺序不影响摘要。
    guard = LoopGuard()
    guard.observe("tool-a", {"a": 1})
    guard.observe("tool-a", {"a": 1})
    checked += _expect(guard.observe("tool-a", {"a": 2}) is None, True, "参数变化重置")
    guard.observe("tool-a", {"a": 2})
    checked += _expect(guard.observe("tool-a", {"a": 2}) is not None, True, "变化后重新计数")
    guard = LoopGuard()
    guard.observe("tool-a", {"a": 1, "b": 2})
    guard.observe("tool-a", {"b": 2, "a": 1})
    checked += _expect(guard.observe("tool-a", {"a": 1, "b": 2}) is not None, True, "键序归一")
    checked += _expect(_argument_digest("tool-a", {"a": 1, "b": 2}),
                       _argument_digest("tool-a", {"b": 2, "a": 1}), "摘要键序")
    checked += _expect(_argument_digest("tool-a", {"a": 1}) !=
                       _argument_digest("tool-b", {"a": 1}), True, "摘要工具名")
    checked += _expect(_argument_digest("tool-a", {"a": 1}) !=
                       _argument_digest("tool-a", {"a": 1.0}), True, "数值区分")
    # 行为：reset 清空计数，新指令后重新从 1 开始。
    guard = LoopGuard()
    guard.observe("tool-a", {"a": 1})
    guard.observe("tool-a", {"a": 1})
    guard.reset()
    checked += _expect(guard.observe("tool-a", {"a": 1}) is None, True, "重置清空")
    guard.observe("tool-a", {"a": 1})
    checked += _expect(guard.observe("tool-a", {"a": 1}) is not None, True, "重置后计数")
    # 行为：不可序列化参数放弃观察并清空旧计数。
    loop: list = []
    loop.append(loop)
    for label, arguments in (("非数值", {"x": float("nan")}),
                             ("混合键", {1: "a", "b": 2}),
                             ("循环引用", {"x": loop})):
        guard = LoopGuard()
        guard.observe("tool-a", {"a": 1})
        guard.observe("tool-a", {"a": 1})
        checked += _expect(guard.observe("tool-a", arguments), None, f"放弃观察 {label}")
        checked += _expect(guard.observe("tool-a", {"a": 1}), None, f"放弃后重置 {label}")
        guard.observe("tool-a", {"a": 1})
        checked += _expect(guard.observe("tool-a", {"a": 1}) is not None, True,
                           f"放弃后重新计数 {label}")
        checked += _expect(_argument_digest("tool-a", arguments), None, f"摘要放弃 {label}")
    # 行为：工具名或参数含孤立代理项（JSON 转义形式）时无法按 UTF-8 编码，
    # 与不可序列化同样放弃观察并清空旧计数，不抛 UnicodeEncodeError。
    for label, tool_name, arguments in (
            ("参数值", "tool-a", {"a": "\ud800"}),
            ("参数键", "tool-a", {"\ud800": 1}),
            ("嵌套值", "tool-a", {"a": [{"b": "\udfff"}]}),
            ("工具名", "tool-\ud800", {"a": 1})):
        guard = LoopGuard()
        guard.observe("tool-a", {"a": 1})
        guard.observe("tool-a", {"a": 1})
        checked += _expect(guard.observe(tool_name, arguments), None, f"孤立代理项放弃观察 {label}")
        checked += _expect(guard.observe("tool-a", {"a": 1}), None, f"孤立代理项放弃后重置 {label}")
        guard.observe("tool-a", {"a": 1})
        checked += _expect(guard.observe("tool-a", {"a": 1}) is not None, True,
                           f"孤立代理项放弃后重新计数 {label}")
        checked += _expect(_argument_digest(tool_name, arguments), None, f"孤立代理项摘要放弃 {label}")
    # 行为：超过 64 KiB 的参数不参与摘要并放弃观察。
    oversized = {"a": "x" * (64 * 1024)}
    checked += _expect(_argument_digest("tool-a", oversized), None, "超长摘要")
    guard = LoopGuard()
    guard.observe("tool-a", {"a": 1})
    checked += _expect(guard.observe("tool-a", oversized), None, "超长放弃观察")
    checked += _expect(guard.observe("tool-a", {"a": 1}), None, "超长后重置")
    # 行为：提醒只含截断后的工具名与次数，不含参数，且不超过上限。
    guard = LoopGuard()
    reminder = None
    for _ in range(3):
        reminder = guard.observe("boss_hr_greet", {"secret": "TOPSECRET-VALUE"})
    checked += _expect(reminder is not None and "TOPSECRET-VALUE" not in reminder
                       and "secret" not in reminder, True, "提醒不含参数")
    checked += _expect(len(reminder) <= EXPECTED_CONSTANTS["MAX_REMINDER_CHARS"], True,
                       "提醒长度上限")
    # 行为：逐工具策略。显式 count 与默认一致；ignore 直接跳过且不触碰状态；
    # 非法策略显式报错且不改状态。
    checked += _expect(tuple(LOOP_POLICIES), ("count", "ignore"), "策略集合")
    guard = LoopGuard()
    guard.observe("tool-a", {"a": 1}, policy="count")
    checked += _expect(guard.observe("tool-a", {"a": 1}, policy="count") is None, True,
                       "显式 count 计数")
    checked += _expect(guard.observe("tool-a", {"a": 1}, policy="count") is not None, True,
                       "显式 count 提醒")
    for label, policy in (("非字符串", 1), ("布尔", True), ("未知", "skip"), ("空串", "")):
        guard = LoopGuard()
        guard.observe("tool-a", {"a": 1})
        try:
            guard.observe("tool-a", {"a": 1}, policy=policy)
        except ValueError as error:
            checked += _expect(str(error), _POLICY_ERROR, f"非法策略报错 {label}")
        else:
            raise ValueError(f"非法策略 {label} 未抛出 ValueError")
        guard.observe("tool-a", {"a": 1})
        checked += _expect(guard.observe("tool-a", {"a": 1}) is not None, True,
                           f"非法策略不改状态 {label}")
    # 回归：Issue #4744 场景——两次相同业务调用之间夹杂 ignore 工具（含不可安全
    # 序列化参数），第 3 次相同调用仍在阈值提醒；ignore 不重置也不打断连续计数，
    # 也不返回提醒。
    guard = LoopGuard()
    checked += _expect(guard.observe("boss_hr_jobs", {"page": 1}) is None, True,
                       "第 1 次业务调用静默")
    checked += _expect(guard.observe("boss_hr_jobs", {"page": 1}) is None, True,
                       "第 2 次业务调用静默")
    loop: list = []
    loop.append(loop)
    for arguments in ({"a": 1}, {"a": 2}, {"x": float("nan")}, {"x": loop}, None):
        checked += _expect(guard.observe("boss_status", arguments, policy="ignore") is None, True,
                           "ignore 不提醒")
    checked += _expect(guard.observe("boss_hr_jobs", {"page": 1}) is not None, True,
                       "第 3 次业务调用仍提醒")
    guard = LoopGuard()
    guard.observe("boss_hr_jobs", {"page": 1})
    checked += _expect(guard.observe("boss_hr_jobs", {"page": 1}, policy="ignore") is None, True,
                       "ignore 重置前静默")
    checked += _expect(guard.observe("boss_hr_jobs", {"page": 1}) is None, True,
                       "ignore 不推进计数")
    checked += _expect(guard.observe("boss_hr_jobs", {"page": 1}) is not None, True,
                       "ignore 后 count 正常计数")
    guard = LoopGuard()
    reminder = None
    for _ in range(3):
        reminder = guard.observe("n" * 100, {"a": 1})
    checked += _expect(reminder is not None and "n" * 64 in reminder
                       and "n" * 65 not in reminder, True, "工具名截断")
    # 行为：不同观察器实例互不影响。
    first, second = LoopGuard(), LoopGuard()
    first.observe("tool-a", {"a": 1})
    first.observe("tool-a", {"a": 1})
    second.observe("tool-a", {"a": 1})
    checked += _expect((first.observe("tool-a", {"a": 1}) is not None,
                        second.observe("tool-a", {"a": 1}) is None,
                        second.observe("tool-a", {"a": 1}) is not None),
                       (True, True, True), "实例隔离")

    # 行为：连续工具错误第 3 次提醒、第 5 次阻断；成功调用清零连续失败。
    guard = LoopGuard()
    errors = [guard.observe("tool-a", {"i": index}, failed=True) for index in range(6)]
    checked += _expect([item is None for item in errors],
                       [True, True, False, True, False, True], "连续错误节奏")
    checked += _expect((guard.blocked, guard.block_reason,
                        "3 次" in errors[2], "5 次" in errors[4],
                        "循环守卫已阻断" in errors[4]),
                       (True, "tool_errors", True, True, True), "连续错误阻断")
    guard = LoopGuard()
    guard.observe("tool-a", {"i": 0}, failed=True)
    guard.observe("tool-a", {"i": 1}, failed=True)
    checked += _expect(guard.observe("tool-a", {"i": 2}, failed=False), None,
                       "成功调用清零连续错误")
    checked += _expect(guard.observe("tool-a", {"i": 3}, failed=True), None,
                       "成功后错误重新计数")
    checked += _expect(guard.observe("tool-a", {"i": 4}, failed=True), None,
                       "成功后第 2 次错误静默")
    checked += _expect(guard.observe("tool-a", {"i": 5}, failed=True) is not None, True,
                       "成功后第 3 次错误提醒")
    guard = LoopGuard()
    guard.observe("tool-a", {"i": 0}, failed=True)
    guard.observe("tool-b", {"i": 1}, failed=True)
    checked += _expect(guard.observe("tool-c", {"i": 2}, failed=True) is not None, True,
                       "跨工具连续错误累计")

    # 行为：无工具调用空转独白第 2 次提醒、第 4 次阻断，提醒不泄露回复内容。
    guard = LoopGuard()
    monologue = [guard.observe_monologue(f"TOPSECRET-{index}") for index in range(5)]
    checked += _expect([item is None for item in monologue],
                       [True, False, True, False, True], "空转独白节奏")
    checked += _expect((guard.blocked, guard.block_reason,
                        "2 次" in monologue[1], "4 次" in monologue[3],
                        "循环守卫已阻断" in monologue[3],
                        all("TOPSECRET" not in item for item in monologue if item is not None)),
                       (True, "monologue", True, True, True, True), "空转独白阻断与脱敏")
    guard = LoopGuard()
    for index in range(3):
        guard.observe_monologue(f"round-{index}")
    guard.observe("tool-a", {"a": 1})
    checked += _expect(guard.observe_monologue("after-tool") is None, True,
                       "工具调用清零空转独白")
    # 行为：A/B 工具交替第 4 次提醒、第 6 次阻断；重复次数被证据截断但阈值内稳定。
    guard = LoopGuard()
    alternation = [guard.observe("tool-a" if index % 2 == 0 else "tool-b",
                                 {"kind": "same"} if index % 2 == 0 else {"other": 2})
                   for index in range(8)]
    checked += _expect([item is None for item in alternation],
                       [True, True, True, False, True, False, True, True], "A/B 交替节奏")
    checked += _expect((guard.blocked, guard.block_reason,
                        "tool-a" in alternation[3] and "tool-b" in alternation[3],
                        "4 次" in alternation[3], "6 次" in alternation[5],
                        "循环守卫已阻断" in alternation[5]),
                       (True, "tool_alternation", True, True, True, True), "A/B 交替阻断")
    guard = LoopGuard()
    for index in range(2):
        guard.observe("tool-a" if index % 2 == 0 else "tool-b", {"same": True})
    checked += _expect(guard.observe("tool-a", {"same": True}), None, "A/B 交替第 3 次静默")
    checked += _expect(guard.observe("tool-a", {"same": True}), None, "同工具打断 A/B 交替")
    # 行为：参数递增的分页调用（同工具或两工具交替）不误报。
    guard = LoopGuard()
    pagination = [guard.observe("boss_hr_jobs", {"page": page, "limit": 20})
                  for page in range(1, 13)]
    checked += _expect((all(item is None for item in pagination), guard.blocked),
                       (True, False), "递增分页不误报")
    guard = LoopGuard()
    two_tool_pages = [guard.observe("boss_hr_jobs", {"page": page}) if index % 2 == 0
                      else guard.observe("boss_hr_status", {"page": page})
                      for index in range(12) for page in (index // 2 + 1,)]
    checked += _expect((all(item is None for item in two_tool_pages), guard.blocked),
                       (True, False), "两工具递增参数不误报")
    # 行为：阻断后不再推进；mark_resumed 与 reset 清空全部计数并允许继续。
    guard = LoopGuard()
    for _ in range(5):
        guard.observe("tool-a", {"a": 1})
    checked += _expect((guard.blocked, guard.block_reason), (True, "repeated_arguments"),
                       "阻断状态就绪")
    checked += _expect(guard.observe("tool-b", {"b": 2}) is None, True, "阻断后不再推进")
    checked += _expect((guard.blocked, guard.block_reason), (True, "repeated_arguments"),
                       "阻断后状态保持")
    guard.mark_resumed()
    checked += _expect((guard.blocked, guard.block_reason), (False, None), "用户恢复清空阻断")
    resumed_calls = [guard.observe("tool-a", {"a": 1}) for _ in range(3)]
    checked += _expect((resumed_calls[0], resumed_calls[1], resumed_calls[2] is not None),
                       (None, None, True), "恢复后重新计数")
    guard = LoopGuard()
    for _ in range(4):
        guard.observe_monologue("spin")
    guard.reset()
    checked += _expect((guard.blocked, guard.block_reason), (False, None), "reset 清空阻断")
    checked += _expect(guard.observe_monologue("fresh"), None, "reset 后空转从 1 开始")
    # 阻断状态仅存在于实例内存，新实例不受影响。
    stalled = LoopGuard()
    for _ in range(5):
        stalled.observe("tool-a", {"a": 1})
    fresh = LoopGuard()
    checked += _expect((stalled.blocked, fresh.blocked, fresh.block_reason),
                       (True, False, None), "阻断状态不跨实例持久化")
    # 策略 ignore 也跳过失败计数与空转计数，不重置其他模式。
    guard = LoopGuard()
    guard.observe("tool-a", {"a": 1}, failed=True)
    checked += _expect(guard.observe("tool-b", {"b": 2}, policy="ignore", failed=True), None,
                       "ignore 跳过失败观察")
    checked += _expect(guard.observe("tool-c", {"c": 3}, failed=True), None,
                       "ignore 不推进错误计数")
    checked += _expect(guard.observe("tool-d", {"d": 4}, failed=True) is not None, True,
                       "ignore 后错误计数正确")

    checked += _check_turn_runner_blocking()
    return 2, checked


def main() -> int:
    try:
        functions, guards = check_loop_guard()
    except ValueError as error:
        print(f"循环停滞守卫边界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"循环停滞守卫边界一致：{functions} 个观察函数、{guards} 项阈值、注入防护与回合阻断探针")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
