#!/usr/bin/env python3
"""核对重新读取工具清单结束后的键盘焦点。

「技能与工具」页的「已连接工具」区域在读取失败或内核未声明工具时提供
「重新读取」按钮。点击后状态进入「正在读取工具清单…」，按钮保留在页面中
但被禁用并标记 `aria-busy`，重复点击不会再次调用 `onRefresh`；读取成功加载
出工具时按钮退出，仍然失败或仍为空时按钮恢复可点击。
`ConnectedToolsSection.tsx` 在点击时记录回执，等 `state` 真正进入
`loading`、再回到终态后结算：按钮恢复可用时把焦点交回「重新读取」；成功
加载出工具时把焦点交给「已连接工具」标题，便于继续浏览刷新后的列表；用户
已移到别处时不抢占。`toolCatalogFocus.ts` 只表达判定本身；`WorkspacePages.tsx`
只负责传入 `onRefreshTools` 与工具清单。状态播报固定使用常驻的 polite 与
assertive 两个 live region，错误文案只进入 assertive 区。这里静态核对模块与
接线，用 Node 加载真实纯函数试算，并用 jsdom 渲染真实组件核对交互行为。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/toolCatalogFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/ConnectedToolsSection.tsx"
PAGES = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 重新读取工具清单结束后的键盘焦点。",
    "export function shouldFocusToolCatalogTarget(",
    "  present: boolean,",
    "  idle: boolean,",
    "  onTrigger: boolean,",
    "  return present && (idle || onTrigger);",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusToolCatalogTarget } from "../data/toolCatalogFocus";',
    'export function ConnectedToolsSection({ tools, state, error = "", preview = false, onRefresh, headingRef }: ConnectedToolsSectionProps) {',
    "const heading = useRef<HTMLHeadingElement>(null);",
    "const refresh = useRef<HTMLButtonElement>(null);",
    'const restoreFocus = useRef<"wait" | "loading" | null>(null);',
    "const pending = restoreFocus.current;",
    'if (state === "loading") { restoreFocus.current = "loading"; return; }',
    'if (pending !== "loading") return;',
    "restoreFocus.current = null;",
    "const active = document.activeElement;",
    "const onTrigger = active === refresh.current || (active instanceof HTMLElement && active.dataset.toolCatalogRefresh !== undefined);",
    "const button = refresh.current;",
    "if (button !== null && !button.disabled) {",
    "if (!shouldFocusToolCatalogTarget(true, idle, onTrigger)) return;",
    "button.focus();",
    "if (tools.length === 0) return;",
    "if (!shouldFocusToolCatalogTarget(heading.current !== null, idle, onTrigger)) return;",
    "heading.current?.focus();",
    "}, [state, tools.length]);",
    'const loading = state === "loading";',
    'const refreshAvailable = Boolean(onRefresh && !preview && (state === "error" || state === "empty" || loading));',
    "{refreshAvailable && <button",
    "aria-busy={loading || undefined}",
    "data-tool-catalog-refresh",
    "ref={refresh}",
    "disabled={loading}",
    "onClick={triggerRefresh}",
    "if (loading || restoreFocus.current !== null) return;",
    "ref={setHeading}",
    "tabIndex={-1}",
    'id="connected-tools-heading"',
    'aria-labelledby="connected-tools-heading"',
)

PAGES_FRAGMENTS = (
    'import { ConnectedToolsSection } from "../components/ConnectedToolsSection";',
    "<ConnectedToolsSection tools={tools} state={toolCatalogState} error={toolCatalogError} preview={preview} onRefresh={onRefreshTools} />",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusToolCatalogTarget } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true, false],
  [true, false, true],
  [true, false, false],
  [false, true, true],
  [true, true, true],
  [false, false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle, onTrigger]) => shouldFocusToolCatalogTarget(present, idle, onTrigger))));
"""

EXPECTED = (True, True, False, False, True, False)

