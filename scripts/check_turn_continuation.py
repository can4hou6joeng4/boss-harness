#!/usr/bin/env python3
"""核对中断回合续接的预检边界与文档一致性。

`turn/continuation/read` 的预检决定「继续中断回合」入口是否出现，也决定
`turn/continue` 能否启动新回合：最新回合与已有续接回合都按当前分支判定，
`continuationId` 去重却按整份会话日志判定。原因码散落在预检的各个门禁里，
技术参考的原因码表必须与源码双向一致，否则用户看到新的拒绝码却无处可查。
这里同时固定桌面入口的触发条件、回执形状校验与按钮禁用条件，避免把不可
续接的回合显示成可续接，或在回执未知时自动重发。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.application import ApplicationService  # noqa: E402
from boss_harness.compaction import CompactionPolicy  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.types import ToolSpec  # noqa: E402
from boss_harness.workspace_instructions import WorkspaceInstruction  # noqa: E402

APPLICATION = "harness/src/boss_harness/application.py"
SESSION = "harness/src/boss_harness/session.py"
REFERENCE = "docs/TECHNICAL_REFERENCE.md"
STATUS = "docs/STATUS.md"
USER_GUIDE = "docs/USER_GUIDE.md"
DESKTOP_GUIDE = "docs/DESKTOP_GUIDE.md"
APP = "apps/desktop/src/renderer/src/App.tsx"
RECEIPT = "apps/desktop/src/renderer/src/data/continuation.ts"
SHARED = "packages/shared/src/index.ts"
CONVERSATION = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
WORKFLOW = ".github/workflows/build.yml"
IMPORT_LINE = 'import { codePointLength } from "@boss-harness/shared";\n'

EXPECTED_CODES = 28
REASON_CODE = re.compile(r'fail\("([A-Z][A-Z0-9_]+)"')
TABLE_ROW = re.compile(r"^\| `([A-Z][A-Z0-9_]+)` \|", re.MULTILINE)

# 预检顺序：运行状态门禁 → 按当前分支读取 → 最新回合 → 中断状态 → 已有续接。
PLAN_ORDERED = (
    "def _turn_continuation_plan(self, thread_id: str, source_turn_id: str) -> dict[str, Any]:",
    'if thread.get("archived"):',
    'return fail("THREAD_ARCHIVED", "请先恢复会话，再检查中断回合。")',
    'return fail("KERNEL_SHUTTING_DOWN", "内核正在关闭，当前不能续接。")',
    'return fail("THREAD_BUSY", "会话仍有运行或收尾任务。")',
    'return fail("THREAD_REQUIRES_REVIEW", "工具结果持久化状态需要人工核对。")',
    'return fail("QUEUE_REQUIRES_REVIEW", "队列中仍有投递状态未核对的请求。")',
    'return fail("TURN_ADMISSION_WAITING", "已有更早排队的任务等待并发槽位。")',
    "entries = self.sessions._active_entries(self.sessions.read_entries_snapshot(thread_id))",
    "turns = self.sessions._turns(entries, thread_id)",
    'if not turns or turns[-1].get("turnId") != source_turn_id:',
    'return fail("CONTINUATION_NOT_LATEST", "只有最新回合可以续接。")',
    'if source is None or source.get("status") != "interrupted":',
    'return fail("CONTINUATION_NOT_INTERRUPTED", "来源回合不是可检查的中断状态。")',
    'if any(turn.get("continuedFromTurnId") == source_turn_id for turn in turns):',
    'return fail("CONTINUATION_ALREADY_EXISTS", "该中断回合已经创建过续接回合。")',
)
# 链式续接：没有新增完整工具批次时保留继承边界类型，并把继承计数累计到本回合。
INHERIT_MARK = (
    'has_inherited_boundary = source.get("continuedFromTurnId") is not None',
    "            if has_inherited_boundary:\n"
    "                if completed_call_count == 0:\n"
    "                    boundary_kind = inherited_boundary_kind\n"
    "                completed_call_count += inherited_call_count",
)
# `turn/continue`：去重先读整份日志，再走同一预检。
CONTINUE_ORDERED = (
    "def on_turn_continue(self, params: dict | None) -> dict:",
    "entries = self.sessions.read_entries_snapshot(thread_id)",
    "turns = self.sessions._turns(entries, thread_id)",
    'matches = [turn for turn in turns if turn.get("continuationId") == continuation_id]',
    "if (len(matches) != 1 or matches[0].get(\"continuedFromTurnId\") != source_turn_id):",
    '{"code": "CONTINUATION_ID_CONFLICT"}',
    '"deduplicated": True',
    "plan = self._turn_continuation_plan(thread_id, source_turn_id)",
    '{"code": plan.get("reasonCode", "CONTINUATION_REJECTED"),',
    'runner.system_prompt = plan["systemPrompt"]',
    'runner.external_messages = plan["externalMessages"]',
)
PLAN_EXTERNAL_ORDERED = (
    "instructions = self.workspace_instructions.load()",
    "fingerprint = self._continuation_context_fingerprint(",
    "self._workspace_context_fingerprint(instructions),",
    '"externalMessages": self._external_context_messages(skill_text, instructions),',
)
TURN_START_CONTEXT_ORDERED = (
    "instructions = self.workspace_instructions.load()",
    "external_messages = self._external_context_messages(skill_text, instructions)",
    "runner.external_messages = external_messages",
    "continuation_fingerprint = self._continuation_context_fingerprint(",
    "self._workspace_context_fingerprint(instructions),",
)
READ_MARK = (
    'if set(params) != {"threadId", "sourceTurnId"}:',
    'result = {"threadId": thread_id, "sourceTurnId": source_turn_id,',
    '"eligible": plan["eligible"], "warning": CONTINUATION_WARNING}',
    'for key in ("boundary", "completedToolCalls", "reasonCode", "reason"):',
    'CONTINUATION_WARNING = ("续接会发起新的模型请求，可能重复调用并产生额外费用；已完成工具结果会沿用，"',
)
# 桌面入口：能力字段 → 当前分支中断回合 → 只读预检 → 回执校验 → 一次性编号 → 未知回执不重发。
APP_MARK = (
    "setContinuationSupported(status?.capabilities?.explicitTurnContinuation === true);",
    'const sourceTurnId = session.lastTurnStatus === "interrupted" ? session.turnId : undefined;',
    "if (!window.boss || !continuationSupported || !sourceTurnId || session.projectId !== HARNESS_PROJECT_ID || session.archived === true) {",
    "const raw = await readTurnContinuation({ threadId: session.id, sourceTurnId });",
    "const response = continuationReadOf(raw, { threadId: session.id, sourceTurnId });",
    "const continuationId = crypto.randomUUID();",
    "const response = await continueTurn({ threadId: check.threadId, sourceTurnId: check.sourceTurnId, continuationId });",
    "if (response.continuedFromTurnId !== check.sourceTurnId || response.continuationId !== continuationId || !continuedTurnId) {",
    "续接请求的回执尚未确认：",
    "本次不会自动重发。",
    "matchesContinuation(previous, check) ? null : previous",
    "const readContinuationCheck = useCallback(async (session: SessionItem, explicitRejection?: string, uncertain = false) => {",
    "const continuationSubmitTimer = useRef<ReturnType<typeof setTimeout> | null>(null);",
    "const continuationSubmitToken = useRef<object | null>(null);",
    "const timer = setTimeout(() => {",
    "}, 10000);",
    'const notice = "续接请求等待超时，回执尚未确认；已重新读取预检状态，本次不会自动重发。";',
    "if (session?.id === check.threadId) void readContinuationCheck(session, notice, true);",
    "if (timedOut) return;",
    "if (continuationSubmitTimer.current) { clearTimeout(continuationSubmitTimer.current); continuationSubmitTimer.current = null; }",
)
RECEIPT_MARK = (
    IMPORT_LINE.rstrip("\n"),
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    "function isId(value: unknown): value is string {",
    'if (typeof value !== "string") return false;',
    "const length = codePointLength(value);",
    "return length > 0 && length <= ID_LIMIT;",
    'const BOUNDARIES: ReadonlySet<string> = new Set(["user_input", "completed_tool_batch"]);',
    "if (!raw || raw.threadId !== expected.threadId || raw.sourceTurnId !== expected.sourceTurnId) {",
    'if (typeof raw.eligible !== "boolean") invalid();',
    'if (typeof raw.warning !== "string") invalid();',
    'if (typeof raw.boundary !== "string" || !BOUNDARIES.has(raw.boundary)) invalid();',
    "if (!isCount(raw.completedToolCalls)) invalid();",
    "Number.isSafeInteger(value) && value >= 0;",
    "const text = field.trim();",
    "warning: sliceCodePoints(raw.warning, WARNING_LIMIT),",
    "result[key] = sliceCodePoints(text, limit);",
)
NODE_SCRIPT = r"""
const E = "😀";
const C = "中";
const { continuationReadOf } = await import("./continuation.ts");
const valid = { threadId: "abcdef123456", sourceTurnId: "turn_abcdef" };
const raw = (overrides = {}) => ({
  threadId: valid.threadId,
  sourceTurnId: valid.sourceTurnId,
  eligible: false,
  warning: "ok",
  ...overrides,
});
const read = (value, expected = valid) => continuationReadOf(value, expected);
const fail = fn => {
  try {
    fn();
    return "NO_ERROR";
  } catch (error) {
    return error instanceof Error ? error.message : String(error);
  }
};
const compact = value => [value.isWellFormed(), Array.from(value).length, value.length, value.endsWith("…")];
const keys = value => Object.keys(value).sort();
const clean = read(raw({ boundary: null, completedToolCalls: null, reason: " \t ", reasonCode: "" }));
const result = {
  identity: [
    fail(() => read(null)),
    fail(() => read([])),
    fail(() => read(raw({ threadId: "other" }))),
    fail(() => read(raw({ sourceTurnId: "other" }))),
    fail(() => read(raw({ threadId: "", sourceTurnId: "" }), { threadId: "", sourceTurnId: "" })),
  ],
  eligibility: [
    fail(() => read(raw({ eligible: "false" }))),
    fail(() => read(raw({ eligible: 0 }))),
    fail(() => read(raw({ eligible: null }))),
    read(raw({ eligible: true })).eligible,
    read(raw({ eligible: false })).eligible,
  ],
  ids: [
    read(raw({ threadId: "a".repeat(200), sourceTurnId: "b".repeat(200) }),
      { threadId: "a".repeat(200), sourceTurnId: "b".repeat(200) }).threadId,
    read(raw({ threadId: E.repeat(200), sourceTurnId: E.repeat(200) }),
      { threadId: E.repeat(200), sourceTurnId: E.repeat(200) }).sourceTurnId,
    read(raw({ threadId: "a" + E.repeat(199), sourceTurnId: "b" + E.repeat(199) }),
      { threadId: "a" + E.repeat(199), sourceTurnId: "b" + E.repeat(199) }).sourceTurnId,
    fail(() => read(raw({ threadId: E.repeat(201) }),
      { threadId: E.repeat(201), sourceTurnId: valid.sourceTurnId })),
    fail(() => read(raw({ sourceTurnId: E.repeat(201) }),
      { threadId: valid.threadId, sourceTurnId: E.repeat(201) })),
    fail(() => read(raw({ threadId: "a" + E.repeat(200) }),
      { threadId: "a" + E.repeat(200), sourceTurnId: valid.sourceTurnId })),
    fail(() => read(raw({ threadId: "", sourceTurnId: "" }), { threadId: "", sourceTurnId: "" })),
  ],
  warning: [
    read(raw({ warning: "" })).warning,
    read(raw({ warning: "  x  " })).warning,
    read(raw({ warning: "a".repeat(2048) })).warning.length,
    read(raw({ warning: "a".repeat(2049) })).warning.length,
    fail(() => read(raw({ warning: 1 }))),
    read(raw({ warning: E.repeat(2048) })).warning,
    read(raw({ warning: E.repeat(2049) })).warning,
    compact(read(raw({ warning: E.repeat(2049) })).warning),
    read(raw({ warning: "a" + E.repeat(2047) })).warning,
    read(raw({ warning: "ab" + E.repeat(2047) })).warning,
    read(raw({ warning: "  " + E.repeat(2048) + "  " })).warning,
    read(raw({ warning: C.repeat(2049) })).warning,
  ],
  boundary: [
    "boundary" in read(raw()),
    "boundary" in read(raw({ boundary: null })),
    read(raw({ boundary: "user_input" })).boundary,
    read(raw({ boundary: "completed_tool_batch" })).boundary,
    fail(() => read(raw({ boundary: "other" }))),
    fail(() => read(raw({ boundary: 1 }))),
  ],
  counts: [
    "completedToolCalls" in read(raw()),
    "completedToolCalls" in read(raw({ completedToolCalls: null })),
    read(raw({ completedToolCalls: 0 })).completedToolCalls,
    read(raw({ completedToolCalls: 3 })).completedToolCalls,
    fail(() => read(raw({ completedToolCalls: -1 }))),
    fail(() => read(raw({ completedToolCalls: 1.5 }))),
    fail(() => read(raw({ completedToolCalls: "1" }))),
    fail(() => read(raw({ completedToolCalls: 9007199254740992 }))),
  ],
  reason: [
    "reason" in read(raw()),
    "reason" in read(raw({ reason: null })),
    "reason" in read(raw({ reason: " \t " })),
    fail(() => read(raw({ reason: 1 }))),
    read(raw({ reason: "  原因  " })).reason,
    read(raw({ reason: "a".repeat(2048) })).reason.length,
    read(raw({ reason: "a".repeat(2049) })).reason.length,
    read(raw({ reason: E.repeat(2048) })).reason,
    read(raw({ reason: E.repeat(2049) })).reason,
    read(raw({ reason: "ab" + E.repeat(2047) })).reason,
    read(raw({ reason: "a" + E.repeat(2047) })).reason,
    read(raw({ reason: "  " + E.repeat(2049) + "  " })).reason,
    read(raw({ reason: C.repeat(2049) })).reason,
  ],
  reasonCode: [
    "reasonCode" in read(raw()),
    "reasonCode" in read(raw({ reasonCode: null })),
    "reasonCode" in read(raw({ reasonCode: " \t " })),
    fail(() => read(raw({ reasonCode: 1 }))),
    read(raw({ reasonCode: "  R  " })).reasonCode,
    read(raw({ reasonCode: "a".repeat(120) })).reasonCode.length,
    read(raw({ reasonCode: "a".repeat(121) })).reasonCode.length,
    read(raw({ reasonCode: E.repeat(120) })).reasonCode,
    read(raw({ reasonCode: E.repeat(121) })).reasonCode,
    read(raw({ reasonCode: "a" + E.repeat(120) })).reasonCode,
    read(raw({ reasonCode: "ab" + E.repeat(119) })).reasonCode,
    read(raw({ reasonCode: "  " + E.repeat(121) + "  " })).reasonCode,
    read(raw({ reasonCode: C.repeat(121) })).reasonCode,
  ],
  shape: [
    keys(read(raw({
      extra: 1, boundary: "user_input", completedToolCalls: 2,
      reason: "r", reasonCode: "c", unknown: true,
    }))),
    [keys(clean), "boundary" in clean, "completedToolCalls" in clean, "reason" in clean, "reasonCode" in clean],
    read(raw({ warning: "" })).warning,
  ],
};
process.stdout.write(JSON.stringify(result));
"""
EMOJI = "😀"
CJK = "中"
INVALID = "续接预检回执无法识别，已停止操作。"
MISMATCH = "预检结果与来源回合不一致"
EXPECTED = {
    "identity": (MISMATCH, MISMATCH, MISMATCH, MISMATCH, INVALID),
    "eligibility": (INVALID, INVALID, INVALID, True, False),
    "ids": ("a" * 200, EMOJI * 200, "b" + EMOJI * 199, INVALID, INVALID, INVALID, INVALID),
    "warning": (
        "",
        "  x  ",
        2048,
        2048,
        INVALID,
        EMOJI * 2048,
        EMOJI * 2048,
        [True, 2048, 4096, False],
        "a" + EMOJI * 2047,
        "ab" + EMOJI * 2046,
        "  " + EMOJI * 2046,
        CJK * 2048,
    ),
    "boundary": (False, False, "user_input", "completed_tool_batch", INVALID, INVALID),
    "counts": (False, False, 0, 3, INVALID, INVALID, INVALID, INVALID),
    "reason": (
        False,
        False,
        False,
        INVALID,
        "原因",
        2048,
        2048,
        EMOJI * 2048,
        EMOJI * 2048,
        "ab" + EMOJI * 2046,
        "a" + EMOJI * 2047,
        EMOJI * 2048,
        CJK * 2048,
    ),
    "reasonCode": (
        False,
        False,
        False,
        INVALID,
        "R",
        120,
        120,
        EMOJI * 120,
        EMOJI * 120,
        "a" + EMOJI * 119,
        "ab" + EMOJI * 118,
        EMOJI * 120,
        CJK * 120,
    ),
    "shape": (
        [
            "boundary",
            "completedToolCalls",
            "eligible",
            "reason",
            "reasonCode",
            "sourceTurnId",
            "threadId",
            "warning",
        ],
        [["eligible", "sourceTurnId", "threadId", "warning"], False, False, False, False],
        "",
    ),
}
CONVERSATION_MARK = (
    "<strong>此回合已中断</strong>",
    "续接会再次发起模型请求；若上次请求结果未能确认，可能重复调用并产生额外费用。",
    '检查点：{currentContinuationCheck.response.boundary === "user_input" ? "用户输入" : "已完成的工具批次"}',
    " · 已完成 ${formatCount(currentContinuationCheck.response.completedToolCalls)} 次工具调用",
    'currentContinuationCheck.response.reason ?? "当前检查点不满足续接条件。"',
    "（${currentContinuationCheck.response.reasonCode}）",
    '"正在提交续接…" : currentContinuationCheck.uncertain ? "等待核对续接结果" : "继续中断回合"',
    "disabled={Boolean(!harnessUp || currentContinuationCheck.submitting || currentContinuationCheck.uncertain || running || taskBlocked)}",
)
REFERENCE_MARK = (
    "## 中断回合续接",
    "`turn/continuation/read`（能力 `explicitTurnContinuation`）是只读预检",
    "最新回合」与「是否已有续接回合」按当前分支判定",
    "`continuationId` 的去重则按整份会话日志判定",
    "返回 `CONTINUATION_ID_CONFLICT`",
    "幂等回执（`deduplicated: true`）只说明编号已被使用",
    "继承的 `continuationBoundaryDigest` 因此按复制后的前缀重算",
    "累计已完成工具调用数与继承边界类型沿续接链保留",
    "普通回合启动前复位 runner 的历史提供者",
    "`fork_thread` 在 `_write_new` 之前按复制前缀重算继承边界",
    "rc.422 之前创建的分叉会话没有这层重算",
    "预检回执固定包含 `threadId`、`sourceTurnId`、`eligible` 与 `warning`",
    "### `check_turn_continuation.py`",
    "[`check_turn_continuation.py`](#check_turn_continuationpy)",
    "原因码集合由 `check_turn_continuation.py` 与技术参考的表格双向核对",
    "`continuationReadOf()` 对 `warning`、`reason` 与 `reasonCode` 按 Unicode 码点分别最多保留 2048 / 2048 / 120 个码点",
    "Node 24 在临时目录加载真实 `continuation.ts` 与共享工具核对回执行为",
    "检查不执行续接，也不调用模型",
)
# 边界摘要单点计算：会话存储与分叉重算共用同一实现。
SESSION_MARK = (
    "def continuation_entries_digest(entries: list[dict]) -> str:",
    'encoded = json.dumps(entries, ensure_ascii=False, sort_keys=True,',
    "return hashlib.sha256(encoded).hexdigest()",
    "def _rehash_continuation_boundaries(copied: list[dict]) -> None:",
    'boundary_id = payload.get("continuationBoundaryEntryId")',
    'payload.pop("continuationBoundaryDigest", None)',
    'payload["continuationBoundaryDigest"] = continuation_entries_digest(copied[:index + 1])',
)
FORK_ORDERED = (
    "def fork_thread(",
    'copied_ids.add(entry["id"])',
    "_rehash_continuation_boundaries(copied)",
    "return self._write_new(header, copied)",
)
# 串行复用主 runner 时，续接钉住的历史边界不能留给下一个普通回合。
RESET_MARK = (
    "def _reset_runner_history(self, runner: TurnRunner) -> None:",
    "runner.history_provider = self.context.history\n",
    "runner.external_messages = ()\n",
    "self._reset_runner_history(runner)",
)
USER_MARK = (
    "- [继续中断回合](#继续中断回合)",
    "## 继续中断回合",
    "turn/continuation/read",
    "按当前分支的末回合判断",
    "explicitTurnContinuation",
    "CONTINUATION_ID_CONFLICT",
    "分叉会话遇到 `CONTINUATION_HISTORY_CHANGED` 时先核对来源",
    "[技术参考](TECHNICAL_REFERENCE.md#中断回合续接)",
    "不会自动重发",
)
# 旧分叉的摘要缺口必须留在「待完成」里，不能被当成已修复。
STATUS_MARK = (
    "旧分叉会话的续接摘要迁移：rc.422 之前创建的分叉没有重算继承的边界摘要",
)
DESKTOP_MARK = (
    "- **继续中断回合**：",
    "等待核对续接结果",
    "切回来源回合后可以再次续接",
    "预检回执的警告、原因与原因码按 Unicode 码点分别最多保留 2048 / 2048 / 120 个码点",
    "续接提交超过 10 秒",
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
        raise ValueError(f"续接上下文指纹行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    end = text.find("\n## ", start + len(heading))
    return text[start:] if end < 0 else text[start:end]


def _brief(value: object) -> str:
    text = repr(value)
    return text if len(text) <= 160 else f"{text[:157]}…"


def _context_fingerprint_checks() -> int:
    checked = 0
    instruction = WorkspaceInstruction(
        ".boss-harness/CONTEXT.md", "工作区说明", 12, "b" * 64, None)
    workspace_instruction = ApplicationService._workspace_context_fingerprint(instruction)
    checked += _expect_value(
        (ApplicationService._workspace_context_fingerprint(None), workspace_instruction),
        (None, {"path": ".boss-harness/CONTEXT.md", "digest": "b" * 64,
                "byteLength": 12, "issue": None}),
        "工作区说明指纹字段")
    config = ModelConfig(provider="none", model="none")
    tools = (ToolSpec(name="boss_search", description="只读检索",
                      input_schema={"type": "object"}),)
    attachments = [{"id": "attachment-1", "digest": "a" * 64, "bytes": 5, "name": "note.txt"}]
    policy = CompactionPolicy()
    skills = [{"id": "probe", "digest": "c" * 64, "source": "workspace",
               "overrides": ["user"]}]

    def fingerprint(*, skill_values=None, workspace_value=workspace_instruction):
        selected = skills if skill_values is None else skill_values
        return ApplicationService._continuation_context_fingerprint(
            config, "system", tools, selected, attachments, workspace_value,
            "approval", 6, policy, "bundle")

    base = fingerprint()
    checked += _expect_value(
        (re.fullmatch(r"[a-f0-9]{64}", base) is not None,
         fingerprint() == base,
         fingerprint(workspace_value={**workspace_instruction, "digest": "d" * 64}) != base,
         fingerprint(workspace_value={**workspace_instruction, "byteLength": 13}) != base,
         fingerprint(workspace_value={**workspace_instruction, "issue": "too_large"}) != base,
         fingerprint(workspace_value=None) != base),
        (True, True, True, True, True, True),
        "工作区说明变化会改变续接上下文指纹")
    checked += _expect_value(
        (fingerprint(skill_values=[{**skills[0], "source": "user"}]) != base,
         fingerprint(skill_values=[{**skills[0], "source": "builtin"}]) != base,
         fingerprint(skill_values=[{**skills[0], "overrides": []}]) != base,
         fingerprint(skill_values=[{**skills[0], "overrides": ["user", "builtin"]}]) != base,
         fingerprint(skill_values=[{**skills[0], "digest": "e" * 64}]) != base),
        (True, True, True, True, True),
        "技能来源与覆盖关系变化会改变续接上下文指纹")
    return checked


def _runner_reset_checks() -> int:
    history = object()
    service = SimpleNamespace(context=SimpleNamespace(history=history))
    runner = SimpleNamespace(history_provider=lambda _thread_id: (), external_messages=(object(),))
    ApplicationService._reset_runner_history(service, runner)
    return _expect_value(
        (runner.history_provider is history, runner.external_messages),
        (True, ()), "runner 历史复位同时清空外部上下文前缀")


def _run_node() -> dict:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        source = _read(RECEIPT)
        if IMPORT_LINE not in source:
            raise ValueError("目标模块缺少 codePointLength 导入，无法在隔离目录中试算")
        shared_uri = (folder / "shared.ts").as_uri()
        copied = source.replace(
            IMPORT_LINE,
            f"import {{ codePointLength }} from {json.dumps(shared_uri)};\n",
            1,
        )
        (folder / "continuation.ts").write_text(copied, encoding="utf-8")
        harness = folder / "harness.mjs"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or "").strip()
            if len(detail) > 400:
                detail = detail[:397] + "…"
            raise ValueError(f"Node 续接回执行为检查失败：{detail or error.returncode}") from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的续接回执结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回续接回执行为矩阵")
    return payload


def _compare(payload: dict) -> int:
    total = 0
    for key, expected in EXPECTED.items():
        actual = payload.get(key)
        if not isinstance(actual, list):
            raise ValueError(f"Node 未返回 {key} 列表")
        if len(actual) != len(expected):
            raise ValueError(f"续接回执 {key} 用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
        for index, (got, want) in enumerate(zip(actual, expected)):
            if got != want:
                raise ValueError(
                    f"续接回执 {key} 第 {index + 1} 个用例不符："
                    f"期望 {_brief(want)}，实际 {_brief(got)}"
                )
        total += len(expected)
    return total


def check_turn_continuation() -> tuple[int, int]:
    application = _read(APPLICATION)
    start = application.index("def _turn_continuation_plan(")
    end = application.index("def on_turn_continuation_read(")
    plan = application[start:end]
    reason_codes = set(REASON_CODE.findall(plan))
    if len(reason_codes) != EXPECTED_CODES:
        raise ValueError(f"{APPLICATION} 的续接原因码应为 {EXPECTED_CODES} 个，实际 {len(reason_codes)} 个")
    checked = 1
    checked += _ordered(PLAN_ORDERED, plan, APPLICATION)
    checked += _ordered(PLAN_EXTERNAL_ORDERED, plan, APPLICATION)
    # 继承判定必须由 continuedFromTurnId 派生，并在校验与累计两处复用；否则链式续接会丢失边界类型。
    checked += _expect((INHERIT_MARK[0],), plan, APPLICATION)
    if plan.count("if has_inherited_boundary:") != 2 or \
            plan.index(INHERIT_MARK[0]) > plan.index("if has_inherited_boundary:"):
        raise ValueError(f"{APPLICATION} 的继承边界判定必须在校验与累计前派生并复用两次")
    checked += 1
    # 真实候选边界选出后，无新增完整批次时先保留继承类型再累计计数；两步都不能漏或换序。
    checked += _ordered(
        ("boundary_ordinal, boundary_entry_id, boundary_kind = max(candidates, "
         "key=lambda candidate: candidate[0])",
         INHERIT_MARK[1]),
        plan, APPLICATION)
    if plan.count("boundary_kind = inherited_boundary_kind") != 1 or \
            plan.count("completed_call_count += inherited_call_count") != 1:
        raise ValueError(f"{APPLICATION} 的续接预检必须且只保留一处继承边界类型与累计计数合并")
    checked += 1
    # 分支投影不能缺席：缺失时被放弃分支上的最新回合会再次被当成可续接。
    if plan.count("_active_entries(self.sessions.read_entries_snapshot(thread_id))") != 1:
        raise ValueError(f"{APPLICATION} 的续接预检必须按当前分支读取条目")
    if "entries = self.sessions.read_entries_snapshot(thread_id)\n" in plan:
        raise ValueError(f"{APPLICATION} 的续接预检不得直接读取整份日志")
    checked += 2
    start = application.index("def on_turn_continue(")
    end = application.find("\n    def ", start + 1)
    continuation = application[start:] if end < 0 else application[start:end]
    checked += _ordered(CONTINUE_ORDERED, continuation, APPLICATION)
    # 去重必须按整份日志：切回来源回合后，被放弃分支上的续接回合仍占着编号。
    if "_active_entries" in continuation:
        raise ValueError(f"{APPLICATION} 的 continuationId 去重不得改用分支投影")
    checked += 1
    checked += _expect(READ_MARK, application, APPLICATION)
    # 摘要口径单点计算：应用层只做委托，分叉在写出前按复制前缀重算。
    session = _read(SESSION)
    checked += _expect(SESSION_MARK, session, SESSION)
    start = session.index("def fork_thread(")
    end = session.find("\n    def ", start + 1)
    fork = session[start:] if end < 0 else session[start:end]
    checked += _ordered(FORK_ORDERED, fork, SESSION)
    if fork.count("_rehash_continuation_boundaries(copied)") != 1 or "json.dumps(" in fork:
        raise ValueError(f"{SESSION} 的分叉必须在写出前调用一次共用的边界重算")
    checked += 1
    if "def _continuation_entries_digest(entries: list[dict]) -> str:" not in application or \
            "return continuation_entries_digest(entries)" not in application:
        raise ValueError(f"{APPLICATION} 的续接摘要必须委托 session.continuation_entries_digest")
    start = application.index("def _continuation_entries_digest(")
    end = application.find("\n    def ", start + 1)
    delegation = application[start:] if end < 0 else application[start:end]
    if "hashlib" in delegation or "json.dumps(" in delegation:
        raise ValueError(f"{APPLICATION} 的续接摘要不得内联实现")
    checked += 2
    # 复位必须紧跟取用后的 runner，且只调用一次：续接的历史边界只属于该回合。
    checked += _expect(RESET_MARK, application, APPLICATION)
    start = application.index("def _on_turn_start(")
    end = application.find("\n    def ", start + 1)
    turn_start = application[start:] if end < 0 else application[start:end]
    checked += _ordered(
        ("runner = self._runner_for(config)", "self._reset_runner_history(runner)",
         "runner.max_model_requests = max_model_requests"),
        turn_start, APPLICATION)
    checked += _ordered(TURN_START_CONTEXT_ORDERED, turn_start, APPLICATION)
    if turn_start.count("self._reset_runner_history(runner)") != 1:
        raise ValueError(f"{APPLICATION} 的普通回合启动必须复位一次 runner 历史")
    checked += 1
    reference = _read(REFERENCE)
    checked += _expect(REFERENCE_MARK, reference, REFERENCE)
    documented = set(TABLE_ROW.findall(_section(reference, "## 中断回合续接")))
    if documented != reason_codes:
        missing = sorted(reason_codes - documented)
        extra = sorted(documented - reason_codes)
        raise ValueError(
            f"{REFERENCE} 的续接原因码表与源码不一致：缺少 {missing or '无'}，多出 {extra or '无'}")
    checked += 1
    checked += _expect(USER_MARK, _read(USER_GUIDE), USER_GUIDE)
    checked += _expect(STATUS_MARK, _read(STATUS), STATUS)
    checked += _expect(DESKTOP_MARK, _read(DESKTOP_GUIDE), DESKTOP_GUIDE)
    app = _read(APP)
    checked += _expect(APP_MARK, app, APP)
    # 入口只看当前分支末回合是否为中断，不能用日志末回合的旧状态。
    if 'session.lastTurnStatus === "interrupted" ? session.turnId' not in app:
        raise ValueError(f"{APP} 的续接入口必须按当前分支的中断回合触发")
    checked += 1
    if app.count("await continueTurn(") != 1:
        raise ValueError(f"{APP} 的续接提交只能发起一次，超时或未确认时不得自动重发")
    checked += 1
    if app.count("readContinuationCheck(session, notice, true)") != 1 or "uncertain ? { uncertain: true } : {}" not in app:
        raise ValueError(f"{APP} 的续接超时必须重读预检并保留未确认标记")
    checked += 1
    if "if (continuationSubmitTimer.current !== timer) return;" not in app or \
            "if (continuationSubmitToken.current !== token) return;" not in app or \
            "if (timedOut) return;" not in app:
        raise ValueError(f"{APP} 的续接超时计时器与迟到回执必须按本次提交 token 隔离")
    checked += 1
    receipt = _read(RECEIPT)
    checked += _expect(RECEIPT_MARK, receipt, RECEIPT)
    # eligible 只接受显式布尔：真假值判断会把缺失字段当成可续接。
    if "if (raw.eligible)" in receipt or 'typeof raw.eligible !== "boolean"' not in receipt:
        raise ValueError(f"{RECEIPT} 的 eligible 只能按显式布尔校验")
    checked += 1
    if "safeSlice" in receipt:
        raise ValueError(f"{RECEIPT} 的回执文案必须按 Unicode 码点截断，不能退回 safeSlice")
    checked += 1
    if ".length" in receipt:
        raise ValueError(f"{RECEIPT} 不得按 UTF-16 码元长度校验或截断回执")
    checked += 1
    if receipt.count("codePointLength(") != 1:
        raise ValueError(f"{RECEIPT} 必须恰好调用一次 codePointLength")
    checked += 1
    if receipt.count("sliceCodePoints(") != 3:
        raise ValueError(f"{RECEIPT} 应定义一次 sliceCodePoints 并按码点截取两处")
    checked += 1
    for name in ("ID_LIMIT", "WARNING_LIMIT", "REASON_LIMIT", "REASON_CODE_LIMIT"):
        if receipt.count(name) != 2:
            raise ValueError(f"{RECEIPT} 的 {name} 必须只定义一次并用于一次上限判断或截取")
        checked += 1
    checked += _expect(CONVERSATION_MARK, _read(CONVERSATION), CONVERSATION)
    if "python scripts/check_turn_continuation.py" not in _read(WORKFLOW):
        raise ValueError(f"{WORKFLOW} 缺少 check_turn_continuation.py 步骤")
    checked += 1
    behaviors = _compare(_run_node()) + _context_fingerprint_checks() + _runner_reset_checks()
    expected_counts = f"共 {checked} 项结构、{behaviors} 项行为"
    if expected_counts not in reference:
        raise ValueError(f"{REFERENCE} 需说明 check_turn_continuation.py 检查 {expected_counts}")
    return checked, behaviors


def main() -> int:
    try:
        structure, behavior = check_turn_continuation()
    except ValueError as error:
        print(f"续接预检核对失败，{error}", file=sys.stderr)
        return 2
    print(f"续接预检一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
