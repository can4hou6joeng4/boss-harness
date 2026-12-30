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
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

TOKENS = "apps/desktop/src/renderer/src/styles/tokens.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
ROLES = (
    "background", "foreground", "surface", "muted", "subtle", "muted-foreground", "border", "accent",
    "danger", "success", "warning", "ring", "scrim", "selection", "modal-surface",
)
DIMENSIONS = (
    *(f"space-{index}" for index in range(1, 7)),
    "control-height-sm", "control-height-md", "control-height-lg",
    "row-height", "focus-ring-width", "focus-ring-offset",
    "focus-ring-color", "motion-fast", "motion-normal",
)
COMPACT = (
    *(f"space-{index}" for index in range(1, 7)),
    "control-height-sm", "control-height-md", "control-height-lg",
    "row-height", "density-gap",
)
ALL_NAMES = frozenset((*ROLES, *DIMENSIONS, "density-gap"))
CPUI_DECLARATION = re.compile(r"--cpui-(?P<name>[a-z0-9-]+)\s*:\s*(?P<value>[^;}]*)", re.I)
VAR_RE = re.compile(r"^var\(\s*--[a-z0-9-]+\s*\)$", re.IGNORECASE)
FORBIDDEN = (
    (re.compile(r"!\s*important", re.I), "CPUI 令牌不得使用 important"),
    (re.compile(r"@import\b", re.I), "tokens.css 不得新增 @import"),
    (re.compile(r"\burl\s*\(", re.I), "CPUI token 不得引用外部 URL"),
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def _without_comments(source: str) -> str:
    return re.sub(r"/\*.*?\*/", "", source, flags=re.S)


def _top_level_blocks(css: str) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = []
    index = 0
    buffer: list[str] = []
    while index < len(css):
        char = css[index]
        if char == "{":
            prelude = "".join(buffer).strip()
            buffer = []
            depth = 1
            end = index + 1
            while end < len(css) and depth:
                if css[end] == "{":
                    depth += 1
                elif css[end] == "}":
                    depth -= 1
                end += 1
            if depth:
                raise ValueError("tokens.css 花括号不匹配")
            blocks.append((prelude, css[index + 1:end - 1]))
            index = end
            continue
        if char == "}":
            raise ValueError("tokens.css 花括号不匹配")
        buffer.append(char)
        index += 1
    return blocks


def _unique_block(blocks: list[tuple[str, str]], selector: str) -> str:
    bodies = [body for prelude, body in blocks if prelude == selector]
    if len(bodies) != 1:
        raise ValueError(f"tokens.css 必须且只能包含一个 {selector} 区块")
    return bodies[0]


def _declarations(body: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for declaration in body.split(";"):
        if ":" not in declaration:
            continue
        name, value = declaration.split(":", 1)
        name = name.strip()
        if name.startswith("--"):
            found.setdefault(name, []).append(value.strip())
    return found


def _check_static(source: str) -> int:
    structures = 0
    structures += _expect("/* CPUI compatibility tokens:" in source, "缺少 CPUI token 起始标记")
    cleaned = _without_comments(source)
    blocks = _top_level_blocks(cleaned)
    dark = _declarations(_unique_block(blocks, ":root"))
    light = _declarations(_unique_block(blocks, "html:not(.dark)"))
    compact = _declarations(_unique_block(blocks, 'html[data-density="compact"]'))

    for label, declarations in ((":root", dark), ("html:not(.dark)", light)):
        for role in ROLES:
            name = f"--cpui-{role}"
            values = declarations.get(name, [])
            structures += _expect(len(values) == 1, f"{label} 缺少或重复定义 {name}")
            if values:
                structures += _expect(
                    VAR_RE.fullmatch(values[0]) is not None,
                    f"{name} 必须仅引用既有变量",
                )
    for name in DIMENSIONS:
        structures += _expect(f"--cpui-{name}" in dark, f":root 缺少 --cpui-{name}")
    for name in COMPACT:
        structures += _expect(f"--cpui-{name}" in compact, f"compact 区块缺少 --cpui-{name}")
    structures += _expect(
        compact.get("--cpui-density-gap") == ["2px"],
        "compact 区块必须保留 --cpui-density-gap: 2px",
    )

    declarations = list(CPUI_DECLARATION.finditer(cleaned))
    structures += _expect(bool(declarations), "未找到任何 --cpui-* 声明")
    for match in declarations:
        name = match.group("name")
        value = match.group("value").strip()
        structures += _expect(name in ALL_NAMES, f"发现未登记 token：--cpui-{name}")
        for pattern, message in FORBIDDEN:
            structures += _expect(pattern.search(value) is None, f"--cpui-{name} {message}")
    for prelude, body in blocks:
        if prelude == "@media (prefers-reduced-motion: reduce)":
            continue
        structures += _expect(
            re.search(r"!\s*important", body, re.I) is None,
            f"{prelude} 区块不得使用 !important",
        )
    structures += _expect(
        re.search(r"@import\b", cleaned, re.I) is None,
        "tokens.css 不得新增 @import",
    )
    structures += _expect(
        re.search(r"\burl\s*\(", cleaned, re.I) is None,
        "tokens.css 不得引用外部 URL",
    )
    structures += _expect(
        "@media (prefers-reduced-motion: reduce)" in cleaned,
        "不得删除全局 reduced-motion 区块",
    )
    structures += _expect(
        "--transition-fast: 0.01s" in cleaned and "--transition-normal: 0.01s" in cleaned,
        "reduced-motion 必须保留近零过渡令牌",
    )
    return structures


def _expect_rejected(source: str, label: str) -> None:
    try:
        _check_static(source)
    except ValueError:
        return
    raise ValueError(f"行为变异未被拒绝：{label}")


def _check(source: str) -> tuple[int, int]:
    structures = _check_static(source)
    behaviors = 0
    mutations = (
        ("删除 role", source.replace("--cpui-background:", "--cpui-missing:", 1)),
        ("删除 compact", source.replace('html[data-density="compact"]', 'html[data-density="missing"]', 1)),
        ("硬编码颜色", source.replace("--cpui-accent: var(--accent-color);", "--cpui-accent: #fff;", 1)),
        ("外部 @import", '@import url("https://example.invalid/a.css");\n' + source),
        ("important", source.replace("--cpui-row-height: 28px;", "--cpui-row-height: 28px !important;", 1)),
        ("注释伪装 role", source.replace("--cpui-accent: var(--accent-color);", "/* --cpui-accent: var(--accent-color); */", 1)),
        ("注释伪装 compact", source.replace('html[data-density="compact"]', 'html[data-density="missing"] /* html[data-density="compact"] */', 1)),
        ("未登记 token", source.replace("--cpui-row-height: 28px;", "--cpui-evil: #fff; --cpui-row-height: 28px;", 1)),
        ("大写 URL", source.replace("--cpui-row-height: 28px;", "--cpui-row-height: URL(https://example.invalid/a);", 1)),
        ("颜色 fallback", source.replace("--cpui-accent: var(--accent-color);", "--cpui-accent: var(--accent-color, #fff);", 1)),
    )
    for label, mutated in mutations:
        _expect_rejected(mutated, label)
        behaviors += 1
    clean_comment = source.replace("/* CPUI compatibility tokens:", "/* CPUI compatibility tokens: url(https://example.invalid)", 1)
    try:
        _check_static(clean_comment)
    except ValueError as error:
        raise ValueError("注释中的 inert URL 不应被误判") from error
    behaviors += 1
    behaviors += _expect("--cpui-focus-ring-color: var(--accent-cyan);" in source, "focus ring 颜色映射缺失")
    behaviors += _expect("--cpui-motion-fast: var(--transition-fast);" in source, "motion fast 映射缺失")
    behaviors += _expect("--cpui-motion-normal: var(--transition-normal);" in source, "motion normal 映射缺失")
    behaviors += _expect("--cpui-muted: var(--text-muted);" in source, "legacy muted 兼容映射缺失")
    behaviors += _expect("--cpui-subtle: var(--text-faint);" in source, "subtle 兼容映射缺失")
    behaviors += _expect("--cpui-muted-foreground: var(--text-muted);" in source, "muted foreground 映射缺失")
    return structures, behaviors


def main() -> int:
    try:
        structures, behaviors = _check(_read(TOKENS))
        require_documented_counts(_read(DOCS), DOCS, "check_cpui_tokens.py", structures, behaviors)
    except (OSError, ValueError) as error:
        print(f"CPUI token 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"CPUI tokens: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
