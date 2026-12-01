#!/usr/bin/env python3
"""核对页面重新可见时立即刷新运行中的摘要与压缩任务。

分支摘要与上下文压缩任务的轮询由 `setInterval` 兜底事件推送。窗口隐藏期间
浏览器会节流定时器；回到前台时如果仍等下一次触发，运行中任务的进度或终态
会滞后一个被拉长的间隔。`useSessionBranches.ts` 与 `useContextPanel.ts` 把
轮询体抽成同一个函数，`setInterval` 与 `visibilitychange` 监听共用，并在
清理时移除监听。主壳的待审批徽标轮询另由单飞刷新执行；单飞门与可见性监听
同样只经 `shouldRefreshOnVisibility` 判定，不再保留「非 hidden 即视为可见」
的旧口径。`visibilityRefresh.ts` 只表达「页面可见」判定本身；这里静态核对
两处 hook 与主壳的接线，并用 Node 加载真实纯函数试算。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/visibilityRefresh.ts"
BRANCH = "apps/desktop/src/renderer/src/data/useSessionBranches.ts"
PANEL = "apps/desktop/src/renderer/src/data/useContextPanel.ts"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

DATA_FRAGMENTS = (
    " * 页面重新可见时的轮询补齐。",
    "export function shouldRefreshOnVisibility(visibilityState: string): boolean {",
    '  return visibilityState === "visible";',
    " * 节流定时器，回到前台时不应继续等下一次触发。只有页面可见状态为",
    ' * `"visible"` 时才立即补跑一次轮询。',
)

BRANCH_FRAGMENTS = (
    'import { shouldRefreshOnVisibility } from "./visibilityRefresh";',
    "const pollRunningJobs = () => {",
    "const timer = setInterval(pollRunningJobs, 2000);",
    'const onVisible = () => { if (shouldRefreshOnVisibility(document.visibilityState)) pollRunningJobs(); };',
    'document.addEventListener("visibilitychange", onVisible);',
    'document.removeEventListener("visibilitychange", onVisible);',
)

PANEL_FRAGMENTS = (
    'import { shouldRefreshOnVisibility } from "./visibilityRefresh";',
    "const pollActiveJobs = () => {",
    "const timer = setInterval(pollActiveJobs, 1500);",
    'const onVisible = () => { if (shouldRefreshOnVisibility(document.visibilityState)) pollActiveJobs(); };',
    'document.addEventListener("visibilitychange", onVisible);',
    'document.removeEventListener("visibilitychange", onVisible);',
)

SHELL_FRAGMENTS = (
    'import { shouldRefreshOnVisibility } from "../data/visibilityRefresh";',
    "}, () => shouldRefreshOnVisibility(document.visibilityState));",
    'const onVisibility = () => { if (shouldRefreshOnVisibility(document.visibilityState)) reload.run(); };',
    'document.addEventListener("visibilitychange", onVisibility);',
    'document.removeEventListener("visibilitychange", onVisibility);',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { shouldRefreshOnVisibility } = await import(pathToFileURL(process.argv[1]).href);
const cases = ["visible", "hidden", "", "prerender"];
process.stdout.write(JSON.stringify(cases.map(state => shouldRefreshOnVisibility(state))));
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
    branch = _read(BRANCH)
    panel = _read(PANEL)
    shell = _read(SHELL)
    count = _expect(DATA_FRAGMENTS, _read(TARGET), TARGET)
    count += _expect(BRANCH_FRAGMENTS, branch, BRANCH)
    count += _expect(PANEL_FRAGMENTS, panel, PANEL)
    count += _expect(SHELL_FRAGMENTS, shell, SHELL)

    count += _expect_order(
        branch,
        "const pollRunningJobs = () => {",
        "const timer = setInterval(pollRunningJobs, 2000);",
        "摘要轮询必须先抽出函数，再交给定时器",
    )
    count += _expect_order(
        branch,
        'document.addEventListener("visibilitychange", onVisible);',
        'document.removeEventListener("visibilitychange", onVisible);',
        "摘要轮询必须在清理时移除可见性监听",
    )
    count += _expect_order(
        panel,
        'document.addEventListener("visibilitychange", onVisible);',
        'document.removeEventListener("visibilitychange", onVisible);',
        "压缩轮询必须在清理时移除可见性监听",
    )
    count += _expect_order(
        shell,
        'import { shouldRefreshOnVisibility } from "../data/visibilityRefresh";',
        "const reload = createSingleFlightReload(async () => {",
        "主壳审批轮询必须先导入可见性判定，再交给单飞刷新",
    )
    return count


def _check_reverse() -> None:
    data = _read(TARGET)
    branch = _read(BRANCH)
    panel = _read(PANEL)
    shell = _read(SHELL)
    for banned in ("document.", "window.", "Date.now", ".focus("):
        _reject(banned in data, f"{TARGET} 不应依赖 DOM 或时间：出现 {banned}")
    for name, text, poll in ((BRANCH, branch, "pollRunningJobs"), (PANEL, panel, "pollActiveJobs")):
        _reject(
            text.count("shouldRefreshOnVisibility(") != 1,
            f"{name} 的可见性判定只能在监听回调里试算一次",
        )
        _reject(
            f"setInterval({poll}, " not in text,
            f"{name} 的定时器必须复用抽出的轮询函数",
        )
        _reject(
            "setInterval(() => {" in text,
            f"{name} 不得保留内联定时器回调",
        )
        _reject(
            'document.visibilityState === "hidden"' in text,
            f"{name} 不得把非 hidden 当作可见",
        )
        _reject(
            text.count('document.addEventListener("visibilitychange", onVisible);') != 1
            or text.count('document.removeEventListener("visibilitychange", onVisible);') != 1,
            f"{name} 的可见性监听必须添加与移除各一次",
        )
    # 主壳的单飞门与可见性监听共用同一判定；不得退回「非 hidden 即视为可见」或内联比较。
    for banned in ('document.visibilityState !== "hidden"', 'document.visibilityState === "visible"'):
        _reject(banned in shell, f"{SHELL} 必须经 shouldRefreshOnVisibility 判定可见性：出现 {banned}")
    _reject(
        shell.count("shouldRefreshOnVisibility(") != 2,
        f"{SHELL} 的单飞门与可见性监听都必须经同一判定",
    )
    _reject(
        shell.count('document.addEventListener("visibilitychange", onVisibility);') != 1
        or shell.count('document.removeEventListener("visibilitychange", onVisibility);') != 1,
        f"{SHELL} 的可见性监听必须添加与移除各一次",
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
        raise ValueError("Node 可见性轮询试算超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "Node 可见性轮询试算失败，请核对 Node.js 24+ 与 visibilityRefresh.ts"
            + (f"：{detail[:200]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的可见性轮询结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回可见性轮询列表")
    return payload


def _check_behaviors() -> int:
    actual = _run_node(ROOT / TARGET)
    if len(actual) != len(EXPECTED):
        raise ValueError(f"可见性轮询用例数量变化：期望 {len(EXPECTED)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, EXPECTED)):
        if got != want:
            raise ValueError(f"可见性轮询第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(EXPECTED)


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_background_poll_refresh.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_background_poll_refresh.py")
    if "(#check_background_poll_refreshpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_background_poll_refresh.py 链接")
    if "共 26 项结构、4 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_background_poll_refresh.py 检查 26 项结构、4 项行为")


def check_background_poll_refresh() -> tuple[int, int]:
    structure = _check_structure()
    _check_reverse()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_background_poll_refresh()
    except (OSError, ValueError) as error:
        print(f"可见性轮询核对失败，{error}", file=sys.stderr)
        return 2
    print(f"可见性轮询一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
