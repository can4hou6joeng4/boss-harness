#!/usr/bin/env python3
"""核对队列单项撤回后的键盘焦点落点。

`queueFocusAfterRemoval.ts` 沿撤回前顺序优先选下一个仍在列表的条目，其次前一个，
原顺序缺失时回退当前首项；列表已空或只剩被移除项时返回 undefined。
`QueuePanel.tsx` 在撤回前记录顺序，确认成功后交给相邻条目的撤回按钮；
列表尚未刷新、原撤回按钮仍存在时等待更新，用户已移开焦点时不抢占。

结构侧先用 TypeScript AST 定位真实的结算 `useLayoutEffect`：必须恰好一处，且是
组件函数体里的直接调用，结算前不得有顶层 `return`；再用 AST 固定语句序列（注释与
decoy 不算数），清点 `focusAfterRemove.current` 的全部赋值（arming 一处、位于
`confirmRemove` 的 `if (!failure)` 成功分支并早于关闭确认框；结算内三次清空），
核对 `removeOrder.current` 唯一赋值位于 `startRemove`、右侧是完整的查询 / map /
filter(Boolean) 链，导入未被同名声明遮蔽，撤回按钮接入 `startRemove(item)`，
列表行是 `li`，且结算先于面板卸载早退；撤回按钮读屏标签与批量撤回确认框预览分别按
80 / 120 个 Unicode 码点截断。行为侧除了用 Node 加载真实纯函数试算边界，
还直接执行由 AST 取出的真实结算函数与 `sliceCodePoints` 截断函数：结算覆盖相邻项接管、
用户移开、条目仍在、只剩终态项、行内按钮回退（含跳过禁用按钮）、确认框未关闭与面板卸载等场景，
截断覆盖 80 / 81 与 120 / 121 码点的 ASCII、emoji、混合文本与代理对完整性。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/queueFocusAfterRemoval.ts"
PANEL = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 队列撤回成功后要接管的键盘位置。",
    "export function queueFocusAfterRemoval(",
    "  previous: readonly string[],",
    "  current: readonly string[],",
    "  removed: string,",
    "): string | undefined {",
    "const candidates = current.filter(id => id !== removed);",
    "if (!candidates.length) return undefined;",
    "const index = previous.indexOf(removed);",
    "for (let i = index + 1; i < previous.length; i += 1) {",
    "for (let i = index - 1; i >= 0; i -= 1) {",
    "if (id !== undefined && candidates.includes(id)) return id;",
    "return candidates[0];",
)

PANEL_FRAGMENTS = (
    'import { queueFocusAfterRemoval } from "../data/queueFocusAfterRemoval";',
    'import { codePointLength, formatCount } from "@boss-harness/shared";',
    "const REMOVE_ARIA_INPUT_LIMIT = 80;",
    "const REMOVE_PREVIEW_INPUT_LIMIT = 120;",
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    "const removeListRef = useRef<HTMLUListElement>(null);",
    "const removeOrder = useRef<string[]>([]);",
    "const focusAfterRemove = useRef<string | null>(null);",
    "focusAfterRemove.current = removeTarget.id;",
    'removeOrder.current = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])]',
    "<ul ref={removeListRef}>",
    "data-queue-remove={item.id} aria-label={`撤回排队消息：${sliceCodePoints(item.input, REMOVE_ARIA_INPUT_LIMIT)}`}",
    "<p>{sliceCodePoints(item.input, REMOVE_PREVIEW_INPUT_LIMIT)}</p>",
)

SETTLEMENT_FLOW = (
    "const removed = focusAfterRemove.current;\n"
    "if (!removed || removeTarget) return;\n"
    "const active = document.activeElement;\n"
    'const onTrigger = active instanceof HTMLElement && active.dataset.queueRemove === removed;\n'
    "if (active !== null && active !== document.body && !onTrigger) { focusAfterRemove.current = null; return; }\n"
    'const buttons = [...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])];\n'
    'const ids = buttons.map(button => button.dataset.queueRemove ?? "").filter(Boolean);\n'
    "const target = queueFocusAfterRemoval(removeOrder.current, ids, removed);\n"
    "if (target) {\n"
    "focusAfterRemove.current = null;\n"
    "buttons.find(button => button.dataset.queueRemove === target)?.focus();\n"
    "return;\n"
    "}\n"
    "if (ids.includes(removed)) return;\n"
    "focusAfterRemove.current = null;\n"
    '(removeListRef.current?.querySelector<HTMLButtonElement>("li button:not(:disabled)")\n'
    '?? removeListRef.current?.closest<HTMLElement>(".turn-queue")?.querySelector<HTMLButtonElement>(".turn-queue-refresh"))\n'
    "?.focus();"
)

REMOVE_ORDER_FLOW = (
    '[...(removeListRef.current?.querySelectorAll<HTMLButtonElement>("[data-queue-remove]") ?? [])]'
    ' .map(button => button.dataset.queueRemove ?? "") .filter(Boolean)'
)

# AST 分析脚本：用 TypeScript AST 定位真实结算钩子、清点赋值并核对接线。
AST_SCRIPT = r"""
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(process.cwd() + "/");
const ts = require("typescript");
const file = process.argv[1];
const text = readFileSync(file, "utf8");
const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);

