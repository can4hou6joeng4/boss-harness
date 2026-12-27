#!/usr/bin/env python3
"""核对结构化提问卡的语义、提交回执与模拟场景渲染。

提问卡只在 `onSendMessage` 明确发送成功后才写回 `answered: true`；`false` 是明确拒绝，
`"uncertain"`、同步抛错与 Promise 拒绝都必须保留卡片与选择，并允许手动重试。
结构侧固定纯逻辑、组件语义、面板接线与样式；行为侧用 Node 加载真实纯函数，
并以 TypeScript 编译真实 `QuestionCard.tsx` 后用 `react-dom/server` 渲染 mock 场景。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LOGIC = "apps/desktop/src/renderer/src/data/questionCard.ts"
CARD = "apps/desktop/src/renderer/src/components/QuestionCard.tsx"
PANEL = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/question-card.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

LOGIC_FRAGMENTS = (
    'import { composerSendResult, type ComposerSendOutcome } from "./composerDraft";',
    'export type QuestionSubmissionStatus = "idle" | "submitting" | "sent" | "rejected" | "uncertain";',
    "export function toggleQuestionPick(",
    "if (!allowMultiple) return [option];",
    "const unique = [...new Set(picked)];",
    "export function questionOptionStep(",
    'if (key === "ArrowRight" || key === "ArrowDown") return (index + 1) % count;',
    'if (key === "ArrowLeft" || key === "ArrowUp") return (index - 1 + count) % count;',
    'if (key === "Home") return 0;',
    'if (key === "End") return count - 1;',
    "export function questionSubmissionStatus(",
    "return composerSendResult(transferred);",
    "export async function runQuestionSubmission(",
    "return { status: questionSubmissionStatus(await send()) };",
    'return { status: "uncertain", error };',
    "export function questionSelectionFor(",
    "return [...(picks ?? selected ?? [])];",
    "export function questionRadioTabIndex(",
    "if (selectedIndex >= 0) return index === selectedIndex ? 0 : -1;",
    "export function questionCanSubmit(",
    'return !answered && picked.length > 0 && status !== "submitting" && status !== "sent";',
    "export function questionStatusLabel(",
    'if (status === "sent") return "已提交";',
    'if (status === "submitting") return "正在提交，请稍候…";',
    "提交失败：",
    "提交结果尚未确认：",
    "export function questionFocusTarget(",
    "if (previous === status || activeState === \"outside\") return null;",
    'if (status === "sent") return "status";',
    'if (status === "rejected" || status === "uncertain") return "submit";',
)

CARD_FRAGMENTS = (
    'import type { QuestionData } from "../data/mockData";',
    "const priorStatusRef = useRef<QuestionSubmissionStatus | null>(null);",
    "const allowMultiple = question.allowMultiple === true;",
    "const answered = question.answered === true;",
    "const submitting = submission.status === \"submitting\";",
    "const locked = answered || submitting;",
    "const status = questionStatusLabel(effectiveStatus, submission.notice);",
    "const submitDisabled = !questionCanSubmit(answered, picked, submission.status);",
    'role={allowMultiple ? "group" : "radiogroup"}',
    "aria-labelledby={promptId}",
    'role={allowMultiple ? undefined : "radio"}',
    "aria-checked={allowMultiple ? undefined : isPicked}",
    "aria-pressed={allowMultiple ? isPicked : undefined}",
    "tabIndex={allowMultiple ? undefined : questionRadioTabIndex(index, picked.indexOf(option), question.options.length)}",
    "disabled={locked}",
    "const target = questionOptionStep(index, question.options.length, event.key);",
    "event.preventDefault();",
    '?.querySelectorAll<HTMLButtonElement>(\'[role="radio"]\')',
    "data-question-submit={messageId}",
    "disabled={submitDisabled}",
    "aria-busy={submitting || undefined}",
    "ref={statusRef}",
    "role={failed ? \"alert\" : \"status\"}",
    "aria-live={failed ? \"assertive\" : \"polite\"}",
    "tabIndex={effectiveStatus === \"sent\" ? -1 : undefined}",
    "data-question-status={messageId}",
    "data-question-phase={effectiveStatus}",
    "if (previous === null) return;",
    "const target = questionFocusTarget(effectiveStatus, previous, activeState);",
    "statusRef.current?.focus({ preventScroll: true })",
    "submitRef.current?.focus({ preventScroll: true })",
)

PANEL_FRAGMENTS = (
    'import { QuestionCard } from "../components/QuestionCard";',
    'import { harnessErrorText, type SkillCatalogState, type ApprovalDelivery, type ApprovalOutcome } from "../data/harnessBridge";',
    "IDLE_QUESTION_SUBMISSION,",
    "questionCanSubmit,",
    "questionSelectionFor,",
    "runQuestionSubmission,",
    "toggleQuestionPick,",
    "type QuestionSubmissionState,",
    "const [questionSubmissions, setQuestionSubmissions] = useState<Record<string, QuestionSubmissionState>>({});",
    "const questionSubmitting = useRef(new Set<string>());",
    "const handleQuestionToggle =",
    "const handleQuestionSubmit = async (msgId: string) => {",
    "if (questionSubmitting.current.has(msgId)) return;",
    "questionSubmitting.current.add(msgId);",
    'setQuestionSubmissions(prev => ({ ...prev, [msgId]: { status: "submitting", notice: "" } }));',
    "const outcome = await runQuestionSubmission(() => onSendMessage(`回答：${picked.join(\"、\")}`));",
    'if (outcome.status === "sent") {',
    "{ ...message.question, selected: picked, answered: true }",
    'setQuestionSubmissions(prev => ({ ...prev, [msgId]: { status: "sent", notice: "" } }));',
    "const notice = outcome.error === undefined ? \"\" : harnessErrorText(outcome.error);",
    "setQuestionSubmissions(prev => ({ ...prev, [msgId]: { status: outcome.status, notice } }));",
    "questionSubmitting.current.delete(msgId);",
    "<QuestionCard",
    "messageId={item.id}",
    "question={item.question}",
    "picked={questionSelectionFor(questionPicks[item.id], item.question.selected)}",
    "submission={questionSubmissions[item.id] ?? IDLE_QUESTION_SUBMISSION}",
    "onToggle={(option, allowMultiple) => handleQuestionToggle(item.id, option, allowMultiple)}",
    "onSubmit={() => { void handleQuestionSubmit(item.id); }}",
)

STYLE_FRAGMENTS = (
    ".question-card-surface > .question-options-row > .question-opt-btn:disabled {",
    ".question-card-surface > .question-options-row > .question-opt-btn:focus-visible {",
    ".question-card-surface > .question-actions {",
    ".question-card-surface > .question-status {",
    ".question-card-surface > .question-status.is-submitted {",
    ".question-card-surface > .question-status.is-error {",
    ".question-card-surface > .question-status:focus-visible {",
)

NODE_SCRIPT = r"""
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
const require = createRequire(process.cwd() + "/");
const ts = require("typescript");
const react = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const logicPath = process.argv[2];
const cardSource = readFileSync(process.argv[3], "utf8");
const mockSource = readFileSync(process.argv[4], "utf8");

