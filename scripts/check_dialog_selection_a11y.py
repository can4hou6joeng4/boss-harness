#!/usr/bin/env python3
"""核对变更审阅与分支目标选择的程序化选中态。

`UnifiedDiffModal` 的「统一差异 / 并排对比」与文件列表此前只在 `className` 上写
`.selected`，`BranchDialog` 的分支端点与回合列表也只靠 `.selected` 区分目标：
读屏无法知道当前选中哪一项（`aria-pressed`），也无法把「当前所在位置」与
「已选为目标」分开（`aria-current="location"`）。这里用 TypeScript AST 直接读取
真实 JSX 属性与条件表达式，核对：

- 差异模式与文件按钮保有 `aria-pressed`，且与 `.selected` 同源；两个分组有明确
  的 `role="group"` 与 `aria-label`；
- 分支端点、会话开头与回合按钮通过 `aria-pressed` 暴露目标选择，通过
  `aria-current="location"` 只标出精确的当前位置；端点行仍用 `.current` 与
  「含当前位置」徽标表达 `containsLeaf`，不得把它误报成当前位置；
- 选择变化只更新状态与属性，不改变按钮的 `key`、不把按钮放进按选中态过滤或
  条件渲染的分支，避免焦点随重挂载丢失；
- 既有差异渲染、文件选择、分支计算与切换回调不被改写。

Node 直接编译并执行真实 JSX 中提取的条件表达式，覆盖选中 / 取消 / 当前 / 含当前
位置等状态矩阵，并对真实源码做变异测试，确认缺少或错绑属性都会被检出。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DIFF = "apps/desktop/src/renderer/src/components/UnifiedDiffModal.tsx"
BRANCH = "apps/desktop/src/renderer/src/components/BranchDialog.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

NODE_SCRIPT = r"""
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(process.cwd() + "/");
const ts = require("typescript");

const [diffFile, branchFile] = process.argv.slice(1);
const norm = value => value.replace(/\s+/g, " ").trim();
const unwrap = node => {
  let current = node;
  while (current && (ts.isParenthesizedExpression(current) || ts.isAsExpression(current)
    || ts.isNonNullExpression(current) || ts.isSatisfiesExpression(current))) {
    current = current.expression;
  }
  return current;
};

function attrValue(prop, sf) {
  if (!prop.initializer) return { kind: "bool", value: true, raw: "true", node: null };
  if (ts.isStringLiteral(prop.initializer)) {
    return { kind: "string", value: prop.initializer.text, raw: prop.initializer.getText(sf), node: prop.initializer };
  }
  if (ts.isJsxExpression(prop.initializer)) {
    const expr = prop.initializer.expression ? unwrap(prop.initializer.expression) : null;
    return {
      kind: "expr",
      value: expr ? norm(expr.getText(sf)) : "",
      raw: expr ? expr.getText(sf) : "",
      node: expr,
    };
  }
  return { kind: "other", value: norm(prop.initializer.getText(sf)), raw: prop.initializer.getText(sf), node: prop.initializer };
}

function openingOf(element) {
  return ts.isJsxElement(element) ? element.openingElement : element;
}

function attrsOf(opening, sf) {
  const attrs = {};
  const spreads = [];
  for (const prop of opening.attributes.properties) {
    if (ts.isJsxSpreadAttribute(prop)) {
      spreads.push(norm(prop.getText(sf)));
      continue;
    }
    if (!ts.isJsxAttribute(prop)) continue;
    attrs[prop.name.getText(sf)] = attrValue(prop, sf);
  }
  return { attrs, spreads };
}

function referencesAny(node, names) {
  let found = false;
  const visit = child => {
    if (!child || found) return;
    if (ts.isIdentifier(child) && names.has(child.text)) {
      found = true;
      return;
    }
    ts.forEachChild(child, visit);
  };
  visit(node);
  return found;
}

function callbackKeySource(callback, sf) {
  if (!callback) return null;
  let body = callback.body;
  if (body && ts.isBlock(body)) {
    const returned = body.statements.find(statement => ts.isReturnStatement(statement) && statement.expression);
    body = returned ? returned.expression : null;
  }
  body = body ? unwrap(body) : null;
  if (!body || (!ts.isJsxElement(body) && !ts.isJsxSelfClosingElement(body))) return null;
  const { attrs } = attrsOf(openingOf(body), sf);
  return attrs.key ? attrs.key.value : null;
}

function contextOf(node, parents, sf) {
  const conditionals = [];
  let mapInfo = null;
  let parentRow = null;
  let parentContainer = null;
  let cursor = node;
  while (cursor) {
    const parent = parents.get(cursor);
    if (!parent) break;
    if (ts.isBinaryExpression(parent) && parent.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken
      && cursor === parent.right) {
      conditionals.push(norm(parent.left.getText(sf)));
    }
    if (ts.isConditionalExpression(parent) && (cursor === parent.whenTrue || cursor === parent.whenFalse)) {
      conditionals.push(norm(parent.condition.getText(sf)));
    }
    if (!mapInfo && ts.isCallExpression(parent) && ts.isPropertyAccessExpression(parent.expression)
      && parent.expression.name.text === "map" && parent.arguments[0]) {
      const callback = parent.arguments[0];
      if (cursor === callback || (cursor.pos >= callback.pos && cursor.end <= callback.end)) {
        mapInfo = {
          source: norm(parent.expression.expression.getText(sf)),
          key: callbackKeySource(callback, sf),
        };
      }
    }
    if ((ts.isJsxElement(parent) || ts.isJsxSelfClosingElement(parent)) && !parentContainer) {
      const opening = openingOf(parent);
      const { attrs } = attrsOf(opening, sf);
      const cls = attrs.className && attrs.className.kind === "string" ? attrs.className.value : null;
      if (cls === "segmented-control" || cls === "diff-file-list") parentContainer = cls;
      if (!parentRow && (attrs["data-branch-endpoint"] || attrs["data-branch-turn"])) {
        parentRow = {
          className: attrs.className ? attrs.className.value : "",
          classNameNode: attrs.className ? attrs.className.node : null,
          key: attrs.key ? attrs.key.value : null,
          endpoint: attrs["data-branch-endpoint"] ? attrs["data-branch-endpoint"].value : null,
          turn: attrs["data-branch-turn"] ? attrs["data-branch-turn"].value : null,
          turnKind: attrs["data-branch-turn"] ? attrs["data-branch-turn"].kind : null,
          spreads: [],
          conditionals: [],
        };
      }
    }
    cursor = parent;
  }
  return { conditionals, mapInfo, parentRow, parentContainer };
}

