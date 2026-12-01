#!/usr/bin/env python3
"""核对窗口装饰按平台分支的规则。

`titleBarStyle: "hiddenInset"`、`trafficLightPosition`、`vibrancy` 与透明背景都是
macOS 语义。它们此前被无条件写进 `new BrowserWindow`，Windows 与 Linux 上不会
得到系统红绿灯，也不会得到系统标题栏，窗口因此没有可用的最小化 / 最大化 / 关闭
按钮；自绘标题栏里那三个圆点又只是 `aria-hidden` 的装饰元素，点不动。

主进程与渲染层分属不同构建目标、不能互相 import，所以两边各自持有一份同规则
判断。本脚本固定两份判断一致，并直接调用主进程侧的 `windowChrome` 与渲染层侧的
`showsTrafficLightDots` 核对三平台返回值。
"""

from __future__ import annotations

from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CHROME = "apps/desktop/src/main/windowChrome.ts"
WINDOW = "apps/desktop/src/main/window.ts"
RENDERER_CHROME = "apps/desktop/src/renderer/src/data/titleBarChrome.ts"
TOKENS = "apps/desktop/src/renderer/src/styles/tokens.css"
TITLE_BAR = "apps/desktop/src/renderer/src/shell/TitleBar.tsx"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"

CHROME_FRAGMENTS = (
    "export type WindowChrome = {",
    'titleBarStyle: "hiddenInset" | "default";',
    "export const OPAQUE_WINDOW_BACKGROUNDS = { dark: \"#141a17\", light: \"#ebe7e4\" } as const;",
    "export function windowChrome(platform: string, dark: boolean): WindowChrome {",
    'if (platform === "darwin") {',
    'titleBarStyle: "hiddenInset",',
    'backgroundColor: "#00000000",',
    "trafficLightPosition: { x: 10, y: 14 },",
    'vibrancy: "menu",',
    'visualEffectState: "active",',
    "backgroundColor: dark ? OPAQUE_WINDOW_BACKGROUNDS.dark : OPAQUE_WINDOW_BACKGROUNDS.light,",
    "export function showsTrafficLightDots(platform: string): boolean {",
    'return platform === "darwin";',
)
WINDOW_FRAGMENTS = (
    'import { windowChrome } from "./windowChrome";',
    '...windowChrome(process.platform, nativeTheme.shouldUseDarkColors),',
)
RENDERER_FRAGMENTS = (
    'import type { CommandPlatform } from "./shortcuts";',
    "export function showsTrafficLightDots(platform: CommandPlatform): boolean {",
    'return platform === "mac";',
)
TITLE_BAR_FRAGMENTS = (
    'import { showsTrafficLightDots } from "../data/titleBarChrome";',
    'import { currentCommandPlatform } from "../data/shortcuts";',
    "showsTrafficLightDots(currentCommandPlatform()) && <div className=\"titlebar-window-controls\"",
)

# 三平台的期望返回值。macOS 保留 Codex 实测的四项装饰；其余平台只要系统标题栏
# 与不透明底色，不得携带任何 macOS 专有字段。
EXPECTED = {
    "darwin": {
        "titleBarStyle": "hiddenInset",
        "backgroundColor": "#00000000",
        "trafficLightPosition": {"x": 10, "y": 14},
        "vibrancy": "menu",
        "visualEffectState": "active",
        "light": "#00000000",
        "dots": True,
    },
    "win32": {
        "titleBarStyle": "default",
        "backgroundColor": "#141a17",
        "light": "#ebe7e4",
        "dots": False,
    },
    "linux": {
        "titleBarStyle": "default",
        "backgroundColor": "#141a17",
        "light": "#ebe7e4",
        "dots": False,
    },
}

