import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(import.meta.url);
const ts = require("typescript");
const { JSDOM } = require("jsdom");

const cacheRoot = path.join(ROOT, "node_modules", ".cache");
fs.mkdirSync(cacheRoot, { recursive: true });
const buildDir = fs.mkdtempSync(path.join(cacheRoot, "login-choice-radio-"));

function transpile(source, filename, target) {
  const result = ts.transpileModule(source, {
    fileName: filename,
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.ReactJSX,
      esModuleInterop: true,
      sourceMap: false,
    },
  });
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, result.outputText, "utf8");
}

transpile(
  fs
    .readFileSync(path.join(ROOT, "apps/desktop/src/renderer/src/components/LoginChoice.tsx"), "utf8")
    .replace(/import "\.\.\/styles\/login-choice\.css";/g, ""),
  "LoginChoice.tsx",
  path.join(buildDir, "components/LoginChoice.js"),
);
transpile(
  fs.readFileSync(path.join(ROOT, "apps/desktop/src/renderer/src/components/Icons.tsx"), "utf8"),
  "Icons.tsx",
  path.join(buildDir, "components/Icons.js"),
);
transpile(
  fs.readFileSync(path.join(ROOT, "apps/desktop/src/renderer/src/data/loginActionFocus.ts"), "utf8"),
  "loginActionFocus.ts",
  path.join(buildDir, "data/loginActionFocus.js"),
);
transpile(
  fs.readFileSync(path.join(ROOT, "apps/desktop/src/renderer/src/data/loginChoiceKeys.ts"), "utf8"),
  "loginChoiceKeys.ts",
  path.join(buildDir, "data/loginChoiceKeys.js"),
);

