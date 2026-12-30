#!/usr/bin/env python3
"""核对输入框焦点替代，以及设置弹窗输入焦点环的可见性。

搜索框与 Composer 为了统一外观会写 `outline: none`。一旦这样做，键盘
Tab 聚焦时浏览器默认焦点环消失；此时容器必须提供 `:focus-within` 的
边框或背景变化，否则界面没有任何可见反馈。设置弹窗的数字与模型输入
不得再用 `outline: none` 关闭共享焦点环，且焦点环在深浅主题下对输入
底色与所在面板都要达到 3:1。这里固定这些输入与容器的对应关系，并离线
实算 `--text-main` 焦点环的对比度；输入独占规则、宽泛选择器或 `outline-*`
长属性都不得覆盖共享焦点环。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from style_contrast import (  # noqa: E402
    contrast_ratio,
    declarations,
    resolve_color,
    resolve_value,
    rule_bodies,
    rule_body,
    rule_blocks,
    strip_comments,
    theme_variables,
)

STYLES = ROOT / "apps/desktop/src/renderer/src/styles"
TOKENS = "apps/desktop/src/renderer/src/styles/tokens.css"
SETTINGS = "apps/desktop/src/renderer/src/styles/settings.css"
COMPOSER = "apps/desktop/src/renderer/src/styles/composer-surface-visual.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SETTINGS_FOCUS_SELECTOR = (
    ".settings-dialog :is(button, select, a, input):focus-visible"
)
COMPOSER_FOCUS_SELECTOR = ".composer-cpui-surface:focus-within"
SETTINGS_TARGETS = (
    (".settings-number-input", ".settings-dialog"),
    (".settings-model-input", ".settings-model-form"),
)
MIN_FOCUS_CONTRAST = 3.0
OUTLINE_VALUE = re.compile(
    r"(?P<width>\d+(?:\.\d+)?)px\s+(?P<style>solid|double|dashed|dotted)\s+(?P<color>.+)",
    re.IGNORECASE,
)
OUTLINE_PROPERTY = re.compile(r"outline(?:-[a-z-]+)?\Z")
FOCUS_PSEUDO = re.compile(r":focus(?:-visible)?(?![\w-])")
SETTINGS_INPUT_SELECTOR = re.compile(
    r"\.settings-number-input(?![\w-])|\.settings-model-input(?![\w-])"
    r"|\.settings-dialog\b[^,{]*?(?<![\w-])input(?![\w-])"
    r"|\.settings-model-form\b[^,{]*?(?<![\w-])input(?![\w-])"
)

INPUTS = (
    (".workspace-pages-surface .page-search input", (".workspace-pages-surface .page-search:focus-within",)),
    (".search-dialog-surface .search-field input", (".search-dialog-surface .search-field:focus-within",)),
    (".composer-cpui-menu .composer-menu-search input", (".composer-cpui-menu .composer-menu-search:focus-within",)),
    (".composer-cpui-surface > textarea", (COMPOSER_FOCUS_SELECTOR,)),
    (".dialog-form input", (".dialog-form input:focus-visible",)),
    (".sidechat-surface .sidechat-composer-surface input", (".sidechat-surface .sidechat-composer-surface input:focus-visible",)),
    (".settings-number-input", (SETTINGS_FOCUS_SELECTOR,)),
    (".settings-model-input", (SETTINGS_FOCUS_SELECTOR,)),
)
VISIBLE_MARKERS = (
    "outline: 2px",
    "outline: var(--cpui-focus-ring-width)",
    "border",
    "background",
    "box-shadow",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _read_all() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(STYLES.glob("*.css"))
    )


def _rule_body(css: str, selector: str) -> str | None:
    return rule_body(css, selector)


def _visible_focus(css: str, fallback: str) -> bool:
    body = _rule_body(css, fallback)
    return body is not None and any(marker in body for marker in VISIBLE_MARKERS)


def _focus_problems(css: str) -> list[str]:
    problems: list[str] = []
    for selector, fallbacks in INPUTS:
        bodies = [_rule_body(css, selector), _rule_body(css, selector + ":focus-visible")]
        if all(body is None for body in bodies):
            problems.append(f"缺少输入规则 {selector}")
            continue
        if not any(body is not None and "outline: none" in body for body in bodies):
            continue
        if not any(_visible_focus(css, fallback) for fallback in fallbacks):
            problems.append(
                f"{selector} 移除了默认焦点环，但缺少替代：" + "、".join(fallbacks)
            )
    return problems


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"焦点可见性变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_true(condition: bool, label: str) -> int:
    if not condition:
        raise ValueError(f"焦点可见性行为不满足：{label}")
    return 1


def _var_reference(value: str | None) -> bool:
    return value is not None and re.fullmatch(
        r"var\(\s*--[a-z0-9-]+\s*\)", value.strip(), re.IGNORECASE
    ) is not None


def _outline_spec(body: str) -> tuple[float, str, str, float | None] | None:
    properties = declarations(body)
    outline = properties.get("outline")
    if outline is None:
        return None
    match = OUTLINE_VALUE.fullmatch(" ".join(outline.split()))
    if match is None:
        return None
    offset_text = properties.get("outline-offset")
    offset = None
    if offset_text is not None:
        offset_match = re.fullmatch(
            r"(\d+(?:\.\d+)?)px", offset_text.strip(), re.IGNORECASE
        )
        if offset_match is not None:
            offset = float(offset_match.group(1))
    return (
        float(match.group("width")),
        match.group("style").lower(),
        match.group("color").strip(),
        offset,
    )


def _outline_properties(body: str) -> list[str]:
    return sorted(
        name for name in declarations(body) if OUTLINE_PROPERTY.fullmatch(name)
    )


def _targets_settings_input_focus(selector: str) -> bool:
    if FOCUS_PSEUDO.search(selector) is None:
        return False
    if SETTINGS_INPUT_SELECTOR.search(selector) is not None:
        return True
    return (
        any(scope in selector for scope in (".settings-dialog", ".settings-model-form"))
        and ":is(" in selector
        and re.search(r"(?<![\w-])input(?![\w-])", selector) is not None
    )


def _settings_focus_override_problems(
    settings_css: str, shared_selector: str
) -> list[str]:
    problems: list[str] = []
    exact_selectors = {selector + ":focus-visible" for selector, _ in SETTINGS_TARGETS}
    shared_count = 0
    for selector, body in rule_blocks(settings_css):
        if selector == shared_selector:
            shared_count += 1
            continue
        if selector in exact_selectors:
            continue
        outline_properties = _outline_properties(body)
        if outline_properties and _targets_settings_input_focus(selector):
            problems.append(
                f"{selector} 不得声明 {'、'.join(outline_properties)} 覆盖设置输入共享焦点环"
            )
    if shared_count != 1:
        problems.append(f"{shared_selector} 必须且只能声明一次")
    return problems


def _settings_focus_problems(
    tokens_css: str, settings_css: str
) -> tuple[int, list[str]]:
    checked = 0
    problems: list[str] = []
    try:
        themes = theme_variables(tokens_css)
    except ValueError as error:
        return 1, [str(error)]
    checked += 1

    clean_settings = strip_comments(settings_css)
    shared = re.search(
        r"(?m)^(\.settings-dialog\s+:is\(([^)]*)\):focus-visible)\s*\{([^}]*)\}",
        clean_settings,
    )
    checked += 1
    if shared is None:
        return checked, problems + [f"缺少 {SETTINGS_FOCUS_SELECTOR} 规则"]
    shared_selector = " ".join(shared.group(1).split())

    selector_args = {part.strip() for part in shared.group(2).split(",")}
    checked += 1
    if not {"button", "select", "a", "input"} <= selector_args:
        problems.append(
            "设置弹窗焦点规则必须同时覆盖 button / select / a / input，复用统一焦点环"
        )

    outline = _outline_spec(shared.group(3))
    checked += 1
    if outline is None:
        return checked, problems + ["设置焦点规则缺少有效的 2px outline"]
    width, style, outline_color, offset = outline

    checked += 1
    if width < 2:
        problems.append(f"设置焦点环宽度不足 2px：{width:g}px")
    checked += 1
    if style != "solid":
        problems.append(f"设置焦点环线型应为 solid，实际为 {style}")
    checked += 1
    if not _var_reference(outline_color):
        problems.append("设置焦点环颜色必须引用主题变量")
    checked += 1
    if offset is None or offset < 0:
        problems.append("设置焦点规则缺少非负 outline-offset")

    checked += 1
    problems.extend(_settings_focus_override_problems(settings_css, shared_selector))

    for selector, outer_selector in SETTINGS_TARGETS:
        input_body = rule_body(settings_css, selector)
        checked += 1
        if input_body is None:
            problems.append(f"缺少设置输入规则 {selector}")
            continue
        input_properties = declarations(input_body)
        input_background = input_properties.get(
            "background"
        ) or input_properties.get("background-color")
        checked += 1
        if input_background is None:
            problems.append(f"{selector} 缺少背景色，无法计算焦点对比度")
            continue

        checked += 1
        focus_bodies = rule_bodies(settings_css, selector + ":focus-visible")
        if any(_outline_properties(body) for body in focus_bodies):
            problems.append(f"{selector}:focus-visible 不得覆盖共享焦点环")

        outer_body = rule_body(settings_css, outer_selector)
        checked += 1
        outer_properties = declarations(outer_body or "")
        outer_background = outer_properties.get(
            "background"
        ) or outer_properties.get("background-color")
        checked += 1
        if outer_body is None or outer_background is None:
            problems.append(f"{outer_selector} 缺少背景色，无法计算焦点对比度")
            continue

        for theme_name, variables in themes.items():
            theme_label = "暗色" if theme_name == "dark" else "浅色"
            try:
                outline_value = resolve_color(outline_color, variables)
                input_background_value = resolve_color(input_background, variables)
                outer_background_value = resolve_color(outer_background, variables)
                for surface_label, background in (
                    ("输入底色", input_background_value),
                    ("所在面板", outer_background_value),
                ):
                    ratio = contrast_ratio(outline_value, background)
                    checked += 1
                    if ratio + 1e-9 < MIN_FOCUS_CONTRAST:
                        problems.append(
                            f"{theme_label}主题 {selector} 焦点环与{surface_label}对比度 "
                            f"{ratio:.2f}:1，低于 {MIN_FOCUS_CONTRAST:.1f}:1"
                        )
            except ValueError as error:
                problems.append(
                    f"{theme_label}主题无法计算 {selector} 焦点对比度：{error}"
                )
    return checked, problems


def _composer_focus_problems(
    tokens_css: str, composer_css: str
) -> tuple[int, list[str]]:
    checked = 0
    problems: list[str] = []
    body = _rule_body(composer_css, COMPOSER_FOCUS_SELECTOR)
    checked += 1
    if body is None:
        return checked, [f"缺少 {COMPOSER_FOCUS_SELECTOR} 焦点规则"]

    properties = declarations(body)
    checked += 1
    outline = properties.get("outline")
    if outline is None or " ".join(outline.split()) != (
        "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
    ):
        problems.append(
            "Composer 焦点必须使用 CPUI 3px 焦点环宽度、实线与主题颜色令牌"
        )
    checked += 1
    if properties.get("outline-offset", "").strip() != (
        "var(--cpui-focus-ring-offset)"
    ):
        problems.append("Composer 焦点必须使用 CPUI outline-offset 令牌")

    try:
        themes = theme_variables(tokens_css)
    except ValueError as error:
        return checked + 1, problems + [str(error)]
    checked += 1

    for theme_name, variables in themes.items():
        theme_label = "暗色" if theme_name == "dark" else "浅色"
        try:
            width_value = resolve_value(
                "var(--cpui-focus-ring-width)", variables
            ).strip()
            offset_value = resolve_value(
                "var(--cpui-focus-ring-offset)", variables
            ).strip()
            width_match = re.fullmatch(
                r"(\d+(?:\.\d+)?)px", width_value, re.IGNORECASE
            )
            offset_match = re.fullmatch(
                r"(\d+(?:\.\d+)?)px", offset_value, re.IGNORECASE
            )
            checked += 2
            if width_match is None or float(width_match.group(1)) < 2:
                problems.append(
                    f"{theme_label}主题 Composer 焦点环宽度不足 2px：{width_value}"
                )
            if offset_match is None or float(offset_match.group(1)) < 0:
                problems.append(
                    f"{theme_label}主题 Composer 焦点偏移无效：{offset_value}"
                )

            ring = resolve_color("var(--cpui-focus-ring-color)", variables)
            for background_name, background_value in (
                ("输入表面", "var(--cpui-surface)"),
                ("窗口背景", "var(--bg-window)"),
            ):
                background = resolve_color(background_value, variables)
                ratio = contrast_ratio(ring, background)
                checked += 1
                if ratio + 1e-9 < MIN_FOCUS_CONTRAST:
                    problems.append(
                        f"{theme_label}主题 Composer 焦点环与{background_name}"
                        f"对比度 {ratio:.2f}:1，低于 {MIN_FOCUS_CONTRAST:.1f}:1"
                    )
        except ValueError as error:
            problems.append(
                f"{theme_label}主题无法计算 Composer 焦点参数：{error}"
            )
    return checked, problems


def _check_behaviors() -> int:
    sample = "\n".join(
        f"{selector} {{ border: 0; outline: none; }}\n"
        + "\n".join(f"{fallback} {{ border-color: red; }}" for fallback in fallbacks)
        for selector, fallbacks in INPUTS
    )
    checked = 0
    checked += _expect_value(len(_focus_problems(sample)), 0, "干净样本")
    checked += _expect_value(
        len(_focus_problems(sample.replace(".workspace-pages-surface .page-search:focus-within { border-color: red; }\n", ""))),
        1, "缺少页面搜索容器焦点")
    checked += _expect_value(
        len(_focus_problems(sample.replace(
            ".search-dialog-surface .search-field input { border: 0; outline: none; }",
            ".search-dialog-surface .search-field input { border: 0; }"))),
        0, "保留默认焦点环时不要求容器")
    checked += _expect_value(
        len(_focus_problems(sample.replace(".search-dialog-surface .search-field input { border: 0; outline: none; }\n", ""))),
        1, "缺少输入规则")
    return checked


def _check_settings_focus_behaviors() -> int:
    tokens = _read(TOKENS)
    settings = _read(SETTINGS)
    checked = 0

    _, problems = _settings_focus_problems(tokens, settings)
    checked += _expect_value(len(problems), 0, "设置焦点干净样本")

    low_contrast = settings.replace(
        "outline: 2px solid var(--text-main);",
        "outline: 2px solid var(--border-active);",
        1,
    )
    _, problems = _settings_focus_problems(tokens, low_contrast)
    checked += _expect_true(
        any("低于 3.0:1" in problem for problem in problems),
        "低对比度设置焦点环应被检出",
    )

    without_input = settings.replace("button, select, a, input", "button, select, a", 1)
    _, problems = _settings_focus_problems(tokens, without_input)
    checked += _expect_true(
        any("必须同时覆盖" in problem for problem in problems),
        "未覆盖 input 的共享设置焦点规则应被检出",
    )

    no_outline = settings.replace(
        "outline: 2px solid var(--text-main);", "outline: none;", 1
    )
    _, problems = _settings_focus_problems(tokens, no_outline)
    checked += _expect_true(
        any("缺少有效的 2px outline" in problem for problem in problems),
        "移除设置输入焦点环应被检出",
    )

    overridden = (
        settings
        + "\n.settings-number-input:focus-visible { outline: none; }\n"
    )
    _, problems = _settings_focus_problems(tokens, overridden)
    checked += _expect_true(
        any("不得覆盖共享焦点环" in problem for problem in problems),
        "输入独占焦点规则覆盖共享焦点环应被检出",
    )

    overridden_longhand = (
        settings
        + "\n.settings-model-input:focus-visible { outline-width: 0; }\n"
    )
    _, problems = _settings_focus_problems(tokens, overridden_longhand)
    checked += _expect_true(
        any("不得覆盖共享焦点环" in problem for problem in problems),
        "输入独占焦点规则用 outline 长属性覆盖共享焦点环应被检出",
    )

    overridden_broad = (
        settings
        + "\n.settings-dialog input:focus-visible { outline: none; }\n"
    )
    _, problems = _settings_focus_problems(tokens, overridden_broad)
    checked += _expect_true(
        any("不得声明 outline" in problem for problem in problems),
        "宽泛的设置输入焦点规则覆盖共享焦点环应被检出",
    )

    missing_token = tokens.replace("--text-main: #ece7df;", "", 1)
    _, problems = _settings_focus_problems(missing_token, settings)
    checked += _expect_true(
        any("无法计算" in problem or "未定义的 CSS 变量" in problem for problem in problems),
        "缺失焦点颜色令牌应被检出",
    )
    return checked


def _check_composer_focus_behaviors() -> int:
    tokens = _read(TOKENS)
    composer = _read(COMPOSER)
    checked = 0

    _, problems = _composer_focus_problems(tokens, composer)
    checked += _expect_value(len(problems), 0, "Composer 焦点干净样本")

    weak_outline = composer.replace(
        "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color);",
        "border-color: color-mix(in srgb, var(--cpui-accent) 45%, var(--cpui-border));",
        1,
    )
    _, problems = _composer_focus_problems(tokens, weak_outline)
    checked += _expect_true(
        any("必须使用 CPUI" in problem for problem in problems),
        "弱化 Composer 焦点环应被检出",
    )

    low_contrast = composer.replace(
        "solid var(--cpui-focus-ring-color)", "solid var(--cpui-border)", 1
    )
    _, problems = _composer_focus_problems(tokens, low_contrast)
    checked += _expect_true(
        any("必须使用 CPUI" in problem for problem in problems),
        "替换 Composer 焦点环颜色令牌应被检出",
    )

    thin_ring = tokens.replace(
        "--cpui-focus-ring-width: 3px;", "--cpui-focus-ring-width: 1px;", 1
    )
    _, problems = _composer_focus_problems(thin_ring, composer)
    checked += _expect_true(
        any("宽度不足 2px" in problem for problem in problems),
        "过细 Composer 焦点环应被检出",
    )
    return checked


def _check_documentation(structure: int, behavior: int) -> None:
    docs = (ROOT / DOCS).read_text(encoding="utf-8")
    if "`check_focus_visibility.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_focus_visibility.py")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_focus_visibility.py 检查 {summary}")


def check_focus_visibility() -> tuple[int, int]:
    css = _read_all()
    problems = _focus_problems(css)
    if problems:
        raise ValueError("焦点可见性不一致：" + "；".join(problems))
    settings_checked, settings_problems = _settings_focus_problems(
        _read(TOKENS), _read(SETTINGS)
    )
    if settings_problems:
        raise ValueError("设置输入焦点可见性不一致：" + "；".join(settings_problems))
    composer_checked, composer_problems = _composer_focus_problems(
        _read(TOKENS), _read(COMPOSER)
    )
    if composer_problems:
        raise ValueError("Composer 焦点可见性不一致：" + "；".join(composer_problems))
    structure = len(INPUTS) * 2 + settings_checked + composer_checked
    behavior = (
        _check_behaviors()
        + _check_settings_focus_behaviors()
        + _check_composer_focus_behaviors()
    )
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_focus_visibility()
    except (OSError, ValueError) as error:
        print(f"焦点可见性核对失败，{error}", file=sys.stderr)
        return 2
    print(f"焦点可见性一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
