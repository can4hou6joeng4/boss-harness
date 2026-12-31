#!/usr/bin/env python3
"""核对 QueuePanel CPUI 实时 section 的视觉作用域与交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/queue-panel.css"
STYLES_DIR = ROOT / "apps/desktop/src/renderer/src/styles"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
SCOPE = '[data-queue-panel-surface="queue"] .turn-queue'
FOCUS_OUTLINE = (
    "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"
)
FOCUS_OFFSET = "calc(var(--cpui-focus-ring-width) * -1)"
FOCUS_RULES = {
    SCOPE + " .turn-queue-heading > button:focus-visible": {
        "outline": FOCUS_OUTLINE,
        "outline-offset": FOCUS_OFFSET,
    },
    SCOPE + " li > button:focus-visible": {
        "outline": FOCUS_OUTLINE,
        "outline-offset": FOCUS_OFFSET,
    },
    SCOPE + " .turn-queue-batch button:focus-visible": {
        "outline": FOCUS_OUTLINE,
        "outline-offset": FOCUS_OFFSET,
    },
    SCOPE + " .turn-queue-expand:focus-visible": {
        "outline": FOCUS_OUTLINE,
        "outline-offset": FOCUS_OFFSET,
    },
}
PROTECTED_THEME_TOKEN_SELECTORS = {
    "--cpui-focus-ring-width": (":root",),
    "--cpui-focus-ring-color": (":root",),
    "--cpui-focus-ring-offset": (":root",),
    "--cpui-surface": (":root", "html:not(.dark)"),
    "--panel-bg": (":root", "html:not(.dark)"),
    "--cpui-background": (":root", "html:not(.dark)"),
    "--bg-app": (":root", "html:not(.dark)"),
    "--cpui-foreground": (":root", "html:not(.dark)"),
    "--text-main": (":root", "html:not(.dark)"),
    "--cpui-border": (":root", "html:not(.dark)"),
    "--border-color": (":root", "html:not(.dark)"),
    "--cpui-ring": (":root", "html:not(.dark)"),
    "--accent-cyan": (":root", "html:not(.dark)"),
    "--bg-window": (":root", "html:not(.dark)"),
    "--btn-ghost-hover": (":root", "html:not(.dark)"),
}
PROTECTED_THEME_TOKENS = tuple(PROTECTED_THEME_TOKEN_SELECTORS)
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from legacy_cascade import (  # noqa: E402
    class_tokens,
    parse_at_rules,
    parse_rules as parse_cascade_rules,
    protected_theme_token_problems,
    property_family_matches,
    selector_mentions_class,
    split_css_declarations,
    unescape_css,
)
ALLOWED_MEDIA = frozenset((
    "@media (max-width: 640px)",
    "@media (prefers-reduced-motion: reduce)",
))
ALLOWED_SELECTORS = frozenset((
    '[data-queue-panel-surface="queue"]',
    SCOPE,
    SCOPE + " .turn-queue-heading",
    SCOPE + " .turn-queue-heading strong",
    SCOPE + " .turn-queue-heading > span",
    SCOPE + " .turn-queue-status",
    SCOPE + " .turn-queue-more",
    SCOPE + " .turn-queue-heading .turn-queue-refresh",
    SCOPE + " .turn-queue-heading .turn-queue-show-all",
    SCOPE + " .turn-queue-more + .turn-queue-refresh",
    SCOPE + " .turn-queue-show-all + .turn-queue-refresh",
    SCOPE + " .turn-queue-heading > button",
    SCOPE + " li > button",
    SCOPE + " .turn-queue-batch button",
    SCOPE + " .turn-queue-heading > button:hover",
    SCOPE + " li > button:hover",
    SCOPE + " .turn-queue-batch button:hover",
    SCOPE + " .turn-queue-heading > button:focus-visible",
    SCOPE + " li > button:focus-visible",
    SCOPE + " .turn-queue-batch button:focus-visible",
    SCOPE + " .turn-queue-heading > button:disabled",
    SCOPE + " li > button:disabled",
    SCOPE + " .turn-queue-batch button:disabled",
    SCOPE + " .turn-queue-stale",
    SCOPE + " .turn-queue-error",
    SCOPE + " .turn-queue-note",
    SCOPE + " > ul",
    SCOPE + " > ul > li",
    SCOPE + " .turn-queue-item-copy",
    SCOPE + " .turn-queue-kind",
    SCOPE + " .turn-queue-skills",
    SCOPE + " .turn-queue-kind.is-steering",
    SCOPE + " .turn-queue-kind.is-followUp",
    SCOPE + " .turn-queue-item-copy > p",
    SCOPE + " li > button.turn-queue-retry",
    SCOPE + " li > button.turn-queue-edit",
    SCOPE + " li > button.turn-queue-steer",
    SCOPE + " li > button.turn-queue-retry:hover",
    SCOPE + " li > button.turn-queue-edit:hover",
    SCOPE + " li > button.turn-queue-steer:hover",
    SCOPE + " .turn-queue-expand",
    SCOPE + " .turn-queue-expand:disabled",
    SCOPE + " .turn-queue-expand:focus-visible",
    SCOPE + " .turn-queue-expand:hover",
    SCOPE + " .turn-queue-batch",
    SCOPE + " .turn-queue-batch-remove",
    SCOPE + " button",
))
NAMED_COLORS = frozenset("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue
blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk
crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki
darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen
darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue
dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite
gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki
lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen
lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen
magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen
mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid
palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum
powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown
seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen
steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen
""".split())
RUNTIME_PATTERNS = (
    r"\bfetch\s*\(",
    r"ipcRenderer|window\.boss|\b(?:ipc|rpc)\.invoke",
    r"\b(?:localStorage|sessionStorage)\b",
    r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(",
    r"\bpostMessage\s*\(",
    r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)",
    r"\b(?:querySelector|querySelectorAll|createElement)\s*\(",
    r"\b(?:WebSocket|EventSource)\s*\(",
    r"\b(?:eval|Function)\s*\(",
    r"\bimport\s*\(",
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


LEGACY_CLASSES = (
    "turn-queue",
    "turn-queue-heading",
    "turn-queue-more",
    "turn-queue-status",
    "turn-queue-show-all",
    "turn-queue-refresh",
    "turn-queue-stale",
    "turn-queue-error",
    "turn-queue-note",
    "turn-queue-item-copy",
    "turn-queue-kind",
    "turn-queue-skills",
    "turn-queue-expand",
    "turn-queue-edit",
    "turn-queue-steer",
    "turn-queue-retry",
    "turn-queue-batch",
    "turn-queue-batch-stop",
    "turn-queue-batch-remove",
)
LEGACY_CLASS_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_-])\.(?:" + "|".join(map(re.escape, LEGACY_CLASSES)) + r")(?![A-Za-z0-9_-])"
)


