#!/usr/bin/env python3
"""核对重新读取工具清单结束后的键盘焦点。

「技能与工具」页的「已连接工具」区域在读取失败或内核未声明工具时提供
「重新读取」按钮。点击后状态进入「正在读取工具清单…」，按钮随错误 / 空
列表提示一起移除，焦点从按钮退回页面根部；读取成功加载出工具时按钮不再
出现，仍然失败或仍为空时按钮恢复可点击，焦点都不会回来。
`ConnectedToolsSection.tsx` 在点击时记录回执，等 `state` 真正进入
`loading`、再回到终态后结算：按钮恢复可用时把焦点交回「重新读取」；成功
加载出工具时把焦点交给「已连接工具」标题，便于继续浏览刷新后的列表；用户
已移到别处时不抢占。`toolCatalogFocus.ts` 只表达判定本身；`WorkspacePages.tsx`
只负责传入 `onRefreshTools` 与工具清单。这里静态核对模块与接线，并用 Node
加载真实纯函数试算。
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
    'const refreshAvailable = Boolean(onRefresh && !preview && (state === "error" || state === "empty"));',
    "{refreshAvailable && <button",
    "data-tool-catalog-refresh",
    "ref={refresh}",
    'onClick={() => { restoreFocus.current = "wait"; onRefresh?.(); }}',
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
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_tool_catalog_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_tool_catalog_focus.py")
    if "(#check_tool_catalog_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_tool_catalog_focus.py 链接")
    if "共 39 项结构、6 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_tool_catalog_focus.py 检查 39 项结构、6 项行为")


def check_tool_catalog_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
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