EXPECTED_COMPONENT_CHECKS = 36

NODE_COMPONENT_SCRIPT = r"""
(async () => {
  const { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } = require("node:fs");
  const { join } = require("node:path");
  const ts = require("typescript");
  const { JSDOM } = require("jsdom");
  const componentPath = process.argv[1];
  const focusPath = process.argv[2];
  const parent = join(process.cwd(), ".local-tests");
  mkdirSync(parent, { recursive: true });
  const directory = mkdtempSync(join(parent, "tool-catalog-a11y-"));
  let dom;
  let root;
  let act;
  let unmounted = false;
  try {
    mkdirSync(join(directory, "components"));
    mkdirSync(join(directory, "data"));
    const compile = (source, name, jsx = false) => ts.transpileModule(source, {
      compilerOptions: {
        jsx: jsx ? ts.JsxEmit.ReactJSX : undefined,
        module: ts.ModuleKind.CommonJS,
        target: ts.ScriptTarget.ES2022,
      },
      fileName: name,
    }).outputText;
    writeFileSync(join(directory, "data/toolCatalogFocus.js"),
      compile(readFileSync(focusPath, "utf8"), "toolCatalogFocus.ts"));
    const component = compile(readFileSync(componentPath, "utf8"), "ConnectedToolsSection.tsx", true)
      .replace(/require\("\.\.\/styles\/connected-tools\.css"\);\s*/g, "");
    writeFileSync(join(directory, "components/ConnectedToolsSection.js"), component);

    dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', {
      pretendToBeVisual: true,
      url: "http://localhost/",
    });
    globalThis.window = dom.window;
    globalThis.document = dom.window.document;
    globalThis.HTMLElement = dom.window.HTMLElement;
    globalThis.Node = dom.window.Node;
    globalThis.navigator = dom.window.navigator;
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;

    const React = require("react");
    const { createRoot } = require("react-dom/client");
    act = React.act;
    const { ConnectedToolsSection } = require(join(directory, "components/ConnectedToolsSection.js"));
    const container = document.getElementById("root");
    root = createRoot(container);
    let checks = 0;
    const expect = (condition, label) => {
      checks += 1;
      if (!condition) throw new Error(`工具目录无障碍行为不符：${label}`);
    };
    const render = async props => {
      await act(async () => { root.render(React.createElement(ConnectedToolsSection, props)); });
    };
    const polite = () => container.querySelector('[role="status"]');
    const alert = () => container.querySelector('[role="alert"]');
    const button = () => container.querySelector("button[data-tool-catalog-refresh]");
    const section = () => container.querySelector("section[data-connected-tools-section]");
    const heading = () => container.querySelector("#connected-tools-heading");
    const tools = [
      { name: "tool_a", description: "说明 A", readOnly: true, requiresApproval: false, executionMode: "parallel" },
      { name: "tool_b", description: "说明 B", readOnly: false, requiresApproval: true, executionMode: "sequential" },
    ];

    let calls = 0;
    const onRefresh = () => { calls += 1; };

    await render({ tools, state: "ready", error: "", preview: false, onRefresh });
    expect(polite() !== null && alert() !== null, "常驻 polite 与 assertive 播报区");
    expect(polite().getAttribute("role") === "status" && polite().getAttribute("aria-live") === "polite", "polite 播报区语义");
    expect(alert().getAttribute("role") === "alert" && alert().getAttribute("aria-live") === "assertive", "assertive 播报区语义");
    expect(polite().getAttribute("aria-atomic") === "true" && alert().getAttribute("aria-atomic") === "true", "播报区原子更新");
    expect(polite().textContent === "" && alert().textContent === "", "有工具时不播报状态");
    expect(button() === null, "有工具时不显示刷新按钮");
    expect(section().getAttribute("aria-busy") === null, "空闲时不标记 aria-busy");
    expect(container.querySelectorAll('[role="listitem"]').length === 2, "工具条目渲染");
    expect(heading().getAttribute("tabindex") === "-1", "区域标题可编程聚焦");

    await render({ tools: [], state: "error", error: "boom", preview: false, onRefresh });
    expect(polite().textContent === "", "错误态 polite 区清空");
    expect(alert().textContent === "工具清单读取失败：boom。读取没有完成，不代表内核没有可用工具。", "错误态 assertive 文案");
    expect(button() !== null && !button().disabled, "错误态刷新按钮可用");
    expect(button().getAttribute("aria-busy") === null, "空闲刷新按钮不带 aria-busy");
    expect(button().textContent === "重新读取", "空闲刷新按钮文案");

    button().focus();
    expect(document.activeElement === button(), "刷新按钮可获得焦点");
    await act(async () => { button().click(); button().click(); button().click(); });
    expect(calls === 1, "读取前连续触发只调用一次 onRefresh");

    await render({ tools: [], state: "loading", error: "", preview: false, onRefresh });
    expect(button() !== null, "loading 期间刷新按钮不卸载");
    expect(button().disabled && button().getAttribute("aria-busy") === "true", "loading 期间按钮禁用并标记 aria-busy");
    expect(button().textContent === "正在读取…", "loading 期间按钮显示读取中文案");
    expect(section().getAttribute("aria-busy") === "true", "loading 期间区域标记 aria-busy");
    expect(polite().textContent === "正在读取工具清单…" && alert().textContent === "", "loading 播报进入 polite 区");
    expect(document.activeElement === button(), "loading 期间焦点仍留在按钮");
    await act(async () => { button().click(); });
    expect(calls === 1, "loading 期间点击不重复触发");

    await render({ tools: [], state: "error", error: "boom", preview: false, onRefresh });
    expect(button() !== null && !button().disabled, "读取失败后按钮恢复可用");
    expect(document.activeElement === button(), "读取失败后焦点回到刷新按钮");
    expect(
      alert().textContent === "工具清单读取失败：boom。读取没有完成，不代表内核没有可用工具。" && polite().textContent === "",
      "失败后播报回到 assertive 区",
    );
    await act(async () => { button().click(); });
    expect(calls === 2, "终态后可以再次触发刷新");

    await render({ tools: [], state: "loading", error: "", preview: false, onRefresh });
    await render({ tools, state: "ready", error: "", preview: false, onRefresh });
    expect(button() === null, "读取成功后刷新按钮退出");
    expect(document.activeElement === heading(), "读取成功后焦点回到区域标题");
    expect(polite().textContent === "" && alert().textContent === "", "读取成功后播报区清空");

    await render({ tools: [], state: "unavailable", error: "", preview: true, onRefresh });
    expect(button() === null, "预览状态不显示刷新按钮");
    expect(polite().textContent === "浏览器预览未连接工具。启动桌面端后显示实际工具清单。", "预览状态播报");
    expect(alert().textContent === "", "预览状态 assertive 区为空");

    await render({ tools: [], state: "empty", error: "", preview: false, onRefresh });
    expect(button() !== null && !button().disabled, "空态提供刷新按钮");
    expect(polite().textContent === "内核当前没有声明可用工具。", "空态播报");

    await render({ tools: [], state: "error", error: "offline", preview: false });
    expect(button() === null && alert().textContent.includes("offline"), "无刷新回调时仍保留错误播报");

    await act(async () => { root.unmount(); });
    unmounted = true;
    process.stdout.write(JSON.stringify({ passed: checks }));
  } finally {
    if (root && !unmounted) {
      try { await act(async () => { root.unmount(); }); } catch {}
    }
    if (dom) dom.window.close();
    rmSync(directory, { recursive: true, force: true });
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
"""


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


