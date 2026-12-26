#!/usr/bin/env python3
"""核对导航栏壳层的 CPUI 纯视觉切片。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/shell/NavigationRail.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/navigation-rail.css"
SCOPE = ".navigation-rail"
FORBIDDEN_PATTERNS = (
    (re.compile(r"!\s*important", re.I), "样式使用 important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
)
FORBIDDEN_RUNTIME = ("window.boss", "window.require", "ipcRenderer", "fetch(")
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


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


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
        if char in ("\'", "\"", "`"):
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
                    raise ValueError(f"发现导航栏外的未作用域选择器：{prelude}")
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


def _assert_rules_rejected(css: str, label: str) -> None:
    try:
        _rules(_without_comments(css))
    except ValueError:
        return
    raise ValueError(f"行为变异未被拒绝：{label}")


def check_structure(component: str, style: str) -> int:
    cleaned = _without_comments(style)
    checks = (
        ('import "../styles/navigation-rail.css";' in component, "缺少导航栏样式导入"),
        (len(_rules(cleaned)) >= 8, "导航栏作用域规则不足"),
        (all(token in cleaned for token in ("--cpui-background", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-ring", "--cpui-focus-ring-color")), "未使用完整 CPUI 导航令牌"),
        ("@media (max-width: 640px)" in cleaned, "缺少窄窗规则"),
        ("@media (prefers-reduced-motion: reduce)" in cleaned, "缺少减少动效规则"),
        ("transition-duration: 0.01s" in cleaned, "减少动效必须使用近零时长而不是 transition: none"),
        ("outline: var(--cpui-focus-ring-width) solid var(--cpui-focus-ring-color)" in cleaned, "缺少焦点环令牌"),
    )
    return sum(expect(condition, message) for condition, message in checks)


def check_behavior(component: str, style: str) -> int:
    cleaned = _without_comments(style)
    rules = _rules(cleaned)
    checks = (
        ('aria-label="快捷导航"' in component, "导航栏缺少无障碍名称"),
        ('aria-current={props.page === "home" ? "page" : undefined}' in component, "主页缺少当前页语义"),
        ('aria-haspopup="menu"' in component and 'aria-expanded={menu === "explore"}' in component, "探索菜单语义缺失"),
        ('role="menuitemcheckbox"' in component and "aria-checked={layout.pinned.includes(item.id)}" in component, "固定导航菜单语义缺失"),
        ('role="status"' in component and "STORAGE_WARNING" in component, "存储状态语义缺失"),
        ("setMenu(null)" in component and "onNavigate" in component, "导航回调契约缺失"),
        (all(value not in component for value in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML")), "新增危险 DOM"),
        (not any(value in component for value in FORBIDDEN_RUNTIME), "组件新增 IPC 或网络调用"),
        (all(fragment not in cleaned for fragment in ("@import", "url(")), "样式引入外部资源"),
        (not _forbidden_problems(cleaned), "样式包含禁止的外部资源或 important"),
        (not _declaration_colors(rules), "样式硬编码颜色"),
        (".project-sidebar" not in cleaned and ".titlebar" not in cleaned, "切片越界修改项目侧栏或标题栏"),
    )
    passed = sum(expect(condition, message) for condition, message in checks)
    _assert_rules_rejected(f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号选择器绕过作用域")
    passed += 1
    _assert_rules_rejected("@media (max-width: 640px) { body { color: var(--cpui-muted); } }", "单行 at-rule 绕过作用域")
    passed += 1
    for value, label in (("rgb(0, 0, 0)", "rgb 颜色"), ("hsl(0 0% 0%)", "hsl 颜色"), ("red", "命名颜色")):
        if not _declaration_colors([(SCOPE, f"color: {value};")]):
            raise ValueError(f"行为变异未被拒绝：{label}")
        passed += 1
    if not _forbidden_problems("background: URL(https://example.invalid/a.png);"):
        raise ValueError("行为变异未被拒绝：大写 URL")
    passed += 1
    return passed


def main() -> int:
    try:
        component = _without_ts_comments(read(COMPONENT))
        style = read(STYLE)
        structures = check_structure(component, style)
        behaviors = check_behavior(component, style)
    except (OSError, ValueError) as error:
        print(f"Navigation rail visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Navigation rail visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