function parseFile(path, source) {
  const sf = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const parents = new Map();
  const walk = (node, parent = null) => {
    parents.set(node, parent);
    ts.forEachChild(node, child => walk(child, node));
  };
  walk(sf);
  return { sf, parents };
}

function collectFacts(path, source, kind) {
  const { sf, parents } = parseFile(path, source);
  const containers = [];
  const rows = [];
  const buttons = [];
  const confirms = [];
  const walk = node => {
    if (ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node)) {
      const opening = openingOf(node);
      const tag = opening.tagName.getText(sf);
      const { attrs, spreads } = attrsOf(opening, sf);
      const cls = attrs.className && attrs.className.kind === "string" ? attrs.className.value : null;
      const context = contextOf(node, parents, sf);
      if (kind === "diff" && (cls === "segmented-control" || cls === "diff-file-list")) {
        containers.push({
          className: cls,
          role: attrs.role && attrs.role.kind === "string" ? attrs.role.value : null,
          ariaLabel: attrs["aria-label"] && attrs["aria-label"].kind === "string" ? attrs["aria-label"].value : null,
          spreads,
          conditionals: context.conditionals,
        });
      }
      if (kind === "branch" && cls === "branch-confirm") {
        confirms.push({ conditionals: context.conditionals, spreads });
      }
      if (kind === "branch" && (attrs["data-branch-endpoint"] || attrs["data-branch-turn"])) {
        const row = {
          className: attrs.className ? attrs.className.value : "",
          classNameNode: attrs.className ? attrs.className.node : null,
          key: attrs.key ? attrs.key.value : null,
          keyNode: attrs.key ? attrs.key.node : null,
          endpoint: attrs["data-branch-endpoint"] ? attrs["data-branch-endpoint"].value : null,
          turn: attrs["data-branch-turn"] ? attrs["data-branch-turn"].value : null,
          turnKind: attrs["data-branch-turn"] ? attrs["data-branch-turn"].kind : null,
          spreads,
          conditionals: context.conditionals,
          mapInfo: context.mapInfo,
        };
        rows.push(row);
      }
      if (tag === "button") {
        let text = "";
        if (ts.isJsxElement(node)) {
          for (const child of node.children) {
            if (ts.isJsxText(child)) text += child.getText(sf);
          }
        }
        buttons.push({
          attrs,
          spreads,
          conditionals: context.conditionals,
          mapInfo: context.mapInfo,
          parentRow: context.parentRow,
          parentContainer: context.parentContainer,
          text: norm(text),
        });
      }
    }
    ts.forEachChild(node, walk);
  };
  walk(sf);
  return { containers, rows, buttons, confirms, source, sf };
}

const compile = (raw, names, label) => {
  try {
    return new Function(...names, `return (${raw});`);
  } catch (error) {
    throw new Error(`无法编译${label}：${raw}（${error.message}）`);
  }
};

const evaluateRaw = (raw, names, values, label) => {
  const fn = compile(raw, names, label);
  return fn(...names.map(name => values[name]));
};

const asExpr = (info, label) => {
  if (!info || info.kind !== "expr" || !info.node) throw new Error(`${label}必须是对应表达式`);
  return info;
};

const isBoolean = value => typeof value === "boolean";

function ariaCurrentParts(attr, label) {
  const info = asExpr(attr, label);
  const node = info.node;
  if (!ts.isConditionalExpression(node)) throw new Error(`${label}必须写成条件分支`);
  if (!ts.isStringLiteral(node.whenTrue) || node.whenTrue.text !== "location") {
    throw new Error(`${label}的真分支必须是 "location"`);
  }
  if (!ts.isIdentifier(node.whenFalse) || node.whenFalse.text !== "undefined") {
    throw new Error(`${label}的假分支必须是 undefined`);
  }
  return { testRaw: node.condition.getText(attr.evalSf ?? node.getSourceFile()), testNode: node.condition };
}

