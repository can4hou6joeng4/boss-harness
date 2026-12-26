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
    "transition-duration: 0.01s",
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


def _rules(css: str) -> list[tuple[str, str]]:
    rules: list[tuple[str, str]] = []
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
                rules.extend(_rules(body))
            else:
                selectors = _split_selectors(prelude)
                if not selectors or any(not selector or scope_pattern.match(selector) is None for selector in selectors):
                    raise ValueError(f"发现未作用域选择器：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                rules.append((prelude, body))
            index = end
            continue
        if char == "}":
            raise ValueError("样式花括号不匹配")
        buffer.append(char)
        index += 1
    if "".join(buffer).strip():
        raise ValueError("样式存在未闭合内容")
    return rules


def _declaration_colors(rules: list[tuple[str, str]]) -> list[str]:
    found: list[str] = []
    for prelude, body in rules:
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


def check_behavior(conversation: str, composer: str, styles: str) -> int:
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
    for value, label in (
        ("#fff", "hex 颜色"),
        ("rgb(0, 0, 0)", "rgb 颜色"),
        ("hsl(0 0% 0%)", "hsl 颜色"),
        ("red", "命名颜色"),
    ):
        if not _declaration_colors([(SCOPE, f"color: {value};")]):
            raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    if not _forbidden_problems("background: URL(https://example.invalid/a.png);"):
        raise ValueError("行为变异未被拒绝：大写 URL")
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
        structure = check_structure(conversation, composer, styles)
        behavior = check_behavior(conversation, composer, styles)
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
