#!/usr/bin/env python3
"""核对输入区底部 dock 提示的 CPUI scoped visual contract。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

DOCS = "docs/TECHNICAL_REFERENCE.md"
CONVERSATION = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
COMPOSER = "apps/desktop/src/renderer/src/shell/Composer.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/composer-dock-notices.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
APP = "apps/desktop/src/renderer/src/styles/app.css"
SCOPE = ".composer-dock-notices-surface"

CONVERSATION_FRAGMENTS = (
    'import "../styles/composer-dock-notices.css";',
    '<div className="thread-composer-inner composer-dock-notices-surface">',
    'ref={archivedNoticeRef} tabIndex={-1} className="composer-notice archived-notice"',
    '<span role="status">{archivedCopy.text}</span>',
    'onRestoreArchived !== undefined && <button ref={restoreButton} type="button" className="archived-notice-action" disabled={restoreBusy}',
    "await onRestoreArchived();",
    "restoreButton.current?.focus();",
    "textareaRef.current?.focus();",
    'approvalSubmission.error && <div className="composer-notice" role="alert">{approvalSubmission.error}</div>',
    'className="message-edit-confirm" role="alert" data-message-edit-confirm',
    "resolveMessageEdit(true)",
    "resolveMessageEdit(false)",
    "disabled={messageEditBusy}",
)

COMPOSER_FRAGMENTS = (
    'skillQueueNotice && <div className="composer-notice"><span role="status">{skillQueueNotice}</span><button type="button" className="composer-menu-retry"',
    '(notice || readingAttachments || submitting) && <div className="composer-notice" role="status">',
    'uncertainQueue && <div className="composer-notice-actions">',
    "onClick={restoreQueueSubmission}",
    "onClick={() => { void checkUncertainQueueSubmission(); }}",
    'currentQueueRestore && <div className="composer-notice" role="alert" data-queue-restore-confirm>',
    "onClick={() => applyQueueRestore(currentQueueRestore.draft, currentQueueRestore)}",
    "setPendingQueueRestore(null); focusInput();",
)

STYLE_FRAGMENTS = (
    SCOPE,
    "var(--cpui-surface)",
    "var(--cpui-border)",
    "var(--cpui-foreground)",
    "var(--cpui-muted)",
    "var(--cpui-warning)",
    "var(--cpui-control-height-sm)",
    "var(--cpui-focus-ring-color)",
    "var(--cpui-motion-fast)",
    f"{SCOPE} > .composer-notice",
    f"{SCOPE} > .archived-notice",
    f"{SCOPE} > .archived-notice > .archived-notice-action",
    f"{SCOPE} > .message-edit-confirm",
    "@media (max-width: 699px)",
    "@media (prefers-reduced-motion: reduce)",
    "transition-duration: 0.01ms",
    "overflow-wrap: anywhere",
    "outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)",
)

FORBIDDEN_PATTERNS = (
    (re.compile(r"!\s*important", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
)
FORBIDDEN_RUNTIME = ("window.boss", "window.require", "ipcRenderer", "fetch(", "dangerouslySetInnerHTML")
COLOR_FUNCTIONS = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
ALLOWED_MEDIA = frozenset((
    "@media (max-width: 699px)",
    "@media (prefers-reduced-motion: reduce)",
))
REDUCED_MEDIA = re.compile(r"^@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)$", re.I)
MOTION_PROPERTY = re.compile(r"^(?:transition|animation)(?:-[a-z-]+)?$", re.I)
EXACT_NEAR_ZERO = re.compile(r"^0\.01ms$", re.I)
ZERO_DURATION = re.compile(r"(?<![\w.-])0+(?:\.0+)?\s*(?:s|ms)\b", re.I)
BARE_ZERO = re.compile(r"(?<![\w.-])0(?![\w.%-])")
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


def read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


CSS_ESCAPE = re.compile(r"\\([0-9a-fA-F]{1,6})\s?|\\(.)", re.S)
NOTICE_CLASS = re.compile(r"\.(?:composer-notice-actions|composer-notice)(?![A-Za-z0-9_-])")
CLASS_ATTRIBUTE = re.compile(r"\[\s*class\s*(?:[*~^$|]?=)\s*(?:\"([^\"]*)\"|'([^']*)'|([^\]]+))\]", re.I)
NOTICE_TOKENS = ("composer-notice", "composer-notice-actions")


def _css_unescape(text: str) -> str:
    def decode(match: re.Match[str]) -> str:
        hex_digits = match.group(1)
        if hex_digits is not None:
            try:
                return chr(int(hex_digits, 16))
            except (ValueError, OverflowError):
                return "\ufffd"
        escaped = match.group(2)
        return "" if escaped == "\n" else escaped

    return CSS_ESCAPE.sub(decode, text)


def _selector_preludes(css: str) -> list[str]:
    preludes: list[str] = []

    def parse(source: str) -> None:
        index = 0
        buffer: list[str] = []
        quote = ""
        while index < len(source):
            char = source[index]
            if quote:
                buffer.append(char)
                if char == "\\" and index + 1 < len(source):
                    buffer.append(source[index + 1])
                    index += 2
                    continue
                if char == quote:
                    quote = ""
                index += 1
                continue
            if char in ("'", '"'):
                quote = char
                buffer.append(char)
                index += 1
                continue
            if char == "{":
                prelude = "".join(buffer).strip()
                buffer = []
                depth = 1
                end = index + 1
                inner_quote = ""
                while end < len(source) and depth:
                    current = source[end]
                    if inner_quote:
                        if current == "\\":
                            end += 2
                            continue
                        if current == inner_quote:
                            inner_quote = ""
                        end += 1
                        continue
                    if current in ("'", '"'):
                        inner_quote = current
                    elif current == "{":
                        depth += 1
                    elif current == "}":
                        depth -= 1
                    end += 1
                body = source[index + 1:end - 1]
                if prelude.startswith("@"):
                    parse(body)
                elif prelude:
                    preludes.append(prelude)
                index = end
                continue
            buffer.append(char)
            index += 1

    parse(css)
    return preludes


def _legacy_composer_notice_problems(replica_css: str) -> list[str]:
    problems: list[str] = []
    for prelude in _selector_preludes(replica_css):
        normalized = _css_unescape(prelude)
        if NOTICE_CLASS.search(normalized):
            problems.append(prelude)
            continue
        for match in CLASS_ATTRIBUTE.finditer(normalized):
            value = next(group for group in match.groups() if group is not None)
            if any(
                re.search(r"(?<![A-Za-z0-9_-])" + re.escape(token) + r"(?![A-Za-z0-9_-])", value)
                for token in NOTICE_TOKENS
            ):
                problems.append(prelude)
                break
    return problems


def _without_ts_comments(source: str) -> str:
    result: list[str] = []
    index = 0
    quote = ""
    while index < len(source):
        char = source[index]
        following = source[index + 1] if index + 1 < len(source) else ""
        if quote:
            result.append(char)
            if char == "\\" and index + 1 < len(source):
                result.append(following)
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in ("'", '"', "`"):
            quote = char
            result.append(char)
            index += 1
            continue
        if char == "/" and following == "/":
            index += 2
            while index < len(source) and source[index] != "\n":
                index += 1
            continue
        if char == "/" and following == "*":
            index += 2
            while index + 1 < len(source) and source[index:index + 2] != "*/":
                index += 1
            index += 2
            continue
        result.append(char)
        index += 1
    return "".join(result)


def _split_selectors(prelude: str) -> list[str]:
    selectors: list[str] = []
    depth = 0
    buffer: list[str] = []
    for char in prelude:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            selectors.append("".join(buffer).strip())
            buffer = []
            continue
        buffer.append(char)
    selectors.append("".join(buffer).strip())
    return selectors


def _normalize_media(prelude: str) -> str:
    return re.sub(r"\s+", " ", prelude.strip())


def _rules(css: str, contexts: tuple[str, ...] = ()) -> list[tuple[str, str, tuple[str, ...]]]:
    rules: list[tuple[str, str, tuple[str, ...]]] = []
    index = 0
    buffer: list[str] = []
    scope_pattern = re.compile(rf"^{re.escape(SCOPE)}(?=$|[\s.:#>+~])")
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
                raise ValueError("样式花括号不匹配")
            body = css[index + 1:end - 1]
            if prelude.startswith("@"):
                at_name = prelude.split(None, 1)[0].lower()
                if at_name != "@media":
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                normalized = _normalize_media(prelude)
                if normalized not in ALLOWED_MEDIA:
                    raise ValueError(f"发现不允许的媒体查询：{prelude}")
                if contexts:
                    raise ValueError(f"不允许嵌套媒体查询：{prelude}")
                rules.extend(_rules(body, contexts + (normalized,)))
            else:
                selectors = _split_selectors(prelude)
                if not selectors or any(not selector or scope_pattern.match(selector) is None for selector in selectors):
                    raise ValueError(f"发现未作用域选择器：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                rules.append((prelude, body, contexts))
            index = end
            continue
        if char == "}":
            raise ValueError("样式花括号不匹配")
        buffer.append(char)
        index += 1
    if "".join(buffer).strip():
        raise ValueError("样式存在未闭合内容")
    return rules


def _declaration_colors(rules: list[tuple[str, str, tuple[str, ...]]]) -> list[str]:
    found: list[str] = []
    for prelude, body, _ in rules:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            if HEX_COLOR.search(value) or COLOR_FUNCTIONS.search(value):
                found.append(f"{prelude} 使用了硬编码颜色")
                break
            words = {word.lower() for word in re.findall(r"[A-Za-z-]+", value)}
            if words & NAMED_COLORS:
                found.append(f"{prelude} 使用了硬编码颜色")
                break
    return found


def _forbidden_problems(text: str) -> list[str]:
    return [message for pattern, message in FORBIDDEN_PATTERNS if pattern.search(text)]


def _runtime_problems(text: str) -> list[str]:
    return [fragment for fragment in FORBIDDEN_RUNTIME if fragment in text]


def _motion_declarations(body: str) -> list[tuple[str, str]]:
    declarations: list[tuple[str, str]] = []
    for declaration in body.split(";"):
        if ":" not in declaration:
            continue
        prop, value = declaration.split(":", 1)
        prop = prop.strip()
        if MOTION_PROPERTY.match(prop):
            declarations.append((prop, value.strip()))
    return declarations


def _strip_functions(value: str) -> str:
    result: list[str] = []
    depth = 0
    for char in value:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            result.append(char)
    return "".join(result)


def _base_motion_invalid(value: str) -> bool:
    stripped = _strip_functions(value)
    if re.search(r"\bnone\b", stripped, re.I):
        return True
    return bool(ZERO_DURATION.search(stripped) or BARE_ZERO.search(stripped))


def _motion_kind(prop: str) -> str | None:
    lower = prop.lower()
    if lower.startswith("transition"):
        return "transition"
    if lower.startswith("animation"):
        return "animation"
    return None


def _motion_problems(rules: list[tuple[str, str, tuple[str, ...]]]) -> list[str]:
    reduced_after: dict[tuple[str, str], int] = {}
    base_last: dict[tuple[str, str], int] = {}
    has_reduced_rule = False
    problems: list[str] = []
    for index, (prelude, body, contexts) in enumerate(rules):
        selectors = [selector for selector in _split_selectors(prelude) if selector]
        motion = _motion_declarations(body)
        reduced = any(REDUCED_MEDIA.match(context) for context in contexts)
        if reduced:
            has_reduced_rule = True
            allowed_kinds: list[str] = []
            valid = True
            for prop, value in motion:
                lower = prop.lower()
                normalized_value = re.sub(r"\s+", "", value)
                if lower in ("transition-duration", "animation-duration") and EXACT_NEAR_ZERO.match(normalized_value):
                    allowed_kinds.append(lower.split("-", 1)[0])
                else:
                    valid = False
            if not allowed_kinds:
                problems.append(
                    f"{prelude} 的 reduced-motion 规则缺少精确的 transition-duration / animation-duration: 0.01ms"
                )
            if not valid:
                problems.append(f"{prelude} 的 reduced-motion 规则包含未允许的动效声明")
            if valid and allowed_kinds:
                for kind in allowed_kinds:
                    for selector in selectors:
                        reduced_after[(selector, kind)] = max(
                            reduced_after.get((selector, kind), -1), index
                        )
            continue
        if not motion:
            continue
        if any(_base_motion_invalid(value) for _, value in motion):
            problems.append(f"{prelude} 使用无效的动效时长或 none")
        kinds = {kind for prop, _ in motion if (kind := _motion_kind(prop)) is not None}
        for kind in kinds:
            for selector in selectors:
                base_last[(selector, kind)] = index
    if not has_reduced_rule:
        problems.append("缺少 prefers-reduced-motion: reduce 媒体查询及作用域规则")
    for (selector, kind), base_index in sorted(base_last.items()):
        reduced_index = reduced_after.get((selector, kind), -1)
        if reduced_index < 0:
            problems.append(f"动效规则未在 reduced-motion 下覆盖：{selector}（{kind}）")
        elif reduced_index <= base_index:
            problems.append(f"reduced-motion 覆盖必须出现在基础动效之后：{selector}（{kind}）")
    return problems


def _expect_count(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def _assert_rules_rejected(css: str, label: str) -> None:
    try:
        _rules(_without_comments(css))
    except ValueError:
        return
    raise ValueError(f"行为变异未被拒绝：{label}")


def check_structure(conversation: str, composer: str, styles: str) -> int:
    missing = [fragment for fragment in CONVERSATION_FRAGMENTS if fragment not in conversation]
    missing.extend(fragment for fragment in COMPOSER_FRAGMENTS if fragment not in composer)
    missing.extend(fragment for fragment in STYLE_FRAGMENTS if fragment not in styles)
    if missing:
        raise ValueError("缺少视觉契约：" + "、".join(missing))
    return len(CONVERSATION_FRAGMENTS) + len(COMPOSER_FRAGMENTS) + len(STYLE_FRAGMENTS)


def check_behavior(conversation: str, composer: str, styles: str, replica: str, app: str) -> int:
    passed = 0
    checks = (
        (conversation.count('<div className="thread-composer-inner composer-dock-notices-surface">') == 1,
         "会话区 dock 提示作用域必须唯一"),
        ("composer-dock-notices-surface" not in composer,
         "Composer 内部不得复用 dock 提示作用域"),
        (conversation.count("data-message-edit-confirm") == 1,
         "消息编辑确认标记必须唯一"),
        (composer.count("data-queue-restore-confirm") == 1,
         "队列恢复确认标记必须唯一"),
        ('className="composer-notice archived-notice" role="status"' not in conversation
         and '<span role="status">{archivedCopy.text}</span>' in conversation,
         "归档提示必须只让提示文字进入 live region"),
        ('className="composer-notice" role="status">{skillQueueNotice}' not in composer
         and '<span role="status">{skillQueueNotice}</span>' in composer,
         "技能队列提示必须只让提示文字进入 live region"),
        ("restoreButton.current?.focus();" in conversation
         and "textareaRef.current?.focus();" in conversation,
         "归档提示的焦点回执缺失"),
        ("resolveMessageEdit(true)" in conversation
         and "resolveMessageEdit(false)" in conversation,
         "消息编辑确认回调缺失"),
        ('<button type="button" disabled={messageEditBusy} onClick={() => resolveMessageEdit(true)}>替换</button>' in conversation
         and '<button type="button" onClick={() => resolveMessageEdit(false)}>取消</button>' in conversation
         and conversation.count("disabled={messageEditBusy}") == 1,
         "消息编辑确认只能禁用替换，取消必须始终可用"),
        ("onClick={restoreQueueSubmission}" in composer
         and "checkUncertainQueueSubmission()" in composer
         and "applyQueueRestore(currentQueueRestore.draft, currentQueueRestore)" in composer
         and "setPendingQueueRestore(null); focusInput();" in composer,
         "队列恢复与核对回调缺失"),
        (not _runtime_problems(conversation + composer), "组件新增运行时能力或危险 DOM"),
    )
    for condition, message in checks:
        passed += _expect_count(condition, message)

    cleaned = _without_comments(styles)
    rules = _rules(cleaned)
    passed += _expect_count(len(rules) >= 14, f"作用域规则不足：实际 {len(rules)}，至少需要 14")
    passed += _expect_count(
        len(re.findall(r"var\(--cpui-", cleaned)) >= 25,
        "样式必须使用完整的 CPUI 语义令牌",
    )
    passed += _expect_count(not _forbidden_problems(cleaned), "样式包含禁止的外部资源或 important")
    passed += _expect_count(not re.search(r"transition\s*:\s*none", cleaned, re.I),
                            "减少动效应使用有效时长令牌，不应写无效的 transition: none")
    motion = _motion_problems(rules)
    passed += _expect_count(not motion, "、".join(motion) or "动效规则未完整限定 reduced-motion")
    colors = _declaration_colors(rules)
    passed += _expect_count(not colors, "、".join(colors) or "样式硬编码颜色")
    passed += _expect_count(not _runtime_problems(styles), "视觉样式包含禁止的运行时能力")

    _assert_rules_rejected(f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号选择器绕过作用域")
    passed += 1
    _assert_rules_rejected(
        "@media (max-width: 699px) { body { color: var(--cpui-muted); } }",
        "单行 at-rule 绕过作用域",
    )
    passed += 1
    _assert_rules_rejected(
        "@media (min-width: 1px) { .composer-dock-notices-surface > .composer-notice { color: var(--cpui-muted); } }",
        "媒体条件越界",
    )
    passed += 1
    _assert_rules_rejected(
        "@media (max-width: 699px) { @media (prefers-reduced-motion: reduce) { "
        ".composer-dock-notices-surface > .composer-notice { transition-duration: 0.01ms; } } }",
        "嵌套媒体查询",
    )
    passed += 1
    _assert_rules_rejected(
        "@supports (display: grid) { .composer-dock-notices-surface > .composer-notice { color: var(--cpui-muted); } }",
        "非媒体 at-rule",
    )
    passed += 1
    for value, label in (
        ("#fff", "hex 颜色"),
        ("rgb(0, 0, 0)", "rgb 颜色"),
        ("hsl(0 0% 0%)", "hsl 颜色"),
        ("red", "命名颜色"),
    ):
        if not _declaration_colors([(SCOPE, f"color: {value};", ())]):
            raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    if not _forbidden_problems("background: URL(https://example.invalid/a.png);"):
        raise ValueError("行为变异未被拒绝：大写 URL")
    passed += 1
    motion_base = f"{SCOPE} > .composer-notice {{ transition: color var(--cpui-motion-fast); }}"
    motion_reduced = (
        "@media (prefers-reduced-motion: reduce) { "
        f"{SCOPE} > .composer-notice {{ transition-duration: 0.01ms; }} }}"
    )
    if _motion_problems(_rules(_without_comments(motion_base + "\n" + motion_reduced))):
        raise ValueError("mutation baseline 必须是合法动效样式")
    passed += 1
    for value in ("0.01s", "0.1s", "1s", "0", "none"):
        bad_reduced = (
            "@media (prefers-reduced-motion: reduce) { "
            f"{SCOPE} > .composer-notice {{ transition-duration: {value}; }} }}"
        )
        if not _motion_problems(_rules(_without_comments(motion_base + "\n" + bad_reduced))):
            raise ValueError(f"行为变异未被拒绝：reduced-motion 时长 {value}")
        passed += 1
    shorthand_reduced = (
        "@media (prefers-reduced-motion: reduce) { "
        f"{SCOPE} > .composer-notice {{ transition: color 0.01ms; }} }}"
    )
    if not _motion_problems(_rules(_without_comments(motion_base + "\n" + shorthand_reduced))):
        raise ValueError("行为变异未被拒绝：reduced-motion 简写动效")
    passed += 1
    uncovered_base = f"{SCOPE} > .composer-notice {{ transition: color 1s; }}"
    if not _motion_problems(_rules(_without_comments(uncovered_base))):
        raise ValueError("行为变异未被拒绝：基础动效缺少 reduced-motion 覆盖")
    passed += 1
    mismatched_reduced = (
        "@media (prefers-reduced-motion: reduce) { "
        f"{SCOPE} > .message-edit-confirm {{ transition-duration: 0.01ms; }} }}"
    )
    if not _motion_problems(_rules(_without_comments(uncovered_base + "\n" + mismatched_reduced))):
        raise ValueError("行为变异未被拒绝：reduced-motion 选择器不匹配")
    passed += 1
    if not _motion_problems(_rules(_without_comments(motion_reduced + "\n" + motion_base))):
        raise ValueError("行为变异未被拒绝：reduced-motion 覆盖出现在基础动效之前")
    passed += 1
    animation_base = f"{SCOPE} > .composer-notice {{ animation: fade 1s; }}"
    animation_transition_reduced = (
        "@media (prefers-reduced-motion: reduce) { "
        f"{SCOPE} > .composer-notice {{ transition-duration: 0.01ms; }} }}"
    )
    if not _motion_problems(
        _rules(_without_comments(animation_base + "\n" + animation_transition_reduced))
    ):
        raise ValueError("行为变异未被拒绝：animation 仅靠 transition-duration 覆盖")
    passed += 1
    animation_reduced = (
        "@media (prefers-reduced-motion: reduce) { "
        f"{SCOPE} > .composer-notice {{ animation-duration: 0.01ms; }} }}"
    )
    if _motion_problems(_rules(_without_comments(animation_base + "\n" + animation_reduced))):
        raise ValueError("合法 animation reduced-motion 覆盖被误拒")
    passed += 1
    for declaration, label in (
        ("animation-duration: 0.1s;", "reduced animation 错误时长"),
        ("animation: fade 0.01ms;", "reduced animation 简写"),
        ("animation-iteration-count: 1;", "reduced animation 其它属性"),
        ("transition-delay: 0.01ms;", "reduced transition 其它属性"),
    ):
        bad_reduced = (
            "@media (prefers-reduced-motion: reduce) { "
            f"{SCOPE} > .composer-notice {{ {declaration} }} }}"
        )
        if not _motion_problems(_rules(_without_comments(motion_base + "\n" + bad_reduced))):
            raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    if _legacy_composer_notice_problems(_without_comments(replica)):
        raise ValueError("replica.css 仍保留 Composer notice 旧级联")
    passed += 1
    if _legacy_composer_notice_problems(_without_comments(app)):
        raise ValueError("app.css 仍保留 Composer notice 旧级联")
    passed += 1
    if _legacy_composer_notice_problems(_without_comments("/* .composer-notice {} */")):
        raise ValueError("replica.css 注释被误判为旧级联")
    passed += 1
    if _legacy_composer_notice_problems(
        _without_comments(".composer-notice-supplement { color: var(--cpui-muted); }")
    ):
        raise ValueError("相近类名被误判为旧级联")
    passed += 1
    for legacy_css, label in (
        (".composer-surface .composer-notice { margin: 7px 5px 0; }", "基础 notice 旧选择器"),
        (".composer-surface .composer-notice-actions button { color: var(--text-main); }", "notice actions 旧选择器"),
        ('[class~="composer-notice"] { display: flex; }', "属性选择器回流旧级联"),
        (".composer-surface .composer-not\\69 ce { color: var(--text-main); }", "CSS 转义绕过"),
        ("@media (max-width: 640px) { .composer-notice { margin: 0; } }", "媒体查询内旧级联"),
        ("div.composer-notice { margin: 0; }", "类型选择器前缀"),
        (".is-compact.composer-notice { margin: 0; }", "复合类选择器前缀"),
        ("div.composer-notice-actions button { color: var(--text-main); }", "notice actions 类型前缀"),
        (".composer\\-notice { margin: 0; }", "非十六进制 CSS 转义"),
    ):
        if not _legacy_composer_notice_problems(_without_comments(legacy_css)):
            raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    for legacy_css, label in (
        (app + "\ndiv.composer-notice { margin: 0; }", "app.css 基础 notice 旧级联"),
        (app + "\n.is-compact.composer-notice-actions { margin: 0; }", "app.css 复合类 notice-actions 旧级联"),
        (app + "\n.composer\\-notice { margin: 0; }", "app.css 非十六进制转义旧级联"),
    ):
        if not _legacy_composer_notice_problems(_without_comments(legacy_css)):
            raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    return passed


def check_documentation(structure: int, behavior: int) -> None:
    docs = read(DOCS)
    if "`check_composer_dock_notices_visual.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_composer_dock_notices_visual.py")
    require_documented_counts(docs, DOCS, "check_composer_dock_notices_visual.py", structure, behavior)


def main() -> int:
    try:
        conversation = _without_ts_comments(read(CONVERSATION))
        composer = _without_ts_comments(read(COMPOSER))
        styles = read(STYLE)
        replica = read(REPLICA)
        app = read(APP)
        structure = check_structure(conversation, composer, styles)
        behavior = check_behavior(conversation, composer, styles, replica, app)
        check_documentation(structure, behavior)
    except (OSError, ValueError) as error:
        print(f"Composer dock notices visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(
        f"Composer dock notices visual: {structure} structural checks, "
        f"{behavior} behavior checks passed"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