def legacy_errors(css: str) -> list[str]:
    cleaned = strip_comments(css)
    errors: list[str] = []
    for match in re.finditer(r"([^{}]+)\{", cleaned):
        selector = match.group(1).strip()
        if selector.startswith("@"):
            continue
        if LEGACY_CLASS_PATTERN.search(selector) or re.search(r'\[class\s*~=\s*["\'](?:turn-queue(?:-[A-Za-z0-9_-]+)?|turn-queue)["\']\]', selector):
            errors.append("旧文件残留 QueuePanel selector：" + selector)
    return errors


def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    escaped = False
    for index in range(opening + 1, end):
        char = text[index]
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def split_selectors(prelude: str) -> list[str]:
    result: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in prelude:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("selector 括号不匹配")
        if char == "," and depth == 0:
            result.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    if depth:
        raise ValueError("selector 括号不匹配")
    result.append("".join(buffer).strip())
    return result


def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []

    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude)
                if normalized not in ALLOWED_MEDIA:
                    raise ValueError("不允许的媒体条件：" + prelude)
                if contexts:
                    raise ValueError("不允许嵌套媒体条件：" + prelude)
                walk(opening + 1, closing, contexts + (normalized,))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError("越界或未登记 selector：" + prelude)
                if "{" in body or "}" in body:
                    raise ValueError("禁止嵌套 CSS 规则")
                result.append((prelude, body, contexts))
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return result