const assertion = (label, condition) => {
  if (!condition) throw new Error(`提问卡行为不符：${label}`);
};

const directory = mkdtempSync(join(tmpdir(), "question-card-render-"));
let logic;
let QuestionCard;
let mockScenario;
try {
  writeFileSync(join(directory, "shared-stub.cjs"),
    "module.exports = { codePointLength: value => [...value].length };\n");
  const compile = (source, name, jsx = false) => ts.transpileModule(source, {
    compilerOptions: {
      jsx: jsx ? ts.JsxEmit.React : undefined,
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
    fileName: name,
  }).outputText
    .replace(/require\("@boss-harness\/shared"\)/g, 'require("./shared-stub.cjs")')
    .replace(/require\("\.\/composerDraft"\)/g, 'require("./composer-draft.cjs")')
    .replace(/require\("\.\.\/data\/questionCard"\)/g, 'require("./question-logic.cjs")')
    .replace(/require\("\.\.\/styles\/question-card\.css"\)/g, '{}')
    .replace(/require\("\.\/Icons"\)/g, 'require("./icons-stub.cjs")')
    .replace(/require\("react"\)/g, 'require("react")');

  const composerSource = readFileSync(
    join(process.cwd(), "apps/desktop/src/renderer/src/data/composerDraft.ts"), "utf8");
  writeFileSync(join(directory, "composer-draft.cjs"), compile(composerSource, "composerDraft.ts"));
  const logicSource = readFileSync(logicPath, "utf8");
  writeFileSync(join(directory, "question-logic.cjs"), compile(logicSource, "questionCard.ts"));
  const logicOutput = join(directory, "question-logic.cjs");
  logic = require(logicOutput);

  const mockOutput = join(directory, "mock-data.cjs");
  writeFileSync(mockOutput, compile(mockSource, "mockData.ts"));
  const mockData = require(mockOutput);
  const mockQuestion = mockData.MOCK_CONVERSATION_THREAD.find(item => item.question)?.question;
  assertion("mock conversation question", Boolean(mockQuestion?.prompt && mockQuestion?.options?.length));
  mockScenario = { ...mockQuestion, answered: false, selected: [mockQuestion.options[0]] };

  writeFileSync(join(directory, "icons-stub.cjs"),
    "module.exports = { IconCheck: () => null, IconHelp: () => null };\n");
  const componentOutput = join(directory, "question-card-component.cjs");
  writeFileSync(componentOutput, compile(cardSource, "QuestionCard.tsx", true));
  const componentText = readFileSync(componentOutput, "utf8");
  const reactAssign = /const react_1 = require\("react"\);/;
  if (reactAssign.test(componentText)) {
    globalThis.React = react;
    writeFileSync(componentOutput, componentText.replace(
      reactAssign,
      'const react_1 = Object.assign({ default: globalThis.React }, globalThis.React);',
    ));
  }
  const componentModule = require(componentOutput);
  QuestionCard = componentModule.QuestionCard;
} finally {
  rmSync(directory, { recursive: true, force: true });
}

const results = {};
results.statuses = [
  logic.questionSubmissionStatus(undefined),
  logic.questionSubmissionStatus(true),
  logic.questionSubmissionStatus(false),
  logic.questionSubmissionStatus("uncertain"),
];
results.sync = await logic.runQuestionSubmission(() => false);
results.uncertain = await logic.runQuestionSubmission(() => "uncertain");
results.syncThrow = await logic.runQuestionSubmission(() => { throw new Error("sync boom"); });
results.reject = await logic.runQuestionSubmission(() => Promise.reject(new Error("async boom")));
results.trueResult = await logic.runQuestionSubmission(() => true);
results.voidResult = await logic.runQuestionSubmission(() => undefined);
results.asyncTrue = await logic.runQuestionSubmission(async () => true);
results.asyncFalse = await logic.runQuestionSubmission(async () => false);
let calls = 0;
results.singleCall = await logic.runQuestionSubmission(() => { calls += 1; return false; });
results.calls = calls;

const radio = ["甲", "乙", "丙"];
results.single = logic.toggleQuestionPick(radio, "乙", false);
results.multiAdd = logic.toggleQuestionPick(radio, "乙", true);
results.multiRemove = logic.toggleQuestionPick(["甲", "乙", "乙"], "乙", true);
results.multiDedupe = logic.toggleQuestionPick(["甲", "甲"], "乙", true);
results.fallback = logic.questionSelectionFor(undefined, ["已有"]);
results.emptyPicked = logic.questionSelectionFor([], ["已有"]);
results.picked = logic.questionSelectionFor(["新选"], ["已有"]);
results.steps = [
  logic.questionOptionStep(0, 3, "ArrowRight"),
  logic.questionOptionStep(2, 3, "ArrowRight"),
  logic.questionOptionStep(0, 3, "ArrowLeft"),
  logic.questionOptionStep(1, 3, "ArrowDown"),
  logic.questionOptionStep(1, 3, "ArrowUp"),
  logic.questionOptionStep(2, 3, "Home"),
  logic.questionOptionStep(0, 3, "End"),
  logic.questionOptionStep(0, 3, "Enter"),
  logic.questionOptionStep(-1, 3, "ArrowRight"),
  logic.questionOptionStep(3, 3, "ArrowRight"),
  logic.questionOptionStep(0, 0, "ArrowRight"),
];
results.tabs = [
  logic.questionRadioTabIndex(0, 1, 3),
  logic.questionRadioTabIndex(1, 1, 3),
  logic.questionRadioTabIndex(2, 1, 3),
  logic.questionRadioTabIndex(0, -1, 3),
  logic.questionRadioTabIndex(1, -1, 3),
];
results.canSubmit = [
  logic.questionCanSubmit(false, [], "idle"),
  logic.questionCanSubmit(false, ["甲"], "idle"),
  logic.questionCanSubmit(false, ["甲"], "submitting"),
  logic.questionCanSubmit(false, ["甲"], "rejected"),
  logic.questionCanSubmit(false, ["甲"], "uncertain"),
  logic.questionCanSubmit(true, ["甲"], "sent"),
  logic.questionCanSubmit(true, ["甲"], "idle"),
];
results.notices = [
  logic.questionStatusLabel("idle"),
  logic.questionStatusLabel("submitting"),
  logic.questionStatusLabel("sent"),
  logic.questionStatusLabel("rejected", "内核拒绝"),
  logic.questionStatusLabel("rejected"),
  logic.questionStatusLabel("uncertain", "网络中断"),
  logic.questionStatusLabel("uncertain"),
];
results.focus = [
  logic.questionFocusTarget("sent", "submitting", "lost"),
  logic.questionFocusTarget("rejected", "submitting", "card"),
  logic.questionFocusTarget("uncertain", "submitting", "lost"),
  logic.questionFocusTarget("sent", "submitting", "outside"),
  logic.questionFocusTarget("sent", "sent", "lost"),
  logic.questionFocusTarget("sent", "idle", "lost"),
  logic.questionFocusTarget("rejected", "idle", "lost"),
];

const render = props => renderToStaticMarkup(react.createElement(QuestionCard, props));
const base = {
  messageId: "msg-3",
  question: { ...mockScenario },
  picked: [mockScenario.options[0]],
  submission: { status: "idle", notice: "" },
  onToggle: () => {},
  onSubmit: () => {},
};
const single = render(base);
const multiple = render({ ...base, question: { ...mockScenario, allowMultiple: true }, picked: [mockScenario.options[0]] });
const submitting = render({ ...base, submission: { status: "submitting", notice: "" } });
const rejected = render({ ...base, submission: { status: "rejected", notice: "内核拒绝" } });
const uncertain = render({ ...base, submission: { status: "uncertain", notice: "IPC 断开" } });
const sent = render({ ...base, question: { ...mockScenario, answered: true }, submission: { status: "sent", notice: "" } });
results.render = { single, multiple, submitting, rejected, uncertain, sent };
process.stdout.write(JSON.stringify(results));
"""

EXPECTED_STATUSES = ["sent", "sent", "rejected", "uncertain"]
EXPECTED_SYNC = {"status": "rejected"}
EXPECTED_UNCERTAIN = {"status": "uncertain"}
EXPECTED_TRUE = {"status": "sent"}
EXPECTED_STEPS = [1, 0, 2, 2, 0, 0, 2, None, None, None, None]
EXPECTED_TABS = [-1, 0, -1, 0, -1]
EXPECTED_CAN_SUBMIT = [False, True, False, True, True, False, False]
EXPECTED_FOCUS = ["status", "submit", "submit", None, None, "status", "submit"]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure() -> int:
    count = _expect(LOGIC_FRAGMENTS, _read(LOGIC), LOGIC)
    count += _expect(CARD_FRAGMENTS, _read(CARD), CARD)
    count += _expect(PANEL_FRAGMENTS, _read(PANEL), PANEL)
    count += _expect(STYLE_FRAGMENTS, _read(STYLE), STYLE)
    panel = _read(PANEL)
    handle = panel.index("const handleQuestionSubmit = async (msgId: string) => {")
    sent = panel.index('if (outcome.status === "sent") {', handle)
    answered = panel.index("answered: true", sent)
    if answered < sent:
        raise ValueError("提问卡只能在 sent 分支写回 answered")
    if panel.count("answered: true") != 1:
        raise ValueError("提问卡写回 answered 的入口应唯一")
    return count + 2


def _run_node() -> dict:
    with tempfile.TemporaryDirectory() as directory:
        harness = Path(directory) / "question-card-check.mjs"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness), str(ROOT / LOGIC), str(ROOT / CARD),
                 str(ROOT / "apps/desktop/src/renderer/src/data/mockData.ts")],
                cwd=ROOT, capture_output=True, text=True, timeout=120,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 提问卡行为试算超时") from None
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise ValueError("Node 提问卡行为试算失败，请核对 Node.js 24+、TypeScript 与 React 依赖"
                             + (f"：{detail[:400]}" if detail else ""))
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的提问卡行为结果") from None
    return payload


def _check_values(payload: dict) -> int:
    checks = 0
    if payload["statuses"] != EXPECTED_STATUSES:
        raise ValueError(f"发送回执状态矩阵不符：{payload['statuses']!r}")
    checks += 1
    expected_objects = {
        "sync": EXPECTED_SYNC, "uncertain": EXPECTED_UNCERTAIN, "trueResult": EXPECTED_TRUE,
        "voidResult": EXPECTED_TRUE, "asyncTrue": EXPECTED_TRUE, "asyncFalse": EXPECTED_SYNC,
        "singleCall": EXPECTED_SYNC,
    }
    for key, expected in expected_objects.items():
        actual = payload[key]
        if actual.get("status") != expected["status"]:
            raise ValueError(f"提交结果 {key} 不符：{actual!r}")
        checks += 1
    for key in ("syncThrow", "reject"):
        if payload[key].get("status") != "uncertain" or "error" not in payload[key]:
            raise ValueError(f"异常提交必须归为 uncertain 并保留原因：{payload[key]!r}")
        checks += 1
    if payload["calls"] != 1:
        raise ValueError("一次提交只能调用一次 onSendMessage")
    checks += 1
    if payload["single"] != ["乙"] or payload["multiAdd"] != ["甲", "丙"]:
        raise ValueError("选择切换行为不符")
    if payload["multiRemove"] != ["甲"] or payload["multiDedupe"] != ["甲", "乙"]:
        raise ValueError("多选去重 / 取消行为不符")
    checks += 1
    if payload["fallback"] != ["已有"] or payload["emptyPicked"] != [] or payload["picked"] != ["新选"]:
        raise ValueError("选择回退行为不符")
    checks += 1
    if payload["steps"] != EXPECTED_STEPS:
        raise ValueError(f"方向键目标不符：{payload['steps']!r}")
    checks += 1
    if payload["tabs"] != EXPECTED_TABS:
        raise ValueError(f"roving tabindex 不符：{payload['tabs']!r}")
    checks += 1
    if payload["canSubmit"] != EXPECTED_CAN_SUBMIT:
        raise ValueError(f"提交禁用判定不符：{payload['canSubmit']!r}")
    checks += 1
    notices = payload["notices"]
    if notices[0] != "待回答" or notices[1] != "正在提交，请稍候…" or notices[2] != "已提交":
        raise ValueError(f"基础状态文案不符：{notices[:3]!r}")
    if "提交失败" not in notices[3] or "内核拒绝" not in notices[3] or "已提交" in notices[3]:
        raise ValueError("明确拒绝文案不得提示已提交")
    if "提交结果尚未确认" not in notices[5] or "网络中断" not in notices[5] or "已提交" in notices[5]:
        raise ValueError("待核对文案不得提示已提交")
    checks += 1
    if payload["focus"] != EXPECTED_FOCUS:
        raise ValueError(f"焦点接管判定不符：{payload['focus']!r}")
    checks += 1
    return checks


def _check_render(payload: dict) -> int:
    rendered = payload["render"]
    checks = 0
    single = rendered["single"]
    if 'role="radiogroup"' not in single or single.count('role="radio"') != 3:
        raise ValueError("单选场景缺少 radiogroup / radio 语义")
    if 'aria-checked="true"' not in single or 'aria-checked="false"' not in single:
        raise ValueError("单选场景缺少 aria-checked 状态")
    if 'tabindex="0"' not in single or 'tabindex="-1"' not in single:
        raise ValueError("单选场景缺少 roving tabindex")
    checks += 1
    multiple = rendered["multiple"]
    if 'role="group"' not in multiple:
        raise ValueError("多选场景缺少具名分组")
    if 'aria-pressed="true"' not in multiple or 'aria-pressed="false"' not in multiple:
        raise ValueError("多选场景缺少 aria-pressed 状态")
    if 'role="radio"' in multiple or 'role="radiogroup"' in multiple:
        raise ValueError("多选场景不得伪装成单选组")
    checks += 1
    submitting = rendered["submitting"]
    if "disabled" not in submitting or "正在提交" not in submitting or 'aria-busy="true"' not in submitting:
        raise ValueError("提交中场景缺少禁用或忙碌状态")
    checks += 1
    for key in ("rejected", "uncertain"):
        html = rendered[key]
        if 'role="alert"' not in html or "重试提交" not in html or "已提交" in html:
            raise ValueError(f"{key} 场景必须报错、允许重试且不得显示已提交")
        button = html.split("data-question-submit", 1)[1].split(">", 1)[0]
        if "disabled" in button:
            raise ValueError(f"{key} 场景的提交按钮必须可重试")
        checks += 1
    sent = rendered["sent"]
    if 'role="status"' not in sent or "已提交" not in sent or 'tabindex="-1"' not in sent:
        raise ValueError("成功场景缺少可朗读且可聚焦的状态节点")
    if "data-question-submit" in sent:
        raise ValueError("成功场景不得保留提交按钮")
    checks += 1
    return checks


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_question_card.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_question_card.py")
    if "(#check_question_cardpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_question_card.py 链接")
    if "共 99 项结构、24 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_question_card.py 检查 99 项结构、24 项行为")


def check_question_card() -> tuple[int, int]:
    structure = _check_structure()
    payload = _run_node()
    behavior = _check_values(payload) + _check_render(payload)
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_question_card()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"提问卡核对失败，{error}", file=sys.stderr)
        return 2
    print(f"提问卡一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
