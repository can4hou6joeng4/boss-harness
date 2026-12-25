// 真实组件 DOM 的分支目标可访问名称回归。
//
// 用 esbuild 打包真实的 BranchDialog.tsx（含 ModalSurface），在 jsdom 中挂载 React
// 19 组件，用 dom-accessibility-api 计算按钮的可访问名称，并用 user-event 驱动
// Tab、Enter 与 Space。这里不读 AST：断言对象就是浏览器会暴露给读屏的 DOM。
import { build } from "esbuild";
import { JSDOM } from "jsdom";
import { computeAccessibleName } from "dom-accessibility-api";
import userEvent from "@testing-library/user-event";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const DIALOG = "apps/desktop/src/renderer/src/components/BranchDialog.tsx";
const TIMESTAMP = "2026-12-18T10:05:00.000Z";

function endpoint(turnId, inputPreview, depth, overrides = {}) {
  return {
    turnId,
    status: "completed",
    startedAt: TIMESTAMP,
    updatedAt: TIMESTAMP,
    completedAt: TIMESTAMP,
    depth,
    forkTurnId: null,
    branchTurnId: turnId,
    branchInputPreview: null,
    inputPreview,
    containsLeaf: false,
    isLeaf: false,
    selectable: true,
    ...overrides,
  };
}

function turn(turnId, status = "completed") {
  return { turnId, status, startedAt: TIMESTAMP, updatedAt: TIMESTAMP, completedAt: TIMESTAMP };
}

function userMessage(turnId, content) {
  return { id: `message-${turnId}`, turnId, role: "user", content };
}

const baseEndpoints = [
  endpoint("turn-1", "第一条输入", 1),
  endpoint("turn-3", "第三条输入", 3, { containsLeaf: true, isLeaf: true }),
  endpoint("turn-4", "第四条输入", 4),
  endpoint("turn-5", "未结束输入", 5, { selectable: false }),
];
const baseTurns = [turn("turn-1"), turn("turn-2"), turn("turn-3")];
const baseMessages = [
  userMessage("turn-1", "第一条输入"),
  userMessage("turn-2", "第二条输入"),
  userMessage("turn-3", "第三条输入"),
];
const baseState = {
  loading: false,
  loaded: true,
  error: "",
  branched: true,
  leafTurnId: "turn-3",
  turnCount: 3,
  endpoints: baseEndpoints,
  endpointsTruncated: false,
  turns: baseTurns,
  turnsTruncated: false,
  summaries: [],
  summaryIssues: [],
  summaryIssueCount: 0,
  summaryError: "",
  summaryPollError: "",
  switching: false,
  switchError: "",
  cancelInFlight: false,
};

const baseProps = {
  isOpen: true,
  onClose: () => {},
  state: baseState,
  support: { summary: true, summaryRead: true },
  owner: { threadId: "thread-a11y", title: "可访问名称测试" },
  messages: baseMessages,
  block: null,
  summaryUnavailable: null,
  onSwitch: async () => true,
  onRefresh: () => {},
  initialTarget: null,
};

let assertions = 0;
let cases = 0;
let observedNames = [];
const failures = [];
let dom = null;
let module = null;
let bundleDirectory = null;

function expect(condition, message) {
  assertions += 1;
  if (!condition) throw new Error(message);
}

function equal(actual, expected, label) {
  assertions += 1;
  if (!Object.is(actual, expected)) {
    throw new Error(`${label}：期望 ${JSON.stringify(expected)}，实际 ${JSON.stringify(actual)}`);
  }
}

function includes(text, fragment, label) {
  assertions += 1;
  if (typeof text !== "string" || !text.includes(fragment)) {
    throw new Error(`${label}：${JSON.stringify(text)} 未包含 ${JSON.stringify(fragment)}`);
  }
}

