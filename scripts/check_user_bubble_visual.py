#!/usr/bin/env python3
"""核对用户消息气泡行的 CPUI scoped 视觉与旧级联契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402
from legacy_cascade import parse_rules as parse_legacy_rules, selector_mentions_class, strip_comments  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
SKILL_CHIPS = ROOT / "apps/desktop/src/renderer/src/components/UserMessageSkillChips.tsx"
CONTEXT_BADGE = ROOT / "apps/desktop/src/renderer/src/components/ContextEditBadge.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/user-bubble.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
LEGACY_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
SETTINGS_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/settings.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_user_bubble_visual.py"
SCOPE = ".user-message-surface"
SKILL_GROUP_TAG = 'className="user-skill-chips"'
SKILL_GROUP_ROLE = 'role="group"'
SKILL_GROUP_LABEL = 'aria-label={`本回合技能：${names.join("、")}`}'
SKILL_CHIP_LABEL = '<span className="user-skill-chips-label">本回合技能</span>'
SKILL_CHIP_BUTTON = '<button type="button" className="user-skill-chip" key={chip.id} title={`查看技能：${chip.id}`} onClick={() => onInspectSkill(chip.id)}>{chip.name}</button>'
SKILL_CHIP_SPAN = '<span className="user-skill-chip" key={chip.id} title={chip.id}>{chip.name}</span>'
CONTEXT_BADGE_TAG = '<span className={`context-edit-badge ${variant}`}>{label}</span>'
CONTEXT_BADGE_EDIT_SITE = '<ContextEditBadge variant={item.contextEdit.excluded ? "excluded" : "replaced"} label={item.contextEdit.excluded ? "后续模型上下文已排除；原始记录保留" : "后续模型上下文已替换；原始记录保留"} />'
LEGACY_CLASSES = (
    "msg-row-user",
    "user-bubble",
    "user-skill-chips",
    "user-skill-chips-label",
    "user-skill-chip",
    "user-msg-footer",
    "user-msg-action-btn",
)
ALLOWED_MEDIA = frozenset((
    "@media (max-width: 699px)",
    "@media (max-width: 640px)",
    "@media (prefers-reduced-motion: reduce)",
))
ALLOWED_SELECTORS = frozenset((
    SCOPE,
    SCOPE + " .user-bubble",
    SCOPE + ".is-focus-target .user-bubble",
    SCOPE + ".is-find-current .user-bubble",
    SCOPE + " .user-skill-chips",
    SCOPE + " .user-skill-chips-label",
    SCOPE + " .user-skill-chip",
    SCOPE + " button.user-skill-chip",
    SCOPE + " button.user-skill-chip:hover",
    SCOPE + " button.user-skill-chip:focus-visible",
    SCOPE + " .context-edit-badge",
    SCOPE + " .context-edit-badge.excluded",
    SCOPE + " .context-edit-badge.replaced",
    SCOPE + " .user-msg-footer",
    SCOPE + ":hover .user-msg-footer",
    SCOPE + ":focus-within .user-msg-footer",
    SCOPE + " .user-msg-action-btn",
    SCOPE + " .user-msg-action-btn:hover",
    SCOPE + " .user-msg-action-btn:focus-visible",
))
REQUIRED_DECLARATIONS = {
    ((), SCOPE): (
        ("display", "flex"),
        ("flex-direction", "column"),
        ("align-items", "flex-end"),
        ("margin", "6px 0 10px"),
        ("scroll-margin-top", "20px"),
    ),
    ((), SCOPE + " .user-bubble"): (
        ("max-width", "84%"),
        ("padding", "11px 16px"),
        ("border-radius", "22px"),
        ("background", "color-mix(in srgb, var(--cpui-accent) 10%, var(--cpui-background))"),
        ("border", "1px solid color-mix(in srgb, var(--cpui-accent) 22%, var(--cpui-background))"),
        ("color", "var(--cpui-foreground)"),
        ("font-size", "calc(var(--ui-font-size, 13px) + 1px)"),
        ("line-height", "1.65"),
        ("user-select", "text"),
        ("white-space", "pre-wrap"),
    ),
    ((), SCOPE + ".is-focus-target .user-bubble"): (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "3px"),
    ),
    ((), SCOPE + ".is-find-current .user-bubble"): (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "3px"),
    ),
    ((), SCOPE + " .user-skill-chips"): (
        ("display", "flex"),
        ("flex-wrap", "wrap"),
        ("align-items", "center"),
        ("justify-content", "flex-end"),
        ("gap", "4px"),
        ("max-width", "84%"),
        ("margin-top", "4px"),
    ),
    ((), SCOPE + " .user-skill-chips-label"): (
        ("font-size", "10px"),
        ("color", "var(--cpui-muted)"),
    ),
    ((), SCOPE + " .user-skill-chip"): (
        ("border", "1px solid var(--cpui-border)"),
        ("border-radius", "999px"),
        ("padding", "1px 7px"),
        ("background", "transparent"),
        ("color", "var(--cpui-muted)"),
        ("font-size", "10px"),
        ("line-height", "1.5"),
        ("max-width", "160px"),
        ("overflow", "hidden"),
        ("text-overflow", "ellipsis"),
        ("white-space", "nowrap"),
    ),
    ((), SCOPE + " button.user-skill-chip"): (("cursor", "pointer"),),
    ((), SCOPE + " button.user-skill-chip:hover"): (
        ("border-color", "var(--cpui-muted)"),
        ("color", "var(--cpui-foreground)"),
    ),
    ((), SCOPE + " .context-edit-badge"): (
        ("border-color", "var(--cpui-border)"),
        ("color", "var(--cpui-muted)"),
    ),
    ((), SCOPE + " .context-edit-badge.excluded"): (
        ("border-color", "color-mix(in srgb, var(--cpui-danger) 45%, var(--cpui-border))"),
        ("color", "var(--cpui-danger)"),
    ),
    ((), SCOPE + " .context-edit-badge.replaced"): (
        ("border-color", "color-mix(in srgb, var(--cpui-accent) 45%, var(--cpui-border))"),
        ("color", "var(--cpui-accent)"),
    ),
    ((), SCOPE + " .user-msg-footer"): (
        ("display", "flex"),
        ("align-items", "center"),
        ("gap", "4px"),
        ("margin-top", "4px"),
        ("min-height", "16px"),
        ("font-size", "11px"),
        ("color", "var(--cpui-muted)"),
        ("opacity", "0"),
    ),
    ((), SCOPE + ":hover .user-msg-footer"): (("opacity", "1"),),
    ((), SCOPE + ":focus-within .user-msg-footer"): (("opacity", "1"),),
    ((), SCOPE + " .user-msg-action-btn"): (
        ("width", "24px"),
        ("height", "24px"),
        ("border-radius", "var(--radius-sm)"),
        ("background", "transparent"),
        ("border", "none"),
        ("cursor", "pointer"),
        ("display", "inline-flex"),
        ("align-items", "center"),
        ("justify-content", "center"),
        ("padding", "0"),
        ("color", "var(--cpui-muted)"),
        ("transition", "background-color var(--cpui-motion-fast), color var(--cpui-motion-fast)"),
    ),
    ((), SCOPE + " .user-msg-action-btn:hover"): (
        ("background", "color-mix(in srgb, var(--cpui-foreground) 6%, transparent)"),
        ("color", "var(--cpui-foreground)"),
    ),
    ((), SCOPE + " .user-msg-action-btn:focus-visible"): (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
    ((), SCOPE + " button.user-skill-chip:focus-visible"): (
        ("outline", "var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)"),
        ("outline-offset", "var(--cpui-focus-ring-offset)"),
    ),
    (("@media (max-width: 699px)",), SCOPE + " .user-bubble"): (("max-width", "94%"),),
    (("@media (max-width: 640px)",), SCOPE + " .user-bubble"): (("max-width", "94%"),),
    (("@media (max-width: 640px)",), SCOPE + " .user-skill-chips"): (("max-width", "94%"),),
    (("@media (prefers-reduced-motion: reduce)",), SCOPE + " .user-msg-action-btn"): (
        ("animation-duration", "0.01ms"),
        ("animation-iteration-count", "1"),
        ("transition-duration", "0.01ms"),
    ),
    (("@media (prefers-reduced-motion: reduce)",), SCOPE + " .user-msg-action-btn:hover"): (
        ("animation-duration", "0.01ms"),
        ("animation-iteration-count", "1"),
        ("transition-duration", "0.01ms"),
    ),
    (("@media (prefers-reduced-motion: reduce)",), SCOPE + " .user-msg-action-btn:focus-visible"): (
        ("animation-duration", "0.01ms"),
        ("animation-iteration-count", "1"),
        ("transition-duration", "0.01ms"),
    ),
}
ALLOWED_VARS = frozenset(("--ui-font-size", "--radius-sm"))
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
steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow
yellowgreen
""".split())
RUNTIME_PATTERNS = (
    r"fetch\s*\(", r"ipcRenderer", r"window\.boss", r"(?:localStorage|sessionStorage)",
    r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(", r"postMessage\s*\(",
    r"(?:innerHTML|outerHTML|insertAdjacentHTML)", r"(?:querySelector|querySelectorAll)\s*\(",
    r"createElement\s*\(", r"WebSocket\s*\(", r"\beval\s*\(", r"\bimport\s*\(",
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
    buffer: list[str] = []
    depth = 0
    bracket = 0
    quote = ""
    escaped = False
    for char in prelude:
        if escaped:
            buffer.append(char)
            escaped = False
            continue
        if char == "\\":
            buffer.append(char)
            escaped = True
            continue
        if quote:
            buffer.append(char)
            if char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
            buffer.append(char)
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == "[":
            bracket += 1
        elif char == "]":
            bracket = max(0, bracket - 1)
        if char == "," and depth == 0 and bracket == 0:
            selectors.append("".join(buffer).strip())
            buffer = []
            continue
        buffer.append(char)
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
        elif char == "\\":
            escaped = True
        elif quote:
            if char == quote:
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
            if closing < 0 or closing > end:
                raise ValueError("CSS 花括号不完整")
            prelude = " ".join(cleaned[cursor:opening].split())
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if contexts:
                    raise ValueError("禁止嵌套媒体查询：" + prelude)
                if prelude not in ALLOWED_MEDIA:
                    raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, closing, contexts + (prelude,))
            else:
                selectors = split_selectors(prelude)
                prefix = re.compile(r"^" + re.escape(SCOPE) + r"(?=$|[\s.:#>+~])")
                if not selectors or any(not selector or prefix.match(selector) is None for selector in selectors):
                    raise ValueError("越界 selector：" + prelude)
                if any("*" in selector for selector in selectors):
                    raise ValueError("不允许宽泛 selector：" + prelude)
                if any("\\" in selector for selector in selectors):
                    raise ValueError("不允许 CSS 转义 selector：" + prelude)
                if any(re.search(r":(?:is|where|has)\s*\(", selector, re.I) for selector in selectors):
                    raise ValueError("不允许函数式 selector：" + prelude)
                if any(re.search(r"\[[^\]]*\]", selector) for selector in selectors):
                    raise ValueError("不允许属性 selector：" + prelude)
                if any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError("未登记 selector：" + prelude)
                if "{" in body or "}" in body:
                    raise ValueError("发现嵌套样式块")
                result.append((prelude, body, contexts))
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return result


def declarations(body: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        name = name.strip().lower()
        if name:
            result.append((name, " ".join(value.split())))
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
    if re.search(r"@import|@font-face", cleaned, re.I):
        errors.append("不允许的外部资源规则")
    if re.search(r"\burl\s*\(", cleaned, re.I):
        errors.append("不允许 URL 资源")
    if re.search(r"!\s*important", cleaned, re.I):
        errors.append("不允许 important 覆写")
    if re.search(r"\\", cleaned):
        errors.append("不允许 CSS 转义")
    if re.search(r":has\s*\(", cleaned, re.I):
        errors.append("不允许 :has selector")
    if re.search(
        r"(?:transition|animation)\s*:\s*none\b|"
        r"(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*?"
        r"\b[-+]?(?:0+(?:\.0+)?|\.[0]+)\s*(?:s|ms)\b",
        cleaned,
        re.I,
    ):
        errors.append("无效动效时长")
    for _, body, _ in parsed:
        for _, value in declarations(body):
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I):
                errors.append("硬编码颜色")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS:
                errors.append("硬编码命名颜色")
            for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", value):
                if variable.startswith("--cpui-") or variable in ALLOWED_VARS:
                    continue
                errors.append("未登记变量：" + variable)
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms", cleaned):
        errors.append("缺少 0.01ms")
    return errors


def declaration_errors(style: str) -> list[str]:
    parsed = parse_rules(style)
    errors: list[str] = []
    for (contexts, selector), expected in REQUIRED_DECLARATIONS.items():
        matching = [
            body
            for prelude, body, rule_contexts in parsed
            if selector in split_selectors(prelude) and rule_contexts == contexts
        ]
        if len(matching) != 1:
            errors.append("声明快照缺失或重复：" + selector)
            continue
        actual = declarations(matching[0])
        if len(actual) != len(expected) or set(actual) != set(expected):
            errors.append("声明漂移：" + selector)
    return errors


def extract_user_row(source: str) -> str:
    marker = 'className={"msg-row-user user-message-surface"'
    marker_index = source.find(marker)
    if marker_index < 0:
        raise ValueError("用户消息 surface marker 缺失")
    start = source.rfind("<div", 0, marker_index)
    depth = 0
    for match in re.finditer(r"</?div\b[^>]*>", source[start:], re.I):
        if match.group(0).startswith("</"):
            depth -= 1
            if depth == 0:
                return source[start:start + match.end()]
        else:
            depth += 1
    raise ValueError("用户消息 JSX 区块未闭合")


def skill_group_errors(source: str) -> list[str]:
    tags = [
        match.group(0)
        for match in re.finditer(r"<div\b[^>]*>", source, re.S)
        if SKILL_GROUP_TAG in match.group(0)
    ]
    if len(tags) != 1:
        return ["技能组根节点必须唯一"]
    tag = tags[0]
    errors: list[str] = []
    if SKILL_GROUP_ROLE not in tag:
        errors.append("技能组缺少 role=group")
    if SKILL_GROUP_LABEL not in tag:
        errors.append("技能组缺少动态 aria-label")
    if source.count(SKILL_CHIP_LABEL) != 1:
        errors.append("技能组缺少唯一标题")
    if source.count(SKILL_CHIP_BUTTON) != 1:
        errors.append("技能标签按钮契约缺失或重复")
    if source.count(SKILL_CHIP_SPAN) != 1:
        errors.append("技能标签文本契约缺失或重复")
    if "chips.map(chip => onInspectSkill" not in source:
        errors.append("技能标签按钮/文本两态契约缺失")
    if "if (!chips.length) return null;" not in source:
        errors.append("技能组空态门禁缺失")
    return errors


def context_badge_errors(source: str) -> list[str]:
    errors: list[str] = []
    props = re.search(r"export interface ContextEditBadgeProps\s*\{(.*?)\}", source, re.S)
    fields = ("label: string;", 'variant: "excluded" | "replaced";')
    if not props or not all(field in props.group(1) for field in fields):
        errors.append("上下文编辑徽标 props 契约缺失")
    if source.count(CONTEXT_BADGE_TAG) != 1:
        errors.append("上下文编辑徽标根节点契约缺失或重复")
    if re.search(r"\b(?:MessageItem|contextEdit|harnessNotice|item)\b", source):
        errors.append("上下文编辑徽标不得接收业务对象或状态")
    if re.search(r"\b(?:useState|useReducer|useEffect|useRef|useMemo|useCallback|useLayoutEffect)(?:\s*<[^>]*>)?\s*\(", source):
        errors.append("上下文编辑徽标不得使用状态 hooks")
    if runtime_errors(source):
        errors.append("上下文编辑徽标新增危险 runtime")
    return errors


def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]


def legacy_cascade_errors(source: str, name: str) -> list[str]:
    errors: list[str] = []
    for rule in parse_legacy_rules(source):
        if any(selector_mentions_class(rule.selector, token) for token in LEGACY_CLASSES):
            context = " ".join(rule.contexts)
            prefix = context + " " if context else ""
            errors.append(f"{name} 残留旧级联：{prefix}{rule.selector}")
    return errors


def main() -> int:
    try:
        component, skill_chips, context_badge, style, docs = read(COMPONENT), read(SKILL_CHIPS), read(CONTEXT_BADGE), read(STYLE), read(DOCS)
        user_source = component + "\n" + skill_chips + "\n" + context_badge
        app_style, legacy_style, settings_style = read(APP_STYLE), read(LEGACY_STYLE), read(SETTINGS_STYLE)
        structures = 0
        structures += expect(component.count('import "../styles/user-bubble.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count("msg-row-user user-message-surface") == 1, "消息 surface marker 必须唯一")
        structures += expect(component.count('id={"message-" + item.id}') == 2, "用户与助手消息 id 契约应各保留一次")
        structures += expect('import { UserMessageSkillChips } from "../components/UserMessageSkillChips";' in component, "技能标签组件导入缺失")
        structures += expect(component.count("<UserMessageSkillChips") == 1, "技能标签组件挂载必须唯一")
        structures += expect(component.count(SKILL_GROUP_TAG) == 0, "旧技能标签 JSX 应从父层移除")
        structures += expect(skill_chips.count("export interface UserMessageSkillChipsProps") == 1, "技能标签 props 接口必须唯一")
        structures += expect(skill_chips.count(SKILL_GROUP_TAG) == 1, "技能组根节点 marker 必须唯一")
        structures += expect(skill_chips.count(SKILL_GROUP_LABEL) == 1, "技能组无障碍标签必须唯一")
        structures += expect('import { ContextEditBadge } from "../components/ContextEditBadge";' in component, "上下文编辑徽标组件导入缺失")
        structures += expect(component.count("<ContextEditBadge") == 3, "上下文编辑徽标挂载必须唯一且覆盖三处")
        structures += expect("context-edit-badge" not in component, "旧上下文编辑徽标 JSX 应从父层移除")
        structures += expect(context_badge.count("export interface ContextEditBadgeProps") == 1, "上下文编辑徽标 props 接口必须唯一")
        structures += expect(context_badge.count(CONTEXT_BADGE_TAG) == 1, "上下文编辑徽标根节点契约必须唯一")
        parsed = parse_rules(style)
        structures += expect(len(parsed) >= 18, "视觉规则过少：" + str(len(parsed)))
        structures += expect(all(token in style for token in ("--cpui-accent", "--cpui-background", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CPUI token 不完整")
        structures += expect(all(media in style for media in ALLOWED_MEDIA), "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        structures += expect(not declaration_errors(style), "scoped 声明快照漂移")
        structures += expect(not legacy_cascade_errors(app_style, "app.css"), "app.css 不得保留 UserBubble 旧级联")
        structures += expect(not legacy_cascade_errors(legacy_style, "replica.css"), "replica.css 不得保留 UserBubble 旧级联")
        structures += expect("html :is(.agent-markdown, .user-bubble," in settings_style and "font-size: calc(var(--ui-font-size, 13px) + 1px);" in settings_style, "settings.css 字号偏好覆盖缺失")
        structures += expect('html[data-density="compact"] .msg-row-user' in settings_style and "margin-top: 4px;" in settings_style and "margin-bottom: 4px;" in settings_style, "settings.css compact density 覆盖缺失")
        structures += expect(SCOPE + " .user-msg-footer" in style and "opacity: 0;" in style and SCOPE + ":hover .user-msg-footer" in style and SCOPE + ":focus-within .user-msg-footer" in style, "footer hover/focus-within 显隐契约缺失")
        row = extract_user_row(component)
        behaviors = 0
        checks = (
            ("消息 id 定位", 'id={"message-" + item.id}' in row),
            ("查找匹配状态", 'findMatch ? " is-find-match"' in row),
            ("当前查找状态", 'currentFindId === item.id ? " is-find-current"' in row),
            ("焦点闪现状态", 'focusFlash === item.id ? " is-focus-target"' in row),
            ("技能 chips 无障碍播报", "本回合技能：" in skill_chips and not skill_group_errors(skill_chips)),
            ("技能组 role=group", SKILL_GROUP_ROLE in skill_chips),
            ("技能组动态标签", SKILL_GROUP_LABEL in skill_chips),
            ("技能检查回调", "onInspectSkill(chip.id)" in skill_chips and "onInspectSkill={onInspectSkill}" in row),
            ("技能标签派生", "const ids = turnSkillIdsFor(turnSkillIds, item.turnId);" in row and "if (!ids.length) return null;" in row and "const chips = ids.map(id => ({ id, name: skills.find(skill => skill.id === id)?.name ?? id }));" in row),
            ("技能标签组件接线", "<UserMessageSkillChips chips={chips} onInspectSkill={onInspectSkill} />" in row),
            ("上下文编辑徽标父层门禁", component.count(CONTEXT_BADGE_EDIT_SITE) == 2 and row.count(CONTEXT_BADGE_EDIT_SITE) == 1),
            ("上下文编辑徽标纯展示边界", not context_badge_errors(context_badge)),
            ("消息编辑入口", 'aria-label="编辑消息"' in row and 'requestMessageEdit(item.content || "")' in row),
            ("上下文编辑入口", "onOpenContextEdit?.(item.id)" in row),
            ("分支入口", "sessionBranches.onOpen(item.turnId)" in row and "data-restart-turn={item.turnId}" in row),
            ("回溯入口", "onClick={onOpenRewind}" in row),
            ("根节点同时承载查找/焦点状态", 'className={"msg-row-user user-message-surface" + (findMatch ? " is-find-match" : "") + (currentFindId === item.id ? " is-find-current" : "") + (focusFlash === item.id ? " is-focus-target" : "")}' in row),
            ("可选中文本", "user-select: text" in style and "white-space: pre-wrap" in style),
            ("禁止危险 DOM", not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", user_source)),
            ("禁止新 runtime 能力", not runtime_errors(row) and not runtime_errors(skill_chips) and not runtime_errors(context_badge)),
        )
        for label, condition in checks:
            behaviors += expect(condition, label + "契约缺失")
        behaviors += expect(not re.search(r"window\.boss|fetch\s*\(|ipcRenderer|localStorage|sessionStorage", style, re.I), "样式不得引入 runtime 能力")
        behaviors += expect(not re.search(r":has\s*\(", style, re.I), "样式不得依赖未登记的关系选择器")
        behaviors += expect(SCRIPT in docs, "技术参考缺少守卫说明")

        scoped_mutations = (
            (style.replace("max-width: 84%;", "max-width: 75%;", 1), "bubble max-width 回退"),
            (style.replace("font-size: calc(var(--ui-font-size, 13px) + 1px);", "font-size: 14px;", 1), "bubble 字号写死"),
            (style.replace("max-width: 94%;", "max-width: 90%;", 1), "699px 回退漂移"),
            (style.replace("opacity: 0;", "opacity: 1;", 1), "footer 隐藏漂移"),
            (style.replace("opacity: 1;", "opacity: 0;", 1), "footer 显隐漂移"),
            (style.replace("width: 24px;", "width: 28px;", 1), "action 尺寸漂移"),
            (style.replace("padding: 11px 16px;", "padding: 10px 14px;", 1), "bubble padding 回退"),
            (style.replace("gap: 4px;", "gap: 8px;", 1), "footer gap 回退"),
        )
        for mutated, label in scoped_mutations:
            behaviors += expect(bool(declaration_errors(mutated) or style_errors(mutated)), "scoped mutation 未拒绝：" + label)

        mutations = (
            (SCOPE + ", body { color: var(--cpui-muted); }", "逗号外部 selector", "越界 selector"),
            (SCOPE + "-evil { color: var(--cpui-muted); }", "前缀绕过", "越界 selector"),
            ("@media (max-width: 640px) { body { color: var(--cpui-muted); } }", "media 越界", "越界 selector"),
            ("@media (min-width: 641px) { " + SCOPE + " .user-bubble { color: var(--cpui-muted); } }", "未允许 media", "不允许的 at-rule"),
            ("@media (max-width: 640px) { @media (max-width: 699px) { " + SCOPE + " .user-bubble { max-width: 94%; } } }", "嵌套 media", "禁止嵌套媒体查询"),
            (SCOPE + " * { color: var(--cpui-muted); }", "通配后代", "不允许宽泛 selector"),
            (SCOPE + " .user-bubble { transition: all 0s ease; }", "transition 0s", "无效动效时长"),
            (SCOPE + " .user-bubble { animation-duration: 0s; }", "animation 0s", "无效动效时长"),
            (SCOPE + " .user-bubble { transition-duration: 0ms; }", "transition 0ms", "无效动效时长"),
            (SCOPE + " .user-bubble { animation: spin 0ms linear; }", "animation 0ms", "无效动效时长"),
            (SCOPE + " .user-bubble { animation: none; }", "animation none", "无效动效时长"),
            (SCOPE + " .user-bubble { color: var(--cpui-muted) !IMPORTANT; }", "important", "不允许 important 覆写"),
            (SCOPE + " .user-bubble { background: URL(https://example.test/a); }", "URL", "不允许 URL 资源"),
            (SCOPE + " .user-bubble { color: RGB(0,0,0); }", "RGB", "硬编码颜色"),
            (SCOPE + " .user-bubble { color: reD; }", "命名颜色", "硬编码命名颜色"),
            (SCOPE + " .user-bubble { color: var(--text-main); }", "旧变量", "未登记变量"),
            (SCOPE + " .user-bubble { color: var(--user-bubble-text); }", "旧气泡变量", "未登记变量"),
            ("/* scoped comment */", "允许注释", None),
            (".msg-row-user.is-focus-target .user-bubble { outline: 1px solid var(--cpui-focus-ring-color); }", "未作用域 parent-state selector", "越界 selector"),
            (SCOPE + ".is-focus-target .user-bubble, .msg-row-user.is-focus-target .user-bubble { outline: 1px solid var(--cpui-focus-ring-color); }", "逗号注入 parent-state selector", "越界 selector"),
            (SCOPE + ' [class~="user-bubble"] { color: var(--cpui-muted); }', "属性 selector", "不允许属性 selector"),
            (SCOPE + " .user-bub\\62 le { color: var(--cpui-muted); }", "CSS 转义 selector", "不允许 CSS 转义"),
            (SCOPE + " .user-bubble:has(.x) { color: var(--cpui-muted); }", "函数式 selector", "不允许函数式 selector"),
        )
        for mutation, label, expected_error in mutations:
            errors = style_errors(style + "\n" + mutation)
            if expected_error is None:
                behaviors += expect(not errors and not declaration_errors(style + "\n" + mutation), "合法 scoped mutation 被误拒绝：" + label)
            else:
                behaviors += expect(any(expected_error in error for error in errors), "mutation 诊断不匹配：{}，得到 {}，预期 {}".format(label, errors, expected_error))

        legacy_mutations = (
            (app_style, "\n.msg-row-user { margin: 6px 0 10px; }", "app row geometry"),
            (app_style, "\n.user-bubble { max-width: 75%; padding: 10px 14px; }", "app bubble geometry"),
            (app_style, "\n.user-msg-footer { opacity: 0; gap: 8px; }", "app footer geometry"),
            (app_style, "\n.user-msg-action-btn { width: 24px; }", "app action geometry"),
            (legacy_style, "\n.user-bubble { border-radius: 22px; max-width: 84%; }", "replica bubble geometry"),
            (legacy_style, "\n.user-skill-chips { display: flex; gap: 4px; }", "replica skill geometry"),
            (legacy_style, "\n.user-skill-chip { max-width: 160px; }", "replica chip geometry"),
            (legacy_style, "\n.user-msg-footer:hover { opacity: 1; }", "replica footer hover"),
            (legacy_style, "\n@media (max-width: 699px) { .user-bubble { max-width: 94%; } }", "replica 699 media"),
            (legacy_style, "\n.msg-row-user:hover .user-msg-footer { opacity: 1; }", "replica footer focus"),
            (legacy_style, '\n[class~="user-bubble"] { max-width: 94%; }', "attribute selector"),
            (legacy_style, "\n.user-bub\\62 le { max-width: 94%; }", "escaped class"),
            (legacy_style, "\n:where(.user-bubble) { max-width: 94%; }", "functional selector"),
        )
        for base, addition, label in legacy_mutations:
            mutated = base + addition
            name = "app.css" if base == app_style else "replica.css"
            behaviors += expect(bool(legacy_cascade_errors(mutated, name)), "legacy cascade mutation 未拒绝：" + label)
        behaviors += expect(not legacy_cascade_errors(app_style + "\n.user-bubble-extra { max-width: 75%; }", "app.css"), "相似 class 不得误报：user-bubble-extra")
        behaviors += expect(not legacy_cascade_errors(legacy_style + "\n.user-skill-chip-extra { padding: 2px; }", "replica.css"), "相似 class 不得误报：user-skill-chip-extra")
        behaviors += expect(not legacy_cascade_errors(legacy_style + "\n.msg-row-user-extra { margin: 0; }", "replica.css"), "相似 class 不得误报：msg-row-user-extra")

        for mutation, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            behaviors += expect(bool(runtime_errors(row + mutation)), "runtime mutation 未拒绝：" + label)
        behaviors += expect(all(token in skill_chips for token in ("chips: readonly UserMessageSkillChip[];", "onInspectSkill?: (skillId: string) => void;")) and not re.search(r"\b(?:MessageItem|SkillDescriptor|turnSkillIds|skills)\b", skill_chips), "技能标签组件必须只接收父层派生结果")
        skill_group_mutations = (
            (skill_chips.replace(SKILL_GROUP_ROLE, "", 1), "缺少 role", "role=group"),
            (skill_chips.replace(SKILL_GROUP_ROLE, 'role="region"', 1), "错误 role", "role=group"),
            (skill_chips.replace(SKILL_GROUP_LABEL, "", 1), "缺少 aria-label", "动态 aria-label"),
            (skill_chips.replace(SKILL_GROUP_LABEL, 'aria-label="本回合技能"', 1), "静态 aria-label", "动态 aria-label"),
            (skill_chips.replace('type="button"', 'type="submit"', 1), "按钮类型", "技能标签按钮契约"),
            (skill_chips.replace('onClick={() => onInspectSkill(chip.id)}', "", 1), "检查回调", "技能标签按钮契约"),
            (skill_chips.replace("key={chip.id}", "key={chip.name}", 1), "按钮 key", "技能标签按钮契约"),
            (skill_chips.replace("title={`查看技能：${chip.id}`}", "title={chip.id}", 1), "按钮 title", "技能标签按钮契约"),
            (skill_chips.replace(SKILL_CHIP_SPAN, SKILL_CHIP_SPAN.replace("key={chip.id}", "key={chip.name}"), 1), "文本 key", "技能标签文本契约"),
            (skill_chips.replace(SKILL_CHIP_SPAN, '<span className="user-skill-chip">{chip.name}</span>', 1), "文本 title", "技能标签文本契约"),
            (skill_chips.replace("chips.map(chip => onInspectSkill", "chips.map(chip => false", 1), "两态门禁", "两态契约"),
            (skill_chips.replace("if (!chips.length) return null;", "", 1), "空态门禁", "空态门禁"),
        )
        for mutation, label, expected_error in skill_group_mutations:
            errors = skill_group_errors(mutation)
            behaviors += expect(any(expected_error in error for error in errors), "skill group mutation 未拒绝：{}，得到 {}".format(label, errors))
        behaviors += expect(not skill_group_errors(skill_chips + '<div className="user-skill-chips-extra"></div>'), "相似 class 不得误报")
        behaviors += expect(bool(runtime_errors(skill_chips + " fetch(\"x\")")), "技能标签组件 runtime mutation 未拒绝")
        context_badge_mutations = (
            (context_badge.replace("label: string;", "label?: string;", 1), "props label", "props 契约"),
            (context_badge.replace('variant: "excluded" | "replaced";', "variant: string;", 1), "props variant", "props 契约"),
            (context_badge.replace(CONTEXT_BADGE_TAG, '<div className={`context-edit-badge ${variant}`}>{label}</div>', 1), "根节点", "根节点契约"),
            (context_badge.replace(">{label}</span>", ">{variant}</span>", 1), "文本节点", "根节点契约"),
            (context_badge.replace("label: string;", "label: string;\n  item: unknown;", 1), "业务字段", "业务对象"),
            (context_badge + "\nconst value = useState<boolean>(false);", "hooks", "状态 hooks"),
            (context_badge + "\nfetch(\"x\");", "runtime", "危险 runtime"),
        )
        for mutation, label, expected_error in context_badge_mutations:
            errors = context_badge_errors(mutation)
            behaviors += expect(any(expected_error in error for error in errors), "上下文编辑徽标 mutation 未拒绝：{}，得到 {}".format(label, errors))
        require_documented_counts(docs, str(DOCS), SCRIPT, structures, behaviors)
    except (OSError, ValueError) as error:
        print("UserBubble visual 检查失败：" + str(error), file=sys.stderr)
        return 1
    print("UserBubble visual: {} structural checks, {} behavior checks passed".format(structures, behaviors))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
