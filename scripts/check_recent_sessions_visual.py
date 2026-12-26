#!/usr/bin/env python3
"""核对最近聊天页与侧栏会话行的 CPUI 纯视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
SIDEBAR = ROOT / "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
MAIN = ROOT / "apps/desktop/src/renderer/src/main.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/recent-sessions.css"
RECENTS_SCOPE = ".recent-sessions-surface"
SIDEBAR_SCOPE = ".project-sidebar"
SCOPE_PATTERNS = tuple(re.compile(rf"^{re.escape(scope)}(?=$|[\s.:#>+~[])") for scope in (RECENTS_SCOPE, SIDEBAR_SCOPE))
FORBIDDEN = (
    (re.compile(r"!\s*important", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*\bnone\b", re.I), "样式禁用了 transition 或 animation"),
    (re.compile(r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*\b0(?:\.0+)?(?:s|ms)\b", re.I), "样式使用零时长动效"),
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
GLOBAL_ELEMENT = re.compile(r"(?:^|[\s>+~])(?:html|body|head|script|style|iframe|object|embed)(?=$|[\s.:#\[{])", re.I)
FORBIDDEN_RUNTIME = (
    re.compile(r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(", re.I),
    re.compile(r"(?:window\.boss|ipcRenderer|localStorage|sessionStorage|postMessage)", re.I),
    re.compile(r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)", re.I),
    re.compile(r"(?:querySelector(?:All)?|createElement)\s*\(", re.I),
    re.compile(r"(?:eval|new\s+Function|import)\s*\(", re.I),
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


def rules(css: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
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
                    raise ValueError(f"发现不允许的 at-rule: {prelude}")
                result.extend(rules(body))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(
                    not any(pattern.match(selector) for pattern in SCOPE_PATTERNS)
                    or "*" in selector
                    or GLOBAL_ELEMENT.search(selector)
                    for selector in selectors
                ):
                    raise ValueError(f"发现未作用域选择器: {prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块: {prelude}")
                result.append((prelude, body))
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


def colors_found(parsed: list[tuple[str, str]]) -> bool:
    for _, body in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value):
                return True
            if set(re.findall(r"[A-Za-z-]+", value.lower())) & NAMED_COLORS:
                return True
    return False


def assert_rejected(css: str, label: str) -> None:
    try:
        rules(strip_comments(css))
    except ValueError:
        return
    raise ValueError(f"行为变异未被拒绝：{label}")


def assert_style_rejected(css: str, label: str) -> None:
    cleaned = strip_comments(css)
    if not any(pattern.search(cleaned) for pattern, _ in FORBIDDEN):
        raise ValueError(f"行为变异未被拒绝：{label}")


def assert_runtime_rejected(component: str, label: str) -> None:
    if not any(pattern.search(component) for pattern in FORBIDDEN_RUNTIME):
        raise ValueError(f"runtime mutation 未被拒绝：{label}")


def main() -> int:
    try:
        workspace = read(WORKSPACE)
        sidebar = read(SIDEBAR)
        main_source = read(MAIN)
        style = read(STYLE)
        cleaned = strip_comments(style)
        parsed = rules(cleaned)
        structures = 0
        structures += expect(workspace.count("className=\"workspace-page recent-sessions-surface\"") == 1, "最近聊天作用域标记必须唯一")
        structures += expect('data-screen-label="最近聊天"' in workspace, "最近聊天屏幕标记缺失")
        structures += expect("ref={recentsSearch}" in workspace and 'aria-label="筛选最近聊天"' in workspace, "搜索框契约缺失")
        structures += expect("data-recents-search-clear" in workspace and "onClick={clearRecentsFilter}" in workspace, "搜索清除契约缺失")
        structures += expect("className=\"recent-table\"" in workspace and "className=\"recent-row\"" in workspace, "最近列表结构缺失")
        structures += expect("onClick={() => onSelect(session)}" in workspace and "key={session.id}" in workspace, "最近行选择契约缺失")
        structures += expect(all(f'data-recents-empty=\"{value}\"' in workspace for value in ("none", "archived", "no-match")), "最近聊天空态不完整")
        structures += expect(all(fragment in workspace for fragment in ("onNewTask", "onShowArchived", "onShowHidden", "archivedReveal.current = true", "hiddenReveal.current = true", "archivedHeading.current?.focus()")), "最近聊天回调或焦点契约缺失")
        structures += expect('import "./styles/recent-sessions.css";' in main_source and main_source.count('import "./styles/recent-sessions.css";') == 1, "最近聊天样式导入必须唯一")
        structures += expect("className={\"sidebar-session popover-anchor\"" in sidebar and "data-session-id={session.id}" in sidebar, "侧栏会话行标记缺失")
        structures += expect("onSelectSession(session)" in sidebar and "aria-current={selected ? \"page\"" in sidebar, "侧栏选择契约缺失")
        structures += expect(all(fragment in sidebar for fragment in ("session-state", "running", "interrupted", "failed", "session-hidden-badge", "session-archived-badge", "session-completed-badge", "session-approval-badge", "session-queue-badge", "session-failure-badge")), "侧栏状态徽标契约缺失")
        structures += expect("className=\"session-overflow titlebar-btn\"" in sidebar and 'aria-haspopup="menu"' in sidebar and "onClick={() => toggle(key)}" in sidebar, "侧栏溢出菜单契约缺失")
        structures += expect(all(fragment in sidebar for fragment in ("markSessionFocus", "markArchiveFocus", "sidebarSessionFocusTarget", "sidebarArchiveFocusTarget", "sidebar-recent-section")), "侧栏焦点与最近分组契约缺失")
        structures += expect(len(parsed) >= 20, "最近聊天视觉规则不足")
        structures += expect(all(token in cleaned for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-ring", "--cpui-danger", "--cpui-warning", "--cpui-success", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CPUI 令牌不完整")
        structures += expect(":focus-visible" in cleaned and "@media (max-width: 699px)" in cleaned and "@media (prefers-reduced-motion: reduce)" in cleaned and "transition-duration: 0.01s" in cleaned, "焦点、窄窗或减少动效契约缺失")
        behaviors = 0
        behaviors += expect(not any(pattern.search(cleaned) for pattern, _ in FORBIDDEN), "样式包含禁止内容")
        behaviors += expect(not colors_found(parsed), "样式硬编码颜色")
        behaviors += expect(not any(legacy in cleaned for legacy in ("--text-", "--accent-", "--border-", "--panel-", "--btn-", "#0000000d")), "样式残留旧令牌或硬编码阴影")
        behaviors += expect(all(selector.startswith((RECENTS_SCOPE, SIDEBAR_SCOPE)) for selector, _ in parsed), "样式存在越界选择器")
        workspace_component = workspace[workspace.find('if (page === "recents")'):workspace.find('if (page === "recents")') + 12000]
        for mutation, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("element.innerHTML = value", "HTML injection"), ("eval(\"x\")", "dynamic code")):
            assert_runtime_rejected(workspace_component + mutation, label)
            behaviors += 1
        assert_rejected(f"{RECENTS_SCOPE}, body {{ color: var(--cpui-muted); }}", "最近页逗号绕过作用域")
        behaviors += 1
        assert_rejected(f"{RECENTS_SCOPE}-evil {{ color: var(--cpui-muted); }}", "最近页恶意前缀绕过作用域")
        behaviors += 1
        assert_rejected(f"{SIDEBAR_SCOPE}-evil {{ color: var(--cpui-muted); }}", "侧栏恶意前缀绕过作用域")
        behaviors += 1
        assert_rejected(f"@media (max-width: 699px) {{ body {{ color: var(--cpui-muted); }} }}", "媒体查询绕过作用域")
        behaviors += 1
        for media, label in (("@media (min-width: 1px)", "未允许的最小宽度媒体查询"), ("@media (orientation: portrait)", "未允许的方向媒体查询")):
            assert_rejected(f"{media} {{ {RECENTS_SCOPE} {{ color: var(--cpui-muted); }} }}", label)
            behaviors += 1
        for selector, label in ((f"{RECENTS_SCOPE} body", "body 宽泛后代"), (f"{RECENTS_SCOPE} script", "script 宽泛后代"), (f"{RECENTS_SCOPE} > body", "body 直接后代")):
            assert_rejected(f"{selector} {{ color: var(--cpui-muted); }}", label)
            behaviors += 1
        for declaration, label in (("animation: spin 0s linear;", "animation shorthand 0s"), ("transition-duration: 0ms;", "transition duration 0ms"), ("animation: none;", "animation none"), ("transition: opacity 0.0s ease;", "transition shorthand 0.0s")):
            assert_style_rejected(f"{RECENTS_SCOPE} {{ {declaration} }}", label)
            behaviors += 1
        for value, label in (("rgb(0, 0, 0)", "rgb 颜色"), ("#123456", "hex 颜色"), ("rebeccapurple", "命名颜色"), ("fuchsia", "扩展命名颜色")):
            if not colors_found([(RECENTS_SCOPE, f"color: {value};")]):
                raise ValueError(f"行为变异未被拒绝：{label}")
            behaviors += 1
        return_code = 0
    except (OSError, ValueError) as error:
        print(f"Recent sessions visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Recent sessions visual: {structures} structural checks, {behaviors} behavior checks passed")
    return return_code


if __name__ == "__main__":
    raise SystemExit(main())
