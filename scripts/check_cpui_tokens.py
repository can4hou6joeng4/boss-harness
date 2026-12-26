#!/usr/bin/env python3
"""核对 CPUI 设计词汇在 Electron/React CSS 中的兼容令牌。

这些令牌只映射现有项目变量，不引入 Rust runtime、字体或外部资源。检查
通过临时文本变异验证缺失令牌、硬编码颜色、外部 URL 与 `!important` 会失败。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
TOKENS = "apps/desktop/src/renderer/src/styles/tokens.css"
ROLES = (
    "background", "foreground", "surface", "muted", "border", "accent",
    "danger", "success", "warning", "ring", "scrim", "selection",
)
DIMENSIONS = (
    *(f"space-{index}" for index in range(1, 7)),
    "control-height-sm", "control-height-md", "control-height-lg",
    "row-height", "focus-ring-width", "focus-ring-offset",
    "focus-ring-color", "motion-fast", "motion-normal",
)
ROLE_RE = re.compile(r"--cpui-(?P<name>[a-z0-9-]+)\s*:\s*(?P<value>[^;]+);")
VAR_RE = re.compile(r"^var\(\s*--[a-z0-9-]+(?:\s*,[^)]*)?\s*\)$", re.IGNORECASE)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def _check(source: str) -> tuple[int, int]:
    structures = 0
    structures += _expect("/* CPUI compatibility tokens:" in source, "缺少 CPUI token 起始标记")
    structures += _expect("html[data-density=\"compact\"]" in source, "缺少 compact 密度覆盖")
    structures += _expect("--cpui-density-gap: 2px;" in source, "缺少 compact gap 覆盖")
    for theme in (":root", "html:not(.dark)"):
        start = source.find(theme)
        end = source.find("}", start)
        body = source[start:end] if start >= 0 and end >= 0 else ""
        for role in ROLES:
            structures += _expect(
                f"--cpui-{role}:" in body,
                f"{theme} 缺少 --cpui-{role}",
            )
    for name in DIMENSIONS:
        structures += _expect(f"--cpui-{name}:" in source, f"缺少 --cpui-{name}")
    for match in ROLE_RE.finditer(source):
        if match.group("name") in ROLES:
            structures += _expect(
                VAR_RE.fullmatch(match.group("value").strip()) is not None,
                f"--cpui-{match.group('name')} 必须引用既有变量",
            )
    structures += _expect("@import" not in source, "tokens.css 不得新增 @import")
    structures += _expect("url(" not in source, "CPUI token 不得引用外部 URL")
    marker = source.find("/* CPUI compatibility tokens:")
    block_end = source.find("\n}", marker)
    token_block = source[marker:block_end if block_end >= 0 else len(source)]
    structures += _expect("!important" not in token_block, "CPUI token 区块不得使用 !important")

    behaviors = 0
    mutations = (
        ("删除 role", source.replace("--cpui-background:", "--cpui-missing:", 1)),
        ("删除 compact", source.replace("html[data-density=\"compact\"]", "html[data-density=\"missing\"]", 1)),
        ("硬编码颜色", source.replace("--cpui-accent: var(--accent-color);", "--cpui-accent: #fff;", 1)),
        ("外部 URL", source.replace("/* CPUI compatibility tokens:", "/* CPUI compatibility tokens: url(https://example.invalid)", 1)),
        ("important", source.replace("--cpui-row-height: 28px;", "--cpui-row-height: 28px !important;", 1)),
    )
    for label, mutated in mutations:
        try:
            _check_static(mutated)
        except ValueError:
            behaviors += 1
        else:
            raise ValueError(f"行为变异未被拒绝：{label}")
    behaviors += _expect("--cpui-focus-ring-color: var(--accent-cyan);" in source, "focus ring 颜色映射缺失")
    behaviors += _expect("--cpui-motion-fast: var(--transition-fast);" in source, "motion fast 映射缺失")
    behaviors += _expect("--cpui-motion-normal: var(--transition-normal);" in source, "motion normal 映射缺失")
    return structures, behaviors


def _check_static(source: str) -> None:
    """只运行结构检查，供行为变异使用，避免递归执行变异。"""
    if "/* CPUI compatibility tokens:" not in source:
        raise ValueError("缺少 CPUI token 起始标记")
    if "html[data-density=\"compact\"]" not in source:
        raise ValueError("缺少 compact 密度覆盖")
    for theme in (":root", "html:not(.dark)"):
        start = source.find(theme)
        end = source.find("}", start)
        body = source[start:end] if start >= 0 and end >= 0 else ""
        for role in ROLES:
            if f"--cpui-{role}:" not in body:
                raise ValueError(f"{theme} 缺少 --cpui-{role}")
    for match in ROLE_RE.finditer(source):
        if match.group("name") in ROLES and VAR_RE.fullmatch(match.group("value").strip()) is None:
            raise ValueError("CPUI role alias 必须引用变量")
    marker = source.find("/* CPUI compatibility tokens:")
    block_end = source.find("\n}", marker)
    token_block = source[marker:block_end if block_end >= 0 else len(source)]
    if "!important" in token_block or "url(" in token_block or "@import" in token_block:
        raise ValueError("CPUI token 区块含危险样式")


def main() -> int:
    try:
        structures, behaviors = _check(_read(TOKENS))
    except (OSError, ValueError) as error:
        print(f"CPUI token 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"CPUI tokens: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