function setupDom() {
  const instance = new JSDOM("<!doctype html><html><body></body></html>", {
    url: "http://localhost/",
    pretendToBeVisual: true,
  });
  const { window } = instance;
  globalThis.window = window;
  globalThis.document = window.document;
  Object.defineProperty(globalThis, "navigator", { value: window.navigator, configurable: true });
  for (const key of [
    "HTMLElement", "HTMLButtonElement", "HTMLTextAreaElement", "HTMLInputElement", "HTMLSelectElement",
    "HTMLAnchorElement", "HTMLDivElement", "HTMLSpanElement", "HTMLIFrameElement", "SVGElement",
    "Element", "Node", "Text", "Comment", "DocumentFragment", "Event", "UIEvent", "KeyboardEvent",
    "MouseEvent", "FocusEvent", "InputEvent", "CustomEvent", "MutationObserver", "DOMRect",
  ]) {
    if (window[key] !== undefined) globalThis[key] = window[key];
  }
  globalThis.getComputedStyle = window.getComputedStyle.bind(window);
  globalThis.requestAnimationFrame = window.requestAnimationFrame?.bind(window) ?? (callback => setTimeout(callback, 0));
  globalThis.cancelAnimationFrame = window.cancelAnimationFrame?.bind(window) ?? clearTimeout;
  // jsdom 没有布局，ModalSurface 用 getClientRects 过滤可聚焦控件；给出最小矩形，
  // 让焦点陷阱按真实 DOM 顺序工作，而不是把所有控件当成不可见。
  window.Element.prototype.getClientRects = function () { return [{ width: 1, height: 1 }]; };
  window.Element.prototype.getBoundingClientRect = function () {
    return { x: 0, y: 0, width: 1, height: 1, top: 0, left: 0, right: 1, bottom: 1, toJSON: () => ({}) };
  };
  window.HTMLElement.prototype.scrollIntoView = () => {};
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  return instance;
}

async function loadComponent() {
  const dialog = join(ROOT, DIALOG);
  const result = await build({
    stdin: {
      contents: `import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { BranchDialog } from ${JSON.stringify(dialog)};
export { React, act, createRoot, BranchDialog };`,
      resolveDir: ROOT,
      sourcefile: "branch-target-a11y-entry.tsx",
      loader: "tsx",
    },
    bundle: true,
    write: false,
    format: "esm",
    platform: "node",
    target: "node24",
    jsx: "automatic",
    define: { "process.env.NODE_ENV": '"test"' },
    // 视觉切片会引入 scoped CSS；打包环境只核对 DOM 结构，样式导入置空即可。
    loader: { ".css": "empty" },
    alias: {
      "@boss-harness/shared": join(ROOT, "packages/shared/src/index.ts"),
      "@boss-harness/protocol": join(ROOT, "packages/protocol/src/index.ts"),
      "@boss-harness/app-client": join(ROOT, "packages/app-client/src/index.ts"),
    },
    logLevel: "silent",
  });
  bundleDirectory = await mkdtemp(join(tmpdir(), "boss-branch-a11y-"));
  const bundle = join(bundleDirectory, "bundle.mjs");
  await writeFile(bundle, result.outputFiles[0].text, "utf8");
  return import(pathToFileURL(bundle).href);
}

function targetButtons() {
  return [...document.querySelectorAll(".branch-row button")];
}

function rowFor(attribute, value) {
  return [...document.querySelectorAll(`[${attribute}]`)].find(row => row.getAttribute(attribute) === value) ?? null;
}

function buttonFor(attribute, value) {
  const row = rowFor(attribute, value);
  return row === null ? null : row.querySelector("button");
}

function nameOf(button) {
  return computeAccessibleName(button).replace(/\s+/g, " ").trim();
}

function pressed(button) {
  return button?.getAttribute("aria-pressed") === "true";
}

function current(button) {
  return button?.getAttribute("aria-current") ?? null;
}

async function mount(overrides = {}) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = module.createRoot(container);
  await module.act(async () => {
    root.render(module.React.createElement(module.BranchDialog, { ...baseProps, ...overrides }));
  });
  return { root, container };
}