def _check_structure() -> int:
    component = _read(COMPONENT)
    pages = _read(PAGES)
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(COMPONENT_FRAGMENTS, component, COMPONENT)
    count += _expect(PAGES_FRAGMENTS, pages, PAGES)

    count += _expect_order(
        component,
        'restoreFocus.current = "wait";',
        "onRefresh?.();",
        "重试时必须先记录回执，再发起读取",
    )
    count += _expect_order(
        component,
        'if (state === "loading") { restoreFocus.current = "loading"; return; }',
        'if (pending !== "loading") return;\n    restoreFocus.current = null;',
        "工具清单尚未真正进入读取态前必须等待，不能提前消费回执",
    )
    count += _expect_order(
        component,
        "restoreFocus.current = null;\n    const active = document.activeElement;",
        "if (!shouldFocusToolCatalogTarget(true, idle, onTrigger)) return;",
        "回到终态后必须先判定再交还焦点",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    pages = _read(PAGES)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count("data-tool-catalog-refresh") != 1,
        "「重新读取」按钮只能有一处读取标记",
    )
    _reject(
        component.count("shouldFocusToolCatalogTarget(") != 2,
        "按钮与区域标题两条路径各只能经由纯函数试算一次",
    )
    _reject(
        component.count("restoreFocus.current = null;") != 1,
        "回执只能在终态结算时清除",
    )
    _reject(
        "!button.disabled" not in component,
        "按钮被禁用时不能把焦点交给它",
    )
    _reject(
        "dataset.toolCatalogRefresh" not in component,
        "判定必须识别「重新读取」按钮上的标记",
    )
    _reject(
        "tabIndex={-1}" not in component,
        "工具清单加载成功后必须有可编程聚焦的区域标题",
    )
    _reject(
        "disabled={loading}" not in component,
        "工具清单读取期间必须禁用重新读取按钮",
    )
    _reject(
        component.count("aria-busy={loading || undefined}") != 2,
        "工具清单区域与重新读取按钮都必须标记 aria-busy",
    )
    _reject(
        "if (loading || restoreFocus.current !== null) return;" not in component,
        "工具清单读取期间与回执未结算前不得重复触发",
    )
    _reject(
        component.count("aria-live=") != 2 or "{status && <p" in component,
        "工具清单必须常驻 polite 与 assertive 两个播报区",
    )
    _reject(
        "shouldFocusToolCatalogTarget" in pages or "toolFocus" in pages or "data-tool-catalog-refresh" in pages,
        "焦点回执必须留在 ConnectedToolsSection，不得在 WorkspacePages 重复实现",
    )