const norm = value => value.replace(/\s+/g, " ").trim();
const lineOf = node => sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1;
const unwrap = node => {
  let current = node;
  while (current && ts.isParenthesizedExpression(current)) current = current.expression;
  return current;
};

const parents = new Map();
const walk = (node, parent = null) => {
  parents.set(node, parent);
  ts.forEachChild(node, child => walk(child, node));
};
walk(sf);

let component = null;
for (const statement of sf.statements) {
  if (ts.isFunctionDeclaration(statement) && statement.name?.text === "QueuePanel") component = statement;
}
const fail = message => {
  process.stdout.write(JSON.stringify({ error: message }));
  process.exit(0);
};
if (!component?.body) fail("找不到 QueuePanel 函数体");

let sliceCodePointsSource = null;
let ariaLimit = null;
let previewLimit = null;
for (const statement of sf.statements) {
  if (ts.isFunctionDeclaration(statement) && statement.name?.text === "sliceCodePoints") {
    sliceCodePointsSource = statement.getText(sf);
  }
  if (!ts.isVariableStatement(statement)) continue;
  for (const declaration of statement.declarationList.declarations) {
    if (!ts.isIdentifier(declaration.name) || !declaration.initializer) continue;
    if (!ts.isNumericLiteral(declaration.initializer)) continue;
    if (declaration.name.text === "REMOVE_ARIA_INPUT_LIMIT") ariaLimit = Number(declaration.initializer.text);
    if (declaration.name.text === "REMOVE_PREVIEW_INPUT_LIMIT") previewLimit = Number(declaration.initializer.text);
  }
}

const functionName = node => {
  let current = node;
  while (current) {
    if (ts.isFunctionDeclaration(current)) return current.name?.text ?? null;
    if (ts.isArrowFunction(current) || ts.isFunctionExpression(current)) {
      const parent = parents.get(current);
      if (parent && ts.isVariableDeclaration(parent) && ts.isIdentifier(parent.name)) return parent.name.text;
      return null;
    }
    if (ts.isMethodDeclaration(current)) return current.name?.getText(sf) ?? null;
    current = parents.get(current);
  }
  return null;
};
const enclosingIf = node => {
  let current = node;
  while (current) {
    if (ts.isIfStatement(current)) return norm(current.expression.getText(sf));
    current = parents.get(current);
  }
  return null;
};

const isHookCall = node => ts.isCallExpression(node) && ts.isIdentifier(node.expression)
  && node.expression.text === "useLayoutEffect";
const isSettlementCall = node => {
  if (!isHookCall(node)) return false;
  const fn = node.arguments[0];
  if (!fn || !ts.isArrowFunction(fn) || !ts.isBlock(fn.body)) return false;
  const first = fn.body.statements[0];
  if (!first || !ts.isVariableStatement(first)) return false;
  return first.declarationList.declarations.some(declaration =>
    ts.isIdentifier(declaration.name) && declaration.name.text === "removed"
    && declaration.initializer && norm(declaration.initializer.getText(sf)) === "focusAfterRemove.current");
};

const directHooks = component.body.statements.filter(statement =>
  ts.isExpressionStatement(statement) && isHookCall(statement.expression));
const settlementCalls = [];
(function collect(node) {
  if (ts.isCallExpression(node) && isSettlementCall(node)) settlementCalls.push(node);
  ts.forEachChild(node, collect);
})(sf);
const settlementDirect = directHooks.filter(statement => isSettlementCall(statement.expression));
const settlementCall = settlementDirect.length === 1 ? settlementDirect[0].expression : null;
const settlementStatement = settlementDirect.length === 1 ? settlementDirect[0] : null;
const settlementBody = settlementCall
  ? settlementCall.arguments[0].body.statements.map(statement =>
      statement.getText(sf).split("\n").map(line => line.trim()).filter(Boolean).join("\n")).join("\n")
  : null;

