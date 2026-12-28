#!/usr/bin/env python3
"""核对会话内查找的高亮区间、折叠块语义与搜索结果关键词对比度。

查找把归一化文本的命中偏移映射回原文，合并同一次字素展开产生的重叠区间，
并按上限收束；关闭的 `<details>` 内文字不参与统计与高亮。这里固定这些规则，
避免高亮标错位置、计数大于可见命中，或长会话挂载过多区间。

同时核对 `SearchDialog.tsx` 的 `.search-match` 使用主题令牌，并在深色 / 浅色
主题与各结果行状态下按 WCAG 实算对比度（不低于 4.5:1）；颜色解析与叠层合成
由 `scripts/style_contrast.py` 离线完成，不依赖浏览器。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from style_contrast import (  # noqa: E402
    composite,
    contrast_ratio,
    declarations,
    format_hex,
    parse_color,
    resolve_value,
    resolve_color,
    rule_bodies,
    rule_body,
    rule_blocks,
    theme_variables,
)

HIGHLIGHT = "apps/desktop/src/renderer/src/data/findHighlight.ts"
TOKENS = "apps/desktop/src/renderer/src/styles/tokens.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
MODAL_SURFACE = "apps/desktop/src/renderer/src/styles/modal-surface.css"
SEARCH_DIALOG_STYLE = "apps/desktop/src/renderer/src/styles/search-dialog.css"
SEARCH_DIALOG = "apps/desktop/src/renderer/src/components/SearchDialog.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"
MIN_SEARCH_MATCH_CONTRAST = 4.5
SEARCH_MATCH_OVERRIDE_PROPERTY = re.compile(
    r"(?:color|background(?:-[a-z-]+)?|opacity)\Z"
)

SEARCH_MATCH_STATES = (
    ("默认结果行", ".search-result"),
    ("选中结果行", ".search-result.highlighted"),
    ("悬停消息命中", ".search-message-hit:hover"),
)

FRAGMENTS = (
    "export const FIND_HIGHLIGHT_LIMIT = 200;",
    "const { normalized, starts, ends } = mapped;",
    "const index = normalized.indexOf(needle, from);",
    "const start = starts[index];",
    "const end = ends[index + needle.length - 1];",
    "if (start === undefined || end === undefined) break;",
    "if (previous && start < previous.end) previous.end = Math.max(previous.end, end);",
    "else ranges.push({ start, end });",
    "from = index + needle.length;",
    "if (start < cursor) continue;",
    'if (start > cursor) segments.push({ text: text.slice(cursor, start), match: false });',
    'segments.push({ text: text.slice(start, end), match: true });',
    'if (cursor < text.length) segments.push({ text: text.slice(cursor), match: false });',
    "if (element instanceof HTMLDetailsElement && !element.open) {",
    'const summary = element.querySelector(":scope > summary");',
    "if (!summary || !summary.contains(node)) return true;",
    "if (!text.data || (!includeFolded && foldedAway(text, root))) continue;",
    "if (end < combined.length) {",
    "range.setEnd(last, last.data.length);",
    "const needle = searchText(query).trim();",
    "const needle = kernelSearchText(query.trim());",
    "return scanRanges(searchTextWithMap(text), needle, limit);",
    "return scanRanges(kernelSearchTextWithMap(text), needle, limit);",
)

ORDERED = (
    # 扫描：归一化文本找命中 → 映射回原文 → 重叠合并 → 从命中末尾继续。
    (
        "const { normalized, starts, ends } = mapped;",
        "const index = normalized.indexOf(needle, from);",
        "const start = starts[index];",
        "const end = ends[index + needle.length - 1];",
        "if (start === undefined || end === undefined) break;",
        "if (previous && start < previous.end) previous.end = Math.max(previous.end, end);",
        "from = index + needle.length;",
    ),
    # 拆分：按区间顺序输出未命中 / 命中片段，末尾补剩余原文。
    (
        "if (start < cursor) continue;",
        "if (start > cursor) segments.push({ text: text.slice(cursor, start), match: false });",
        "segments.push({ text: text.slice(start, end), match: true });",
        "if (cursor < text.length) segments.push({ text: text.slice(cursor), match: false });",
    ),
    # 折叠块：从节点向上找最近一层未展开的 details，summary 例外。
    (
        "if (element instanceof HTMLDetailsElement && !element.open) {",
        'const summary = element.querySelector(":scope > summary");',
        "if (!summary || !summary.contains(node)) return true;",
    ),
    # 收集：跳过折叠内容（可配置）→ 合并文本 → 映射区间 → 末尾收束。
    (
        "if (!text.data || (!includeFolded && foldedAway(text, root))) continue;",
        "const combined = parts.join(\"\");",
        "if (end < combined.length) {",
        "range.setEnd(last, last.data.length);",
    ),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"搜索结果高亮变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_true(condition: bool, label: str) -> int:
    if not condition:
        raise ValueError(f"搜索结果高亮行为不满足：{label}")
    return 1


def _var_reference(value: str | None) -> bool:
    return value is not None and re.fullmatch(
        r"var\(\s*--[a-z0-9-]+\s*\)", value.strip(), re.IGNORECASE
    ) is not None


def _rule_property(css: str, selector: str, *names: str) -> str | None:
    body = rule_body(css, selector)
    if body is None:
        return None
    properties = declarations(body)
    for name in names:
        if name in properties:
            return properties[name]
    return None


def _rule_property_scoped(css: str, selector: str, *names: str) -> str | None:
    value = _rule_property(css, selector, *names)
    if value is not None:
        return value
    return _rule_property(css, ".search-dialog-surface " + selector, *names)


def _resolve_visual_color(value: str, variables: dict[str, str]):
    resolved = resolve_value(value, variables).strip()
    match = re.fullmatch(
        r"color-mix\(in\s+srgb,\s*(.+?)\s+(\d+(?:\.\d+)?)%\s*,\s*(.+?)\s*\)",
        resolved,
        re.IGNORECASE,
    )
    if not match:
        return parse_color(resolved)
    foreground = _resolve_visual_color(match.group(1), variables)
    background = _resolve_visual_color(match.group(3), variables)
    foreground = type(foreground)(foreground.red, foreground.green, foreground.blue, foreground.alpha * float(match.group(2)) / 100)
    return composite(foreground, background)


def _search_match_override_problems(replica_css: str) -> list[str]:
    problems: list[str] = []
    if len(rule_bodies(replica_css, ".search-match")) != 1:
        problems.append(".search-match 主规则必须恰好声明一次")
    for selector, body in rule_blocks(replica_css):
        if selector == ".search-match" or ".search-match" not in selector:
            continue
        properties = sorted(
            name for name in declarations(body)
            if SEARCH_MATCH_OVERRIDE_PROPERTY.fullmatch(name)
        )
        if properties:
            problems.append(
                f"{selector} 不得用 {'、'.join(properties)} 覆盖 .search-match 对比度"
            )
    return problems


def _search_match_measurements(
    tokens_css: str, replica_css: str, dialog_source: str
) -> tuple[int, dict[tuple[str, str], float], list[str]]:
    checked = 0
    problems: list[str] = []
    ratios: dict[tuple[str, str], float] = {}

    checked += 1
    if '<mark className="search-match"' not in dialog_source:
        problems.append(f"{SEARCH_DIALOG} 未将搜索命中绑定到 .search-match")

    match_body = rule_body(replica_css, ".search-match")
    if match_body is None:
        return checked + 2, ratios, problems + [".search-match 规则缺失"]
    checked += 1
    problems.extend(_search_match_override_problems(replica_css))
    match_properties = declarations(match_body)
    background = match_properties.get("background") or match_properties.get(
        "background-color"
    )
    foreground = match_properties.get("color")
    checked += 1
    if not _var_reference(background):
        problems.append(".search-match 背景必须引用主题变量")
    checked += 1
    if not _var_reference(foreground):
        problems.append(".search-match 前景必须引用主题变量，不能继承或写死")

    surface_background = _rule_property(
        replica_css, ".surface-dialog", "background", "background-color"
    )
    checked += 1
    if surface_background is None:
        problems.append(".surface-dialog 缺少背景色，无法计算搜索结果高亮")

    row_backgrounds: dict[str, str] = {}
    for state_label, selector in SEARCH_MATCH_STATES:
        row_background = _rule_property_scoped(
            replica_css, selector, "background", "background-color"
        )
        checked += 1
        if row_background is None:
            problems.append(f"{selector} 缺少背景色，无法计算{state_label}高亮")
        else:
            row_backgrounds[selector] = row_background

    if (
        background is None
        or foreground is None
        or surface_background is None
        or len(row_backgrounds) != len(SEARCH_MATCH_STATES)
    ):
        return checked, ratios, problems

    try:
        themes = theme_variables(tokens_css)
    except ValueError as error:
        return checked + 1, ratios, problems + [str(error)]
    checked += 1

    for theme_name, variables in themes.items():
        theme_label = "暗色" if theme_name == "dark" else "浅色"
        try:
            surface = _resolve_visual_color(surface_background, variables)
            match_background = _resolve_visual_color(background, variables)
            text_color = _resolve_visual_color(foreground, variables)
            for state_label, selector in SEARCH_MATCH_STATES:
                row_overlay = _resolve_visual_color(row_backgrounds[selector], variables)
                row_color = composite(row_overlay, surface)
                mark_color = composite(match_background, row_color)
                ratio = contrast_ratio(text_color, mark_color)
                ratios[(theme_name, state_label)] = ratio
                checked += 1
                if ratio + 1e-9 < MIN_SEARCH_MATCH_CONTRAST:
                    problems.append(
                        f"{theme_label}主题{state_label} .search-match 对比度为 "
                        f"{ratio:.2f}:1，低于 {MIN_SEARCH_MATCH_CONTRAST:.1f}:1"
                    )
        except ValueError as error:
            problems.append(f"{theme_label}主题无法计算 .search-match 对比度：{error}")
    return checked, ratios, problems


def _replace_rule(css: str, selector: str, replacement: str) -> str:
    pattern = re.compile(
        r"(?m)^" + re.escape(selector) + r"\s*\{[^}]*\}", re.MULTILINE
    )
    replaced, count = pattern.subn(lambda _: replacement, css, count=1)
    if count != 1:
        raise ValueError(f"行为样本缺少规则 {selector}")
    return replaced


def _match_rule(background: str, color: str) -> str:
    return (
        f".search-match {{ background: {background}; color: {color}; "
        "border-radius: 3px; padding: 0 1px; }"
    )


def _check_search_match_behaviors() -> int:
    tokens = _read(TOKENS)
    styles = _read(REPLICA) + "\n" + _read(MODAL_SURFACE) + "\n" + _read(SEARCH_DIALOG_STYLE)
    dialog = _read(SEARCH_DIALOG)
    checked = 0

    _, ratios, problems = _search_match_measurements(tokens, styles, dialog)
    checked += _expect_value(len(problems), 0, "干净样本")
    checked += _expect_true(
        len(ratios) == 6
        and all(ratio >= MIN_SEARCH_MATCH_CONTRAST for ratio in ratios.values()),
        "两套主题 × 三种结果行状态的实算对比度均须不低于 4.5:1",
    )

    old_muted = _replace_rule(
        styles, ".search-match", _match_rule("var(--highlight-search-match-bg)", "var(--text-muted)")
    )
    _, muted_ratios, muted_problems = _search_match_measurements(
        tokens, old_muted, dialog
    )
    checked += _expect_true(
        bool(muted_problems)
        and muted_ratios[("dark", "默认结果行")] < MIN_SEARCH_MATCH_CONTRAST,
        "旧继承 --text-muted 在暗色默认结果行应被检出",
    )

    old_faint = _replace_rule(
        styles, ".search-match", _match_rule("var(--highlight-search-match-bg)", "var(--text-faint)")
    )
    _, faint_ratios, faint_problems = _search_match_measurements(
        tokens, old_faint, dialog
    )
    checked += _expect_true(
        bool(faint_problems)
        and faint_ratios[("light", "默认结果行")] < MIN_SEARCH_MATCH_CONTRAST,
        "旧继承 --text-faint 在浅色默认结果行应被检出",
    )

    literal_background = _replace_rule(
        styles,
        ".search-match",
        _match_rule("rgba(255, 214, 102, .28)", "var(--text-main)"),
    )
    _, _, literal_problems = _search_match_measurements(
        tokens, literal_background, dialog
    )
    checked += _expect_true(
        any("背景必须引用主题变量" in problem for problem in literal_problems),
        "写死背景色应被检出",
    )

    inherited_color = _replace_rule(
        styles,
        ".search-match",
        _match_rule("var(--highlight-search-match-bg)", "inherit"),
    )
    _, _, inherited_problems = _search_match_measurements(
        tokens, inherited_color, dialog
    )
    checked += _expect_true(
        any("前景必须引用主题变量" in problem for problem in inherited_problems),
        "继承前景色应被检出",
    )

    missing_token = tokens.replace(
        "--highlight-search-match-bg: rgba(255,214,102,.28);", ""
    )
    _, _, missing_problems = _search_match_measurements(
        missing_token, styles, dialog
    )
    checked += _expect_true(
        any("未定义的 CSS 变量" in problem for problem in missing_problems),
        "缺失主题令牌应被检出",
    )

    blended = composite(
        parse_color("rgba(255,214,102,.28)"), parse_color("#171e1a")
    )
    checked += _expect_true(
        format_hex(blended) == "#58522f"
        and contrast_ratio(parse_color("#ece7df"), blended)
        >= MIN_SEARCH_MATCH_CONTRAST,
        "透明暖黄须先与底色合成再计算对比度",
    )

    overridden_specific = (
        styles
        + "\n.search-dialog .search-match { color: inherit; }\n"
    )
    _, _, specific_problems = _search_match_measurements(
        tokens, overridden_specific, dialog
    )
    checked += _expect_true(
        any("不得用 color" in problem for problem in specific_problems),
        "更具体的 .search-match 规则覆盖前景色应被检出",
    )

    duplicated = styles + "\n.search-match { background: #fff; }\n"
    _, _, duplicate_problems = _search_match_measurements(
        tokens, duplicated, dialog
    )
    checked += _expect_true(
        any("主规则必须恰好声明一次" in problem for problem in duplicate_problems),
        "重复 .search-match 主规则应被检出",
    )
    return checked


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_find_highlight.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_find_highlight.py")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_find_highlight.py 检查 {summary}")


def check_find_highlight() -> tuple[int, int]:
    source = _read(HIGHLIGHT)
    checked = 0
    checked += _expect(FRAGMENTS, source, HIGHLIGHT)
    for group in ORDERED:
        checked += _ordered(group, source, HIGHLIGHT)
    # 反向断言：不得直接对原文扫描，不得省略重叠合并或折叠块排除。
    if re.search(r"text\.indexOf\(needle", source):
        raise ValueError(f"{HIGHLIGHT} 必须先归一化再扫描，不得直接对原文使用 indexOf")
    if "previous.end = end;" in source:
        raise ValueError(f"{HIGHLIGHT} 的重叠区间必须取最大结束位置")
    if "foldedAway(text, root)" not in source:
        raise ValueError(f"{HIGHLIGHT} 必须保留关闭折叠块的排除")
    if "FIND_HIGHLIGHT_LIMIT = 200" not in source:
        raise ValueError(f"{HIGHLIGHT} 的高亮区间上限必须保持 200")
    algorithm_structure = checked + 4

    styles = _read(REPLICA) + "\n" + _read(MODAL_SURFACE) + "\n" + _read(SEARCH_DIALOG_STYLE)
    style_structure, _, style_problems = _search_match_measurements(
        _read(TOKENS), styles, _read(SEARCH_DIALOG)
    )
    if style_problems:
        raise ValueError("搜索结果关键词高亮不合格：" + "；".join(style_problems))
    structure = algorithm_structure + style_structure
    behavior = _check_search_match_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_find_highlight()
    except ValueError as error:
        print(f"查找高亮核对失败，{error}", file=sys.stderr)
        return 2
    print(f"查找高亮一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
