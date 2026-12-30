#!/usr/bin/env python3
"""核对 DiffCard 的 CPUI scoped 视觉边界与既有交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402
from legacy_cascade import (  # noqa: E402
    parse_rules as parse_cascade_rules,
    protected_theme_token_problems,
    property_family_matches,
    selector_mentions_class,
    split_css_declarations,
    unescape_css,
)

COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/DiffCard.tsx"
FILE_LIST = ROOT / "apps/desktop/src/renderer/src/components/DiffCardFileList.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/diff-card.css"
STYLES_DIR = ROOT / "apps/desktop/src/renderer/src/styles"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_diff_card_visual.py"
SCOPE = ".codex-diff-card-surface"
HEADER_BUTTON = SCOPE + " .codex-diff-card__btn"
FOOTER_BUTTON = SCOPE + " .codex-diff-card__more-btn"
FOCUS_OUTLINE = "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
FOCUS_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
POSITIVE_OFFSET = "var(--cpui-focus-ring-offset)"
HEADER_FOCUS = HEADER_BUTTON + ":focus-visible"
FOOTER_FOCUS = FOOTER_BUTTON + ":focus-visible"
INSET_FOCUS_DECLARATIONS = {
    HEADER_FOCUS: {
        "outline": FOCUS_OUTLINE,
        "outline-offset": FOCUS_OFFSET,
    },
    FOOTER_FOCUS: {
        "outline": FOCUS_OUTLINE,
        "outline-offset": FOCUS_OFFSET,
    },
}
PROTECTED_THEME_TOKEN_SELECTORS = {
    "--cpui-focus-ring-width": (":root",),
    "--cpui-focus-ring-color": (":root",),
    "--cpui-focus-ring-offset": (":root",),
    "--accent-cyan": (":root", "html:not(.dark)"),
}
PROTECTED_THEME_TOKENS = tuple(PROTECTED_THEME_TOKEN_SELECTORS)
ALLOWED_SELECTORS = frozenset((
    SCOPE,
    SCOPE + " .codex-diff-card__header",
    SCOPE + " .codex-diff-card__header-left",
    SCOPE + " .codex-diff-card__title-row",
    SCOPE + " .codex-diff-card__icon",
    SCOPE + " .codex-diff-card__stats-row",
    SCOPE + " .codex-diff-stat--add",
    SCOPE + " .codex-diff-stat--del",
    SCOPE + " .codex-diff-card__header-right",
    SCOPE + " .codex-diff-card__btn",
    SCOPE + " .codex-diff-card__btn:hover",
    SCOPE + " .codex-diff-card__btn:active",
    SCOPE + " .codex-diff-card__btn:focus-visible",
    SCOPE + " .codex-diff-card__file-list",
    SCOPE + " .codex-diff-card__file-row",
    SCOPE + " .codex-diff-card__file-row:hover",
    SCOPE + " .codex-diff-card__file-name",
    SCOPE + " .codex-diff-card__file-stats",
    SCOPE + " .codex-diff-card__footer",
    SCOPE + " .codex-diff-card__more-btn",
    SCOPE + " .codex-diff-card__more-btn:hover",
    SCOPE + " .codex-diff-card__more-btn:active",
    SCOPE + " .codex-diff-card__more-btn:focus-visible",
    SCOPE + " .codex-diff-card__chevron",
    SCOPE + " .codex-diff-card__chevron.is-expanded",
))
NAMED_COLORS = frozenset(
    "aliceblue antiquewhite aqua aquamarine azure beige bisque black blue brown coral crimson cyan fuchsia gold goldenrod gray green grey indigo ivory khaki lavender lime magenta maroon navy olive orange orchid pink plum purple rebeccapurple red salmon silver tan teal tomato turquoise violet white yellow".split()
)
RUNTIME_PATTERNS = (
    r"fetch\s*\(", r"ipcRenderer", r"window\.boss",
    r"(?:localStorage|sessionStorage)",
    r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(",
    r"postMessage\s*\(", r"(?:innerHTML|outerHTML|insertAdjacentHTML)",
    r"(?:querySelector|querySelectorAll)\s*\(", r"createElement\s*\(",
    r"\b(?:WebSocket|EventSource)\s*\(", r"\b(?:eval|Function)\s*\(", r"\bimport\s*\(",
)

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in prelude:
        if char == "(": depth += 1
        elif char == ")": depth -= 1
        if char == "," and depth == 0:
            selectors.append("".join(buffer).strip()); buffer = []; continue
        buffer.append(char)
    if depth != 0:
        raise ValueError("CSS selector 括号不匹配")
    selectors.append("".join(buffer).strip())
    return selectors

def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    escaped = False
    for index in range(opening + 1, end):
        char = text[index]
        if escaped:
            escaped = False
        elif char == chr(92):
            escaped = True
        elif quote:
            if char == quote: quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char == "{": depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = cleaned.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0: raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if not re.fullmatch(r"@media\s*\((?:max-width\s*:\s*640px|prefers-reduced-motion\s*:\s*reduce)\)", prelude, re.I):
                    raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, closing, contexts + (re.sub(r"\s+", " ", prelude),))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError("越界或未登记 selector：" + prelude)
                if any("*" in selector or re.search(r"(?:^|\s)(?:html|body|script)(?:\b|[.#:\[]|$)", selector, re.I) for selector in selectors):
                    raise ValueError("禁止宽泛 selector")
                if "{" in body or "}" in body: raise ValueError("CSS 规则体包含嵌套区块")
                result.append((prelude, body, contexts))
            cursor = closing + 1
    walk(0, len(cleaned), ())
    return result

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try: parsed = parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    errors: list[str] = []
    if not parsed: errors.append("缺少样式规则")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I): errors.append("外部资源或 important")
    if re.search(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", cleaned, re.I): errors.append("无效动效时长")
    for selector, body, contexts in parsed:
        has_motion = re.search(r"\b(?:transition|animation)(?:-(?:duration|delay)|\s*):", body, re.I) is not None
        reduced = any("prefers-reduced-motion" in context for context in contexts)
        if has_motion and not reduced:
            overrides = [candidate_body for candidate_selector, candidate_body, candidate_contexts in parsed
                if selector in split_selectors(candidate_selector)
                and any("prefers-reduced-motion" in context for context in candidate_contexts)]
            if not any(re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", override, re.I) for override in overrides):
                errors.append("动效规则未限定 reduced-motion")
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            value = declaration.split(":", 1)[1]
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I): errors.append("硬编码颜色")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS: errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts): errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", cleaned): errors.append("缺少 0.01ms")
    return errors

def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]

def _focus_pairs(body: str) -> list[tuple[str, str]] | None:
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for declaration in split_css_declarations(body):
        name, separator, value = declaration.partition(":")
        normalized = unescape_css(name).strip().lower()
        if not separator or not normalized or normalized in seen:
            return None
        seen.add(normalized)
        pairs.append((normalized, " ".join(value.split())))
    return pairs or None

def _forbidden_focus_names(body: str) -> list[str]:
    pairs = _focus_pairs(body)
    if pairs is None:
        return ["声明格式无效或重复"]
    names = {name for name, _ in pairs}
    return (
        property_family_matches(names, ("outline", "all"))
        + sorted(names & set(PROTECTED_THEME_TOKENS))
    )

def _rule_scope_text(rule) -> str:
    return " ".join((*rule.contexts, rule.selector))

def _normalized_selector(selector: str) -> str:
    return " ".join(unescape_css(selector).split())

def _mentions_diff_card(selector: str) -> bool:
    cleaned = unescape_css(selector)
    return any(
        selector_mentions_class(cleaned, token)
        for token in ("codex-diff-card-surface", "codex-diff-card__btn", "codex-diff-card__more-btn")
    )

def _focus_selector_locked(rule, selector: str) -> bool:
    return (
        not rule.contexts
        and _normalized_selector(rule.selector) == selector
    )

def focus_errors(style: str, style_documents: dict[str, str]) -> list[str]:
    """锁定 DiffCard 头部/底部按钮焦点环完全内缩，拒绝回流正向偏移或跨表覆盖。"""
    documents = dict(style_documents)
    documents["diff-card.css"] = style
    problems: list[str] = []
    try:
        rules = parse_cascade_rules(style)
    except ValueError as error:
        return [str(error)]
    for selector, expected in INSET_FOCUS_DECLARATIONS.items():
        matches = [rule for rule in rules if _focus_selector_locked(rule, selector)]
        if len(matches) != 1:
            problems.append(f"diff-card.css: {selector} 必须且只能声明一次，实际 {len(matches)} 条")
            continue
        pairs = _focus_pairs(matches[0].body)
        if pairs is None or dict(pairs) != expected or len(pairs) != len(expected):
            problems.append(f"diff-card.css: {selector} 焦点声明集合失配")
    for filename, css in documents.items():
        try:
            other_rules = parse_cascade_rules(css)
        except ValueError as error:
            problems.append(f"{filename}: {error}")
            continue
        for rule in other_rules:
            if filename == "diff-card.css" and _focus_selector_locked(rule, HEADER_FOCUS) or (
                filename == "diff-card.css" and _focus_selector_locked(rule, FOOTER_FOCUS)
            ):
                continue
            if not (_mentions_diff_card(_rule_scope_text(rule)) and ":focus" in _rule_scope_text(rule)):
                continue
            forbidden = _forbidden_focus_names(rule.body)
            if forbidden:
                problems.append(f"{filename}: {_rule_scope_text(rule)} 不得声明 " + "、".join(forbidden))
    problems.extend(
        protected_theme_token_problems(
            documents,
            token_filename="tokens.css",
            allowed_selectors=PROTECTED_THEME_TOKEN_SELECTORS,
        )
    )
    return problems

def expanded_semantics_errors(component: str) -> list[str]:
    more_button = re.search(
        r'<button\b[^>]*className="codex-diff-card__more-btn"[^>]*>.*?</button>',
        component,
        re.S,
    )
    if more_button is None:
        return ["展开按钮缺失"]
    button = more_button.group(0)
    errors: list[str] = []
    if "aria-expanded={expanded}" not in button:
        errors.append("展开按钮缺少 aria-expanded 状态绑定")
    if "aria-controls={fileListId}" not in button:
        errors.append("展开按钮缺少 aria-controls 关联")
    if "onClick={() => setExpanded(!expanded)}" not in button:
        errors.append("展开按钮状态切换缺失")
    file_list = re.search(
        r'<div\b[^>]*className="codex-diff-card__file-list"[^>]*>',
        component,
    )
    if file_list is None or "id={fileListId}" not in file_list.group(0):
        errors.append("文件列表缺少受控 id")
    if "useId()" not in component:
        errors.append("缺少稳定的列表 id 生成")
    return errors

def replace_once(source: str, old: str, new: str, label: str) -> str:
    if source.count(old) < 1: raise ValueError("mutation 基线缺失：" + label)
    return source.replace(old, new, 1)

def assert_rejected(css: str, label: str, expected: str) -> None:
    errors = style_errors(css)
    if not any(expected in error for error in errors): raise ValueError("mutation 未命中目标诊断：" + label + "；诊断=" + str(errors))

def main() -> int:
    try:
        component, file_list, style, docs = read(COMPONENT), read(FILE_LIST), read(STYLE), read(DOCS)
        style_documents = {path.name: read(path) for path in sorted(STYLES_DIR.glob("*.css"))}
        structures = 0
        structures += expect(component.count('import "../styles/diff-card.css";') == 1, "样式导入必须唯一")
        structures += expect('className="codex-diff-card codex-diff-card-surface"' in component, "根标记必须保留原 class 并增加 CPUI marker")
        structures += expect(len(parse_rules(style)) >= 25, "视觉规则过少")
        structures += expect(all(token in style for token in ("--cpui-foreground", "--cpui-surface", "--cpui-muted", "--cpui-border", "--cpui-accent", "--cpui-danger", "--cpui-success", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast", "--cpui-space-4")), "CPUI token 不完整")
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        structures += expect(not focus_errors(style, style_documents), "焦点环边界失败：" + "；".join(focus_errors(style, style_documents)))
        behaviors = 0
        contracts = (
            ("region role / aria", 'role="region" aria-label="文件变更统计卡片"' in component),
            ("file count formatting", "formatCount(fileCount)" in component),
            ("addition/deletion formatting", "formatCount(additions)" in component and "formatCount(deletions)" in component),
            ("file list component wiring", "import { DiffCardFileList } from \"../components/DiffCardFileList\";" in component and "<DiffCardFileList initialFiles={initialFiles} extraFiles={extraFiles} expanded={expanded} fileListId={fileListId} />" in component),
            ("initial files map", "initialFiles.map((file, idx) =>" in file_list),
            ("extra files map", "expanded && extraFiles.map((file, idx) =>" in file_list),
            ("per-file formatting", file_list.count("formatCount(file.additions)") == 2 and file_list.count("formatCount(file.deletions)") == 2),
            ("expanded labels", "收起文件列表" in component and "再显示 ${formatCount(extraFiles.length)} 个文件" in component),
            ("expanded state update", "onClick={() => setExpanded(!expanded)}" in component),
            ("review callback", "onClick={onReviewChanges}" in component),
            ("revert callback", "onClick={onRevertChanges}" in component),
            ("tooltips retained", "撤销本次更改" in component and "查看代码统一差异" in component),
            ("three buttons remain buttons", component.count('type="button"') == 3),
            ("chevron state class", 'codex-diff-card__chevron${expanded ? " is-expanded" : ""}' in component),
        )
        for label, condition in contracts: behaviors += expect(condition, label + " 契约缺失")
        expanded_errors = expanded_semantics_errors(component + "\n" + file_list)
        behaviors += expect(not expanded_errors, "展开按钮无障碍契约失败：" + "；".join(expanded_errors))
        behaviors += expect(not runtime_errors(component + "\n" + file_list), "DiffCard JSX 存在新增危险 runtime 能力")
        behaviors += expect("check_diff_card_visual.py" in docs, "技术参考缺少 guard 说明")
        mutations = (
            (replace_once(style, SCOPE + " {", SCOPE + ", body {", "comma selector"), "comma selector", "越界或未登记 selector"),
            (replace_once(style, SCOPE + " {", SCOPE + "-evil {", "evil prefix"), "evil prefix", "越界或未登记 selector"),
            (replace_once(style, SCOPE + " {", "body {", "wide selector"), "wide selector", "越界或未登记 selector"),
            (replace_once(style, SCOPE + " {", SCOPE + " * {", "wildcard selector"), "wildcard selector", "越界或未登记 selector"),
            (replace_once(style, "@media (max-width: 640px) {", "@media (min-width: 641px) {", "media boundary"), "media boundary", "不允许的 at-rule"),
            (replace_once(style, "transition: color var(--cpui-motion-fast);", "transition: none;", "transition none"), "transition none", "无效动效时长"),
            (replace_once(style, "transition: color var(--cpui-motion-fast);", "transition: color 0s;", "zero shorthand"), "zero shorthand", "无效动效时长"),
            (replace_once(style, "transition: color var(--cpui-motion-fast);", "transition: color 0ms;", "zero ms shorthand"), "zero ms shorthand", "无效动效时长"),
            (replace_once(style, "transition: color var(--cpui-motion-fast);", "transition-duration: 0ms;", "zero duration"), "zero duration", "无效动效时长"),
            (replace_once(style, "transition: color var(--cpui-motion-fast);", "transition-delay: 0s;", "zero delay"), "zero delay", "无效动效时长"),
            (replace_once(style, "transition: color var(--cpui-motion-fast);", "animation: none;", "animation none"), "animation none", "无效动效时长"),
            (replace_once(style, "transition: color var(--cpui-motion-fast);", "animation: fade 0s;", "animation zero"), "animation zero", "无效动效时长"),
            (replace_once(style, "color: var(--cpui-muted);", "color: rgb(0,0,0);", "RGB color"), "RGB color", "硬编码颜色"),
            (replace_once(style, "color: var(--cpui-muted);", "color: hsl(0 0% 0%);", "HSL color"), "HSL color", "硬编码颜色"),
            (replace_once(style, "color: var(--cpui-muted);", "color: rebeccapurple;", "named color"), "named color", "硬编码命名颜色"),
            (replace_once(style, "color: var(--cpui-muted);", "color: var(--cpui-muted) !IMPORTANT;", "important"), "important", "外部资源或 important"),
            (replace_once(style, "background: color-mix(in srgb, var(--cpui-foreground) 2%, transparent);", "background: URL(https://example.test/a);", "URL"), "URL", "外部资源或 important"),
            (replace_once(style, ".codex-diff-card-surface {", ".codex-diff-card-surface {\n  & body { color: red; }", "nested css"), "nested css", "CSS 规则体包含嵌套区块"),
        )
        for mutation, label, expected in mutations: assert_rejected(mutation, label, expected); behaviors += 1
        for mutation, label in (
            (replace_once(component, "aria-expanded={expanded}", "", "aria-expanded state"), "aria-expanded"),
            (replace_once(component, "aria-controls={fileListId}", 'aria-controls="file-list"', "aria-controls binding"), "aria-controls"),
        ):
            behaviors += expect(bool(expanded_semantics_errors(mutation)), "无障碍 mutation 未拒绝：" + label)
        for mutation, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            behaviors += expect(bool(runtime_errors(component + "\n" + file_list + mutation)), "runtime mutation 未拒绝：" + label)
        header_rule = HEADER_FOCUS + " {\n  outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";\n}"
        footer_rule = FOOTER_FOCUS + " {\n  outline: " + FOCUS_OUTLINE + ";\n  outline-offset: " + FOCUS_OFFSET + ";\n}"
        expect(header_rule in style and footer_rule in style, "焦点规则文本基线缺失")
        focus_rejections = (
            (style.replace(FOCUS_OFFSET, POSITIVE_OFFSET, 1), "头部按钮焦点不得回流正向偏移"),
            (style.replace(FOCUS_OFFSET, POSITIVE_OFFSET, 1).replace(FOCUS_OFFSET, POSITIVE_OFFSET, 1), "底部按钮焦点不得回流正向偏移"),
            (style + "\n" + HEADER_FOCUS + " { outline: none; }", "头部焦点规则不得重复回流"),
            (style + "\n" + FOOTER_FOCUS + " { all: unset; }", "底部焦点规则不得使用 all 重置"),
            (style.replace(header_rule, header_rule.replace("outline-offset: " + FOCUS_OFFSET + ";", "outline-offset: " + FOCUS_OFFSET + ";\n  outline-width: 0;"), 1), "头部焦点规则不得追加 outline longhand"),
        )
        for source, label in focus_rejections:
            if source == style:
                raise ValueError("焦点 mutation 未改变输入：" + label)
            mutated_documents = dict(style_documents)
            mutated_documents["diff-card.css"] = source
            behaviors += expect(bool(focus_errors(source, mutated_documents)), "焦点变异未拒绝：" + label)
        cross_file = dict(style_documents)
        cross_file["app.css"] = style_documents["app.css"] + "\n" + SCOPE + " .codex-diff-card__btn:focus-visible { outline: none; }"
        behaviors += expect(bool(focus_errors(style, cross_file)), "其他样式表不得覆盖 DiffCard 焦点环")
        safe_cross_file = dict(style_documents)
        safe_cross_file["app.css"] = style_documents["app.css"] + "\n.unrelated-surface .codex-diff-note { color: var(--cpui-muted); }"
        behaviors += expect(not focus_errors(style, safe_cross_file), "非焦点跨样式表规则不应误判")
        require_documented_counts(docs, DOCS, SCRIPT, structures, behaviors)
    except (OSError, ValueError) as error:
        print("DiffCard visual 检查失败：" + str(error), file=sys.stderr); return 1
    print("DiffCard visual: {} structural checks, {} behavior checks passed".format(structures, behaviors)); return 0

if __name__ == "__main__": raise SystemExit(main())