const containsTopReturn = statement => {
  if (ts.isReturnStatement(statement)) return true;
  if (ts.isIfStatement(statement)) {
    const branchReturn = branch => branch && (ts.isReturnStatement(branch)
      || (ts.isBlock(branch) && branch.statements.some(containsTopReturn)));
    return Boolean(branchReturn(statement.thenStatement) || branchReturn(statement.elseStatement));
  }
  return false;
};
const returnsBefore = [];
if (settlementStatement) {
  for (const statement of component.body.statements) {
    if (statement === settlementStatement) break;
    if (containsTopReturn(statement)) {
      returnsBefore.push({ line: lineOf(statement), text: norm(statement.getText(sf)) });
    }
  }
}

const focusAssignments = [];
const orderAssignments = [];
(function scanAssignments(node) {
  if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.EqualsToken
      && ts.isPropertyAccessExpression(node.left) && ts.isIdentifier(node.left.expression)
      && node.left.name.text === "current") {
    const target = node.left.expression.text;
    if (target === "focusAfterRemove" || target === "removeOrder") {
      const entry = {
        target: `${target}.current`,
        rhs: norm(unwrap(node.right).getText(sf)),
        line: lineOf(node),
        container: functionName(node),
        ifCondition: enclosingIf(node),
        inSettlement: Boolean(settlementCall && node.pos >= settlementCall.pos && node.end <= settlementCall.end),
      };
      (target === "focusAfterRemove" ? focusAssignments : orderAssignments).push(entry);
    }
  }
  ts.forEachChild(node, scanAssignments);
})(component);

const callsIn = (name, argumentText) => {
  const found = [];
  (function scan(node) {
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === name
        && node.arguments.length === 1 && norm(node.arguments[0].getText(sf)) === argumentText) {
      found.push({ line: lineOf(node), container: functionName(node) });
    }
    ts.forEachChild(node, scan);
  })(component);
  return found;
};
const closeRemoveCalls = callsIn("setRemoveTarget", "null");
const openRemoveCalls = callsIn("setRemoveTarget", "item");

let importSource = null;
for (const statement of sf.statements) {
  if (!ts.isImportDeclaration(statement)) continue;
  const bindings = statement.importClause?.namedBindings;
  if (!bindings || !ts.isNamedImports(bindings)) continue;
  for (const element of bindings.elements) {
    if (element.name.text === "queueFocusAfterRemoval" || element.propertyName?.text === "queueFocusAfterRemoval") {
      importSource = statement.moduleSpecifier.text;
    }
  }
}
let hookImport = false;
for (const statement of sf.statements) {
  if (!ts.isImportDeclaration(statement) || statement.moduleSpecifier.text !== "react") continue;
  const bindings = statement.importClause?.namedBindings;
  if (!bindings || !ts.isNamedImports(bindings)) continue;
  if (bindings.elements.some(element => (element.propertyName ?? element.name).text === "useLayoutEffect")) hookImport = true;
}
const hookShadow = [];
(function scanHookShadow(node) {
  if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.name.text === "useLayoutEffect") hookShadow.push("var");
  if (ts.isFunctionDeclaration(node) && node.name?.text === "useLayoutEffect") hookShadow.push("function");
  ts.forEachChild(node, scanHookShadow);
})(component);

const shadowDeclarations = [];
(function scanShadows(node) {
  if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.name.text === "queueFocusAfterRemoval") shadowDeclarations.push("var");
  if (ts.isFunctionDeclaration(node) && node.name?.text === "queueFocusAfterRemoval") shadowDeclarations.push("function");
  if (ts.isParameter(node) && ts.isIdentifier(node.name) && node.name.text === "queueFocusAfterRemoval") shadowDeclarations.push("parameter");
  ts.forEachChild(node, scanShadows);
})(component);

let onClick = null;
let rowTag = null;
(function scanJsx(node) {
  if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
    const attributes = node.attributes.properties;
    const remove = attributes.find(attribute => ts.isJsxAttribute(attribute)
      && attribute.name.getText(sf) === "data-queue-remove");
    if (remove) {
      const handler = attributes.find(attribute => ts.isJsxAttribute(attribute)
        && attribute.name.getText(sf) === "onClick");
      const initializer = handler?.initializer;
      if (initializer && ts.isJsxExpression(initializer) && initializer.expression) {
        onClick = norm(initializer.expression.getText(sf));
      }
    }
    const itemId = attributes.find(attribute => ts.isJsxAttribute(attribute)
      && attribute.name.getText(sf) === "data-queue-item-id");
    if (itemId) rowTag = node.tagName.getText(sf);
  }
  ts.forEachChild(node, scanJsx);
})(component);