const dom = new JSDOM(
  '<!doctype html><html><body><div id="root"></div><button id="outside" type="button">外部操作</button></body></html>',
  { pretendToBeVisual: true, url: "http://localhost" },
);
const window = dom.window;
for (const [name, value] of Object.entries({
  window,
  document: window.document,
  navigator: window.navigator,
  Node: window.Node,
  Element: window.Element,
  HTMLElement: window.HTMLElement,
  HTMLButtonElement: window.HTMLButtonElement,
  Event: window.Event,
  MouseEvent: window.MouseEvent,
  KeyboardEvent: window.KeyboardEvent,
  getComputedStyle: window.getComputedStyle.bind(window),
  requestAnimationFrame: window.requestAnimationFrame.bind(window),
  cancelAnimationFrame: window.cancelAnimationFrame.bind(window),
})) {
  Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const React = require("react");
const { act } = React;
const { createRoot } = require("react-dom/client");
const { LoginChoice } = require(path.join(buildDir, "components/LoginChoice.js"));

const container = window.document.getElementById("root");
const outside = window.document.getElementById("outside");
const root = createRoot(container);
const calls = { open: 0, hide: 0, cancel: 0, dismiss: 0, settings: 0 };
const status = {
  state: "waiting",
  phase: "scan",
  summary: "等待完成扫码登录",
  browserId: "browser-1",
  threadId: "thread-1",
};

let passed = 0;
function expect(label, condition, detail = "") {
  if (!condition) throw new Error(`${label}${detail ? `：${detail}` : ""}`);
  passed += 1;
}
function textOfIds(value) {
  return (value ?? "")
    .split(/\s+/)
    .filter(Boolean)
    .map(id => window.document.getElementById(id)?.textContent ?? "")
    .join(" ")
    .replace(/\s+/g, " ")
    .trim();
}
function accessibleName(element) {
  const labelled = textOfIds(element.getAttribute("aria-labelledby"));
  if (labelled) return labelled;
  const label = element.getAttribute("aria-label");
  if (label) return label.trim();
  return (element.textContent ?? "").replace(/\s+/g, " ").trim();
}
function accessibleTree(rootElement) {
  const nodes = [];
  const visit = element => {
    if (element.hidden || element.getAttribute("aria-hidden") === "true") return;
    const role = element.getAttribute("role")
      ?? (element.tagName === "BUTTON" ? "button" : element.tagName === "H3" ? "heading" : undefined);
    if (role !== undefined) {
      nodes.push({
        role,
        name: accessibleName(element),
        ...(role === "radio" ? { checked: element.getAttribute("aria-checked") === "true" } : {}),
        ...(role === "button" ? { expanded: element.getAttribute("aria-expanded") } : {}),
      });
    }
    for (const child of element.children) visit(child);
  };
  visit(rootElement);
  return nodes;
}
function trigger() {
  return window.document.querySelector("[data-login-options-trigger]");
}
function dialog() {
  return window.document.querySelector('[role="dialog"]');
}
function radios() {
  return [...window.document.querySelectorAll('[role="radio"]')];
}
function radio(id) {
  return window.document.querySelector(`[data-login-choice="${id}"]`);
}
function activeChoice() {
  return window.document.activeElement?.getAttribute("data-login-choice");
}
function tabStops() {
  return radios().filter(element => element.tabIndex === 0);
}
async function flushAnimationFrame() {
  await act(async () => {
    await new Promise(resolve => window.setTimeout(resolve, 30));
  });
}
async function click(element) {
  await act(async () => {
    element.click();
  });
}
async function key(key) {
  await act(async () => {
    const target = window.document.activeElement ?? window.document.body;
    target.dispatchEvent(new window.KeyboardEvent("keydown", {
      key,
      bubbles: true,
      cancelable: true,
    }));
  });
}
async function pointerDown(element) {
  await act(async () => {
    element.dispatchEvent(new window.MouseEvent("pointerdown", {
      bubbles: true,
      cancelable: true,
    }));
  });
}

try {
  await act(async () => {
    root.render(React.createElement(LoginChoice, {
      status,
      pending: false,
      busy: false,
      panelOpen: true,
      onOpen: () => { calls.open += 1; },
      onHide: () => { calls.hide += 1; },
      onCancel: () => { calls.cancel += 1; },
      onDismiss: () => { calls.dismiss += 1; },
      onSettings: () => { calls.settings += 1; },
    }));
  });

  const initialTrigger = trigger();
  expect("等待态应挂载登录选项触发器", initialTrigger !== null);
  expect("初始应处于收起状态", initialTrigger.getAttribute("aria-expanded") === "false");
  expect("初始不应渲染选择对话框", dialog() === null);

  await click(initialTrigger);

  const openTrigger = trigger();
  const openDialog = dialog();
  expect("打开面板后触发器必须仍在 DOM 中", openTrigger !== null && openTrigger.isConnected);
  expect("打开面板后 aria-expanded 必须为 true", openTrigger.getAttribute("aria-expanded") === "true");
  const controls = openTrigger.getAttribute("aria-controls");
  expect("触发器必须提供 aria-controls", typeof controls === "string" && controls.length > 0);
  expect("aria-controls 必须指向当前实际存在的对话框", window.document.getElementById(controls) === openDialog);
  expect("受控元素必须声明 dialog", openDialog?.getAttribute("role") === "dialog");
  expect("对话框必须可见且命名自标题", accessibleName(openDialog) === "接下来如何处理登录？");
  expect("等待态状态卡必须与选择面板同时挂载", window.document.querySelector(".login-choice.is-status") !== null);

  const tree = accessibleTree(container);
  expect(
    "accessible tree 中触发器与 dialog 同时存在",
    tree.some(node => node.role === "button" && node.name === "登录选项" && node.expanded === "true")
      && tree.some(node => node.role === "dialog" && node.name === "接下来如何处理登录？"),
  );
  expect(
    "accessible tree 中单选组包含三个选项",
    tree.filter(node => node.role === "radio").map(node => node.name).join("|")
      === "继续登录|稍后继续|取消本次登录",
    JSON.stringify(tree),
  );

  const openRadios = radios();
  expect("单选组应渲染三个 radio", openRadios.length === 3);
  expect("打开后应聚焦当前选中项", activeChoice() === "open");
  expect("全组应只有一个 Tab 停靠点", tabStops().length === 1 && tabStops()[0].dataset.loginChoice === "open");
  expect("当前项应声明 aria-checked", radio("open").getAttribute("aria-checked") === "true");

  await key("ArrowDown");
  expect("方向键下应移动 DOM 焦点", activeChoice() === "later");
  expect("方向键下应同步 aria-checked", radio("later").getAttribute("aria-checked") === "true");
  expect("roving tabindex 应随焦点移动", tabStops().length === 1 && tabStops()[0].dataset.loginChoice === "later");

  await key("End");
  expect("End 应移动到末项", activeChoice() === "cancel");
  await key("Home");
  expect("Home 应回到首项", activeChoice() === "open");
  await key("ArrowUp");
  expect("方向上应循环到末项", activeChoice() === "cancel");
  await key("ArrowDown");
  expect("方向上循环后可回到首项", activeChoice() === "open");
  await key("ArrowDown");
  expect("焦点应停在第二项", activeChoice() === "later");
  await key("End");
  expect("焦点应停在末项以验证 Enter", activeChoice() === "cancel");

  await key("Enter");
  const progress = window.document.querySelector(".login-choice-progress[role='status']");
  expect("Enter 应提交当前聚焦项并进入过渡态", calls.cancel === 0 && progress?.textContent === "正在取消本次登录…");
  expect("过渡态应聚焦可见状态文案", window.document.activeElement === progress);
  expect("过渡态应禁用全部 radio", radios().every(element => element.disabled));
  expect("过渡态应声明 aria-busy", dialog()?.getAttribute("aria-busy") === "true");

  await act(async () => {
    await new Promise(resolve => window.setTimeout(resolve, 230));
  });
  expect("180 ms 后应提交当前聚焦项", calls.cancel === 1);
  expect("提交后面板应收起", dialog() === null && trigger().getAttribute("aria-expanded") === "false");
  expect(
    "提交后焦点应落到可见状态说明",
    window.document.activeElement?.classList.contains("login-choice-description"),
    `${window.document.activeElement?.tagName}.${window.document.activeElement?.className}`,
  );

  await click(trigger());
  expect("重复打开应重新渲染面板", dialog() !== null && trigger().getAttribute("aria-expanded") === "true");
  expect("重复打开应重新聚焦选中项", activeChoice() === "open");

  await pointerDown(dialog().querySelector("h3"));
  expect("面板内部指针不会触发外点关闭", dialog() !== null);

  await key("Escape");
  await flushAnimationFrame();
  expect("Esc 应收起面板", dialog() === null && trigger().getAttribute("aria-expanded") === "false");
  expect("Esc 应把焦点返回触发器", window.document.activeElement === trigger());

  await click(trigger());
  expect("收起后再次打开应成功", dialog() !== null);
  await click(trigger());
  await flushAnimationFrame();
  expect("再次点击触发器应收起面板", dialog() === null && trigger().getAttribute("aria-expanded") === "false");
  expect("触发器切换关闭后应保持焦点", window.document.activeElement === trigger());

  await click(trigger());
  expect("外点测试前应重新打开面板", dialog() !== null);
  outside.focus();
  await pointerDown(outside);
  expect("外部指针应关闭面板", dialog() === null && trigger().getAttribute("aria-expanded") === "false");
  expect("外点关闭不抢走外部焦点", window.document.activeElement === outside);
  expect("外点关闭后触发器仍挂载", trigger().isConnected);

  await click(trigger());
  outside.focus();
  await key("Enter");
  expect("过渡态外点测试前应已进入 180 ms 窗口", calls.open === 0 && dialog() !== null);
  await pointerDown(outside);
  await act(async () => {
    await new Promise(resolve => window.setTimeout(resolve, 230));
  });
  expect("180 ms 过渡中外部指针应取消待提交选择", calls.open === 0);
  expect("过度态外点后应清空对话框", dialog() === null && trigger().getAttribute("aria-expanded") === "false");
  expect("过渡态外点关闭不抢走外部焦点", window.document.activeElement === outside);
  expect("过渡态外点关闭后触发器仍挂载", trigger().isConnected);

  console.log(`PASS ${passed}`);
  console.log(`TREE ${JSON.stringify(tree)}`);
} finally {
  await act(async () => {
    root.unmount();
  });
  window.close();
  fs.rmSync(buildDir, { recursive: true, force: true });
}
