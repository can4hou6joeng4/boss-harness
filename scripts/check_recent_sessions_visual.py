#!/usr/bin/env python3
"""核对最近聊天页与侧栏会话行的 CPUI 纯视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

WORKSPACE = ROOT / "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
RECENT_ROW = ROOT / "apps/desktop/src/renderer/src/components/RecentSessionRow.tsx"
SIDEBAR = ROOT / "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
SIDEBAR_BADGES = ROOT / "apps/desktop/src/renderer/src/components/ProjectSidebarSessionBadges.tsx"
MAIN = ROOT / "apps/desktop/src/renderer/src/main.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/recent-sessions.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
WORKSPACE_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/workspace-pages.css"
PRIMITIVE_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/workspace-primitives.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_recent_sessions_visual.py"
RECENTS_SCOPE = ".recent-sessions-surface"
SIDEBAR_SCOPE = ".project-sidebar-surface"
SCOPE_PATTERNS = tuple(re.compile(rf"^{re.escape(scope)}(?=$|[\s.:#>+~[])") for scope in (RECENTS_SCOPE, SIDEBAR_SCOPE))
FORBIDDEN = (
    (re.compile(r"!\s*important", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"\b(?:transition|animation)(?:-[a-z-]+)?\s*:\s*[^;{}]*\bnone\b", re.I), "样式禁用了 transition 或 animation"),
    (re.compile(r"\b(?:transition|animation)(?:-[a-z-]+)?\s*:\s*[^;{}]*\b0(?:\.0+)?(?:s|ms)\b", re.I), "样式使用零时长动效"),
)
COLOR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
NAMED_COLORS = frozenset((
    "aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue "
    "blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue "
    "cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey "
    "darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon "
    "darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet "
    "deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen "
    "fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew "
    "hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon "
    "lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey "
    "lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey "
    "lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine "
    "mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen "
    "mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite "
    "navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen "
    "paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple "
    "rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell "
    "sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan "
    "teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen").split())
ALLOWED_MEDIA = frozenset(("@media (max-width: 699px)", "@media (prefers-reduced-motion: reduce)"))
GLOBAL_ELEMENT = re.compile(r"(?<![A-Za-z0-9_-])(?:html|body|head|script|style|iframe|object|embed)(?=$|[\s.:#\[{()])", re.I)
UNSAFE_PSEUDO_GLOBAL = re.compile(r":(?:is|where|has)\([^)]*\b(?:html|body|head|script|style|iframe|object|embed)\b", re.I)
ATTRIBUTE_SELECTOR = re.compile(r"\[\s*([A-Za-z_][A-Za-z0-9_-]*)\b[^]]*\]")
ALLOWED_ATTRIBUTES = frozenset(("aria-expanded",))
CSS_BASELINE = """
.recent-sessions-surface .recent-row { color: var(--cpui-foreground); transition: background var(--cpui-motion-fast); }
.project-sidebar-surface .sidebar-session { color: var(--cpui-foreground); transition: background var(--cpui-motion-fast); }
@media (prefers-reduced-motion: reduce) {
  .recent-sessions-surface .recent-row, .project-sidebar-surface .sidebar-session { transition-duration: 0.01ms; }
}
"""
RECENT_ROW_DECLARATIONS = {
    f"{RECENTS_SCOPE} .recent-row": (
        "width: 100%",
        "display: flex",
        "align-items: center",
        "text-align: left",
        "cursor: pointer",
    ),
    f"{RECENTS_SCOPE} .recent-row strong": (
        "display: block",
        "white-space: nowrap",
        "overflow: hidden",
        "text-overflow: ellipsis",
    ),
    f"{RECENTS_SCOPE} .recent-row small": ("display: block",),
}
RECENT_EMPTY_DECLARATIONS = {
    f"{RECENTS_SCOPE} .page-empty.recent-empty": (
        "min-height: 280px",
    ),
}
SIDEBAR_SESSION_DECLARATIONS = {
    f"{SIDEBAR_SCOPE} .sidebar-session": (
        "display: flex",
        "align-items: center",
        "position: relative",
        "min-height: 34px",
        "margin-bottom: var(--cpui-space-1)",
        "border: 1px solid transparent",
        "border-radius: var(--radius-lg)",
        "transition: border-color var(--cpui-motion-fast), background var(--cpui-motion-fast)",
    ),
    f"{SIDEBAR_SCOPE} .sidebar-session .session-select": (
        "display: flex",
        "flex: 1",
        "align-items: center",
        "min-width: 0",
        "gap: var(--cpui-space-2)",
        "padding: 7px var(--cpui-space-1) 7px var(--cpui-space-3)",
        "border: 0",
        "background: transparent",
        "color: var(--cpui-muted)",
        "text-align: left",
        "cursor: pointer",
    ),
    f"{SIDEBAR_SCOPE} .sidebar-session.selected .session-select": ("color: var(--cpui-foreground)",),
    f"{SIDEBAR_SCOPE} .sidebar-session .session-title": (
        "flex: 1",
        "min-width: 0",
        "overflow: hidden",
        "text-overflow: ellipsis",
        "white-space: nowrap",
        "line-height: 1.45",
    ),
    f"{SIDEBAR_SCOPE} .sidebar-session.is-hidden .session-title": ("color: var(--cpui-subtle)",),
    f"{SIDEBAR_SCOPE} .sidebar-session :is(.session-hidden-badge, .session-archived-badge, .session-failure-badge, .session-queue-badge, .session-approval-badge, .session-completed-badge)": (
        "flex: 0 0 auto",
        "max-width: 72px",
        "margin-left: var(--cpui-space-1)",
        "padding: 0 var(--cpui-space-2)",
        "overflow: hidden",
        "border: 1px solid transparent",
        "border-radius: var(--radius-full)",
        "font-size: 9px",
        "font-weight: 500",
        "line-height: 17px",
        "text-overflow: ellipsis",
        "white-space: nowrap",
    ),
}
LEGACY_SIDEBAR_SESSION = re.compile(r"(?m)^\s*\.(?:sidebar-session(?:\.(?:selected|is-hidden))?|session-select|session-title|session-(?:hidden|archived|failure|queue|approval|completed)-badge|session-state(?:\.(?:running|interrupted|failed))?)(?=$|[\s.:#>+~,{\[])")
LEGACY_RECENT_ROW = re.compile(r"(?m)^\s*\.recent-row(?:-[\w-]+)?(?=$|[\s.:#>+~,\[{])")
WORKSPACE_RECENT_ROW_RULE = re.compile(
    r"(?ms)^\s*\.recent-session-row-surface[^{}]*\{([^{}]*)\}"
)
MIGRATED_ROW_PROPERTIES = re.compile(
    r"(?:^|;)\s*(?:width|display|align-items|text-align|cursor|white-space|overflow|text-overflow)\s*:",
    re.I,
)
FORBIDDEN_RUNTIME = (
    re.compile(r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestIdleCallback|requestAnimationFrame)\s*\(", re.I),
    re.compile(r"(?:window\s*\.\s*(?:boss|require)|window\s*\[\s*['\"](?:boss|require)['\"]\s*\]|globalThis\s*\[\s*['\"](?:boss|require)['\"]\s*\]|ipcRenderer|localStorage|sessionStorage|document\s*\.\s*cookie|postMessage)", re.I),
    re.compile(r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)", re.I),
    re.compile(r"(?:querySelector(?:All)?|createElement)\s*\(", re.I),
    re.compile(r"\b(?:XMLHttpRequest|WebSocket|EventSource)\b", re.I),
    re.compile(r"\b(?:eval|new\s+Function|import)\s*\(", re.I),
    re.compile(r"\b(?:require|globalThis\s*\[\s*['\"](?:setTimeout|setInterval|queueMicrotask)['\"]\s*\])\s*\(", re.I),
    re.compile(r"navigator\s*\.\s*clipboard|document\s*\.\s*getElementById\s*\(|\bDOMParser\s*\(", re.I),
    re.compile(r"(?:globalThis|window)\s*\[\s*['\"](?:setTimeout|setInterval|requestAnimationFrame)['\"]\s*\]\s*\(", re.I),
)


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"无法读取 {path}: {error}") from None


def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def split_selectors(prelude: str) -> list[str]:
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
        else:
            buffer.append(char)
    selectors.append("".join(buffer).strip())
    return selectors


def selector_is_scoped(selector: str) -> bool:
    selector = selector.strip()
    if not any(pattern.match(selector) for pattern in SCOPE_PATTERNS):
        return False
    if "*" in selector or GLOBAL_ELEMENT.search(selector) or UNSAFE_PSEUDO_GLOBAL.search(selector):
        return False
    return all(attribute in ALLOWED_ATTRIBUTES for attribute in ATTRIBUTE_SELECTOR.findall(selector))


def rules(css: str, media_depth: int = 0, contexts: tuple[str, ...] = ()) -> list[tuple[str, str, tuple[str, ...]]]:
    if chr(92) in css:
        raise ValueError("不允许 CSS escape")
    result: list[tuple[str, str, tuple[str, ...]]] = []
    index = 0
    buffer: list[str] = []
    scopes = (RECENTS_SCOPE, SIDEBAR_SCOPE)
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
                if prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"at-rule 不在白名单: {prelude}")
                if media_depth:
                    raise ValueError(f"不允许嵌套媒体查询: {prelude}")
                result.extend(rules(body, media_depth + 1, contexts + (prelude,)))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(not selector_is_scoped(selector) for selector in selectors):
                    raise ValueError(f"selector 未限定在 CPUI surface: {prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"不允许嵌套 CSS: {prelude}")
                result.extend((selector, body, contexts) for selector in selectors)
            index = end
            continue
        if char == "}":
            raise ValueError("样式花括号不匹配")
        buffer.append(char)
        index += 1
    if "".join(buffer).strip():
        raise ValueError("样式存在未闭合内容")
    return result


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def motion_errors(parsed: list[tuple[str, str, tuple[str, ...]]]) -> list[str]:
    base_selectors: set[str] = set()
    reduced_selectors: set[str] = set()
    errors: list[str] = []
    for selector, body, contexts in parsed:
        reduced = any("prefers-reduced-motion" in context for context in contexts)
        declarations = [declaration.strip() for declaration in body.split(";") if ":" in declaration]
        motion_declarations = [declaration for declaration in declarations if re.match(r"(?:transition|animation)(?:-[a-z-]+)?\s*:", declaration, re.I)]
        if reduced:
            if not any(re.match(r"transition-duration\s*:\s*0\.01ms\b", declaration, re.I) for declaration in declarations):
                errors.append("reduced-motion 缺少 0.01ms duration")
            else:
                reduced_selectors.add(selector)
            if any(not re.match(r"transition-duration\s*:", declaration, re.I) for declaration in motion_declarations):
                errors.append("reduced-motion 规则包含未允许的动效声明")
        elif motion_declarations:
            base_selectors.add(selector)
    if base_selectors - reduced_selectors:
        errors.append("动效规则未在 reduced-motion 下覆盖")
    return errors


def colors_found(parsed: list[tuple[str, str, tuple[str, ...]]]) -> bool:
    for _, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value):
                return True
            if set(re.findall(r"[A-Za-z-]+", value.lower())) & NAMED_COLORS:
                return True
    return False


def rejection_reason(css: str) -> str | None:
    try:
        parsed = rules(strip_comments(css))
    except ValueError as error:
        return str(error)
    if any(pattern.search(css) for pattern, _ in FORBIDDEN):
        return "样式包含禁止内容"
    motion = motion_errors(parsed)
    if motion:
        return motion[0]
    if colors_found(parsed):
        return "样式硬编码颜色"
    return None


def assert_rejected(baseline: str, mutation: str, label: str, expected: str) -> None:
    reason = rejection_reason(baseline + "\n" + mutation)
    if reason is None or expected not in reason:
        raise ValueError(f"行为变异未按预期拒绝：{label}（原因：{reason or '未拒绝'}）")


def assert_runtime_rejected(component: str, mutation: str, label: str, pattern_index: int) -> None:
    if pattern_index >= len(FORBIDDEN_RUNTIME):
        raise ValueError(f"runtime mutation 未按预期拒绝：{label}")
    pattern = FORBIDDEN_RUNTIME[pattern_index]
    if len(pattern.findall(component + mutation)) <= len(pattern.findall(component)):
        raise ValueError(f"runtime mutation 未按预期拒绝：{label}")


def has_unique_declarations(
    bodies: list[str], declarations: tuple[str, ...]
) -> bool:
    if not bodies:
        return False
    expected_declarations = [
        tuple(part.strip() for part in declaration.split(":", 1))
        for declaration in declarations
    ]
    effective: dict[str, str] = {}
    for body in bodies:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            name, value = (part.strip() for part in declaration.split(":", 1))
            effective[name] = value
    return all(effective.get(name) == value for name, value in expected_declarations)


def main() -> int:
    try:
        workspace = read(WORKSPACE)
        recent_row = read(RECENT_ROW)
        sidebar = read(SIDEBAR)
        sidebar_badges = read(SIDEBAR_BADGES)
        sidebar_source = sidebar + "\n" + sidebar_badges
        main_source = read(MAIN)
        style = read(STYLE)
        replica = strip_comments(read(REPLICA))
        workspace_style = strip_comments(read(WORKSPACE_STYLE))
        primitive_style = strip_comments(read(PRIMITIVE_STYLE))
        docs = read(DOCS)
        cleaned = strip_comments(style)
        parsed = rules(cleaned)
        structures = 0
        structures += expect(workspace.count("className=\"workspace-page workspace-pages-surface recent-sessions-surface\"") == 1, "最近聊天作用域标记必须唯一")
        structures += expect('data-screen-label="最近聊天"' in workspace, "最近聊天屏幕标记缺失")
        structures += expect("ref={recentsSearch}" in workspace and 'aria-label="筛选最近聊天"' in workspace, "搜索框契约缺失")
        structures += expect("data-recents-search-clear" in workspace and "onClick={clearRecentsFilter}" in workspace, "搜索清除契约缺失")
        structures += expect("className=\"recent-table\"" in workspace and "className=\"recent-row recent-session-row-surface\"" in recent_row, "最近列表结构缺失")
        structures += expect("onClick={() => onSelect(session)}" in recent_row and "key={session.id}" in workspace, "最近行选择契约缺失")
        structures += expect(all(f'data-recents-empty=\"{value}\"' in workspace for value in ("none", "archived", "no-match")), "最近聊天空态不完整")
        structures += expect(all(fragment in workspace for fragment in ("onNewTask", "onShowArchived", "onShowHidden", "archivedReveal.current = true", "hiddenReveal.current = true", "archivedHeading.current?.focus()")), "最近聊天回调或焦点契约缺失")
        structures += expect('import "./styles/recent-sessions.css";' in main_source and main_source.count('import "./styles/recent-sessions.css";') == 1, "最近聊天样式导入必须唯一")
        structures += expect("className={\"sidebar-session popover-anchor\"" in sidebar and "data-session-id={session.id}" in sidebar, "侧栏会话行标记缺失")
        structures += expect("onSelectSession(session)" in sidebar and "aria-current={selected ? \"page\"" in sidebar, "侧栏选择契约缺失")
        structures += expect(all(fragment in sidebar_source for fragment in ("session-state", "running", "interrupted", "failed", "session-hidden-badge", "session-archived-badge", "session-completed-badge", "session-approval-badge", "session-queue-badge", "session-failure-badge")), "侧栏状态徽标契约缺失")
        structures += expect("className=\"session-overflow titlebar-btn\"" in sidebar and 'aria-haspopup="menu"' in sidebar and "onClick={() => toggle(key)}" in sidebar, "侧栏溢出菜单契约缺失")
        structures += expect(all(fragment in sidebar for fragment in ("markSessionFocus", "markArchiveFocus", "sidebarSessionFocusTarget", "sidebarArchiveFocusTarget", "sidebar-recent-section")), "侧栏焦点与最近分组契约缺失")
        structures += expect(len(parsed) >= 20, "最近聊天视觉规则不足")
        structures += expect(all(token in cleaned for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-ring", "--cpui-danger", "--cpui-warning", "--cpui-success", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CPUI 令牌不完整")
        structures += expect(":focus-visible" in cleaned and "@media (max-width: 699px)" in cleaned and "@media (prefers-reduced-motion: reduce)" in cleaned and "transition-duration: 0.01ms" in cleaned, "焦点、窄窗或减少动效契约缺失")
        for selector, declarations in RECENT_ROW_DECLARATIONS.items():
            bodies = [
                body
                for parsed_selector, body, contexts in parsed
                if parsed_selector == selector and not contexts
            ]
            complete = has_unique_declarations(bodies, declarations)
            structures += expect(complete, f"{selector} 基础声明不完整")
        for selector, declarations in RECENT_EMPTY_DECLARATIONS.items():
            bodies = [
                body
                for parsed_selector, body, contexts in parsed
                if parsed_selector == selector and not contexts
            ]
            complete = has_unique_declarations(bodies, declarations)
            structures += expect(complete, f"{selector} 空态覆盖声明不完整")
        structures += expect(not LEGACY_RECENT_ROW.search(replica), "replica.css 仍保留 recent-row 旧规则")
        structures += expect(not LEGACY_SIDEBAR_SESSION.search(replica), "replica.css 仍保留侧栏会话行旧规则")
        for selector, declarations in SIDEBAR_SESSION_DECLARATIONS.items():
            bodies = [body for parsed_selector, body, contexts in parsed if parsed_selector == selector and not contexts]
            structures += expect(has_unique_declarations(bodies, declarations), f"{selector} 声明不完整")
        workspace_row_bodies = WORKSPACE_RECENT_ROW_RULE.findall(primitive_style)
        structures += expect(
            bool(workspace_row_bodies) and not any(MIGRATED_ROW_PROPERTIES.search(body) for body in workspace_row_bodies),
            "workspace-primitives.css 的最近会话行基础规则与专属声明冲突",
        )
        structures += expect(".recent-session-row-surface" in primitive_style and ":focus-visible" in primitive_style and "@media (max-width: 699px)" in primitive_style and "@media (prefers-reduced-motion: reduce)" in primitive_style and "transition-duration: 0.01ms" in primitive_style, "最近会话行基础组件样式契约缺失")
        structures += expect(not re.search(r"(?m)^\s*\.workspace-pages-surface\s+\.recent-row\b", workspace_style), "workspace-pages.css 不得保留 recent-row 规则")
        workspace_import = main_source.find('import "./styles/workspace-pages.css";')
        recents_import = main_source.find('import "./styles/recent-sessions.css";')
        structures += expect(".recent-sessions-surface .page-heading" not in style, "最近聊天标题样式应由共享 WorkspacePages scoped 壳层提供")
        structures += expect(not any(re.search(rf"(?m)^\s*{re.escape(selector)}\s*\{{", workspace_style) for selector in (".page-search", ".page-search input", ".page-search:focus-within")), "workspace-pages.css 搜索框规则必须使用 scoped WorkspacePages selector")
        structures += expect(
            workspace_import >= 0 and recents_import > workspace_import,
            "recent-sessions.css 必须在 workspace-pages.css 后导入以保持专属级联",
        )
        behaviors = 0
        behaviors += expect(rejection_reason(CSS_BASELINE) is None, "合法 CSS 基线不得先触发拒绝原因")
        behaviors += expect(not motion_errors(parsed), "动效规则未完整限定 reduced-motion：" + str(motion_errors(parsed)))
        behaviors += expect(not any(pattern.search(cleaned) for pattern, _ in FORBIDDEN), "样式包含禁止内容")
        behaviors += expect(not colors_found(parsed), "样式硬编码颜色")
        behaviors += expect(not any(legacy in cleaned for legacy in ("--text-", "--accent-", "--border-", "--panel-", "--btn-", "#0000000d")), "样式残留旧令牌或硬编码阴影")
        behaviors += expect(all(selector.startswith((RECENTS_SCOPE, SIDEBAR_SCOPE)) for selector, _, _ in parsed), "样式存在越界选择器")
        recents_start = workspace.find('if (page === "recents")')
        recents_end = workspace.find('if (page === "library")', recents_start)
        behaviors += expect(
            workspace.count('if (page === "recents")') == 1
            and workspace.count('if (page === "library")') == 1
            and recents_start >= 0
            and recents_end > recents_start,
            "最近聊天 runtime mutation 片段边界必须唯一且有序",
        )
        workspace_component = workspace[recents_start:recents_end]
        runtime_mutations = (
            ("fetch(\"x\")", "fetch", 0),
            ("window.boss.request(\"x\")", "bridge", 1),
            ("setTimeout(() => {}, 1)", "timer", 0),
            ("postMessage(\"x\")", "postMessage", 1),
            ("localStorage.setItem(\"x\", \"y\")", "storage", 1),
            ("document.querySelector(\"x\")", "DOM query", 3),
            ("element.innerHTML = value", "HTML injection", 2),
            ("eval(\"x\")", "dynamic code", 5),
            ("requestAnimationFrame(callback)", "animation frame", 0),
            ("document.cookie", "cookie", 1),
            ("window.require(\"fs\")", "window require", 1),
            ("new XMLHttpRequest()", "XMLHttpRequest", 4),
            ("new WebSocket(\"wss://example.test\")", "WebSocket", 4),
            ("new EventSource(\"https://example.test\")", "EventSource", 4),
            ("new Function(\"return 1\")", "Function constructor", 5),
            ("require(\"fs\")", "bare require", 6),
            ("navigator.clipboard.writeText(\"x\")", "clipboard", 7),
            ("document.getElementById(\"x\")", "DOM id query", 7),
            ("globalThis[\"setTimeout\"](() => {}, 1)", "bracket timer", 8),
            ("window[\"require\"](\"fs\")", "bracket require", 1),
            ("globalThis[\"queueMicrotask\"](() => {})", "bracket microtask", 6),
            ("window[\"boss\"](\"x\")", "bracket bridge", 1),
            ("new DOMParser()", "DOM parser", 7),
        )
        for mutation, label, pattern_index in runtime_mutations:
            assert_runtime_rejected(workspace_component, mutation, label, pattern_index)
            behaviors += 1
        duplicate_row_rule = f"{RECENTS_SCOPE} .recent-row {{ display: block; }}"
        duplicate_parsed = rules(cleaned + "\n" + duplicate_row_rule)
        duplicate_bodies = [
            body
            for selector, body, contexts in duplicate_parsed
            if selector == f"{RECENTS_SCOPE} .recent-row" and not contexts
        ]
        behaviors += expect(
            not has_unique_declarations(
                duplicate_bodies,
                RECENT_ROW_DECLARATIONS[f"{RECENTS_SCOPE} .recent-row"],
            ),
            "重复 recent-row selector mutation 应被拒绝",
        )
        recent_empty_mutation = cleaned.replace("  min-height: 280px;", "", 1)
        recent_empty_bodies = [
            body
            for parsed_selector, body, contexts in rules(recent_empty_mutation)
            if parsed_selector == f"{RECENTS_SCOPE} .page-empty.recent-empty" and not contexts
        ]
        behaviors += expect(
            not has_unique_declarations(
                recent_empty_bodies,
                RECENT_EMPTY_DECLARATIONS[f"{RECENTS_SCOPE} .page-empty.recent-empty"],
            ),
            "recent empty min-height mutation 应被拒绝",
        )
        for selector, declarations in SIDEBAR_SESSION_DECLARATIONS.items():
            bodies = [body for parsed_selector, body, contexts in parsed if parsed_selector == selector and not contexts]
            for declaration in declarations:
                name, value = (part.strip() for part in declaration.split(":", 1))
                for mutation_value in (None, "0" if value != "0" else "1"):
                    if mutation_value is None:
                        mutated_body = ";".join(
                            item for item in bodies[0].split(";")
                            if item.strip().split(":", 1)[0].strip().lower() != name
                        )
                    else:
                        declaration_pattern = re.compile(rf"({re.escape(name)}\s*:\s*){re.escape(value)}", re.I)
                        mutated_body, count = declaration_pattern.subn(lambda match: match.group(1) + mutation_value, bodies[0], count=1)
                        if count != 1:
                            raise ValueError(f"无法构造 scoped 声明改值变异：{selector} {name}")
                    if has_unique_declarations([mutated_body], declarations):
                        raise ValueError(f"侧栏会话 scoped 声明 mutation 未被拒绝：{selector} {name}")
                    behaviors += 1
        for legacy_selector in (".sidebar-session", ".session-select", ".session-title", ".session-state", ".session-approval-badge"):
            mutated_replica = replica + f"\n{legacy_selector} {{ color: var(--text-main); }}\n"
            if not LEGACY_SIDEBAR_SESSION.search(mutated_replica):
                raise ValueError(f"侧栏会话 legacy 回流 mutation 未被拒绝：{legacy_selector}")
            behaviors += 1
        css_mutations = (
            (f"{RECENTS_SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号越界 selector", "selector 未限定"),
            (f"{RECENTS_SCOPE}-evil {{ color: var(--cpui-muted); }}", "最近页恶意前缀", "selector 未限定"),
            (f"{SIDEBAR_SCOPE}-evil {{ color: var(--cpui-muted); }}", "侧栏恶意前缀", "selector 未限定"),
            (f"@media (max-width: 699px) {{ body {{ color: var(--cpui-muted); }} }}", "媒体内越界 selector", "selector 未限定"),
            (f"@media (min-width: 1px) {{ {RECENTS_SCOPE} {{ color: var(--cpui-muted); }} }}", "未允许的最小宽度媒体查询", "at-rule 不在白名单"),
            (f"@media (orientation: portrait) {{ {RECENTS_SCOPE} {{ color: var(--cpui-muted); }} }}", "未允许的方向媒体查询", "at-rule 不在白名单"),
            (f"@media (max-width: 699px) {{ @media (prefers-reduced-motion: reduce) {{ {RECENTS_SCOPE} {{ color: var(--cpui-muted); }} }} }}", "嵌套媒体查询", "不允许嵌套媒体查询"),
            (f"{RECENTS_SCOPE} body {{ color: var(--cpui-muted); }}", "body 宽泛后代", "selector 未限定"),
            (f"{RECENTS_SCOPE} script {{ color: var(--cpui-muted); }}", "script 宽泛后代", "selector 未限定"),
            (f"{RECENTS_SCOPE} :is(body) {{ color: var(--cpui-muted); }}", "is 全局元素", "selector 未限定"),
            (f"{RECENTS_SCOPE} :where(script) {{ color: var(--cpui-muted); }}", "where 全局元素", "selector 未限定"),
            (f"{RECENTS_SCOPE} :has(body) {{ color: var(--cpui-muted); }}", "has 全局元素", "selector 未限定"),
            (f"{RECENTS_SCOPE} [data-x] {{ color: var(--cpui-muted); }}", "未登记属性选择器", "selector 未限定"),
            (f"{RECENTS_SCOPE} > body {{ color: var(--cpui-muted); }}", "body 直接后代", "selector 未限定"),
            (f"{RECENTS_SCOPE} * {{ color: var(--cpui-muted); }}", "通配后代", "selector 未限定"),
            (f"{RECENTS_SCOPE} {{ & body {{ color: var(--cpui-muted); }} }}", "嵌套 CSS", "不允许嵌套 CSS"),
            (f"{RECENTS_SCOPE} {{ background: URL(https://example.test/a); }}", "外部 URL", "样式包含禁止内容"),
            (f"{RECENTS_SCOPE} {{ color: hsl(0 0% 0%); }}", "hsl 颜色", "样式硬编码颜色"),
            (f"{RECENTS_SCOPE} {{ color: blue; }}", "命名颜色", "样式硬编码颜色"),
            (f"{RECENTS_SCOPE} {{ color: var(--cpui-muted) !IMPORTANT; }}", "important", "样式包含禁止内容"),
            (f"{RECENTS_SCOPE} {{ transition: none; }}", "transition none", "样式包含禁止内容"),
            (f"{RECENTS_SCOPE} {{ animation: none; }}", "animation none", "样式包含禁止内容"),
            (f"{RECENTS_SCOPE} {{ animation: spin 0s linear; }}", "animation shorthand 0s", "样式包含禁止内容"),
            (f"{RECENTS_SCOPE} {{ transition-duration: 0ms; }}", "transition duration 0ms", "样式包含禁止内容"),
            (f"{RECENTS_SCOPE} {{ transition: opacity 0.0s ease; }}", "transition shorthand 0.0s", "样式包含禁止内容"),
            (f"{RECENTS_SCOPE} {{ transition-property: none; }}", "transition-property none", "样式包含禁止内容"),
            (f"{RECENTS_SCOPE} {{ animation-name: none; }}", "animation-name none", "样式包含禁止内容"),
            (f"{RECENTS_SCOPE} {{ transition-property: opacity; }}", "motion property outside reduce", "动效规则未在 reduced-motion 下覆盖"),
            (f"@media (prefers-reduced-motion: reduce) {{ {RECENTS_SCOPE} {{ color: var(--cpui-muted); }} }}", "reduced-motion duration removed", "reduced-motion 缺少 0.01ms duration"),
            (f"@media (prefers-reduced-motion: reduce) {{ {RECENTS_SCOPE} {{ transition: color 1s; }} }}", "nonzero reduced motion", "reduced-motion 缺少 0.01ms duration"),
        )
        for mutation, label, expected in css_mutations:
            assert_rejected(CSS_BASELINE, mutation, label, expected)
            behaviors += 1
        for value, label in (("rgb(0, 0, 0)", "rgb 颜色"), ("#123456", "hex 颜色"), ("rebeccapurple", "命名颜色"), ("fuchsia", "扩展命名颜色")):
            mutation = f"{RECENTS_SCOPE} {{ color: {value}; }}"
            assert_rejected(CSS_BASELINE, mutation, label, "样式硬编码颜色")
            behaviors += 1
        assert_rejected(CSS_BASELINE, f"{RECENTS_SCOPE} {{ color: r\\65 d; }}", "CSS identifier escape", "不允许 CSS escape")
        behaviors += 1
        require_documented_counts(docs, str(DOCS), SCRIPT, structures, behaviors)
        return_code = 0
    except (OSError, ValueError) as error:
        print(f"Recent sessions visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Recent sessions visual: {structures} structural checks, {behaviors} behavior checks passed")
    return return_code


if __name__ == "__main__":
    raise SystemExit(main())