let panelReturnLine = null;
for (const statement of component.body.statements) {
  if (panelReturnLine !== null) break;
  if (ts.isReturnStatement(statement) && statement.expression && statement.expression.kind === ts.SyntaxKind.NullKeyword) {
    panelReturnLine = lineOf(statement);
  } else if (ts.isIfStatement(statement)) {
    for (const branch of [statement.thenStatement, statement.elseStatement]) {
      if (branch && ts.isReturnStatement(branch) && branch.expression && branch.expression.kind === ts.SyntaxKind.NullKeyword) {
        panelReturnLine = lineOf(branch);
      }
    }
  }
}

process.stdout.write(JSON.stringify({
  settlementCalls: settlementCalls.length,
  settlementDirect: settlementDirect.length,
  settlementLine: settlementStatement ? lineOf(settlementStatement) : null,
  settlementBody,
  returnsBefore,
  focusAssignments,
  orderAssignments,
  closeRemoveCalls,
  openRemoveCalls,
  importSource,
  shadowDeclarations,
  hookImport,
  hookShadow,
  onClick,
  rowTag,
  panelReturnLine,
  sliceCodePointsSource,
  ariaLimit,
  previewLimit,
}));
"""

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { queueFocusAfterRemoval } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [["a", "b", "c"], ["a", "c"], "b"],
  [["a", "b", "c"], ["b", "c"], "a"],
  [["a", "b", "c"], ["a", "b"], "c"],
  [["a", "b", "c", "d"], ["a", "d"], "b"],
  [["a", "b", "c"], ["a", "c"], "c"],
  [["a", "b"], ["a", "b"], "a"],
  [["a", "b"], ["b"], "a"],
  [["a"], ["a"], "a"],
  [["a"], [], "a"],
  [[], ["x", "y"], "z"],
];
process.stdout.write(JSON.stringify(cases.map(([previous, current, removed]) => queueFocusAfterRemoval(previous, current, removed) ?? null)));
"""

EXPECTED = (
    "c", "b", "b", "d", "a",
    "b", "b", None, None, "x",
)

# 桩环境执行提取出的真实结算函数。`__SETTLEMENT_BODY__` 由检查脚本替换为面板原文。
SETTLEMENT_HARNESS = r"""
import { pathToFileURL } from "node:url";
const { queueFocusAfterRemoval } = await import(pathToFileURL(process.argv[2]).href);

const ORDER = ["a", "b", "c"];
let trace = null;

class StubElement {
  constructor(id, disabled = false) { this.id = id; this.disabled = disabled; this.dataset = {}; }
  focus() { if (!this.disabled) trace.focused = this.id; }
}

function settle({ current, pending, activeElement, keepInList = false, removeTargetOpen = false, refreshPresent = true, rowButtonPresent = false, rowButtonDisabled = false }) {
  trace = { focused: null };
  const stubBody = new StubElement("body");
  const stubButtons = current.map(id => { const el = new StubElement(id); el.dataset.queueRemove = id; return el; });
  const stubTrigger = new StubElement("trigger");
  stubTrigger.dataset.queueRemove = pending;
  // 被撤项以 cancelled 记录留在列表里；其他条目按仍可撤回的 id 建模。
  const items = [...current.map(id => ({ id })), ...(keepInList ? [{ id: pending, status: "cancelled" }] : [])];
  // 真实面板在没有条目也没有对话框时直接 return null：列表、行内按钮与刷新按钮都不存在。
  const panelMounted = items.length > 0 || removeTargetOpen;
  const stubRefresh = panelMounted && refreshPresent ? new StubElement("refresh") : null;
  const stubRow = panelMounted && rowButtonPresent && !rowButtonDisabled ? new StubElement("row") : null;
  const stubDisabledRow = panelMounted && rowButtonDisabled ? new StubElement("disabled-row", true) : null;
  const stubList = panelMounted ? {
    querySelectorAll(selector) { return selector === "[data-queue-remove]" ? stubButtons : []; },
    querySelector(selector) {
      if (selector === "li button") return stubDisabledRow ?? stubRow;
      if (selector === "li button:not(:disabled)") return stubRow;
      return null;
    },
    closest(selector) {
      if (selector !== ".turn-queue") return null;
      return { querySelector: sel => sel === ".turn-queue-refresh" ? stubRefresh : null };
    },
  } : null;
  const stubElsewhere = new StubElement("elsewhere");
  const document = {
    body: stubBody,
    activeElement: activeElement === "body" ? stubBody : activeElement === "trigger" ? stubTrigger
      : activeElement === "elsewhere" ? stubElsewhere : null,
  };
  const HTMLElement = StubElement;
  const HTMLButtonElement = StubElement;
  const focusAfterRemove = { current: pending };
  const removeTarget = removeTargetOpen ? { id: pending } : null;
  const removeOrder = { current: ORDER };
  const removeListRef = { current: stubList };
  // 结算函数体里的裸 return 只结束本次结算，不能连桩的返回值一起跳过。
  const runSettlement = () => {
__SETTLEMENT_BODY__
  };
  runSettlement();
  return { focused: trace.focused, pending: focusAfterRemove.current };
}

const scenarios = [
  ["相邻条目接管", { current: ["a", "c"], pending: "b", activeElement: "body" }],
  ["触发按钮可用时继续结算", { current: ["a", "c"], pending: "b", activeElement: "trigger" }],
  ["用户已移开焦点时不抢占", { current: ["a", "c"], pending: "b", activeElement: "elsewhere" }],
  ["条目仍在列表时等待刷新", { current: ["b"], pending: "b", activeElement: "body", keepInList: true }],
  ["最后一个可撤回项撤回后仍在列表", { current: [], pending: "b", activeElement: "body", keepInList: true }],
  ["只剩终态项且无刷新按钮", { current: [], pending: "b", activeElement: "body", keepInList: true, refreshPresent: false }],
  ["列表仍有行内按钮时回退首个按钮", { current: [], pending: "b", activeElement: "body", keepInList: true, rowButtonPresent: true }],
  ["行内按钮禁用时回退刷新按钮", { current: [], pending: "b", activeElement: "body", keepInList: true, rowButtonPresent: true, rowButtonDisabled: true }],
  ["确认框仍打开时不结算", { current: ["a", "c"], pending: "b", activeElement: "body", removeTargetOpen: true }],
  ["列表清空且面板卸载时不设置焦点", { current: [], pending: "b", activeElement: "body" }],
];

process.stdout.write(JSON.stringify(scenarios.map(([label, input]) => ({ label, ...settle(input) }))));
"""

