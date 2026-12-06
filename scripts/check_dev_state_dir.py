#!/usr/bin/env python3
"""核对开发运行与正式数据的内核状态目录分离。

桌面主进程在内核子进程与启动自检两处展开同一份环境：打包运行时保持默认状态
目录，未打包时改用 userData 下的独立目录；显式 BOSS_HARNESS_DIR /
BOSS_CLI_HARNESS_DIR 仍然优先，BOSS_HARNESS_DEV_DIR 可覆盖开发目录。这里固定
函数体内的判断顺序与两处接线，避免某一路径被单独改动后开发会话再次写入正式
状态。
"""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = "apps/desktop/src/main/harness.ts"

FUNCTION_ORDER = (
    "function devStateDirEnv(): Record<string, string> {",
    "if (app.isPackaged) return {};",
    'if ((process.env.BOSS_HARNESS_DIR || "").trim() || (process.env.BOSS_CLI_HARNESS_DIR || "").trim()) return {};',
    'const explicit = (process.env.BOSS_HARNESS_DEV_DIR || "").trim();',
    'return { BOSS_HARNESS_DIR: explicit || join(app.getPath("userData"), "harness-dev") };',
)

USE_FRAGMENTS = (
    "...devStateDirEnv(),",
    'const env: NodeJS.ProcessEnv = { ...devStateDirEnv(), PYTHONPATH: resolve(repoRoot, "harness", "src"), PYTHONUNBUFFERED: "1" };',
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{label} 缺少或首次出现顺序变化：{fragment}")
        position = index
    return len(fragments)


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def check_dev_state_dir() -> int:
    text = _read(DESKTOP)
    checked = _ordered(FUNCTION_ORDER, text, DESKTOP)
    checked += _expect(USE_FRAGMENTS, text, DESKTOP)
    if text.count("harness-dev") != 1:
        raise ValueError(f"{DESKTOP} 的开发状态目录只允许在 devStateDirEnv 内拼接一次")
    if text.index("function devStateDirEnv") > text.index("function startupEnv"):
        raise ValueError(f"{DESKTOP} 必须先定义 devStateDirEnv 再用于启动自检环境")
    print(f"开发状态目录分离一致：{checked} 项结构")
    return 0


if __name__ == "__main__":
    sys.exit(check_dev_state_dir())