def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try:
        parsed = parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    errors: list[str] = []
    if not parsed:
        errors.append("缺少样式规则")
    if "\\" in cleaned:
        errors.append("不允许 CSS 转义")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I):
        errors.append("外部资源或 important")
    if re.search(r"var\(\s*--(?!cpui-|radius-sm\b|scrollbar-thumb\b)[A-Za-z0-9_-]+", cleaned, re.I):
        errors.append("旧主题变量")
    zero = r"[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b"
    if re.search(rf"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)\s*:\s*[^;{{}}]*?\b{zero}|(?:transition|animation)(?:-duration|-delay)\s*:\s*{zero}", cleaned, re.I):
        errors.append("无效动效时长")
    reduced_duration_found = False
    for _, body, contexts in parsed:
        declarations = [item.strip() for item in body.split(";") if item.strip()]
        motion = any(re.match(r"(?:transition|animation)(?:-[a-z-]+)?\s*:", item, re.I) for item in declarations)
        reduced = any("prefers-reduced-motion" in context for context in contexts)
        if motion and not reduced:
            errors.append("动效规则未限定 reduced-motion")
        for declaration in declarations:
            if ":" not in declaration:
                errors.append("CSS 声明格式无效")
                continue
            property_name, value = declaration.split(":", 1)
            property_name = property_name.strip().lower()
            value = value.strip()
            if property_name in ("transition-duration", "animation-duration"):
                if re.search(r"\b0\.01ms\b", value, re.I):
                    if not reduced:
                        errors.append("0.01ms 必须位于 reduced-motion")
                    else:
                        reduced_duration_found = True
                if reduced and not re.fullmatch(r"0\.01ms", value, re.I):
                    errors.append("reduced-motion 时长必须为 0.01ms")
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I):
                errors.append("硬编码颜色")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS:
                errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts):
        errors.append("缺少 reduced-motion")
    if not reduced_duration_found:
        errors.append("缺少 0.01ms")
    return errors


def normalized_selector(selector: str) -> str:
    return " ".join(unescape_css(selector).split())


def declaration_pairs(body: str) -> list[tuple[str, str]] | None:
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for declaration in split_css_declarations(body):
        name, separator, value = declaration.partition(":")
        normalized = unescape_css(name).strip()
        if not normalized.startswith("--"):
            normalized = normalized.lower()
        if not separator or not normalized or normalized in seen:
            return None
        seen.add(normalized)
        pairs.append((normalized, " ".join(value.split())))
    return pairs


def forbidden_focus_names(body: str) -> list[str]:
    pairs = declaration_pairs(body)
    if pairs is None:
        return ["声明格式无效或重复"]
    names = {name for name, _ in pairs}
    return (
        property_family_matches(names, ("outline", "all"))
        + sorted(names & set(PROTECTED_THEME_TOKENS))
    )


def rule_scope_text(rule) -> str:
    return " ".join((*rule.contexts, rule.selector))


def targets_queue(rule) -> bool:
    cleaned = unescape_css(rule_scope_text(rule))
    return (
        selector_mentions_class(cleaned, "turn-queue", include_functional=True)
        or "data-queue-panel-surface" in cleaned
    )