SETTLEMENT_EXPECTED = (
    ("c", None),
    ("c", None),
    (None, None),
    (None, "b"),
    ("refresh", None),
    (None, None),
    ("row", None),
    ("refresh", None),
    (None, "b"),
    (None, None),
)

TRUNCATION_HARNESS = r"""
const E = "😀";
const CJK = "中";
__SLICE_FUNCTION__
const aria = value => sliceCodePoints(value, __ARIA_LIMIT__);
const preview = value => sliceCodePoints(value, __PREVIEW_LIMIT__);
const ariaTruncated = aria(E.repeat(81));
const previewTruncated = preview(E.repeat(121));
const result = {
  aria: [
    aria(""),
    aria(E.repeat(80)),
    aria(E.repeat(81)),
    aria("a" + E.repeat(79)),
    aria("a" + E.repeat(80)),
    aria("x".repeat(80)),
    aria("x".repeat(81)),
    aria(E.repeat(40) + "x" + E.repeat(40)),
  ],
  preview: [
    preview(""),
    preview(E.repeat(120)),
    preview(E.repeat(121)),
    preview(E.repeat(120) + "x"),
    preview("a" + E.repeat(119)),
    preview("a" + E.repeat(120)),
    preview("x".repeat(120)),
    preview("x".repeat(121)),
    preview(CJK.repeat(120)),
    preview(CJK.repeat(121)),
    preview(E.repeat(60) + "x" + E.repeat(60)),
  ],
  shapes: [
    [ariaTruncated.isWellFormed(), Array.from(ariaTruncated).length, ariaTruncated.length],
    [previewTruncated.isWellFormed(), Array.from(previewTruncated).length, previewTruncated.length],
    [ariaTruncated.endsWith("…"), previewTruncated.endsWith("…")],
  ],
};
process.stdout.write(JSON.stringify(result));
"""