def _run_node(target: Path) -> list:
    try:
        result = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("Node 工具目录焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 工具目录焦点试算失败，请核对 Node.js 24+ 与 toolCatalogFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的工具目录焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回工具目录焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"工具目录焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"工具目录焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED) + _run_component(ROOT / COMPONENT, ROOT / TARGET)


def _run_component(component: Path, target: Path) -> int:
    try:
        result = subprocess.run(
            ["node", "--no-warnings", "-e", NODE_COMPONENT_SCRIPT, str(component), str(target)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=120,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("工具目录无障碍行为核对超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "工具目录无障碍行为核对失败，请核对 Node.js 24+ 与 ConnectedToolsSection.tsx"
            + (f"：{detail[:400]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的工具目录无障碍结果") from None
    passed = payload.get("passed") if isinstance(payload, dict) else None
    if not isinstance(passed, int) or passed != EXPECTED_COMPONENT_CHECKS:
        raise ValueError(
            f"工具目录无障碍行为用例数量不符：期望 {EXPECTED_COMPONENT_CHECKS}，实际 {passed!r}")
    return passed


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_tool_catalog_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_tool_catalog_focus.py")
    if "(#check_tool_catalog_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_tool_catalog_focus.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_tool_catalog_focus.py 检查 {structure} 项结构、{behavior} 项行为")


def check_tool_catalog_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_tool_catalog_focus()
    except (OSError, ValueError) as error:
        print(f"工具目录焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"工具目录焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