async function unmount(view) {
  await module.act(async () => { view.root.unmount(); });
  view.container.remove();
}

async function test(name, run) {
  cases += 1;
  try {
    await run();
  } catch (error) {
    failures.push(`${name}：${error instanceof Error ? error.message : String(error)}`);
  }
}

async function runCases() {
  await test("真实组件渲染出的每个目标都有唯一完整名称", async () => {
    const view = await mount();
    try {
      const buttons = targetButtons();
      equal(buttons.length, 8, "目标按钮数量");
      const names = buttons.map(nameOf);
      observedNames = names;
      equal(new Set(names).size, names.length, "目标可访问名称必须唯一");
      equal(names[0], "切换到此分支：第 1 个分支端点「第一条输入」，第 1 回合", "第 1 个端点名称");
      equal(names[1], "当前位置：第 2 个分支端点「第三条输入」，第 3 回合", "当前端点名称");
      equal(names[2], "切换到此分支：第 3 个分支端点「第四条输入」，第 4 回合", "第 3 个端点名称");
      equal(names[3], "不可切换：第 4 个分支端点「未结束输入」，第 5 回合", "未结束端点名称");
      equal(names[4], "从会话开头重新开始", "会话开头名称");
      equal(names[5], "从这里重新开始：第 1 回合之后「第一条输入」", "第 1 回合名称");
      equal(names[6], "从这里重新开始：第 2 回合之后「第二条输入」", "第 2 回合名称");
      equal(names[7], "当前位置：第 3 回合之后「第三条输入」", "当前回合名称");
      for (const name of names) {
        expect((name.match(/切换到此分支/g) ?? []).length <= 1, `名称重复朗读动作：${name}`);
        expect((name.match(/从这里重新开始/g) ?? []).length <= 1, `名称重复朗读动作：${name}`);
        expect((name.match(/当前位置/g) ?? []).length <= 1, `名称重复朗读当前位置：${name}`);
      }
      equal(buttons[0].textContent, "切换到此分支", "按钮可见文字保持简短");
      equal(buttons[4].textContent, "从这里重新开始", "会话开头按钮可见文字保持简短");
      equal(document.querySelectorAll(".branch-row [aria-live], .branch-row [role='status'], .branch-row [role='alert']").length, 0, "目标行内不得有动态播报区");
      const lists = [...document.querySelectorAll(".rewind-points[role='list']")];
      equal(lists.length, 2, "两个目标列表都要有 list 语义");
      equal(lists[0].querySelectorAll("[role='listitem']").length, 4, "端点列表项数量");
      equal(lists[1].querySelectorAll("[role='listitem']").length, 4, "当前分支列表项数量");
      for (const button of buttons) {
        expect(button.closest("[role='listitem']") !== null, "每个目标按钮都必须位于 listitem 内");
      }
      equal(document.querySelectorAll(".branch-row [aria-current='location']").length, 2, "当前位置只标出精确端点与回合");
      equal(document.querySelectorAll(".branch-row [aria-pressed='true']").length, 0, "初始不得有已选目标");
    } finally {
      await unmount(view);
    }
  });

  await test("选择、当前与确认区状态同步且焦点不因重渲染丢失", async () => {
    const view = await mount({
      initialTarget: { turnId: "turn-4", label: "第 3 个分支端点「第四条输入」，第 4 回合", abandons: true },
    });
    try {
      const selected = buttonFor("data-branch-endpoint", "turn-4");
      const endpointOne = buttonFor("data-branch-endpoint", "turn-1");
      const currentEndpoint = buttonFor("data-branch-endpoint", "turn-3");
      const currentTurn = buttonFor("data-branch-turn", "turn-3");
      equal(pressed(selected), true, "初始目标端点应为 pressed");
      equal(rowFor("data-branch-endpoint", "turn-4")?.classList.contains("selected"), true, "初始目标行应有 selected 类");
      equal(pressed(endpointOne), false, "未选端点不得 pressed");
      equal(current(currentEndpoint), "location", "当前端点保留 aria-current");
      equal(currentEndpoint?.disabled, true, "当前端点保持禁用");
      equal(pressed(currentEndpoint), false, "当前端点不是已选目标");
      equal(current(currentTurn), "location", "当前回合保留 aria-current");
      equal(currentTurn?.disabled, true, "当前回合保持禁用");
      includes(document.querySelector(".branch-confirm")?.textContent, "第 3 个分支端点「第四条输入」，第 4 回合", "确认区目标");

      const user = userEvent.setup({ document: window.document });
      endpointOne.focus();
      await module.act(async () => { await user.click(endpointOne); });
      equal(pressed(endpointOne), true, "点击后端点应为 pressed");
      equal(pressed(selected), false, "旧目标必须取消 pressed");
      equal(rowFor("data-branch-endpoint", "turn-1")?.classList.contains("selected"), true, "新目标行应有 selected 类");
      equal(rowFor("data-branch-endpoint", "turn-4")?.classList.contains("selected"), false, "旧目标行不得保留 selected 类");
      includes(document.querySelector(".branch-confirm")?.textContent, "第 1 个分支端点「第一条输入」，第 1 回合", "确认区跟随端点");
      equal(document.activeElement, endpointOne, "选择端点后焦点留在原按钮");
      equal(buttonFor("data-branch-endpoint", "turn-1"), endpointOne, "选择端点后按钮节点不得重挂载");
      equal(current(currentEndpoint), "location", "选择端点不改变当前位置");

      const root = buttonFor("data-branch-turn", "root");
      root.focus();
      await module.act(async () => { await user.click(root); });
      equal(pressed(root), true, "点击后会话开头应为 pressed");
      equal(pressed(endpointOne), false, "选择会话开头后端点取消 pressed");
      includes(document.querySelector(".branch-confirm")?.textContent, "会话开头", "确认区跟随会话开头");
      equal(document.activeElement, root, "选择会话开头后焦点留在原按钮");
      equal(current(currentTurn), "location", "选择会话开头不改变当前位置");

      const turnOne = buttonFor("data-branch-turn", "turn-1");
      turnOne.focus();
      await module.act(async () => { await user.click(turnOne); });
      equal(pressed(turnOne), true, "点击后回合应为 pressed");
      equal(pressed(root), false, "选择回合后会话开头取消 pressed");
      includes(document.querySelector(".branch-confirm")?.textContent, "第 1 回合之后", "确认区跟随回合");
      equal(document.activeElement, turnOne, "选择回合后焦点留在原按钮");
      equal(buttonFor("data-branch-turn", "turn-1"), turnOne, "选择回合后按钮节点不得重挂载");
      equal(current(currentTurn), "location", "选择回合不改变当前位置");
    } finally {
      await unmount(view);
    }
  });

  await test("Tab 跳过禁用目标，Enter 与 Space 选择后焦点保持", async () => {
    const view = await mount();
    try {
      const user = userEvent.setup({ document: window.document });
      const endpointOne = buttonFor("data-branch-endpoint", "turn-1");
      const endpointThree = buttonFor("data-branch-endpoint", "turn-4");
      const currentEndpoint = buttonFor("data-branch-endpoint", "turn-3");
      const root = buttonFor("data-branch-turn", "root");
      const turnOne = buttonFor("data-branch-turn", "turn-1");
      const currentTurn = buttonFor("data-branch-turn", "turn-3");
      equal(endpointOne?.disabled, false, "可选端点应可聚焦");
      equal(currentEndpoint?.disabled, true, "当前端点必须退出 Tab 顺序");
      equal(currentTurn?.disabled, true, "当前回合必须退出 Tab 顺序");
      endpointOne.focus();
      await module.act(async () => { await user.tab(); });
      equal(document.activeElement, endpointThree, "Tab 应跳过禁用的当前端点");
      await module.act(async () => { await user.tab(); });
      equal(document.activeElement, root, "第二个 Tab 应进入会话开头");
      await module.act(async () => { await user.tab(); });
      equal(document.activeElement, turnOne, "第三个 Tab 应进入首个可切换回合");
      await module.act(async () => { await user.keyboard("{Enter}"); });
      equal(pressed(turnOne), true, "Enter 应选择当前回合");
      equal(document.activeElement, turnOne, "Enter 选择后焦点不得丢失");
      equal(buttonFor("data-branch-turn", "turn-1"), turnOne, "Enter 选择后按钮节点不得重挂载");
      root.focus();
      await module.act(async () => { await user.keyboard(" "); });
      equal(pressed(root), true, "Space 应选择会话开头");
      equal(pressed(turnOne), false, "Space 选择会话开头后回合取消 pressed");
      equal(document.activeElement, root, "Space 选择后焦点不得丢失");
      equal(current(currentTurn), "location", "键盘选择不改变当前位置");
    } finally {
      await unmount(view);
    }
  });

  await test("预览与深度重复时仍按列表序号区分目标名称", async () => {
    const state = {
      ...baseState,
      leafTurnId: "leaf-3",
      endpoints: [
        endpoint("dup-1", "重复输入", 2),
        endpoint("dup-2", "重复输入", 2),
        endpoint("leaf-3", "当前输入", 3, { containsLeaf: true, isLeaf: true }),
      ],
      turns: [turn("dup-turn-1"), turn("dup-turn-2"), turn("leaf-3")],
    };
    const messages = [
      userMessage("dup-turn-1", "重复输入"),
      userMessage("dup-turn-2", "重复输入"),
      userMessage("leaf-3", "当前输入"),
    ];
    const view = await mount({ state, messages });
    try {
      const names = targetButtons().map(nameOf);
      equal(names.length, 7, "重复夹具目标数量");
      equal(new Set(names).size, names.length, "重复预览与深度也不能产生同名按钮");
      equal(names[0], "切换到此分支：第 1 个分支端点「重复输入」，第 2 回合", "重复端点第一项名称");
      equal(names[1], "切换到此分支：第 2 个分支端点「重复输入」，第 2 回合", "重复端点第二项名称");
      equal(names[4], "从这里重新开始：第 1 回合之后「重复输入」", "重复回合第一项名称");
      equal(names[5], "从这里重新开始：第 2 回合之后「重复输入」", "重复回合第二项名称");
    } finally {
      await unmount(view);
    }
  });

  await test("阻断状态下名称仍唯一并说明暂不可用", async () => {
    const view = await mount({ block: "当前会话仍在运行" });
    try {
      const buttons = targetButtons();
      const names = buttons.map(nameOf);
      equal(new Set(names).size, names.length, "阻断状态下目标名称仍必须唯一");
      equal(buttons.every(button => button.disabled), true, "阻断时所有目标按钮都应禁用");
      includes(names[0], "切换暂不可用：第 1 个分支端点「第一条输入」，第 1 回合", "端点阻断名称");
      includes(names[3], "不可切换：第 4 个分支端点「未结束输入」，第 5 回合", "未结束端点名称不受阻断覆盖");
      includes(names[4], "重新开始暂不可用：会话开头", "会话开头阻断名称");
      includes(names[5], "重新开始暂不可用：第 1 回合之后「第一条输入」", "回合阻断名称");
    } finally {
      await unmount(view);
    }
  });
}

async function main() {
  try {
    dom = setupDom();
    module = await loadComponent();
    await runCases();
  } catch (error) {
    failures.push(error instanceof Error ? error.message : String(error));
  } finally {
    if (bundleDirectory !== null) await rm(bundleDirectory, { recursive: true, force: true });
    dom?.window.close();
  }
  process.stdout.write(JSON.stringify({ assertions, cases, names: observedNames, failures }, null, 2));
  process.exit(0);
}

await main();