EMOJI = "😀"
TRUNCATION_EXPECTED = {
    "aria": (
        "",
        EMOJI * 80,
        EMOJI * 80,
        "a" + EMOJI * 79,
        "a" + EMOJI * 79,
        "x" * 80,
        "x" * 80,
        EMOJI * 40 + "x" + EMOJI * 39,
    ),
    "preview": (
        "",
        EMOJI * 120,
        EMOJI * 120,
        EMOJI * 120,
        "a" + EMOJI * 119,
        "a" + EMOJI * 119,
        "x" * 120,
        "x" * 120,
        "中" * 120,
        "中" * 120,
        EMOJI * 60 + "x" + EMOJI * 59,
    ),
    "shapes": (
        [True, 80, 160],
        [True, 120, 240],
        [False, False],
    ),
}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _expect_order(text: str, first: str, second: str, label: str) -> int:
    start = text.find(first)
    if start < 0:
        raise ValueError(f"{label} 缺少：{first}")
    end = text.find(second, start)
    if end < 0:
        raise ValueError(f"{label} 缺少后续：{second}")
    return 1


def _reject(condition: bool, message: str) -> None:
    if condition:
        raise ValueError(message)


def _strip_type_arguments(source: str) -> str:
    """去掉提取片段里的 TS 泛型实参，让结算函数能在纯 JS 桩环境里逐字执行。

    只处理 DOM 查询方法上的单层类型参数；函数体其余部分保持面板原文，
    这样控制流、条件与语句顺序都被真实执行。
    """
    for method in ("querySelectorAll", "querySelector", "closest"):
        pattern = re.compile(rf"\b{method}<[A-Za-z][A-Za-z0-9_]*>\(")
        source = pattern.sub(f"{method}(", source)
    return source


def _run_ast() -> dict:
    payload = _run_node(AST_SCRIPT, ROOT / PANEL, "队列撤回焦点 AST 分析")
    try:
        report = json.loads(payload)
    except ValueError:
        raise ValueError("Node 未返回有效的队列撤回 AST 结果") from None
    if not isinstance(report, dict):
        raise ValueError("Node 未返回队列撤回 AST 对象")
    if report.get("error"):
        raise ValueError(f"{PANEL} 的 AST 分析失败：{report['error']}")
    return report


def _check_ast(report: dict) -> int:
    """用 AST 固定真实钩子、赋值与接线：注释、decoy 与别名都不算数。"""
    checked = 0
    if report.get("settlementCalls") != 1:
        raise ValueError(f"{PANEL} 必须恰好有一处撤回焦点结算调用")
    if report.get("settlementDirect") != 1:
        raise ValueError(
            f"{PANEL} 的撤回焦点结算必须是组件函数体的直接 useLayoutEffect 调用："
            "不得置于条件、包装函数或同名别名之后")
    checked += 2
    if report.get("returnsBefore"):
        raise ValueError(f"{PANEL} 的结算 effect 之前不得有顶层 return，否则钩子不会注册")
    checked += 1
    if report.get("settlementBody") != SETTLEMENT_FLOW:
        raise ValueError(
            f"{PANEL} 的撤回焦点结算控制流与固定片段不一致：不得在结算中加入、删除或重排语句（含提前 return）")
    checked += 1
    focus = report.get("focusAssignments") or []
    inside = [entry for entry in focus if entry.get("inSettlement")]
    outside = [entry for entry in focus if not entry.get("inSettlement")]
    if len(inside) != 3 or any(entry.get("rhs") != "null" for entry in inside):
        raise ValueError(
            f"{PANEL} 的结算 effect 内必须恰好三次把 focusAfterRemove.current 清空为 null（括号写法也算）")
    if len(outside) != 1:
        raise ValueError(
            f"{PANEL} 在结算 effect 之外只允许 confirmRemove 的一处 arming 赋值")
    checked += 2
    arming = outside[0]
    if (arming.get("container") != "confirmRemove" or arming.get("ifCondition") != "!failure"
            or arming.get("rhs") != "removeTarget.id"):
        raise ValueError(
            f"{PANEL} 的 arming 必须位于 confirmRemove 的 if (!failure) 成功分支，且赋值为 removeTarget.id")
    checked += 1
    close_lines = [call["line"] for call in report.get("closeRemoveCalls") or []
                   if call.get("container") == "confirmRemove"]
    if len(close_lines) != 1 or not arming.get("line", 0) < close_lines[0]:
        raise ValueError(f"{PANEL} 的 arming 必须先于 confirmRemove 关闭确认框")
    checked += 1
    order = report.get("orderAssignments") or []
    if len(order) != 1:
        raise ValueError(f"{PANEL} 的 removeOrder.current 只能有一处赋值")
    entry = order[0]
    if entry.get("container") != "startRemove":
        raise ValueError(f"{PANEL} 的撤回前顺序必须在 startRemove 记录")
    checked += 1
    if entry.get("rhs") != REMOVE_ORDER_FLOW:
        raise ValueError(
            f"{PANEL} 的撤回前顺序必须是以 [data-queue-remove] 查询开始、经 map 与 filter(Boolean) 的完整链，不得插入 reverse 或改写字段")
    checked += 1
    open_lines = [call["line"] for call in report.get("openRemoveCalls") or []
                  if call.get("container") == "startRemove"]
    if len(open_lines) != 1 or not entry.get("line", 0) < open_lines[0]:
        raise ValueError(f"{PANEL} 必须先记录撤回前顺序再打开确认框")
    checked += 1
    if report.get("importSource") != "../data/queueFocusAfterRemoval":
        raise ValueError(f"{PANEL} 必须从数据模块导入 queueFocusAfterRemoval")
    if report.get("shadowDeclarations"):
        raise ValueError(f"{PANEL} 不得声明同名 queueFocusAfterRemoval 遮蔽导入")
    if not report.get("hookImport"):
        raise ValueError(f"{PANEL} 必须从 react 导入 useLayoutEffect")
    if report.get("hookShadow"):
        raise ValueError(f"{PANEL} 不得声明同名 useLayoutEffect 遮蔽导入")
    checked += 4
    if report.get("onClick") != "() => startRemove(item)":
        raise ValueError(f"{PANEL} 的撤回按钮 onClick 必须调用 startRemove(item)")
    checked += 1
    if report.get("rowTag") != "li":
        raise ValueError(f"{PANEL} 的队列行必须是 li")
    checked += 1
    if (report.get("panelReturnLine") is None
            or not report.get("settlementLine", 0) < report["panelReturnLine"]):
        raise ValueError(f"{PANEL} 的焦点结算 effect 必须先于面板卸载早退")
    checked += 1
    if not report.get("sliceCodePointsSource"):
        raise ValueError(f"{PANEL} 缺少按 Unicode 码点截断的 sliceCodePoints 函数")
    checked += 1
    if report.get("ariaLimit") != 80:
        raise ValueError(f"{PANEL} 的撤回按钮读屏标签上限必须为 80 个 Unicode 码点")
    checked += 1
    if report.get("previewLimit") != 120:
        raise ValueError(f"{PANEL} 的批量撤回预览上限必须为 120 个 Unicode 码点")
    checked += 1
    return checked


