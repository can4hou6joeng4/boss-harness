#!/usr/bin/env python3
"""核对关闭消息定位失败提示后的键盘焦点。

跨会话搜索定位到当前分支不可见的消息、或历史尚未载入时，会话区显示
「没有找到要定位的消息」提示与「知道了」按钮；点击后提示关闭、定位目标
清除，焦点随按钮退回页面根部。`ConversationArea.tsx` 在点击时按当前会话
记录回执，等提示真正移除后结算：只有输入框存在且焦点仍在页面根部（或已
随按钮脱离文档）时才把焦点交回消息输入框；切换会话、用户已移到别处或
输入框不存在时不接管。`focusMissDismissFocus.ts` 只表达判定本身；这里静态
核对模块与组件接线，并用 Node 加载真实纯函数试算。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/focusMissDismissFocus.ts"
COMPONENT = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 关闭消息定位失败提示后的键盘焦点。",
    "export function shouldFocusFocusMissDismissTarget(",
    "  present: boolean,",
    "  idle: boolean,",
    "  return present && idle;",
)

COMPONENT_FRAGMENTS = (
    'import { shouldFocusFocusMissDismissTarget } from "../data/focusMissDismissFocus";',
    "/** 定位失败提示关闭回执：提示移除后把焦点交回输入框；按会话记录，切换会话不误接管。 */",
    "const focusMissDismissFocus = useRef<string | null>(null);",
    'if (pending !== (threadId ?? "")) { focusMissDismissFocus.current = null; return; }',
    "if (focusMiss) return;",
    "const idle = active === null || active === document.body || (active instanceof HTMLElement && !active.isConnected);",
    "if (!shouldFocusFocusMissDismissTarget(input !== null, idle)) return;",
    "input?.focus();",
    "}, [focusMiss, threadId]);",
    'focusMissDismissFocus.current = threadId ?? "";',
    '<div className="focus-miss-notice" data-focus-miss>',
    '<p role="status">要定位的消息位于被放弃的分支上：',
    '<p role="status">没有找到要定位的消息：',
)

MARK_FRAGMENTS = (
    "data-focus-miss-dismiss onClick={() => {",
    'focusMissDismissFocus.current = threadId ?? "";',
    "onFocusMessage?.();",
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldFocusFocusMissDismissTarget } = await import(pathToFileURL(process.argv[1]).href);
const cases = [
  [true, true],
  [true, false],
  [false, true],
  [false, false],
];
process.stdout.write(JSON.stringify(cases.map(([present, idle]) => shouldFocusFocusMissDismissTarget(present, idle))));
"""

EXPECTED = (True, False, False, False)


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
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(COMPONENT_FRAGMENTS, component, COMPONENT)
    count += _expect(MARK_FRAGMENTS, component, COMPONENT)

    count += _expect_order(
        component,
        'focusMissDismissFocus.current = threadId ?? "";',
        "setFocusMiss(false);",
        "关闭时必须先记录回执，再移除提示",
    )
    count += _expect_order(
        component,
        'if (pending !== (threadId ?? "")) { focusMissDismissFocus.current = null; return; }',
        "if (focusMiss) return;",
        "切换会话后必须先作废回执，不能接管新会话",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    component = _read(COMPONENT)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    _reject(
        component.count("shouldFocusFocusMissDismissTarget(") != 1,
        "是否接管的判定只能经由纯函数试算一次",
    )
    _reject(
        component.count("focusMissDismissFocus.current = null;") != 2,
        "回执只能在切换会话与终态结算时清除",
    )
    _reject(
        component.count('focusMissDismissFocus.current = threadId ?? "";') != 1,
        "回执只能记录一次当前会话",
    )
    _reject(
        "!active.isConnected" not in component,
        "提示移除后必须识别页面根部或已脱离文档的焦点",
    )
    _reject(
        component.count("data-focus-miss-dismiss") != 1,
        "关闭提示标记应只出现在「知道了」按钮上",
    )
    _reject(
        'className="focus-miss-notice" role="status"' in component,
        "定位失败提示容器不得整体带 live region，否则「知道了」按钮也会进入播报范围",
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
        raise ValueError("Node 定位失败提示焦点试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 定位失败提示焦点试算失败，请核对 Node.js 24+ 与 focusMissDismissFocus.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的定位失败提示焦点结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回定位失败提示焦点列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"定位失败提示焦点用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"定位失败提示焦点第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_focus_miss_dismiss_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_focus_miss_dismiss_focus.py")
    if "(#check_focus_miss_dismiss_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_focus_miss_dismiss_focus.py 链接")
    if "共 23 项结构、4 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_focus_miss_dismiss_focus.py 检查 23 项结构、4 项行为")


def check_focus_miss_dismiss_focus() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_focus_miss_dismiss_focus()
    except (OSError, ValueError) as error:
        print(f"定位失败提示焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"定位失败提示焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