GLOBAL_QUEUE_ANCESTOR_CLASSES = frozenset(("dark",))
GLOBAL_QUEUE_ATTRIBUTES = frozenset((
    "aria-disabled",
    "class",
    "id",
    "role",
    "tabindex",
    "type",
))
ATTRIBUTE_NAME = re.compile(
    r"\[\s*(?:(?:\*|-?[_a-zA-Z][\w-]*)?\|)?([_a-zA-Z][\w-]*)",
    re.IGNORECASE,
)


def generic_queue_selector_may_match(selector: str) -> bool:
    cleaned = unescape_css(selector)
    classes = class_tokens(cleaned, strip_has=False)
    if classes and not classes <= GLOBAL_QUEUE_ANCESTOR_CLASSES:
        return False
    attributes = {
        match.group(1).lower()
        for match in ATTRIBUTE_NAME.finditer(cleaned)
    }
    return attributes <= GLOBAL_QUEUE_ATTRIBUTES


def selector_specificity(selector: str) -> tuple[int, int]:
    cleaned = unescape_css(selector)
    cleaned = re.sub(r":where\s*\([^)]*\)", " ", cleaned, flags=re.I)
    cleaned = re.sub(r":(?:is|not|has)\s*\(", "(", cleaned, flags=re.I)
    attributes = re.findall(r"\[[^\]]*\]", cleaned)
    cleaned = re.sub(r"\[[^\]]*\]", " ", cleaned)
    ids = len(re.findall(r"#[-\w]+", cleaned))
    classes = (
        len(re.findall(r"\.[-_a-zA-Z][\w-]*", cleaned))
        + len(re.findall(r"(?<!:):(?!:)[-_a-zA-Z][\w-]*", cleaned))
        + len(attributes)
    )
    return ids, classes


def can_override_queue_focus(selector: str) -> bool:
    ids, classes = selector_specificity(selector)
    return ids > 0 or classes >= 4


def generic_queue_override(rule) -> bool:
    scope_text = rule_scope_text(rule)
    return (
        generic_queue_selector_may_match(scope_text)
        and can_override_queue_focus(scope_text)
    )


def focus_errors(
    style: str,
    style_documents: dict[str, str] | None = None,
) -> list[str]:
    documents = dict(style_documents or {})
    documents["queue-panel.css"] = style
    problems: list[str] = []
    try:
        rules = parse_cascade_rules(style)
    except ValueError as error:
        return [str(error)]

    for selector, expected in FOCUS_RULES.items():
        matches = [
            rule
            for rule in rules
            if not rule.contexts
            and normalized_selector(rule.selector) == selector
        ]
        if len(matches) != 1:
            problems.append(
                f"{selector} 必须且只能声明一次，实际 {len(matches)} 条"
            )
            continue
        pairs = declaration_pairs(matches[0].body)
        if pairs is None or dict(pairs) != expected or len(pairs) != len(expected):
            problems.append(f"{selector} 焦点声明集合失配")

    for rule in rules:
        if (
            not rule.contexts
            and normalized_selector(rule.selector) in FOCUS_RULES
        ):
            continue
        if not targets_queue(rule):
            if not generic_queue_override(rule):
                continue
        forbidden = forbidden_focus_names(rule.body)
        if forbidden:
            problems.append(
                f"queue-panel.css: {rule_scope_text(rule)} 不得声明 "
                + "、".join(forbidden)
            )

    for filename, css in documents.items():
        if filename == "queue-panel.css":
            continue
        try:
            other_rules = parse_cascade_rules(css)
        except ValueError as error:
            problems.append(f"{filename}: {error}")
            continue
        for rule in other_rules:
            if not targets_queue(rule) and not generic_queue_override(rule):
                continue
            forbidden = forbidden_focus_names(rule.body)
            if forbidden:
                problems.append(
                    f"{filename}: {rule_scope_text(rule)} 不得声明 "
                    + "、".join(forbidden)
                )

    for filename, css in documents.items():
        try:
            at_rules = parse_at_rules(css)
        except ValueError as error:
            problems.append(f"{filename}: {error}")
            continue
        for at_rule in at_rules:
            if not at_rule.name.endswith("keyframes"):
                continue
            try:
                frames = parse_cascade_rules(at_rule.body)
            except ValueError as error:
                problems.append(f"{filename}: {error}")
                continue
            for frame in frames:
                forbidden = forbidden_focus_names(frame.body)
                if forbidden:
                    problems.append(
                        f"{filename}: {at_rule.prelude} {frame.selector} 不得声明 "
                        + "、".join(forbidden)
                    )

    problems.extend(
        protected_theme_token_problems(
            documents,
            token_filename="tokens.css",
            allowed_selectors=PROTECTED_THEME_TOKEN_SELECTORS,
        )
    )
    return problems