def _check_structure(report: dict) -> int:
    data = _read(TARGET)
    panel = _read(PANEL)
    count = _expect(DATA_FRAGMENTS, data, TARGET)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)
    count += _check_ast(report)
    return count


def _check_reverse() -> int:
    data = _read(TARGET)
    panel = _read(PANEL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        panel.count("focusAfterRemove.current = removeTarget.id;") != 1,
        "批量撤回不得记录单项焦点接管：`focusAfterRemove.current = removeTarget.id;` 只应出现一次",
    )
    _reject(
        panel.count("focusAfterRemove.current = null") != 3,
        "`focusAfterRemove.current = null` 应恰好出现 3 次（用户移开、成功落点、无相邻项）",
    )
    _reject(
        panel.count("removeOrder.current = [") != 1,
        "撤回前顺序只应在单项撤回入口记录一次",
    )
    _reject(
        panel.count("data-queue-remove={item.id}") != 1,
        "撤回按钮缺省只应渲染一次并携带条目 id",
    )
    _reject(
        panel.count("REMOVE_ARIA_INPUT_LIMIT") != 2,
        "撤回按钮读屏标签必须只定义并使用一次 80 码点上限",
    )
    _reject(
        panel.count("REMOVE_PREVIEW_INPUT_LIMIT") != 2,
        "批量撤回预览必须只定义并使用一次 120 码点上限",
    )
    _reject("safeSlice" in panel, "队列撤回文案不得退回 safeSlice")
    _reject(
        panel.count("sliceCodePoints(item.input,") != 2,
        "撤回按钮读屏标签与批量撤回预览必须各按 Unicode 码点截断一次",
    )
    aria_line = next((line for line in panel.splitlines() if "aria-label={`撤回排队消息：" in line), "")
    preview_line = next(
        (line for line in panel.splitlines() if "<p>{sliceCodePoints(item.input, REMOVE_PREVIEW_INPUT_LIMIT)}</p>" in line),
        "",
    )
    _reject(
        not aria_line or ".length" in aria_line or ".slice(" in aria_line,
        "撤回按钮读屏标签不得按 UTF-16 码元截断",
    )
    _reject(
        not preview_line or ".length" in preview_line or ".slice(" in preview_line,
        "批量撤回预览不得按 UTF-16 码元截断",
    )
    return 12