function validate(diffSource, branchSource) {
  const failures = [];
  let structures = 0;
  const behaviors = [];
  const check = (label, condition) => {
    structures += 1;
    if (!condition) failures.push(label);
  };
  const behavior = (name, run) => {
    try {
      const detail = run();
      behaviors.push({ name, ok: detail === true || detail === undefined, detail: detail === true || detail === undefined ? "" : String(detail) });
    } catch (error) {
      behaviors.push({ name, ok: false, detail: error.message });
    }
  };
  if (failures.length) return { failures, structures, behaviors };

  let diff;
  let branch;
  try {
    diff = collectFacts(diffFile, diffSource, "diff");
    branch = collectFacts(branchFile, branchSource, "branch");
  } catch (error) {
    return { failures: [`无法解析组件：${error.message}`], structures, behaviors };
  }
  const diffModeContainer = diff.containers.find(container => container.className === "segmented-control");
  const diffFileContainer = diff.containers.find(container => container.className === "diff-file-list");
  check("缺少差异模式分组容器", Boolean(diffModeContainer));
  check("差异模式分组必须 role=group", diffModeContainer?.role === "group");
  check("差异模式分组必须 aria-label=差异模式", diffModeContainer?.ariaLabel === "差异模式");
  check("差异模式分组不得带展开属性", Boolean(diffModeContainer && diffModeContainer.spreads.length === 0));
  check("缺少变更文件分组容器", Boolean(diffFileContainer));
  check("变更文件分组必须 role=group", diffFileContainer?.role === "group");
  check("变更文件分组必须 aria-label=变更文件", diffFileContainer?.ariaLabel === "变更文件");
  check("变更文件分组不得带展开属性", Boolean(diffFileContainer && diffFileContainer.spreads.length === 0));

  const modeButtons = diff.buttons.filter(button => button.parentContainer === "segmented-control");
  const fileButtons = diff.buttons.filter(button => button.parentContainer === "diff-file-list");
  check("差异模式按钮必须恰有两个", modeButtons.length === 2);
  const unified = modeButtons.find(button => button.text === "统一差异");
  const split = modeButtons.find(button => button.text === "并排对比");
  check("缺少统一差异模式按钮", Boolean(unified));
  check("缺少并排对比模式按钮", Boolean(split));
  for (const [label, button] of [["统一差异", unified], ["并排对比", split]]) {
    if (!button) continue;
    check(`${label}按钮必须 type=button`, button.attrs.type?.kind === "string" && button.attrs.type.value === "button");
    check(`${label}按钮必须带 aria-pressed`, Boolean(button.attrs["aria-pressed"]));
    check(`${label}按钮必须带 className 表达式`, Boolean(button.attrs.className?.node));
    check(`${label}按钮不得带展开属性`, button.spreads.length === 0);
    check(`${label}按钮不得条件渲染`, button.conditionals.length === 0);
  }
  check("统一差异按钮仍调用 setMode(\"unified\")", unified?.attrs.onClick?.value === "() => setMode(\"unified\")");
  check("并排对比按钮仍调用 setMode(\"split\")", split?.attrs.onClick?.value === "() => setMode(\"split\")");

  check("变更文件按钮必须恰有一个模板", fileButtons.length === 1);
  const fileButton = fileButtons[0];
  check("变更文件按钮必须 type=button", fileButton?.attrs.type?.kind === "string" && fileButton.attrs.type.value === "button");
  check("变更文件按钮必须带 aria-pressed", Boolean(fileButton?.attrs["aria-pressed"]));
  check("变更文件按钮必须带 className 表达式", Boolean(fileButton?.attrs.className?.node));
  check("变更文件按钮不得带展开属性", Boolean(fileButton && fileButton.spreads.length === 0));
  check("变更文件按钮不得条件渲染", Boolean(fileButton && fileButton.conditionals.length === 0));
  check("变更文件列表必须映射 files", fileButton?.mapInfo?.source === "files");
  check("变更文件按钮 key 必须用 item.name", fileButton?.attrs.key?.value === "item.name");
  check("变更文件按钮 key 不得依赖选中态", Boolean(fileButton?.attrs.key?.node
    && !referencesAny(fileButton.attrs.key.node, new Set(["file", "selected", "mode", "target"]))));
  check("变更文件按钮仍先选中文件再重置复制状态",
    fileButton?.attrs.onClick?.value === "() => { setSelected(index); clipboard.reset(); }");
  check("差异内容仍由 PREVIEW_LINES 派生",
    diffSource.includes("const content = preview && file ? PREVIEW_LINES[file.name] : undefined;"));
  check("并排与统一差异渲染分支保持不变",
    diffSource.includes("mode === \"split\" ? <>{[content.before, content.after].map")
    && diffSource.includes("[...content.before.map(text => ({ text, add: false })), ...content.after.map(text => ({ text, add: true }))].map"));

  const endpointRows = branch.rows.filter(row => row.endpoint !== null);
  const rootRows = branch.rows.filter(row => row.turnKind === "string" && row.turn === "root");
  const turnRows = branch.rows.filter(row => row.turnKind === "expr");
  check("分支端点行必须恰有一个模板", endpointRows.length === 1);
  check("会话开头行必须恰有一个", rootRows.length === 1);
  check("当前分支回合行必须恰有一个模板", turnRows.length === 1);
  const endpointRow = endpointRows[0];
  const rootRow = rootRows[0];
  const turnRow = turnRows[0];
  check("分支端点行 key 必须用 endpoint.turnId", endpointRow?.key === "endpoint.turnId");
  check("分支端点行不得带展开属性", Boolean(endpointRow && endpointRow.spreads.length === 0));
  check("分支端点行不得条件渲染", Boolean(endpointRow && endpointRow.conditionals.length === 0));
  check("分支端点列表必须映射 state.endpoints", endpointRow?.mapInfo?.source === "state.endpoints");
  check("分支端点列表 map key 必须用 endpoint.turnId", endpointRow?.mapInfo?.key === "endpoint.turnId");
  check("会话开头行不得带展开属性", Boolean(rootRow && rootRow.spreads.length === 0));
  check("会话开头行不得条件渲染", Boolean(rootRow && rootRow.conditionals.length === 0));
  check("当前分支回合行 key 必须用 turn.turnId", turnRow?.key === "turn.turnId");
  check("当前分支回合行不得带展开属性", Boolean(turnRow && turnRow.spreads.length === 0));
  check("当前分支回合行不得条件渲染", Boolean(turnRow && turnRow.conditionals.length === 0));
  check("当前分支回合列表必须映射 turns", turnRow?.mapInfo?.source === "turns");
  check("当前分支回合列表 map key 必须用 turn.turnId", turnRow?.mapInfo?.key === "turn.turnId");

  const endpointButton = branch.buttons.find(button => button.parentRow?.endpoint === "endpoint.turnId");
  const rootButton = branch.buttons.find(button => button.parentRow?.turn === "root");
  const turnButton = branch.buttons.find(button => button.parentRow?.turn === "turn.turnId");
  for (const [label, button] of [["分支端点", endpointButton], ["会话开头", rootButton], ["当前分支回合", turnButton]]) {
    check(`${label}目标按钮必须存在`, Boolean(button));
    if (!button) continue;
    check(`${label}目标按钮必须 type=button`, button.attrs.type?.kind === "string" && button.attrs.type.value === "button");
    check(`${label}目标按钮必须带 aria-pressed`, Boolean(button.attrs["aria-pressed"]));
    check(`${label}目标按钮必须带 aria-current`, Boolean(button.attrs["aria-current"]));
    check(`${label}目标按钮不得带展开属性`, button.spreads.length === 0);
    check(`${label}目标按钮不得条件渲染`, button.conditionals.length === 0);
  }
  check("分支端点按钮点击仍设置 endpointTarget",
    endpointButton?.attrs.onClick?.value === "() => setTarget(endpointTarget(endpoint, index))");
  check("会话开头按钮点击仍设置会话开头目标",
    rootButton?.attrs.onClick?.value === "() => setTarget({ turnId: null, label: \"会话开头\", abandons: true })");
  check("当前分支回合按钮点击仍设置对应回合目标",
    turnButton?.attrs.onClick?.value
      === "() => setTarget({ turnId: turn.turnId, label: `第 ${formatCount(index + 1)} 回合之后`, abandons: true })");
  check("分支端点目标仍按 containsLeaf 计算是否放弃分支",
    branchSource.includes("abandons: !endpoint.containsLeaf });"));
  check("分支回合筛选仍只排除未结束回合",
    branchSource.includes("const turns = state.turns.filter(turn => isSettledTurn(turn.status));"));
  check("分支确认仍经 onSwitch 提交且保留摘要参数",
    branchSource.includes("const ok = await onSwitch(target.turnId, summarize && !summaryBlocked);"));
  check("确认区必须恰有一处并仅在 target 存在时渲染",
    branch.confirms.length === 1 && branch.confirms[0].conditionals.length === 1
    && branch.confirms[0].conditionals[0] === "target" && branch.confirms[0].spreads.length === 0);

  for (const [label, button] of [["分支端点", endpointButton], ["会话开头", rootButton], ["当前分支回合", turnButton]]) {
    if (!button) continue;
    check(`${label} aria-pressed 不得引用 containsLeaf`,
      Boolean(button.attrs["aria-pressed"]?.node
        && !referencesAny(button.attrs["aria-pressed"].node, new Set(["containsLeaf"]))));
    check(`${label} aria-current 不得引用 containsLeaf`,
      Boolean(button.attrs["aria-current"]?.node
        && !referencesAny(button.attrs["aria-current"].node, new Set(["containsLeaf"]))));
    check(`${label} aria-current 不得引用 target`,
      Boolean(button.attrs["aria-current"]?.node
        && !referencesAny(button.attrs["aria-current"].node, new Set(["target"]))));
  }

  const context = { diff, branch, endpointButton, rootButton, turnButton, endpointRow, rootRow, turnRow };

  const compileAttr = (attr, names, values, label) => {
    const info = asExpr(attr, label);
    return evaluateRaw(info.raw, names, values, label);
  };
  const renderClass = (attr, names, values, label) => {
    const info = attr;
    if (!info || info.kind !== "expr" || !info.node) throw new Error(`${label}缺少 className 表达式`);
    return evaluateRaw(info.raw, names, values, label);
  };
  const hasClass = (value, token) => typeof value === "string" && value.split(/\s+/).includes(token);

  const modeNames = ["mode"];
  for (const mode of ["unified", "split", "other", undefined]) {
    behavior(`差异模式=${String(mode)} 的选中态与视觉类同步`, () => {
      const states = { mode };
      const unifiedPressed = compileAttr(unified.attrs["aria-pressed"], modeNames, states, "统一差异 aria-pressed");
      const splitPressed = compileAttr(split.attrs["aria-pressed"], modeNames, states, "并排对比 aria-pressed");
      const unifiedClass = renderClass(unified.attrs.className, modeNames, states, "统一差异 className");
      const splitClass = renderClass(split.attrs.className, modeNames, states, "并排对比 className");
      if (!isBoolean(unifiedPressed) || !isBoolean(splitPressed)) return "aria-pressed 必须返回布尔值";
      if (!isBoolean(hasClass(unifiedClass, "selected")) || !isBoolean(hasClass(splitClass, "selected"))) return "className 无法判断 selected";
      if (hasClass(unifiedClass, "selected") !== unifiedPressed) return "统一差异 selected 与 aria-pressed 不一致";
      if (hasClass(splitClass, "selected") !== splitPressed) return "并排对比 selected 与 aria-pressed 不一致";
      if (mode === "unified" && !(unifiedPressed && !splitPressed)) return "统一差异模式下必须只选统一差异";
      if (mode === "split" && !(!unifiedPressed && splitPressed)) return "并排对比模式下必须只选并排对比";
      if ((mode === "other" || mode === undefined) && (unifiedPressed || splitPressed)) return "非法模式下不应有模式被选中";
      return true;
    });
  }

  const fileNames = ["file", "item", "selected", "index"];
  const fileCases = [
    { label: "匹配文件", file: { name: "a.md" }, item: { name: "a.md" }, selected: 0, index: 0, want: true },
    { label: "另一文件", file: { name: "b.md" }, item: { name: "a.md" }, selected: 1, index: 0, want: false },
    { label: "无当前文件", file: undefined, item: { name: "a.md" }, selected: 0, index: 0, want: false },
    { label: "文件为空", file: null, item: { name: "a.md" }, selected: 0, index: 0, want: false },
    { label: "空文件名匹配", file: { name: "" }, item: { name: "" }, selected: 0, index: 0, want: true },
  ];
  for (const scenario of fileCases) {
    behavior(`文件选择「${scenario.label}」的选中态与视觉类同步`, () => {
      const states = scenario;
      const pressed = compileAttr(fileButton.attrs["aria-pressed"], fileNames, states, "文件按钮 aria-pressed");
      const cls = renderClass(fileButton.attrs.className, fileNames, states, "文件按钮 className");
      if (!isBoolean(pressed)) return "aria-pressed 必须返回布尔值";
      if (hasClass(cls, "selected") !== pressed) return "文件按钮 selected 与 aria-pressed 不一致";
      if (pressed !== scenario.want) return `期望选中=${scenario.want}，实际 ${pressed}`;
      return true;
    });
  }

  const endpointNames = ["target", "endpoint", "block"];
  const endpointScenarios = [
    { target: { turnId: "t1" }, endpoint: { turnId: "t1", isLeaf: true, containsLeaf: true, selectable: true }, block: null,
      pressed: true, current: "location", rowCurrent: true, disabled: true },
    { target: { turnId: "t2" }, endpoint: { turnId: "t1", isLeaf: true, containsLeaf: true, selectable: true }, block: null,
      pressed: false, current: "location", rowCurrent: true, disabled: true },
    { target: { turnId: "t1" }, endpoint: { turnId: "t1", isLeaf: false, containsLeaf: true, selectable: true }, block: null,
      pressed: true, current: undefined, rowCurrent: true, disabled: false },
    { target: null, endpoint: { turnId: "t1", isLeaf: false, containsLeaf: true, selectable: true }, block: null,
      pressed: false, current: undefined, rowCurrent: true, disabled: false },
    { target: { turnId: "t1" }, endpoint: { turnId: "t1", isLeaf: false, containsLeaf: false, selectable: true }, block: null,
      pressed: true, current: undefined, rowCurrent: false, disabled: false },
    { target: { turnId: "t1" }, endpoint: { turnId: "t1", isLeaf: true, containsLeaf: true, selectable: true }, block: "运行中",
      pressed: true, current: "location", rowCurrent: true, disabled: true },
    { target: { turnId: "t1" }, endpoint: { turnId: "t1", isLeaf: false, containsLeaf: false, selectable: false }, block: null,
      pressed: true, current: undefined, rowCurrent: false, disabled: true },
    { target: { turnId: "t1" }, endpoint: { turnId: "t1", isLeaf: false, containsLeaf: false, selectable: true }, block: "运行中",
      pressed: true, current: undefined, rowCurrent: false, disabled: true },
  ];
  for (const [index, scenario] of endpointScenarios.entries()) {
    behavior(`分支端点状态 ${index + 1} 的选择 / 位置 / 禁用语义`, () => {
      const states = scenario;
      const pressed = compileAttr(endpointButton.attrs["aria-pressed"], endpointNames, states, "端点 aria-pressed");
      const current = compileAttr(endpointButton.attrs["aria-current"], endpointNames, states, "端点 aria-current");
      const disabled = compileAttr(endpointButton.attrs.disabled, endpointNames, states, "端点 disabled");
      const cls = renderClass(endpointButton.parentRow.classNameNode ? { kind: "expr", raw: endpointButton.parentRow.className, node: endpointButton.parentRow.classNameNode } : null,
        endpointNames, states, "端点行 className");
      if (pressed !== scenario.pressed) return `aria-pressed 期望 ${scenario.pressed}，实际 ${pressed}`;
      if (hasClass(cls, "selected") !== pressed) return "端点行 selected 与 aria-pressed 不一致";
      if (current !== scenario.current) return `aria-current 期望 ${String(scenario.current)}，实际 ${String(current)}`;
      if (hasClass(cls, "current") !== scenario.rowCurrent) return "端点行 current 与 containsLeaf / isLeaf 关系不符";
      if (disabled !== scenario.disabled) return `disabled 期望 ${scenario.disabled}，实际 ${disabled}`;
      if (scenario.endpoint.containsLeaf && !scenario.endpoint.isLeaf && current === "location") {
        return "containsLeaf 不得被误报为精确当前位置";
      }
      return true;
    });
  }

  const rootNames = ["target", "state", "block"];
  const rootScenarios = [
    { target: { turnId: null }, state: { leafTurnId: null }, block: null, pressed: true, current: "location", disabled: true },
    { target: { turnId: "t1" }, state: { leafTurnId: null }, block: null, pressed: false, current: "location", disabled: true },
    { target: { turnId: null }, state: { leafTurnId: "t1" }, block: null, pressed: true, current: undefined, disabled: false },
    { target: null, state: { leafTurnId: "t1" }, block: null, pressed: false, current: undefined, disabled: false },
    { target: { turnId: null }, state: { leafTurnId: "t1" }, block: "运行中", pressed: true, current: undefined, disabled: true },
  ];
  for (const [index, scenario] of rootScenarios.entries()) {
    behavior(`会话开头状态 ${index + 1} 的选择 / 位置 / 禁用语义`, () => {
      const states = scenario;
      const pressed = compileAttr(rootButton.attrs["aria-pressed"], rootNames, states, "会话开头 aria-pressed");
      const current = compileAttr(rootButton.attrs["aria-current"], rootNames, states, "会话开头 aria-current");
      const disabled = compileAttr(rootButton.attrs.disabled, rootNames, states, "会话开头 disabled");
      const cls = renderClass({ kind: "expr", raw: rootRow.className, node: rootRow.classNameNode },
        rootNames, states, "会话开头行 className");
      if (hasClass(cls, "selected") !== pressed) return "会话开头行 selected 与 aria-pressed 不一致";
      if (pressed !== scenario.pressed) return `aria-pressed 期望 ${scenario.pressed}，实际 ${pressed}`;
      if (current !== scenario.current) return `aria-current 期望 ${String(scenario.current)}，实际 ${String(current)}`;
      if (disabled !== scenario.disabled) return `disabled 期望 ${scenario.disabled}，实际 ${disabled}`;
      return true;
    });
  }

  const turnNames = ["target", "turn", "state", "block"];
  const turnScenarios = [
    { target: { turnId: "t1" }, turn: { turnId: "t1" }, state: { leafTurnId: "t1" }, block: null,
      pressed: true, current: "location", disabled: true },
    { target: { turnId: "t2" }, turn: { turnId: "t1" }, state: { leafTurnId: "t1" }, block: null,
      pressed: false, current: "location", disabled: true },
    { target: { turnId: "t1" }, turn: { turnId: "t2" }, state: { leafTurnId: "t1" }, block: null,
      pressed: false, current: undefined, disabled: false },
    { target: null, turn: { turnId: "t1" }, state: { leafTurnId: "t2" }, block: null,
      pressed: false, current: undefined, disabled: false },
    { target: { turnId: "t1" }, turn: { turnId: "t1" }, state: { leafTurnId: "t2" }, block: "运行中",
      pressed: true, current: undefined, disabled: true },
  ];
  for (const [index, scenario] of turnScenarios.entries()) {
    behavior(`当前分支回合状态 ${index + 1} 的选择 / 位置 / 禁用语义`, () => {
      const states = scenario;
      const pressed = compileAttr(turnButton.attrs["aria-pressed"], turnNames, states, "回合 aria-pressed");
      const current = compileAttr(turnButton.attrs["aria-current"], turnNames, states, "回合 aria-current");
      const disabled = compileAttr(turnButton.attrs.disabled, turnNames, states, "回合 disabled");
      const cls = renderClass({ kind: "expr", raw: turnRow.className, node: turnRow.classNameNode },
        turnNames, states, "回合行 className");
      if (hasClass(cls, "selected") !== pressed) return "回合行 selected 与 aria-pressed 不一致";
      if (pressed !== scenario.pressed) return `aria-pressed 期望 ${scenario.pressed}，实际 ${pressed}`;
      if (current !== scenario.current) return `aria-current 期望 ${String(scenario.current)}，实际 ${String(current)}`;
      if (hasClass(cls, "current") !== (scenario.turn.turnId === scenario.state.leafTurnId)) {
        return "回合行 current 与当前位置不一致";
      }
      if (disabled !== scenario.disabled) return `disabled 期望 ${scenario.disabled}，实际 ${disabled}`;
      return true;
    });
  }

  behavior("确认区随 target 出现与消失一致", () => {
    const raw = branch.confirms[0].conditionals[0];
    const whenNone = evaluateRaw(raw, ["target"], { target: null }, "确认区条件");
    const whenSome = evaluateRaw(raw, ["target"], { target: { turnId: "t1" } }, "确认区条件");
    if (!(whenNone === null || whenNone === undefined || whenNone === false)) {
      return `target 为空时确认区条件应为假，实际 ${String(whenNone)}`;
    }
    if (!whenSome) return `选择目标后确认区条件应为真，实际 ${String(whenSome)}`;
    return true;
  });

  behavior("取消再重选目标时端点按钮 key 不变", () => {
    const key = endpointRow.keyNode;
    const values = [
      { target: { turnId: "t1" }, endpoint: { turnId: "t1" } },
      { target: null, endpoint: { turnId: "t1" } },
      { target: { turnId: "t2" }, endpoint: { turnId: "t1" } },
    ];
    const keys = values.map(value => evaluateRaw(key.getText(key.getSourceFile()), ["target", "endpoint"], value, "端点 key"));
    return keys.every(item => item === "t1") ? true : `端点 key 随选择变化：${JSON.stringify(keys)}`;
  });
  behavior("取消再重选目标时回合按钮 key 不变", () => {
    const key = turnRow.keyNode;
    const values = [
      { target: { turnId: "t1" }, turn: { turnId: "t1" } },
      { target: null, turn: { turnId: "t1" } },
      { target: { turnId: "t2" }, turn: { turnId: "t1" } },
    ];
    const keys = values.map(value => evaluateRaw(key.getText(key.getSourceFile()), ["target", "turn"], value, "回合 key"));
    return keys.every(item => item === "t1") ? true : `回合 key 随选择变化：${JSON.stringify(keys)}`;
  });
  behavior("文件选择切换时文件按钮 key 不变", () => {
    const key = fileButton.attrs.key.node;
    const values = [
      { file: { name: "a.md" }, item: { name: "a.md" } },
      { file: { name: "b.md" }, item: { name: "a.md" } },
      { file: undefined, item: { name: "a.md" } },
    ];
    const keys = values.map(value => evaluateRaw(key.getText(key.getSourceFile()), ["file", "item"], value, "文件 key"));
    return keys.every(item => item === "a.md") ? true : `文件 key 随选择变化：${JSON.stringify(keys)}`;
  });

  for (const entry of behaviors) {
    if (!entry.ok) {
      failures.push(`行为用例失败：${entry.name}${entry.detail ? `（${entry.detail}）` : ""}`);
    }
  }
  return { failures, structures, behaviors };
}