def section_markup(component: str) -> str:
    start_marker = '{(items.length > 0 || skipped > 0) && <div data-queue-panel-surface="queue">\n    <section className="turn-queue" aria-label="任务队列">'
    if component.count(start_marker) != 1:
        raise ValueError("QueuePanel section marker 不唯一")
    start = component.index(start_marker)
    end = component.index("</section></div>}", start) + len("</section></div>}")
    return component[start:end]


def runtime_errors(markup: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, markup, re.I)]


def replace_once(source: str, old: str, new: str, label: str) -> str:
    if source.count(old) != 1:
        raise ValueError("变异基线不唯一：" + label)
    return source.replace(old, new, 1)


def assert_rejected(css: str, label: str, expected: str) -> None:
    errors = style_errors(css)
    if not any(expected in error for error in errors):
        raise ValueError(f"变异未命中目标诊断：{label}；诊断={errors}")


def main() -> int:
    try:
        component = read(COMPONENT)
        style = read(STYLE)
        section = section_markup(component)
        parsed = parse_rules(style)
        structures = 0
        structures += expect(component.count('import "../styles/queue-panel.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count('data-queue-panel-surface="queue"') == 1, "视觉 marker 必须唯一")
        structures += expect(component.count('<section className="turn-queue" aria-label="任务队列">') == 1, "原队列 section 与 ARIA 必须保留")
        structures += expect('aria-label="任务队列"' in section and 'role="status"' in section, "区域 ARIA 或 live region 缺失")
        structures += expect(all(attribute in section for attribute in ("data-queue-pending", "data-queue-total", "data-queue-truncated", "data-queue-visible")), "队列计数 data attributes 缺失")
        structures += expect(all(class_name in section for class_name in (
            "turn-queue-heading", "turn-queue-show-all", "turn-queue-refresh", "turn-queue-stale",
            "turn-queue-error", "turn-queue-note", "turn-queue-item-copy", "turn-queue-kind",
            "turn-queue-status", "turn-queue-skills", "turn-queue-expand", "turn-queue-edit",
            "turn-queue-steer", "turn-queue-retry", "turn-queue-batch", "turn-queue-batch-remove",
        )), "队列视觉结构缺失")
        structures += expect(len(parsed) >= 25, "队列视觉规则过少")
        structures += expect(all(token in style for token in (
            "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-accent",
            "--cpui-success", "--cpui-warning", "--cpui-danger", "--cpui-focus-ring-width",
            "--cpui-focus-ring-color", "--cpui-space-2",
            "--cpui-control-height-sm",
        )), "CPUI token 不完整")
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败：" + str(style_errors(style)))
        style_documents = {
            path.name: read(path)
            for path in sorted(STYLES_DIR.glob("*.css"))
        }
        structures += expect(
            not focus_errors(style, style_documents),
            "队列焦点环边界失败：" + str(focus_errors(style, style_documents)),
        )
        structures += expect("max-width: 60%" in style, "队列摘要宽度上限缺失")
        structures += expect("turn-queue-more + .turn-queue-refresh" in style and "turn-queue-show-all + .turn-queue-refresh" in style, "刷新按钮相邻布局缺失")
        structures += expect("color: var(--cpui-success)" in style and "color: var(--cpui-accent)" in style, "队列动作语义颜色缺失")
        structures += expect(".turn-queue-expand:disabled" in style and ".turn-queue-expand:focus-visible" in style, "完整输入按钮状态缺失")
        structures += expect(not legacy_errors(read(APP_STYLE)), "app.css 存在 QueuePanel 旧级联：" + str(legacy_errors(read(APP_STYLE))))
        structures += expect(not legacy_errors(read(REPLICA_STYLE)), "replica.css 存在 QueuePanel 旧级联：" + str(legacy_errors(read(REPLICA_STYLE))))

        behaviors = 0
        contracts = (
            ("(items.length > 0 || skipped > 0) && <div data-queue-panel-surface=\"queue\">" in section, "空列表且无跳过时不渲染队列区域"),
            ("!items.length && skipped <= 0 && !editing && !removeTarget && !removeTargets" in component, "无队列且无跳过早退契约"),
            ("data-queue-skipped={skipped}" in section and "无法识别的记录" in section, "跳过计数提示契约"),
            ('role="status"' in section and "queueLiveStatus({ pending: pendingCount" in component, "live region 摘要"),
            ("data-queue-item-id" in section and "data-queue-remove" in section, "条目与撤回标识"),
            ("aria-expanded={showAll}" in section and "setShowAll(current => !current)" in component, "折叠展开行为"),
            ("refreshing || !connected || batch !== null" in section and "onRefresh" in component, "刷新禁用条件"),
            ("connected ?" in section and "本机内核已断开" in section, "stale 状态"),
            ("retryAll" in component and "removeAll" in component and "stopBatch" in component, "批量操作行为"),
            ("QueueInputDialog" in component and "ModalSurface" in component, "对话框组件保留"),
            ("turn-queue-full-input" in component and "queue-input-dialog" in component and "dialog-actions" in component, "通用对话框样式保留"),
            (not runtime_errors(section), "视觉 section 不新增 runtime 能力"),
        )
        for condition, label in contracts:
            behaviors += expect(condition, label + "契约缺失")

        mutations = (
            (replace_once(style, SCOPE + " {", SCOPE + ", body {", "逗号外部 selector"), "逗号外部 selector", "越界或未登记 selector"),
            (replace_once(style, SCOPE + " {", SCOPE + "-evil {", "恶意前缀"), "恶意前缀", "越界或未登记 selector"),
            (replace_once(style, SCOPE + " > ul {", SCOPE + " body {", "宽泛后代"), "宽泛后代", "越界或未登记 selector"),
            (replace_once(style, SCOPE + " > ul {", SCOPE + " * {", "通配后代"), "通配后代", "越界或未登记 selector"),
            (replace_once(style, "max-width: 60%;", "max-width: 60%; color: var(--text-muted);", "旧主题变量"), "旧主题变量", "旧主题变量"),
            (read(REPLICA_STYLE) + "\n.turn-queue { color: var(--text-muted); }", "legacy selector", "旧文件残留 QueuePanel selector"),
            (read(REPLICA_STYLE) + "\n.thread-workspace .turn-queue { border: 1px solid var(--border-color); }", "legacy ancestor", "旧文件残留 QueuePanel selector"),
            (read(REPLICA_STYLE) + "\n.turn-queue-extra { color: var(--text-muted); }", "similar class", "__no_match__"),
            (replace_once(style, "@media (max-width: 640px) {", "@media (orientation: portrait) {", "越界媒体"), "越界媒体", "不允许的媒体条件"),
            (style + "\n" + SCOPE + " { & body { color: var(--cpui-muted); } }", "嵌套 CSS", "禁止嵌套 CSS 规则"),
            (replace_once(style, "color: var(--cpui-warning);", "color: rgb(0,0,0);", "RGB color"), "RGB color", "硬编码颜色"),
            (replace_once(style, "color: var(--cpui-warning);", "color: rebeccapurple;", "named color"), "named color", "硬编码命名颜色"),
            (replace_once(style, "color: var(--cpui-warning);", "color: darkred;", "complete named color"), "complete named color", "硬编码命名颜色"),
            (replace_once(style, "color: var(--cpui-warning);", r"color: r\65 d;", "escaped named color"), "escaped named color", "不允许 CSS 转义"),
            (replace_once(style, "color: var(--cpui-warning);", "color: var(--cpui-warning) !IMPORTANT;", "important"), "important", "外部资源或 important"),
            (replace_once(style, "color: var(--cpui-warning);", "color: URL(https://example.test/a);", "URL"), "URL", "外部资源或 important"),
            (replace_once(style, "transition-duration: 0.01ms;", "transition: none;", "transition none"), "transition none", "无效动效时长"),
            (replace_once(style, "transition-duration: 0.01ms;", "transition-duration: 0ms;", "zero duration"), "zero duration", "无效动效时长"),
            (replace_once(style, "transition-duration: 0.01ms;", "animation: fade 0s;", "zero animation"), "zero animation", "无效动效时长"),
            (replace_once(style, SCOPE + " {", SCOPE + " { transition-property: opacity;", "motion outside reduce"), "motion outside reduce", "动效规则未限定 reduced-motion"),
            (replace_once(style, SCOPE + " {", SCOPE + " { transition-duration: 0.01ms;", "duration outside reduce"), "duration outside reduce", "0.01ms 必须位于 reduced-motion"),
            (replace_once(style, "@media (max-width: 640px) {", "@media (max-width: 640px) {\n  @media (prefers-reduced-motion: reduce) {", "nested media").replace("  }\n}\n\n@media (prefers-reduced-motion: reduce)", "  }\n  }\n}\n\n@media (prefers-reduced-motion: reduce)", 1), "nested media", "不允许嵌套媒体条件"),
        )
        for mutation, label, expected in mutations:
            if expected == "__no_match__":
                if legacy_errors(mutation):
                    raise ValueError("相似 class 被误报：" + label)
            elif label.startswith("legacy"):
                if not legacy_errors(mutation):
                    raise ValueError("旧级联变异未命中：" + label)
            elif label == "旧主题变量":
                if "var(--text-muted)" not in mutation:
                    raise ValueError("旧主题变量变异失败")
            else:
                assert_rejected(mutation, label, expected)
            behaviors += 1

        focus_rejections = (
            (
                style.replace(
                    FOCUS_OFFSET,
                    "var(--cpui-focus-ring-offset)",
                    1,
                ),
                "队列焦点环不得回退到正向 offset",
                "焦点声明集合失配",
            ),
            (
                style
                + "\n"
                + SCOPE
                + " .turn-queue-expand:focus-visible { outline: none; }",
                "队列焦点规则不得重复回流",
                "必须且只能声明一次",
            ),
            (
                style.replace(
                    "outline: " + FOCUS_OUTLINE + ";",
                    "outline: "
                    + FOCUS_OUTLINE
                    + ";\n  outline-width: 0;",
                    1,
                ),
                "队列焦点规则不得追加 outline longhand",
                "焦点声明集合失配",
            ),
            (
                style
                + "\n"
                + SCOPE
                + " .turn-queue-batch button:focus-visible { all: unset; }",
                "队列焦点规则不得使用 all 重置",
                "必须且只能声明一次",
            ),
            (
                style
                + "\n"
                + SCOPE
                + " { --cpui-focus-ring-width: 0px; }",
                "队列作用域不得重定义焦点令牌",
                "不得声明 --cpui-focus-ring-width",
            ),
            (
                style
                + "\n@scope (.turn-queue) "
                "{ button:focus-visible { outline: none; } }",
                "队列 @scope 不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                style
                + "\n"
                + SCOPE
                + " .turn-queue-expand:foc\\75 s-visible "
                "{ outline: none; }",
                "队列转义焦点选择器不得回流",
                "必须且只能声明一次",
            ),
            (
                style
                + "\n"
                + SCOPE
                + ".turn-queue button:focus-visible { outline: none; }",
                "队列高特异性基础规则不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                style
                + "\n@keyframes hide-queue-focus "
                "{ to { outline: none; } }",
                "队列关键帧不得隐藏焦点",
                "不得声明 outline",
            ),
            (
                style
                + "\n@property --cpui-focus-ring-width "
                '{ syntax: "<length>"; inherits: false; '
                "initial-value: 0px; }",
                "队列样式不得注册焦点令牌",
                "不得注册焦点依赖令牌",
            ),
        )
        for mutation, label, expected in focus_rejections:
            if mutation == style:
                raise ValueError("队列焦点 mutation 未改变输入：" + label)
            documents = dict(style_documents)
            documents["queue-panel.css"] = mutation
            errors = focus_errors(mutation, documents)
            if not any(expected in error for error in errors):
                raise ValueError(
                    f"队列焦点变异未命中目标诊断：{label}；诊断={errors}"
                )
            behaviors += 1

        cross_file_documents = dict(style_documents)
        cross_file_documents["app.css"] = (
            style_documents["app.css"]
            + "\n"
            + SCOPE
            + " button:focus-visible { outline: none; }"
        )
        cross_file_errors = focus_errors(style, cross_file_documents)
        behaviors += expect(
            any("不得声明 outline" in error for error in cross_file_errors),
            "其他样式表不得覆盖队列焦点环",
        )
        generic_focus_mutations = (
            (
                "[class][class][class][class] button:focus-visible "
                "{ outline: none; }",
                "通用 class 属性高特异性规则",
            ),
            (
                ".dark.dark.dark.dark button:focus-visible "
                "{ outline: none; }",
                "重复全局祖先类高特异性规则",
            ),
            (
                "#root #root button:focus-visible { outline: none; }",
                "高特异性 ID 规则",
            ),
        )
        for mutation, label in generic_focus_mutations:
            documents = dict(style_documents)
            documents["app.css"] = (
                style_documents["app.css"] + "\n" + mutation
            )
            errors = focus_errors(style, documents)
            behaviors += expect(
                any("不得声明 outline" in error for error in errors),
                label + "不得覆盖队列焦点环",
            )

        safe_focus_mutations = (
            (
                style
                + "\n"
                + SCOPE
                + ' .turn-queue-note { --template: "a; outline: none"; }',
                "队列字符串分号不应误判焦点覆盖",
            ),
            (
                style
                + "\n"
                + SCOPE
                + " .turn-queue-note "
                "{ --template: {foo; outline: none}; }",
                "队列自定义属性块值不应误判焦点覆盖",
            ),
            (
                style + "\n.turn-queue-extra { outline: none; }",
                "队列相似 class 不应误判焦点覆盖",
            ),
            (
                style + "\n.unrelated-surface button:focus-visible "
                "{ outline: none; }",
                "非队列作用域焦点规则不应误判",
            ),
        )
        for mutation, label in safe_focus_mutations:
            if mutation == style:
                raise ValueError("队列焦点安全样本未改变输入：" + label)
            documents = dict(style_documents)
            documents["queue-panel.css"] = mutation
            behaviors += expect(
                not focus_errors(mutation, documents),
                label + "：" + str(focus_errors(mutation, documents)),
            )

        for mutation, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            behaviors += expect(runtime_errors(section + mutation), "runtime mutation 未拒绝：" + label)

    except (OSError, ValueError) as error:
        print("QueuePanel visual 检查失败：" + str(error), file=sys.stderr)
        return 1
    print(f"QueuePanel visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