def _run_node(script: str, argument: Path, label: str) -> str:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", script, str(argument)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError(f"Node {label}超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            f"Node {label}失败，请核对 Node.js 24+ 与相关 TypeScript 源"
            + (f"：{detail[:400]}" if detail else "")
        ) from None
    return result.stdout


def _check_behaviors() -> int:
    payload = _run_node(NODE_SCRIPT, ROOT / TARGET, "队列撤回焦点试算")
    try:
        actual = json.loads(payload)
    except ValueError:
        raise ValueError("Node 未返回有效的队列撤回焦点结果") from None
    if not isinstance(actual, list):
        raise ValueError("Node 未返回队列撤回焦点列表")
    if len(actual) != len(EXPECTED):
        raise ValueError(f"队列撤回焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"队列撤回焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_settlement_behavior(report: dict) -> int:
    body = _strip_type_arguments(report["settlementBody"])
    script = SETTLEMENT_HARNESS.replace("__SETTLEMENT_BODY__", body)
    with tempfile.TemporaryDirectory() as directory:
        harness = Path(directory) / "settlement.mjs"
        harness.write_text(script, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness), str(ROOT / TARGET)],
                cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 队列撤回结算用例超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 队列撤回结算用例失败，请核对 Node.js 24+ 与 QueuePanel.tsx"
                + (f"：{detail[:400]}" if detail else "")
            ) from None
    payload = result.stdout
    try:
        actual = json.loads(payload)
    except ValueError:
        raise ValueError("Node 未返回有效的结算用例结果") from None
    if not isinstance(actual, list) or len(actual) != len(SETTLEMENT_EXPECTED):
        raise ValueError(f"结算用例数量变化：期望 {len(SETTLEMENT_EXPECTED)}，实际 {len(actual) if isinstance(actual, list) else '非列表'}")
    for index, (entry, (want_focus, want_pending)) in enumerate(zip(actual, SETTLEMENT_EXPECTED)):
        if entry.get("focused") != want_focus or entry.get("pending") != want_pending:
            raise ValueError(
                f"结算用例「{entry.get('label')}」不符：期望焦点 {want_focus!r}、待接管 {want_pending!r}，"
                f"实际 {entry.get('focused')!r}、{entry.get('pending')!r}"
            )
    return len(SETTLEMENT_EXPECTED)


def _check_truncation_behavior(report: dict) -> int:
    source = report.get("sliceCodePointsSource")
    aria_limit = report.get("ariaLimit")
    preview_limit = report.get("previewLimit")
    if not isinstance(source, str) or aria_limit != 80 or preview_limit != 120:
        raise ValueError(f"{PANEL} 缺少可执行的 80 / 120 码点截断函数或上限")
    script = (
        TRUNCATION_HARNESS
        .replace("__SLICE_FUNCTION__", source)
        .replace("__ARIA_LIMIT__", str(aria_limit))
        .replace("__PREVIEW_LIMIT__", str(preview_limit))
    )
    with tempfile.TemporaryDirectory() as directory:
        harness = Path(directory) / "truncation.ts"
        harness.write_text(script, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=directory, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 队列撤回截断用例超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 队列撤回截断用例失败，请核对 Node.js 24+ 与 QueuePanel.tsx"
                + (f"：{detail[:400]}" if detail else "")
            ) from None
    try:
        actual = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的队列撤回截断结果") from None
    if not isinstance(actual, dict):
        raise ValueError("Node 未返回队列撤回截断矩阵")
    total = 0
    for key, expected in TRUNCATION_EXPECTED.items():
        values = actual.get(key)
        if not isinstance(values, list) or len(values) != len(expected):
            raise ValueError(
                f"队列撤回截断 {key} 用例数量变化：期望 {len(expected)}，"
                f"实际 {len(values) if isinstance(values, list) else '非列表'}"
            )
        for index, (got, want) in enumerate(zip(values, expected)):
            if got != want:
                raise ValueError(f"队列撤回截断 {key} 第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
        total += len(expected)
    return total


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_queue_remove_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_queue_remove_focus.py")
    if "(#check_queue_remove_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_queue_remove_focus.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_remove_focus.py 检查 {summary}")


def check_queue_remove_focus() -> tuple[int, int]:
    report = _run_ast()
    structure = _check_structure(report)
    structure += _check_reverse()
    behavior = _check_behaviors()
    behavior += _check_settlement_behavior(report)
    behavior += _check_truncation_behavior(report)
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_queue_remove_focus()
    except (OSError, ValueError) as error:
        print(f"队列撤回焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"队列撤回焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