# `node -e` 下 process.argv 的布局与脚本文件模式不同，路径改由环境变量传入。
NODE_SCRIPT = r"""
const chromePath = process.env.CHROME_MODULE;
const rendererPath = process.env.RENDERER_MODULE;
const chrome = await import(chromePath);
const renderer = await import(rendererPath);
const platforms = ["darwin", "win32", "linux"];
const result = {};
for (const platform of platforms) {
  result[platform] = {
    ...chrome.windowChrome(platform, true),
    dark: chrome.windowChrome(platform, true).backgroundColor,
    light: chrome.windowChrome(platform, false).backgroundColor,
    dots: renderer.showsTrafficLightDots(platform === "darwin" ? "mac" : "other"),
  };
}
result.mainDots = Object.fromEntries(platforms.map(p => [p, chrome.showsTrafficLightDots(p)]));
process.stdout.write(JSON.stringify(result));
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_behaviors() -> int:
    """把两份真实模块复制到临时目录，由 Node 直接加载并核对三平台返回值。"""
    node = shutil.which("node")
    if node is None:
        raise ValueError("找不到 node，无法执行窗口装饰行为核对")
    with tempfile.TemporaryDirectory() as directory:
        chrome = Path(directory) / "windowChrome.ts"
        renderer = Path(directory) / "titleBarChrome.ts"
        shutil.copy(ROOT / CHROME, chrome)
        shutil.copy(ROOT / RENDERER_CHROME, renderer)
        completed = subprocess.run(
            [node, "--input-type=module", "-e", NODE_SCRIPT],
            capture_output=True, text=True,
            env={**os.environ, "CHROME_MODULE": str(chrome), "RENDERER_MODULE": str(renderer)},
        )
        if completed.returncode != 0:
            raise ValueError("窗口装饰行为核对无法执行：" + completed.stderr.strip()[:200])
        actual = json.loads(completed.stdout)

    checked = 0
    for platform, expected in EXPECTED.items():
        observed = actual[platform]
        for key, value in expected.items():
            if key == "dots":
                continue
            if observed.get(key) != value:
                raise ValueError(
                    f"{platform} 的 {key} 期望 {value!r}，实际 {observed.get(key)!r}")
            checked += 1
        if observed["dots"] is not expected["dots"]:
            raise ValueError(f"{platform} 的装饰圆点可见性错误：{observed['dots']}")
        checked += 1
        # 两份判断必须一致，否则会出现有圆点没有系统按钮的组合。
        if actual["mainDots"][platform] is not expected["dots"]:
            raise ValueError(f"{platform} 的主进程与渲染层圆点判断不一致")
        checked += 1
    # 非 macOS 不得携带任何 macOS 专有字段。
    for platform in ("win32", "linux"):
        extra = set(actual[platform]) - {"titleBarStyle", "backgroundColor", "dark", "light", "dots"}
        if extra:
            raise ValueError(f"{platform} 不得携带 macOS 专有窗口选项：{sorted(extra)}")
        checked += 1
    return checked


def _theme_backgrounds() -> tuple[str, str]:
    """从 tokens.css 取暗色与亮色的 `--bg-app`。

    ``:root`` 是暗色默认值，``html:not(.dark)`` 覆盖为亮色值；两处都必须存在，
    否则主进程的兜底底色就会和界面差一截。
    """
    css = _read(TOKENS)
    light_start = css.find("html:not(.dark)")
    if light_start < 0:
        raise ValueError(f"{TOKENS} 缺少亮色主题块")
    dark_match = re.search(r"--bg-app:\s*(#[0-9a-fA-F]{6});", css[:light_start])
    light_match = re.search(r"--bg-app:\s*(#[0-9a-fA-F]{6});", css[light_start:])
    if dark_match is None or light_match is None:
        raise ValueError(f"{TOKENS} 的暗色或亮色主题缺少 --bg-app")
    return dark_match.group(1).lower(), light_match.group(1).lower()


def _check_structures() -> int:
    chrome = _read(CHROME)
    window = _read(WINDOW)
    renderer = _read(RENDERER_CHROME)
    title_bar = _read(TITLE_BAR)
    checked = 0
    checked += _expect(CHROME_FRAGMENTS, chrome, CHROME)
    checked += _expect(WINDOW_FRAGMENTS, window, WINDOW)
    checked += _expect(RENDERER_FRAGMENTS, renderer, RENDERER_CHROME)
    checked += _expect(TITLE_BAR_FRAGMENTS, title_bar, TITLE_BAR)
    # 反向断言：不得退回把 macOS 装饰硬编码进 BrowserWindow 的写法，
    # 也不得无条件渲染装饰圆点。
    if 'titleBarStyle: "hiddenInset"' in window:
        raise ValueError(f"{WINDOW} 不得硬编码 macOS 标题栏样式")
    # 只看代码行：文档注释里提到这些选项名是正当的。
    code_lines = [line for line in window.splitlines() if not line.lstrip().startswith(("*", "//", "/*"))]
    for line in code_lines:
        if "trafficLightPosition" in line or "vibrancy" in line:
            raise ValueError(f"{WINDOW} 不得硬编码 macOS 专有窗口选项")
    if 'className="titlebar-window-controls"' in title_bar.split("showsTrafficLightDots", 1)[0]:
        raise ValueError(f"{TITLE_BAR} 的装饰圆点必须经平台判断")
    # 非 macOS 的两种兜底底色必须与主题令牌一致：主题改了而主进程没跟上时，
    # 窗口会在界面绘出前露出另一种颜色。
    dark_bg, light_bg = _theme_backgrounds()
    for name, expected in (("dark", dark_bg), ("light", light_bg)):
        declaration = f'{name}: "{expected}"'
        if declaration not in chrome:
            raise ValueError(f"{CHROME} 的 {name} 兜底底色必须与 tokens.css 的 --bg-app 一致（{expected}）")
        checked += 1
    # 平台归一必须走既有入口：直接读 preload 字段会漏掉浏览器预览与读取失败的兜底。
    if "window.boss?.versions?.platform" in title_bar:
        raise ValueError(f"{TITLE_BAR} 不得直接读 preload 平台字段")
    return checked


def _check_documentation(structures: int, behaviors: int) -> None:
    """技术参考必须写出与实跑一致的覆盖计数，避免描述停在旧版本。"""
    reference = _read(TECHNICAL_REFERENCE)
    if "scripts/check_window_chrome.py" not in reference:
        raise ValueError(f"{TECHNICAL_REFERENCE} 缺少 check_window_chrome.py 的索引")
    summary = f"共 {structures} 项结构、{behaviors} 项行为"
    if summary not in reference:
        raise ValueError(f"{TECHNICAL_REFERENCE} 缺少窗口装饰检查的计数：{summary}")


def main() -> int:
    try:
        structures = _check_structures()
        behaviors = _check_behaviors()
        _check_documentation(structures, behaviors)
    except (OSError, ValueError) as error:
        print(f"窗口装饰平台分支核对失败，{error}", file=sys.stderr)
        return 2
    print(f"窗口装饰平台分支一致：{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