const replaceOnce = (source, before, after, label) => {
  const count = source.split(before).length - 1;
  if (count !== 1) throw new Error(`${label}片段出现 ${count} 次，期望 1 次：${before}`);
  return source.replace(before, after);
};

const diffSource = readFileSync(diffFile, "utf8");
const branchSource = readFileSync(branchFile, "utf8");
const result = validate(diffSource, branchSource);
const failures = [...result.failures];
let behaviors = result.behaviors;

const mutations = [
  {
    name: "差异模式缺少 aria-pressed",
    expect: "统一差异按钮必须带 aria-pressed",
    apply: () => ({ diff: replaceOnce(diffSource, 'aria-pressed={mode === "unified"}', "", "统一差异 aria-pressed"), branch: branchSource }),
  },
  {
    name: "差异模式 aria-pressed 绑错模式",
    expect: "统一差异 selected 与 aria-pressed 不一致",
    apply: () => ({
      diff: replaceOnce(diffSource, 'aria-pressed={mode === "unified"}', 'aria-pressed={mode === "split"}', "统一差异 aria-pressed"),
      branch: branchSource,
    }),
  },
  {
    name: "文件按钮缺少 aria-pressed",
    expect: "变更文件按钮必须带 aria-pressed",
    apply: () => ({ diff: replaceOnce(diffSource, "aria-pressed={file?.name === item.name}", "", "文件 aria-pressed"), branch: branchSource }),
  },
  {
    name: "文件按钮 aria-pressed 绑错到下标",
    expect: "文件按钮 selected 与 aria-pressed 不一致",
    apply: () => ({
      diff: replaceOnce(diffSource, "aria-pressed={file?.name === item.name}", "aria-pressed={index === selected}", "文件 aria-pressed"),
      branch: branchSource,
    }),
  },
  {
    name: "文件按钮 key 依赖当前文件",
    expect: "变更文件按钮 key 必须用 item.name",
    apply: () => ({ diff: replaceOnce(diffSource, "key={item.name}", "key={file?.name}", "文件 key"), branch: branchSource }),
  },
  {
    name: "差异模式分组标签含糊",
    expect: "差异模式分组必须 aria-label=差异模式",
    apply: () => ({ diff: replaceOnce(diffSource, 'aria-label="差异模式"', 'aria-label="模式"', "模式分组标签"), branch: branchSource }),
  },
  {
    name: "变更文件分组缺少标签",
    expect: "变更文件分组必须 aria-label=变更文件",
    apply: () => ({ diff: replaceOnce(diffSource, ' role="group" aria-label="变更文件"', "", "文件分组建模"), branch: branchSource }),
  },
  {
    name: "选择文件后不再重置复制状态",
    expect: "变更文件按钮仍先选中文件再重置复制状态",
    apply: () => ({
      diff: replaceOnce(diffSource, "onClick={() => { setSelected(index); clipboard.reset(); }}", "onClick={() => { setSelected(index); }}", "文件点击"),
      branch: branchSource,
    }),
  },
  {
    name: "差异渲染绕过 PREVIEW_LINES",
    expect: "差异内容仍由 PREVIEW_LINES 派生",
    apply: () => ({
      diff: replaceOnce(diffSource, "const content = preview && file ? PREVIEW_LINES[file.name] : undefined;",
        "const content = preview && file ? undefined : undefined;", "差异内容来源"),
      branch: branchSource,
    }),
  },
  {
    name: "分支端点缺少 aria-pressed",
    expect: "分支端点目标按钮必须带 aria-pressed",
    apply: () => ({ diff: diffSource, branch: replaceOnce(branchSource, "aria-pressed={target?.turnId === endpoint.turnId}", "", "端点 aria-pressed") }),
  },
  {
    name: "分支端点 aria-pressed 误用 containsLeaf",
    expect: "aria-pressed 不得引用 containsLeaf",
    apply: () => ({
      diff: diffSource,
      branch: replaceOnce(branchSource, "aria-pressed={target?.turnId === endpoint.turnId}", "aria-pressed={endpoint.containsLeaf}", "端点 aria-pressed"),
    }),
  },
  {
    name: "分支端点 aria-current 误用 containsLeaf",
    expect: "aria-current 不得引用 containsLeaf",
    apply: () => ({
      diff: diffSource,
      branch: replaceOnce(branchSource, 'aria-current={endpoint.isLeaf ? "location" : undefined}', 'aria-current={endpoint.containsLeaf ? "location" : undefined}', "端点 aria-current"),
    }),
  },
  {
    name: "分支端点 aria-current 混同已选目标",
    expect: "aria-current 不得引用 target",
    apply: () => ({
      diff: diffSource,
      branch: replaceOnce(branchSource, 'aria-current={endpoint.isLeaf ? "location" : undefined}', 'aria-current={target?.turnId === endpoint.turnId ? "location" : undefined}', "端点 aria-current"),
    }),
  },
  {
    name: "会话开头 aria-pressed 只判断是否有目标",
    expect: "会话开头行 selected 与 aria-pressed 不一致",
    apply: () => ({ diff: diffSource, branch: replaceOnce(branchSource, "aria-pressed={target?.turnId === null}", "aria-pressed={Boolean(target)}", "会话开头 aria-pressed") }),
  },
  {
    name: "会话开头缺少 aria-current",
    expect: "会话开头目标按钮必须带 aria-current",
    apply: () => ({ diff: diffSource, branch: replaceOnce(branchSource, 'aria-current={state.leafTurnId === null ? "location" : undefined}', "", "会话开头 aria-current") }),
  },
  {
    name: "回合 aria-pressed 只判断是否有目标",
    expect: "回合行 selected 与 aria-pressed 不一致",
    apply: () => ({ diff: diffSource, branch: replaceOnce(branchSource, "aria-pressed={target?.turnId === turn.turnId}", "aria-pressed={Boolean(target)}", "回合 aria-pressed") }),
  },
  {
    name: "回合 aria-current 混同已选目标",
    expect: "aria-current 不得引用 target",
    apply: () => ({
      diff: diffSource,
      branch: replaceOnce(branchSource, 'aria-current={turn.turnId === state.leafTurnId ? "location" : undefined}', 'aria-current={Boolean(target) ? "location" : undefined}', "回合 aria-current"),
    }),
  },
  {
    name: "分支端点行 key 随目标变化",
    expect: "分支端点行 key 必须用 endpoint.turnId",
    apply: () => ({ diff: diffSource, branch: replaceOnce(branchSource, "key={endpoint.turnId}", "key={target?.turnId ?? endpoint.turnId}", "端点 key") }),
  },
  {
    name: "确认区不再由 target 条件渲染",
    expect: "确认区必须恰有一处并仅在 target 存在时渲染",
    apply: () => ({
      diff: diffSource,
      branch: replaceOnce(branchSource, '{target && <section className="branch-confirm"', '{true && <section className="branch-confirm"', "确认区条件"),
    }),
  },
  {
    name: "回合列表按选中目标过滤",
    expect: "分支回合筛选仍只排除未结束回合",
    apply: () => ({
      diff: diffSource,
      branch: replaceOnce(branchSource, "const turns = state.turns.filter(turn => isSettledTurn(turn.status));",
        "const turns = state.turns.filter(turn => isSettledTurn(turn.status) && turn.turnId !== target?.turnId);", "回合筛选"),
    }),
  },
  {
    name: "分支放弃判定改用 isLeaf",
    expect: "分支端点目标仍按 containsLeaf 计算是否放弃分支",
    apply: () => ({ diff: diffSource, branch: replaceOnce(branchSource, "abandons: !endpoint.containsLeaf });", "abandons: endpoint.isLeaf });", "分支放弃判定") }),
  },
];

