#!/usr/bin/env python3
"""核对搜索弹窗 CPUI scoped 视觉切片与既有搜索行为边界。"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402
from legacy_cascade import parse_rules as parse_legacy_rules, selector_mentions_class  # noqa: E402

SCRIPT = "check_search_dialog_visual.py"
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/SearchDialog.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/search-dialog.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
GUIDE = ROOT / "docs/DESKTOP_GUIDE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"

SURFACE = ".search-dialog-surface"
ROOT_SELECTOR = SURFACE + ".surface-dialog.search-dialog"
MEDIA_699 = "@media (max-width: 699px)"
MEDIA_640 = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
IMPORT = 'import "../styles/search-dialog.css";'
ROOT_JSX = '<ModalSurface title="搜索聊天" onClose={onClose} className="search-dialog search-dialog-surface">'

BASE_SELECTORS = frozenset((
    ROOT_SELECTOR,
    SURFACE + " > .surface-heading",
    SURFACE + " > .surface-heading h2",
    SURFACE + " > .surface-heading > button",
    SURFACE + " > .surface-heading > button:hover",
    SURFACE + " > .surface-heading > button:focus-visible",
    SURFACE + " .search-field",
    SURFACE + " .search-field > svg",
    SURFACE + " .search-field:focus-within",
    SURFACE + " .search-field input",
    SURFACE + " .search-clear",
    SURFACE + " .search-clear:hover",
    SURFACE + " .search-clear:focus-visible",
    SURFACE + " .search-recent-chip:focus-visible",
    SURFACE + " .search-recent-remove:focus-visible",
    SURFACE + " .search-recent-clear:focus-visible",
    SURFACE + " .search-recent-undo-action:focus-visible",
    SURFACE + " .search-archived-toggle input:focus-visible",
    SURFACE + " .search-results",
    SURFACE + " .search-results > p",
    SURFACE + " .search-archived-hint",
    SURFACE + " .search-recent",
    SURFACE + " .search-recent-label",
    SURFACE + " .search-recent-item",
    SURFACE + " .search-recent-item:hover",
    SURFACE + " .search-recent-item:focus-within",
    SURFACE + " .search-recent-chip",
    SURFACE + " .search-recent-chip:hover",
    SURFACE + " .search-recent-remove",
    SURFACE + " .search-recent-remove:hover",
    SURFACE + " .search-recent-clear",
    SURFACE + " .search-recent-clear:hover",
    SURFACE + " .search-recent-undo",
    SURFACE + " .search-recent-undo-action",
    SURFACE + " .search-recent-undo-action:hover",
    SURFACE + " .search-message-heading",
    SURFACE + " .search-result",
    SURFACE + " .search-result:hover",
    SURFACE + " .search-result.highlighted",
    SURFACE + " .search-result:focus-visible",
    SURFACE + " .search-result > svg",
    SURFACE + " .search-result.highlighted > svg",
    SURFACE + " .search-result:focus-visible > svg",
    SURFACE + " .search-result > span",
    SURFACE + " .search-result strong",
    SURFACE + " .search-result small",
    SURFACE + " .search-message-hit small",
    SURFACE + " .search-message-hit:hover",
    SURFACE + " .search-branch-badge",
    SURFACE + " .search-truncated",
    SURFACE + " .search-empty",
    SURFACE + " .search-empty > svg",
    SURFACE + " .search-empty strong",
    SURFACE + " .search-footer",
    SURFACE + " .search-footer > span",
    SURFACE + " .search-footer kbd",
    SURFACE + " .search-archived-toggle",
    SURFACE + " .search-archived-toggle input",
))
LEGACY_CLASSES = frozenset((
    "search-dialog", "search-field", "search-clear", "search-results", "search-result",
    "search-recent", "search-recent-label", "search-recent-item", "search-recent-chip",
    "search-recent-remove", "search-recent-clear", "search-recent-undo",
    "search-recent-undo-action", "search-message-heading", "search-archived-toggle",
    "search-truncated", "search-message-hit", "search-footer", "search-empty",
    "search-branch-badge",
))
PRESERVED_SHARED_SELECTOR = ".search-match"
REQUIRED_DECLARATIONS = {
    (None, SURFACE + " .search-message-hit:hover"): (
        ("background", "color-mix(in srgb, var(--cpui-foreground) 7%, transparent)"),
        ("color", "var(--cpui-foreground)"),
    ),
}
NARROW_699 = frozenset((
    ROOT_SELECTOR,
    SURFACE + " > .surface-heading",
    SURFACE + " .search-field",
    SURFACE + " .search-footer",
))
COMPACT_640 = frozenset((
    ROOT_SELECTOR,
    SURFACE + " > .surface-heading",
    SURFACE + " .search-field",
    SURFACE + " .search-results",
    SURFACE + " .search-result",
    SURFACE + " .search-empty",
    SURFACE + " .search-footer",
))
REDUCED_SELECTORS = frozenset((
    SURFACE + " > .surface-heading > button",
    SURFACE + " .search-field",
    SURFACE + " .search-clear",
    SURFACE + " .search-result",
    SURFACE + " .search-recent-item",
))
ALLOWED = {
    None: BASE_SELECTORS,
    MEDIA_699: NARROW_699,
    MEDIA_640: COMPACT_640,
    REDUCED: REDUCED_SELECTORS,
}
ALLOWED_VARS = frozenset((
    "--radius-xs", "--radius-sm", "--radius-md", "--radius-lg",
    "--radius-xl", "--radius-full", "--font-mono",
))
REQUIRED_TOKENS = (
    "--cpui-background", "--cpui-surface", "--cpui-foreground",
    "--cpui-muted", "--cpui-border", "--cpui-ring", "--cpui-warning",
    "--cpui-space-1", "--cpui-space-2", "--cpui-space-3",
    "--cpui-space-4", "--cpui-space-5", "--cpui-space-6",
    "--cpui-control-height-sm", "--cpui-control-height-md",
    "--cpui-focus-ring-width", "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset", "--cpui-motion-fast",
)
COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
ZERO_TIME = re.compile(r"(?:^|[\s,(])[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", re.I)
NAMED_COLORS = frozenset("""aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen""".split())

COMPONENT_GROUPS = (
    ("状态与检索", (
        "const [query, setQuery] = useState(",
        "const [selectedKey, setSelectedKey] = useState<string | null>(null);",
        "const [hitBatch, setHitBatch] = useState<ThreadSearchBatch | null>(null);",
        "const [messageState, setMessageState] = useState<MessageSearchState>(\"idle\");",
        "const [settled, setSettled] = useState<MessageSearchSettlement | null>(null);",
        "const options = buildSearchOptions(rows, hits, rowsById);",
    )),
    ("能力门禁与归档", (
        "const includeArchivedScope = effectiveIncludeArchived(searchArchived, includeArchived);",
        "const archivedHint = searchArchived && query.trim() ? hiddenArchivedHint(hiddenArchivedCount) : null;",
        "const rows = sessionRows(folders, query, { includeArchived: includeArchivedScope });",
        "const availableThreadIds = new Set(allRows.map(row => row.session.id));",
        "visibleThreadSearchHits(hitBatch, query, includeArchivedScope, availableThreadIds)",
        "liveMessageSearchState(messageState, query, includeArchivedScope, settled, searchMessages)",
        "const archivedEmpty = emptyVisible && hiddenArchivedCount > 0 && (!query.trim() || !searchArchived);",
        "{searchArchived && <label className=\"search-archived-toggle\"",
        "onChange={event => updateIncludeArchived(event.target.checked)}",
    )),
    ("消息搜索防抖与取消", (
        "const needle = query.trim();",
        "if (!searchMessages || codePointLength(needle) < MESSAGE_SEARCH_MIN_LENGTH) {",
        "if (codePointLength(needle) > MESSAGE_SEARCH_MAX_LENGTH) {",
        "let cancelled = false;",
        "const timer = window.setTimeout(() => {",
        "void searchThreadMessages(needle, MESSAGE_SEARCH_LIMIT, includeArchivedScope).then(result => {",
        "if (cancelled) return;",
        "const parsed = threadSearchResultOf(result);",
        "setHitBatch({ query: needle, includeArchived: includeArchivedScope, matches: parsed.matches, truncated: parsed.truncated });",
        "setSettled({ query: needle, includeArchived: includeArchivedScope });",
        "}, 250);",
        "return () => { cancelled = true; window.clearTimeout(timer); };",
        "}, [query, searchMessages, includeArchivedScope]);",
    )),
    ("最近搜索与焦点", (
        "const [recent, setRecent] = useState<string[]>(readRecentSearches);",
        "const [recentUndo, setRecentUndo] = useState<{ terms: string[]; message: string; focusIndex: number } | null>(null);",
        "const pendingRecentFocus = useRef<number | null>(null);",
        "const buttons = recentRef.current?.querySelectorAll<HTMLButtonElement>(\".search-recent-remove\");",
        "const target = buttons?.length ? buttons[Math.min(index, buttons.length - 1)] : null;",
        "if (target) target.focus(); else inputRef.current?.focus();",
        "pendingRecentFocus.current = recentUndo.focusIndex;",
        "setRecent(restoreRecentSearches(recentUndo.terms));",
        "if (codePointLength(query.trim()) >= RECENT_SEARCH_MIN_LENGTH) setRecent(rememberRecentSearch(query));",
        "className=\"search-recent-undo-action\" onClick={undoRecentChange}>撤销</button>",
    )),
    ("结果选中与定位", (
        "const selected = Math.max(0, options.findIndex(option => option.key === selectedKey));",
        "resultsRef.current?.querySelector<HTMLElement>('[aria-selected=\"true\"]')?.scrollIntoView({ block: \"nearest\" });",
        "if (option.kind === \"session\") { onSelect(option.row.session); onClose(); return; }",
        "const focus = searchHitFocus(option.hit, query);",
        "onOpenMessage(option.row.session, focus.itemId, focus.revealToolBlock, focus.query, option.hit.onBranch === false);",
        "} else { onSelect(option.row.session); onClose(); }",
        "role: \"option\" as const, tabIndex: -1, id: `${listId}-${current}`, \"aria-selected\": current === selected,",
        "if (event.pointerType === \"mouse\" && (event.movementX || event.movementY)) setSelectedKey(option.key);",
        "onClick: () => openOption(option),",
    )),
    ("ARIA 与键盘", (
        "role=\"combobox\" aria-label=\"搜索聊天和项目\" aria-autocomplete=\"list\" aria-expanded=\"true\" aria-controls={listId}",
        "aria-activedescendant={options.length ? `${listId}-${selected}` : undefined}",
        "aria-describedby={archivedHint ? `${statusId} ${hintId}` : archivedEmpty ? `${statusId} ${emptyId}` : statusId}",
        "className=\"search-recent\" role=\"group\" aria-label=\"最近搜索\" ref={recentRef}",
        "aria-label={`从最近搜索中移除「${term}」`}",
        "aria-label=\"清除最近搜索\"",
        "aria-label=\"清除搜索\"",
        "role=\"listbox\" aria-label=\"聊天与消息搜索结果\"",
        "<p id={statusId} role=\"status\">{status}</p>",
        "className=\"search-archived-hint\" id={hintId} role=\"status\">{archivedHint}</span>",
        "className=\"search-empty\" id={emptyId} role={archivedEmpty ? \"status\" : undefined}",
        "if (event.nativeEvent.isComposing || event.keyCode === 229 || event.metaKey || event.ctrlKey || event.altKey) return;",
        "if (event.key === \"ArrowDown\") { event.preventDefault(); move(1); }",
        "if (event.key === \"ArrowUp\") { event.preventDefault(); move(-1); }",
        "if (event.key === \"Enter\" && options[selected]) { event.preventDefault(); event.stopPropagation(); openOption(options[selected]); }",
    )),
    ("展示与视觉标记", (
        "formatRelativeTime(row.session.updatedAt, now)",
        "className=\"search-message-heading\" role=\"presentation\"",
        "className=\"search-truncated\"",
        "className=\"search-branch-badge\"",
        "className=\"search-footer\"",
        "className=\"search-field\"",
        "className=\"search-results\" ref={resultsRef}",
        'className: `search-result${current === selected ? " highlighted" : ""}${option.kind === "message" ? " search-message-hit" : ""}`,',
    )),
)

DANGEROUS_WHOLE = (
    (r"\bdangerouslySetInnerHTML\b", "危险 HTML"),
    (r"\binnerHTML\b|\bouterHTML\b|\binsertAdjacentHTML\b", "危险 DOM 写入"),
    (r"\bfetch\s*\(", "网络请求"),
    (r"\bipcRenderer\b|\bwindow\.boss\b|\bwindow\.require\b", "直接 IPC"),
    (r"\b(?:localStorage|sessionStorage)\b|\bdocument\.cookie\b", "直接存储"),
    (r"\bWebSocket\b|\bEventSource\b", "网络连接"),
    (r"\b(?:eval|Function)\s*\(", "动态代码"),
    (r"\bimport\s*\(", "动态 import"),
)
RENDER_FORBIDDEN = DANGEROUS_WHOLE + (
    (r"\b(?:setTimeout|setInterval|requestAnimationFrame|queueMicrotask)\s*\(", "定时器"),
    (r"\bpostMessage\s*\(", "跨窗口消息"),
    (r"\bwindow\.open\s*\(", "打开窗口"),
    (r"\bnavigator\.clipboard\b", "剪贴板"),
    (r"\bdocument\.(?:querySelector|querySelectorAll|getElementById|createElement|addEventListener)\s*\(", "直接 DOM"),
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
    result: list[str] = []
    buffer: list[str] = []
    paren = bracket = 0
    quote: str | None = None
    escaped = False
    for char in prelude:
        if quote is not None:
            buffer.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
            buffer.append(char)
            continue
        if char == "\\":
            raise ValueError("禁止 CSS 转义")
        if char == "(":
            paren += 1
        elif char == ")":
            paren -= 1
            if paren < 0:
                raise ValueError("selector 括号不匹配")
        elif char == "[":
            bracket += 1
        elif char == "]":
            bracket -= 1
            if bracket < 0:
                raise ValueError("selector 方括号不匹配")
        if char == "," and paren == 0 and bracket == 0:
            item = " ".join("".join(buffer).split())
            if item:
                result.append(item)
            buffer = []
        else:
            buffer.append(char)
    if quote is not None or paren != 0 or bracket != 0:
        raise ValueError("selector 引号或括号不匹配")
    item = " ".join("".join(buffer).split())
    if item:
        result.append(item)
    return result


def matching_brace(text: str, opening: int) -> int:
    depth = 1
    quote: str | None = None
    escaped = False
    for index in range(opening + 1, len(text)):
        char = text[index]
        if quote is not None:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def normalize_media(prelude: str) -> str:
    text = " ".join(prelude.split())
    text = re.sub(r"\(\s*", "(", text)
    text = re.sub(r"\s*\)", ")", text)
    return re.sub(r"\s*:\s*", ": ", text)


def parse_rules(cleaned: str) -> list[tuple[str | None, list[str], str]]:
    rules: list[tuple[str | None, list[str], str]] = []
    seen_media: set[str] = set()
    seen_selectors: set[tuple[str | None, str]] = set()

    def walk(start: int, end: int, context: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening)
            if closing < 0 or closing > end:
                raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if not prelude:
                raise ValueError("缺少 selector 或 at-rule")
            if prelude.startswith("@"):
                if context is not None:
                    raise ValueError("禁止嵌套 at-rule：" + prelude)
                media = normalize_media(prelude)
                if media not in ALLOWED or media is None:
                    raise ValueError("不允许的 at-rule：" + prelude)
                if media in seen_media:
                    raise ValueError("重复媒体区块：" + media)
                seen_media.add(media)
                walk(opening + 1, closing, media)
            else:
                if "{" in body or "}" in body:
                    raise ValueError("禁止嵌套 CSS 规则：" + prelude)
                selectors = split_selectors(prelude)
                if not selectors:
                    raise ValueError("缺少 selector")
                allowed = ALLOWED.get(context, frozenset())
                for selector in selectors:
                    if "*" in selector:
                        raise ValueError("禁止通配 selector")
                    if "::" in selector:
                        raise ValueError("禁止伪元素 selector")
                    if selector not in allowed:
                        raise ValueError("越界或未登记 selector：" + selector)
                    key = (context, selector)
                    if key in seen_selectors:
                        raise ValueError("重复 selector：" + selector)
                    seen_selectors.add(key)
                rules.append((context, selectors, body))
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return rules


def named_color_hits(value: str) -> set[str]:
    words = {word.lower() for word in re.findall(r"[A-Za-z]+", value)}
    return words & NAMED_COLORS


def style_diagnostics(css: str) -> list[str]:
    cleaned = strip_comments(css)
    problems: list[str] = []
    if re.search(r"@import\b|@font-face\b|\burl\s*\(", cleaned, re.I):
        problems.append("external resource: URL and imports are forbidden")
    if re.search(r"!\s*important\b", cleaned, re.I):
        problems.append("important: declarations are forbidden")
    if re.search(r"(?:^|[{;]\s*)content\s*:|\battr\s*\(", cleaned, re.I):
        problems.append("content: pseudo content and attr are forbidden")
    if "\\" in cleaned:
        problems.append("escape: CSS escapes are forbidden")
    if ".search-match" in cleaned:
        problems.append("highlight: search-dialog.css 不得重定义共享 .search-match")
    try:
        rules = parse_rules(cleaned)
    except ValueError as error:
        return problems + ["CSS scope: " + str(error)]
    if not rules:
        problems.append("CSS scope: 缺少样式规则")
    for _context, selectors, _body in rules:
        for selector in selectors:
            if ".search-match" in selector:
                problems.append("highlight: search-dialog.css 不得重定义共享 .search-match")
    motions: dict[tuple[str, str], int] = {}
    overrides: dict[tuple[str, str], int] = {}
    has_reduced = False
    for ordinal, (context, selectors, body) in enumerate(rules):
        if context == REDUCED:
            has_reduced = True
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            prop, value = declaration.split(":", 1)
            prop = prop.strip().lower()
            value = value.strip()
            if not prop:
                continue
            if prop.startswith("--") and not prop.startswith("--cpui-") and prop not in ALLOWED_VARS:
                problems.append("variable: 未登记自定义属性 " + prop)
            for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", value):
                if not variable.startswith("--cpui-") and variable not in ALLOWED_VARS:
                    problems.append("variable: 未登记变量 " + variable)
            if COLOR.search(value) or named_color_hits(value):
                problems.append("color: 硬编码颜色 " + value)
            if re.search(r"\bdisplay\s*:\s*none\b|\bvisibility\s*:\s*hidden\b", declaration, re.I):
                problems.append("state: 不得隐藏必要搜索状态")
            if context == REDUCED:
                if prop not in ("transition-duration", "animation-duration") or value != "0.01ms":
                    problems.append("motion: reduced-motion 只允许精确 0.01ms 时长")
                else:
                    kind = prop.split("-", 1)[0]
                    for selector in selectors:
                        overrides[(selector, kind)] = ordinal
                continue
            if prop.startswith("transition") or prop.startswith("animation"):
                kind = prop.split("-", 1)[0]
                if context in (MEDIA_699, MEDIA_640):
                    problems.append("motion: 窄窗不得声明动效")
                    continue
                if re.search(r"\bnone\b", value, re.I):
                    problems.append("motion: none 动效被禁止")
                if ZERO_TIME.search(value):
                    problems.append("motion: 零时长动效被禁止")
                if "0.01ms" in value:
                    problems.append("motion: 0.01ms 仅用于 reduced-motion 覆盖")
                for selector in selectors:
                    motions[(selector, kind)] = ordinal
    for (selector, kind), base_ordinal in motions.items():
        key = (selector, kind)
        if key not in overrides:
            problems.append("motion: 缺少 reduced-motion 覆盖 " + selector)
        elif overrides[key] <= base_ordinal:
            problems.append("motion: reduced-motion 覆盖必须在基础动效之后 " + selector)
    for key in overrides:
        if key not in motions:
            problems.append("motion: reduced-motion 覆盖了无基础动效的 selector " + key[0])
    if not has_reduced:
        problems.append("motion: 缺少 prefers-reduced-motion 块")
    if not re.search(r"transition-duration\s*:\s*0\.01ms\b", cleaned):
        problems.append("motion: 缺少 0.01ms")
    present: dict[str | None, set[str]] = defaultdict(set)
    for context, selectors, _body in rules:
        present[context].update(selectors)
    for context, allowed in ALLOWED.items():
        missing = allowed - present[context]
        if missing:
            problems.append("scope: 缺少已登记 selector " + sorted(missing)[0])
    for token in REQUIRED_TOKENS:
        if token not in cleaned:
            problems.append("token: 缺少 CPUI token " + token)
    return problems


def declaration_errors(style: str) -> list[str]:
    try:
        rules = parse_rules(strip_comments(style))
    except ValueError as error:
        return ["声明快照无法解析：" + str(error)]
    errors: list[str] = []
    for key, wanted in REQUIRED_DECLARATIONS.items():
        context, selector = key
        matches = [
            body for rule_context, selectors, body in rules
            if rule_context == context and selector in selectors
        ]
        if len(matches) != 1:
            errors.append("声明快照缺失或重复：" + selector)
            continue
        actual = []
        for declaration in matches[0].split(";"):
            if ":" not in declaration:
                continue
            name, value = declaration.split(":", 1)
            actual.append((name.strip().lower(), " ".join(value.split())))
        if set(actual) != set(wanted) or len(actual) != len(wanted):
            errors.append("声明漂移：" + selector)
    return errors


def legacy_cascade_errors(replica: str) -> list[str]:
    errors: list[str] = []
    for rule in parse_legacy_rules(replica):
        if selector_mentions_class(rule.selector, PRESERVED_SHARED_SELECTOR[1:]):
            if rule.selector == PRESERVED_SHARED_SELECTOR:
                continue
            errors.append("replica.css 残留共享高亮回流：" + rule.selector)
            continue
        if any(selector_mentions_class(rule.selector, token) for token in LEGACY_CLASSES):
            context = " ".join(rule.contexts)
            prefix = context + " " if context else ""
            errors.append("replica.css 残留 SearchDialog 旧级联：" + prefix + rule.selector)
    return errors


def replica_diagnostics(replica: str) -> list[str]:
    problems: list[str] = []
    if "search-dialog.css" in replica:
        problems.append("replica: 不得导入 search-dialog.css")
    if "search-dialog-surface" in replica:
        problems.append("replica: 不得出现新 surface marker")
    required = (
        ".search-match { background: var(--highlight-search-match-bg); color: var(--text-main); border-radius: 3px; padding: 0 1px; }",
    )
    for fragment in required:
        if fragment not in replica:
            problems.append("replica: 缺少既有基线 " + fragment)
    problems.extend(legacy_cascade_errors(replica))
    return problems


def extract_render_slice(component: str) -> str:
    start = component.find("return <ModalSurface")
    end = component.rfind("</ModalSurface>;")
    if start < 0 or end < start:
        raise ValueError("无法提取 SearchDialog render JSX")
    return component[start:end + len("</ModalSurface>;")]


def runtime_diagnostics(source: str, patterns: tuple[tuple[str, str], ...]) -> list[str]:
    found: list[str] = []
    for pattern, label in patterns:
        if re.search(pattern, source, re.I):
            found.append("runtime: " + label)
    return found


def component_diagnostics(component: str) -> list[str]:
    problems: list[str] = []
    if component.count(IMPORT) != 1:
        problems.append("组件: 必须恰好导入一次 search-dialog.css")
    if component.count('className="search-dialog search-dialog-surface"') != 1:
        problems.append("组件: search-dialog-surface 根 marker 必须唯一")
    if ROOT_JSX not in component:
        problems.append("组件: ModalSurface 根接线不完整")
    for label, fragments in COMPONENT_GROUPS:
        for fragment in fragments:
            if fragment not in component:
                problems.append(f"契约 {label} 缺少：{fragment}")
    problems.extend("组件: " + item for item in runtime_diagnostics(component, DANGEROUS_WHOLE))
    try:
        render = extract_render_slice(component)
    except ValueError as error:
        problems.append("组件: " + str(error))
    else:
        problems.extend("render: " + item for item in runtime_diagnostics(render, RENDER_FORBIDDEN))
    return problems


def replace_once(source: str, old: str, new: str, label: str) -> str:
    if old not in source:
        raise ValueError("mutation 基线缺失：" + label)
    return source.replace(old, new, 1)


def assert_rejected(css: str, expected: str, label: str) -> None:
    diagnostics = style_diagnostics(css)
    if not any(expected in diagnostic for diagnostic in diagnostics):
        raise ValueError(f"CSS mutation 未由目标诊断拒绝：{label}；diagnostics={diagnostics}")


def assert_component_rejected(source: str, label: str) -> None:
    if not component_diagnostics(source):
        raise ValueError("组件 mutation 未拒绝：" + label)


def assert_render_runtime_rejected(render: str, mutation: str, label: str) -> None:
    diagnostics = runtime_diagnostics(render + "\n" + mutation, RENDER_FORBIDDEN)
    if not diagnostics:
        raise ValueError("render runtime mutation 未拒绝：" + label)


def main() -> int:
    try:
        component, style, replica, docs, guide, manifest = (
            read(COMPONENT), read(STYLE), read(REPLICA), read(DOCS), read(GUIDE), read(MANIFEST)
        )
        baseline = component_diagnostics(component) + style_diagnostics(style) + replica_diagnostics(replica)
        if baseline:
            raise ValueError("搜索弹窗视觉边界失败：" + "；".join(baseline))

        structures = 0
        structures += expect(component.count(IMPORT) == 1, "样式导入必须唯一")
        structures += expect(component.count('className="search-dialog search-dialog-surface"') == 1, "根 marker 必须唯一")
        structures += expect(ROOT_JSX in component, "ModalSurface 根接线缺失")
        for label, fragments in COMPONENT_GROUPS:
            structures += expect(all(fragment in component for fragment in fragments), label + " 契约缺失")
        cleaned_style = strip_comments(style)
        for token in REQUIRED_TOKENS:
            structures += expect(token in cleaned_style, "缺少 CPUI token " + token)
        rules = parse_rules(cleaned_style)
        present: dict[str | None, set[str]] = defaultdict(set)
        for context, selectors, _body in rules:
            present[context].update(selectors)
        structures += expect(present[None] == BASE_SELECTORS, "基础 selector 集合漂移")
        structures += expect(present[MEDIA_699] == NARROW_699, "699px 窄窗 selector 集合漂移")
        structures += expect(present[MEDIA_640] == COMPACT_640, "640px 紧凑 selector 集合漂移")
        structures += expect(present[REDUCED] == REDUCED_SELECTORS, "reduced-motion selector 集合漂移")
        listbox_start = component.find('<div id={listId} role="listbox"')
        listbox = component[listbox_start:].split("</div>", 1)[0] if listbox_start >= 0 else ""
        structures += expect('<p className="search-message-heading"' in listbox, "消息标题必须位于结果 listbox 内")
        structures += expect("--cpui-focus-ring-width" in style and "overflow-wrap: anywhere" in style, "焦点环或长文本约束缺失")
        structures += expect("overflow: auto" in style and "overscroll-behavior: contain" in style, "结果滚动约束缺失")
        structures += expect("min-height: 54px" in style and "max-width: 100%" in style, "行高或宽度约束缺失")
        structures += expect(":focus-within" in style and "border-color: var(--cpui-ring)" in style, "搜索输入焦点可见替代缺失")
        structures += expect(not declaration_errors(style), "scoped 声明快照漂移")
        structures += expect(not replica_diagnostics(replica), "replica 基线被修改")
        structures += expect("check_search_dialog_visual.py" in docs and "#check_search_dialog_visualpy" in docs, "技术参考缺少 guard 索引或小节")
        structures += expect("| CPUI 视觉切片 |" in docs and "check_search_dialog_visual.py" in docs.split("| CPUI 视觉切片 |", 1)[1].split("\n", 1)[0], "技术参考 CPUI 索引缺少 guard")
        structures += expect("搜索弹窗" in guide and "CPUI 0.4.3" in guide, "桌面指南缺少 CPUI 与搜索弹窗说明")
        manifest_line = "Verify SearchDialog visual contract  scripts/check_search_dialog_visual.py"
        structures += expect(manifest_line in manifest, "manifest 缺少 SearchDialog visual guard")

        behaviors = 0
        css_mutations = (
            (style + "\nbody { color: var(--cpui-muted); }\n", "未限定 body selector", "越界或未登记 selector"),
            (replace_once(style, f"{SURFACE} .search-empty {{", f"{SURFACE} .search-empty, body {{", "逗号外部 selector"), "逗号外部 selector", "越界或未登记 selector"),
            (replace_once(style, ROOT_SELECTOR, SURFACE + "-evil.surface-dialog.search-dialog", "恶意前缀"), "恶意前缀", "越界或未登记 selector"),
            (replace_once(style, f"{SURFACE} .search-message-heading {{", f"{SURFACE} .search-results > .search-message-heading {{", "消息标题直系选择器"), "消息标题直系选择器", "越界或未登记 selector"),
            (style + f"\n{SURFACE} .search-result * {{ color: var(--cpui-muted); }}\n", "通配后代", "禁止通配 selector"),
            (replace_once(style, "@media (max-width: 699px)", "@media (min-width: 699px)", "媒体越界"), "媒体越界", "不允许的 at-rule"),
            (style + f"\n@supports (display: grid) {{ {SURFACE} {{ color: var(--cpui-muted); }} }}\n", "不允许的 at-rule", "不允许的 at-rule"),
            (style + f"\n{MEDIA_699} {{ {SURFACE} {{ color: var(--cpui-muted); }} }}\n", "重复媒体区块", "重复媒体区块"),
            (style + f"\n{SURFACE} .search-result {{ & body {{ color: var(--cpui-muted); }} }}\n", "嵌套 CSS", "禁止嵌套 CSS 规则"),
            (replace_once(style, "color: var(--cpui-foreground);", "color: rgb(0, 0, 0);", "rgb 颜色"), "rgb 颜色", "硬编码颜色"),
            (replace_once(style, "color: var(--cpui-foreground);", "color: hsl(0 0% 0%);", "hsl 颜色"), "hsl 颜色", "硬编码颜色"),
            (replace_once(style, "color: var(--cpui-foreground);", "color: rebeccapurple;", "命名颜色"), "命名颜色", "硬编码颜色"),
            (replace_once(style, "color: var(--cpui-foreground);", "color: r\\65 d;", "CSS 转义"), "CSS 转义", "CSS escapes are forbidden"),
            (replace_once(style, "background: var(--cpui-background);", "background: URL(https://example.test/a);", "URL"), "URL", "external resource"),
            (replace_once(style, "color: var(--cpui-foreground);", "color: var(--cpui-foreground) !IMPORTANT;", "important"), "important", "important"),
            (style + f"\n{SURFACE} .search-result::before {{ color: var(--cpui-foreground); }}\n", "伪元素", "禁止伪元素 selector"),
            (style + f"\n{SURFACE} .search-match {{ color: var(--cpui-foreground); }}\n", "重定义搜索高亮", "highlight:"),
            (replace_once(style, "background-color var(--cpui-motion-fast),", "background-color none,", "transition none"), "transition none", "none 动效被禁止"),
            (replace_once(style, "background-color var(--cpui-motion-fast),", "background-color 0s,", "零时长"), "零时长", "零时长动效被禁止"),
            (replace_once(style, "transition-duration: 0.01ms;", "transition-duration: 0.01s;", "reduced 0.01s"), "reduced 0.01s", "reduced-motion 只允许精确 0.01ms"),
            (replace_once(style, "transition-duration: 0.01ms;", "transition-duration: 0ms;", "reduced 0ms"), "reduced 0ms", "reduced-motion 只允许精确 0.01ms"),
            (replace_once(style, "padding: var(--cpui-space-6) var(--cpui-space-4);", "padding: var(--cpui-space-6) var(--cpui-space-4); transition: opacity var(--cpui-motion-fast);", "缺 reduced 覆盖"), "缺 reduced 覆盖", "缺少 reduced-motion 覆盖"),
            (style[style.rfind(REDUCED):] + "\n" + style[:style.rfind(REDUCED)], "reduced 顺序", "必须在基础动效之后"),
            (replace_once(style, "margin-inline: var(--cpui-space-4);", "margin-inline: var(--cpui-space-4); transition: color var(--cpui-motion-fast);", "窄窗动效"), "窄窗动效", "窄窗不得声明动效"),
            (replace_once(style, "  color: var(--cpui-foreground);\n  font-size: 12px;", "  color: #fff;\n  font-size: 12px;", "hex 颜色"), "hex 颜色", "硬编码颜色"),
            (replace_once(style, "  cursor: pointer;\n  transition:", "  display: none;\n  cursor: pointer;\n  transition:", "隐藏结果"), "隐藏结果", "state:"),
            (replace_once(style, "  color: var(--cpui-foreground);\n  font-size: 13px;", "  color: var(--cpui-foreground);\n  content: \"x\";\n  font-size: 13px;", "伪元素文案"), "伪元素文案", "content:"),
            (replace_once(style, "color: var(--cpui-muted);\n  font-size: 10px;\n  line-height: 1.45;", "color: var(--legacy-surface);\n  font-size: 10px;\n  line-height: 1.45;", "未登记变量"), "未登记变量", "未登记变量"),
        )
        for mutated, label, expected in css_mutations:
            assert_rejected(mutated, expected, label)
            behaviors += 1

        declaration_mutation = style.replace(
            "  background: color-mix(in srgb, var(--cpui-foreground) 7%, transparent);\n  color: var(--cpui-foreground);\n}\n\n.search-dialog-surface .search-branch-badge",
            "  background: color-mix(in srgb, var(--cpui-foreground) 8%, transparent);\n  color: var(--cpui-foreground);\n}\n\n.search-dialog-surface .search-branch-badge",
            1,
        )
        behaviors += expect(bool(declaration_errors(declaration_mutation)), "scoped 声明 mutation 未拒绝")
        for mutation, label in (
            ("\n.search-dialog { width: 620px; }\n", "根规则回流"),
            ("\n.search-field:focus-within { border-bottom-color: var(--border-active); }\n", "输入焦点回流"),
            ("\n.search-result.highlighted { background: var(--btn-ghost-hover); color: var(--text-main); }\n", "结果高亮回流"),
            ("\n.search-branch-badge { margin-left: 6px; }\n", "分支徽标回流"),
            ("\n@media (max-width: 699px) { .search-dialog { width: 620px; } }\n", "窄窗旧规则回流"),
            ("\n[class~=\"search-result\"] { color: var(--text-main); }\n", "属性 selector 回流"),
            ("\n:where(.search-result) { color: var(--text-main); }\n", "函数 selector 回流"),
            ("\n.search-resul\\74  { color: var(--text-main); }\n", "转义 selector 回流"),
        ):
            behaviors += expect(bool(legacy_cascade_errors(replica + mutation)), "旧级联 mutation 未拒绝：" + label)
        behaviors += expect(not legacy_cascade_errors(replica + "\n.search-result-extra { color: red; }\n"), "相似 selector 不得误报")

        render = extract_render_slice(component)
        render_mutations = (
            ('fetch("x")', "fetch"),
            ('window.boss.request("x")', "window.boss"),
            ('ipcRenderer.invoke("x")', "ipcRenderer"),
            ('window.require("x")', "window.require"),
            ('localStorage.setItem("x", "y")', "localStorage"),
            ('document.cookie = "x"', "document.cookie"),
            ('setTimeout(() => {}, 1)', "setTimeout"),
            ('setInterval(() => {}, 1)', "setInterval"),
            ('postMessage("x")', "postMessage"),
            ('window.open("https://example.test")', "window.open"),
            ('navigator.clipboard.readText()', "clipboard"),
            ('dangerouslySetInnerHTML={{ __html: "x" }}', "dangerous html"),
            ('document.querySelector("body")', "document.querySelector"),
            ('document.createElement("div")', "document.createElement"),
            ('new WebSocket("wss://example.test")', "WebSocket"),
            ('eval("x")', "eval"),
            ('new Function("return 1")()', "Function"),
            ('import("x")', "dynamic import"),
        )
        for mutation, label in render_mutations:
            assert_render_runtime_rejected(render, mutation, label)
            behaviors += 1

        component_mutations = (
            (component.replace(IMPORT + "\n", ""), "缺少样式导入"),
            (component.replace(IMPORT, IMPORT + "\n" + IMPORT), "重复样式导入"),
            (component.replace("search-dialog search-dialog-surface", "search-dialog search-dialog-outside"), "替换根 marker"),
            (component.replace('title="搜索聊天"', 'title="搜索"'), "改标题"),
            (component.replace("}, 250);", "}, 200);"), "改动防抖"),
            (component.replace("return () => { cancelled = true; window.clearTimeout(timer); };", "return () => { cancelled = true; };"), "删除 clearTimeout"),
            (component.replace("effectiveIncludeArchived(searchArchived, includeArchived)", "includeArchived"), "绕过归档能力门禁"),
            (component.replace('aria-label="搜索聊天和项目"', 'aria-label="搜索"'), "改动 ARIA"),
            (component.replace("event.nativeEvent.isComposing || ", ""), "删除 IME 保护"),
            (component.replace('if (option.kind === "session") { onSelect(option.row.session); onClose(); return; }', 'if (option.kind === "session") { onClose(); onSelect(option.row.session); return; }'), "颠倒会话回调顺序"),
            (component.replace("} else { onSelect(option.row.session); onClose(); }", "} else { onClose(); onSelect(option.row.session); }"), "颠倒回退回调顺序"),
            (component.replace("threadSearchResultOf(result)", "result"), "删除回执形状校验"),
            (component.replace("visibleThreadSearchHits(hitBatch, query, includeArchivedScope, availableThreadIds)", "hits"), "绕过可见会话过滤"),
            (component.replace("liveMessageSearchState(messageState, query, includeArchivedScope, settled, searchMessages)", "messageState"), "绕过实时检索状态"),
            (component.replace("pendingRecentFocus.current = recentUndo.focusIndex;", ""), "删除撤销焦点记录"),
            (component.replace("if (target) target.focus(); else inputRef.current?.focus();", ""), "删除焦点回退"),
            (component.replace('role: "option" as const', 'role: "button" as const'), "改动 option 角色"),
            (component.replace("const parsed = threadSearchResultOf(result);", "const parsed = threadSearchResultOf(result); fetch(\"x\");"), "新增 fetch"),
        )
        for mutated, label in component_mutations:
            assert_component_rejected(mutated, label)
            behaviors += 1

        require_documented_counts(docs, str(DOCS), SCRIPT, structures, behaviors)
    except (OSError, ValueError) as error:
        print("SearchDialog visual 检查失败：" + str(error), file=sys.stderr)
        return 1
    print(f"SearchDialog visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
