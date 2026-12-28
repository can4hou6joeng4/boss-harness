#!/usr/bin/env python3
"""核对 SettingsDialog 外观与主题分区的 CPUI scoped surface。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/settings-appearance.css"
SETTINGS = ROOT / "apps/desktop/src/renderer/src/styles/settings.css"
SETTINGS_SURFACE = ROOT / "apps/desktop/src/renderer/src/styles/settings-surface.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCRIPT = "check_settings_appearance_visual.py"
SCOPE = ".settings-appearance-surface"
NARROW = "@media (max-width: 620px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
ALLOWED_MEDIA = frozenset((NARROW, REDUCED))

ALLOWED_TOKENS = frozenset((
    "--cpui-background", "--cpui-foreground", "--cpui-surface", "--cpui-muted",
    "--cpui-border", "--cpui-focus-ring-width", "--cpui-focus-ring-offset",
    "--cpui-focus-ring-color", "--cpui-motion-fast",
    "--ui-font-size",
))
REQUIRED_TOKENS = (
    "--cpui-background", "--cpui-foreground", "--cpui-surface", "--cpui-muted",
    "--cpui-border", "--cpui-focus-ring-width", "--cpui-focus-ring-offset",
    "--cpui-focus-ring-color", "--cpui-motion-fast",
)

PALETTE: dict[str, dict[str, str]] = {
    SCOPE + " .settings-theme-preview.is-light": {"background": "#f6f2ec", "color": "#24261f"},
    SCOPE + " .settings-theme-preview.is-system": {
        "background": "linear-gradient(135deg, #f6f2ec 50%, #141a17 50%)",
        "color": "#8a8478",
    },
    SCOPE + " .settings-theme-preview.is-dark": {"background": "#141a17", "color": "#ece7df"},
}
REQUIRED_DECLARATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    SCOPE: (
        ("display", "flex"),
        ("flex-direction", "column"),
        ("min-width", "0"),
        ("color", "var(--cpui-foreground)"),
    ),
    SCOPE + " .settings-row-theme": (("min-height", "132px"),),
    SCOPE + " .settings-theme-picker": (("display", "flex"), ("gap", "10px")),
    SCOPE + " .settings-theme-option": (
        ("position", "relative"),
        ("display", "flex"),
        ("flex-direction", "column"),
        ("align-items", "center"),
        ("gap", "7px"),
        ("padding", "0 0 6px"),
        ("border", "none"),
        ("border-radius", "9px"),
        ("background", "transparent"),
        ("color", "var(--cpui-muted)"),
        ("cursor", "pointer"),
    ),
    SCOPE + " .settings-theme-option:focus-visible": (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
    SCOPE + " .settings-theme-preview": (
        ("display", "grid"),
        ("place-items", "center"),
        ("width", "75px"),
        ("height", "53px"),
        ("border", "1px solid var(--cpui-border)"),
        ("border-radius", "8px"),
        ("box-shadow", "inset 0 0 0 3px var(--cpui-background)"),
        ("transition", "border-color var(--cpui-motion-fast), outline-color var(--cpui-motion-fast)"),
    ),
    SCOPE + " .settings-theme-option.is-selected": (("color", "var(--cpui-foreground)"),),
    SCOPE + " .settings-theme-option.is-selected .settings-theme-preview": (
        ("border-color", "var(--cpui-foreground)"),
    ),
    SCOPE + " .settings-theme-option:hover .settings-theme-preview": (
        ("outline", "1px solid var(--cpui-muted)"),
        ("outline-offset", "1px"),
    ),
    SCOPE + " .settings-theme-check": (
        ("position", "absolute"),
        ("right", "15px"),
        ("bottom", "9px"),
    ),
    SCOPE + " .settings-preview": (
        ("margin-top", "20px"),
        ("padding", "16px"),
        ("border", "1px solid var(--cpui-border)"),
        ("border-radius", "10px"),
        ("background", "var(--cpui-surface)"),
        ("line-height", "1.6"),
    ),
    SCOPE + " .settings-preview-label": (
        ("color", "var(--cpui-muted)"),
        ("font-size", "10px"),
    ),
    SCOPE + " .settings-preview p": (
        ("margin", "7px 0 5px"),
        ("color", "var(--cpui-foreground)"),
        ("font-size", "calc(var(--ui-font-size, 13px) + 1px)"),
    ),
    SCOPE + " .settings-preview > span:last-child": (
        ("color", "var(--cpui-muted)"),
        ("font-size", "calc(var(--ui-font-size, 13px) - 1px)"),
    ),
    NARROW + "|" + SCOPE + " .settings-theme-preview": (("width", "65px"),),
    REDUCED + "|" + SCOPE + " .settings-theme-preview": (("transition-duration", "0.01ms"),),
}

LEGACY_TOKENS = (
    "settings-row-theme", "settings-theme-picker", "settings-theme-option",
    "settings-theme-preview", "settings-theme-check", "settings-preview",
    "settings-preview-label",
)
LEGACY_CLASS = re.compile(
    r"(?<![A-Za-z0-9_-])\.(?:" + "|".join(re.escape(token) for token in LEGACY_TOKENS) + r")(?![A-Za-z0-9_-])"
)
LEGACY_VAR = re.compile(r"var\(\s*(--[A-Za-z0-9-]+)")
FORBIDDEN = re.compile(
    r"!\s*important\b|@import\b|@font-face\b|\burl\s*\(|expression\s*\("
    r"|(?:transition|animation)\s*:\s*none\b"
    r"|(?:transition|animation)(?:-duration|-delay)?\s*:\s*0(?:s|ms)\b",
    re.I,
)
COLOR_LITERAL = re.compile(
    r"#[0-9a-fA-F]{3,8}\b"
    r"|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch)\s*\("
    r"|(?<![-\w])(?:black|blue|cyan|green|orange|purple|red|white|yellow|gray|grey)(?![-\w])",
    re.I,
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def clean(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip())


def split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in prelude:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            selectors.append(normalize("".join(buffer)))
            buffer = []
            continue
        buffer.append(char)
    selectors.append(normalize("".join(buffer)))
    return selectors


def matching(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    for index in range(opening + 1, end):
        char = text[index]
        if quote:
            if char == quote and text[index - 1] != "\\":
                quote = ""
        elif char in "'\"":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def scoped(selector: str) -> bool:
    return selector.startswith(SCOPE) and (
        len(selector) == len(SCOPE) or selector[len(SCOPE)] in " .:#>+~["
    )


def parse_rules(css: str) -> list[tuple[str | None, str, tuple[tuple[str, str], ...]]]:
    source = clean(css)
    result: list[tuple[str | None, str, tuple[tuple[str, str], ...]]] = []

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (source[cursor].isspace() or source[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = source.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 未闭合")
            closing = matching(source, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            prelude = normalize(source[cursor:opening])
            body = source[opening + 1:closing]
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED_MEDIA:
                    raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, closing, prelude)
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(not item or not scoped(item) for item in selectors):
                    raise ValueError("越界 selector：" + prelude)
                if "{" in body or "}" in body:
                    raise ValueError("不允许嵌套规则：" + prelude)
                declarations: list[tuple[str, str]] = []
                for part in body.split(";"):
                    if not part.strip():
                        continue
                    if ":" not in part:
                        raise ValueError("无法解析声明：" + prelude)
                    prop, value = part.split(":", 1)
                    declarations.append((normalize(prop).lower(), normalize(value)))
                for selector in selectors:
                    result.append((media, selector, tuple(declarations)))
            cursor = closing + 1

    walk(0, len(source), None)
    return result


def validate_css(css: str) -> list[tuple[str | None, str, tuple[tuple[str, str], ...]]]:
    if FORBIDDEN.search(clean(css)):
        raise ValueError("CSS 含禁止语法")
    parsed = parse_rules(css)
    seen: set[tuple[str | None, str]] = set()
    for media, selector, declarations in parsed:
        key = (media, selector)
        if key in seen:
            raise ValueError("重复 selector：" + selector)
        seen.add(key)
        for prop, value in declarations:
            for token in LEGACY_VAR.findall(value):
                if token not in ALLOWED_TOKENS:
                    raise ValueError("CSS 使用了未登记变量：" + token)
            if COLOR_LITERAL.search(value):
                expected = PALETTE.get(selector, {}).get(prop)
                if expected is None or value != expected:
                    raise ValueError("CSS 含未授权硬编码颜色：" + selector + " " + prop + ": " + value)
    for selector, expected_values in PALETTE.items():
        matches = [declarations for _, item, declarations in parsed if item == selector]
        if len(matches) != 1:
            raise ValueError("主题预览色板 selector 缺失或重复：" + selector)
        actual = dict(matches[0])
        for prop, expected in expected_values.items():
            if actual.get(prop) != expected:
                raise ValueError("主题预览色板声明被改写：" + selector + " " + prop)
    return parsed


def legacy_selector_errors(css: str) -> list[str]:
    source = clean(css)
    selectors: list[str] = []

    def walk(start: int, end: int) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (source[cursor].isspace() or source[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = source.find("{", cursor, end)
            if opening < 0:
                return
            closing = matching(source, opening, end)
            if closing < 0:
                return
            prelude = normalize(source[cursor:opening])
            if prelude.startswith("@"):
                walk(opening + 1, closing)
            else:
                selectors.extend(split_selectors(prelude))
            cursor = closing + 1

    walk(0, len(source))
    return [selector for selector in selectors if LEGACY_CLASS.search(selector)]


def component_errors(component: str) -> list[str]:
    errors: list[str] = []
    if component.count('import "../styles/settings-appearance.css";') != 1:
        errors.append("settings-appearance.css 导入必须唯一")
    if component.count('className="settings-appearance-surface"') != 1:
        errors.append("settings-appearance-surface marker 必须唯一")
    appearance = re.search(
        r'section === "appearance" && \(\s*<div className="settings-appearance-surface">(.*?)</div>\s*\)',
        component,
        re.S,
    )
    if appearance is None:
        errors.append("外观分区缺少 settings-appearance-surface 包装")
        block = ""
    else:
        block = appearance.group(1)
    if 'role="group" aria-label="主题"' not in block:
        errors.append("主题分组 ARIA 缺失")
    if block.count("settings-theme-option") != 3:
        errors.append("主题选项数量应为 3")
    for theme in ("system", "light", "dark"):
        if f"theme === \"{theme}\"" not in block or f'onThemeChange("{theme}")' not in block:
            errors.append("主题选项契约缺失：" + theme)
        if f'aria-pressed={{theme === "{theme}"}}' not in block:
            errors.append("主题 aria-pressed 契约缺失：" + theme)
    if block.count("settings-theme-preview is-") != 3:
        errors.append("主题预览数量应为 3")
    if block.count('className="settings-theme-check"') != 3:
        errors.append("主题选中图标数量应为 3")
    if 'aria-label="字体大小"' not in block or "PREFERENCE_FONT_SIZES.map" not in block:
        errors.append("字体大小选择契约缺失")
    if block.count("<SettingsSwitch") != 2:
        errors.append("外观分区应保留两个 SettingsSwitch")
    if "紧凑会话" not in block or "减少动态效果" not in block:
        errors.append("外观分区 switch 文案缺失")
    if 'themeSaveFailed && <p className="settings-policy-status is-error" role="alert">' not in block:
        errors.append("主题保存失败 alert 契约缺失")
    for text in ("文字预览", "让每一次招聘任务，都有清晰的下一步。", "基于事实、保留判断依据，在你的参与下推进。"):
        if text not in block:
            errors.append("外观预览文案缺失：" + text)
    for contract in ("ConnectionSettings", "localStorage", "useClipboardCopy", "onUnsavedDraftChange", "selectSection", "requestClose"):
        if contract not in component:
            errors.append("设置弹窗既有契约缺失：" + contract)
    return errors


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def rejects_css(css: str) -> bool:
    try:
        validate_css(css)
    except ValueError:
        return True
    return False


def main() -> int:
    try:
        component = clean(read(COMPONENT))
        style = read(STYLE)
        settings = clean(read(SETTINGS))
        settings_surface = clean(read(SETTINGS_SURFACE))
        docs = read(DOCS)
        manifest = read(MANIFEST)
        parsed = validate_css(style)

        structures = 0
        structures += expect(not component_errors(component), "；".join(component_errors(component)) or "组件契约失败")
        structures += expect(SCOPE in style, "缺少 scoped marker")
        structures += len(parsed)
        structures += expect(all(token in style for token in REQUIRED_TOKENS), "CPUI token 不完整")
        structures += expect(any(media == NARROW for media, _, _ in parsed), "缺少 620px 窄窗规则")
        structures += expect(any(media == REDUCED for media, _, _ in parsed), "缺少 reduced-motion 规则")
        for key, expected_items in REQUIRED_DECLARATIONS.items():
            if "|" in key:
                media, selector = key.split("|", 1)
            else:
                media, selector = None, key
            rules = [declarations for item_media, item_selector, declarations in parsed
                     if item_media == media and item_selector == selector]
            actual = dict(rules[0]) if len(rules) == 1 else {}
            for prop, expected in expected_items:
                structures += expect(actual.get(prop) == expected, f"声明契约缺失：{selector} {prop}: {expected}")
        structures += expect(not legacy_selector_errors(settings), "settings.css 残留外观分区旧规则")
        structures += expect(not legacy_selector_errors(settings_surface), "settings-surface.css 残留外观分区旧规则")
        structures += expect(SCRIPT in manifest, "manifest 未接线")

        behavior = 0
        css_mutations = (
            (style + "\nbody { color: var(--cpui-foreground); }", "body selector"),
            (style.replace(SCOPE, SCOPE + "-evil", 1), "scope prefix"),
            (style.replace("var(--cpui-border)", "var(--text-muted)", 1), "legacy var"),
            (style.replace("var(--cpui-surface)", "var(--panel-bg)", 1), "legacy surface var"),
            (style + "\n.settings-appearance-surface .settings-theme-option { color: #ff0000; }\n", "hardcoded color"),
            (style.replace("#24261f", "#ffffff", 1), "palette mutation"),
            (style.replace("linear-gradient(135deg, #f6f2ec 50%, #141a17 50%)", "linear-gradient(135deg, #000 50%, #fff 50%)", 1), "system palette mutation"),
            (style + "\n@supports (display: grid) { .settings-appearance-surface { color: var(--cpui-foreground); } }\n", "at-rule"),
            (style.replace("0.01ms", "0s", 1), "zero motion"),
            (style.replace("color: var(--cpui-muted);", "color: var(--cpui-muted) !important;", 1), "important"),
            (style.replace("width: 75px;", "width: 75px; background: url(x);", 1), "external resource"),
        )
        for mutated, label in css_mutations:
            if mutated == style:
                raise ValueError("CSS 变异未生效：" + label)
            behavior += expect(rejects_css(mutated), "CSS mutation 未拒绝：" + label)

        legacy_mutations = (
            "\n.settings-theme-preview { width: 75px; }\n",
            "\n.settings-preview { margin-top: 20px; }\n",
            "\n.settings-theme-option, .foo { color: red; }\n",
            "\n@media (max-width: 620px) { .settings-theme-preview { width: 65px; } }\n",
        )
        for mutation in legacy_mutations:
            behavior += expect(bool(legacy_selector_errors(settings + mutation)), "旧规则回流 mutation 未拒绝：" + mutation.strip())

        component_mutations = (
            (component.replace('import "../styles/settings-appearance.css";\n', "", 1), "remove import"),
            (component + '\nconst dup = <div className="settings-appearance-surface" />;\n', "duplicate marker"),
            (component.replace('role="group" aria-label="主题"', 'aria-label="主题"', 1), "remove role group"),
            (component.replace('aria-pressed={theme === "system"}', "aria-pressed={false}", 1), "static aria-pressed"),
            (component.replace('className="settings-policy-status is-error" role="alert"', 'className="settings-policy-status is-error"', 1), "missing theme alert"),
            (component.replace("让每一次招聘任务，都有清晰的下一步。", "改写的预览文案", 1), "preview copy mutation"),
            (component.replace("PREFERENCE_FONT_SIZES.map", "SOME_OTHER_SIZES.map", 1), "font size select mutation"),
        )
        for mutated, label in component_mutations:
            if mutated == component:
                raise ValueError("组件变异未生效：" + label)
            behavior += expect(bool(component_errors(mutated)), "组件 mutation 未拒绝：" + label)

        require_documented_counts(docs, str(DOCS.relative_to(ROOT)), SCRIPT, structures, behavior)
    except (OSError, ValueError) as error:
        print(f"Settings appearance visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Settings appearance visual: {structures} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