for (const mutation of mutations) {
  behaviors = [...behaviors, { name: `变异检出：${mutation.name}`, ok: true, detail: "" }];
  try {
    const changed = mutation.apply();
    if (changed.diff === diffSource && changed.branch === branchSource) {
      throw new Error("变异未生效");
    }
    const mutated = validate(changed.diff, changed.branch);
    if (mutated.failures.length === 0) {
      failures.push(`变异未被检出：${mutation.name}`);
    } else if (mutation.expect && !mutated.failures.some(item => item.includes(mutation.expect))) {
      failures.push(`变异「${mutation.name}」未命中预期断言「${mutation.expect}」；实际：${mutated.failures.join("；")}`);
    }
  } catch (error) {
    behaviors[behaviors.length - 1] = { name: `变异检出：${mutation.name}`, ok: false, detail: error.message };
  }
}

process.stdout.write(JSON.stringify({
  failures,
  structures: result.structures,
  behaviors: behaviors.length,
}));
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _run_node() -> dict:
    try:
        result = subprocess.run(
            [
                "node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT,
                str(ROOT / DIFF), str(ROOT / BRANCH),
            ],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=120,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 对话框选中态试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 对话框选中态试算失败，请核对 Node.js 24+、typescript 与相关组件"
            + (f"：{detail[:300]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的对话框选中态结果") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("failures"), list):
        raise ValueError("Node 未返回对话框选中态结果结构")
    return payload


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    heading = "### `check_dialog_selection_a11y.py`"
    if heading not in docs:
        raise ValueError(f"{DOCS} 缺少 check_dialog_selection_a11y.py 的小节")
    if "[`check_dialog_selection_a11y.py`](#check_dialog_selection_a11ypy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_dialog_selection_a11y.py 链接")
    section = docs[docs.index(heading) + len(heading):]
    following = section.find("\n### ")
    if following >= 0:
        section = section[:following]
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in section:
        raise ValueError(f"{DOCS} 需在 check_dialog_selection_a11y.py 小节说明检查 {summary}")


def check_dialog_selection_a11y() -> tuple[int, int]:
    payload = _run_node()
    if payload["failures"]:
        raise ValueError("；".join(str(item) for item in payload["failures"]))
    structure = payload.get("structures")
    behavior = payload.get("behaviors")
    if not isinstance(structure, int) or not isinstance(behavior, int):
        raise ValueError("Node 返回的对话框选中态计数无效")
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_dialog_selection_a11y()
    except (OSError, ValueError) as error:
        print(f"对话框选中态核对失败，{error}", file=sys.stderr)
        return 2
    print(f"对话框选中态一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
