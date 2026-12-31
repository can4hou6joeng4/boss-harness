#!/usr/bin/env python3
"""核对全局错误与重连 Toast 的 CPUI 纯视觉切片。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "apps/desktop/src/renderer/src/App.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/app-toast.css"
LEGACY = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
LOGIN_PAUSE = "apps/desktop/src/renderer/src/data/loginPause.ts"
APP_SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
SCOPE = ".app-toast-surface"
ALLOWED_MEDIA = {
    "@media (max-width: 640px)",
    "@media (prefers-reduced-motion: reduce)",
}
ALLOWED_SELECTORS = {
    SCOPE,
    SCOPE + " > span",
    SCOPE + " button",
    SCOPE + " button:hover",
    SCOPE + " button:active",
    SCOPE + " button:focus-visible",
}
ALLOWED_VARS = {"--radius-lg", "--radius-sm"}
REQUIRED_TOKENS = (
    "--cpui-background", "--cpui-surface", "--cpui-foreground",
    "--cpui-muted", "--cpui-border", "--cpui-danger",
    "--cpui-space-1", "--cpui-space-2", "--cpui-space-3",
    "--cpui-space-4", "--cpui-space-6", "--cpui-control-height-sm",
    "--cpui-focus-ring-width", "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset", "--cpui-motion-fast",
)
NAMED_COLORS = frozenset("""aliceblue antiquewhite aqua aquamarine azure beige bisque black blue
blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk
crimson cyan darkblue darkcyan darkgray darkgreen darkgrey darkkhaki darkmagenta darkorange
darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey
darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite
forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew
hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue
lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon
lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime
limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple
mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue
mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid
palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum
powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen
seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan
teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen""".split())


def read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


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


def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
    cleaned = strip_comments(css)
    result: list[tuple[str | None, str, str]] = []

    def walk(start: int, end: int, media: str | None) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("CSS 存在未闭合规则")
            prelude = re.sub(r"\s+", " ", cleaned[cursor:opening].strip())
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("CSS 花括号不匹配")
            body = cleaned[opening + 1:closing].strip()
            if prelude.startswith("@"):
                if media is not None or prelude not in ALLOWED_MEDIA:
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, prelude)
            else:
                if "," in prelude or prelude not in ALLOWED_SELECTORS:
                    raise ValueError(f"未允许 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现嵌套样式块：{prelude}")
                result.append((media, prelude, body))
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return result


def declarations(body: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        result.append((name.strip().lower(), value.strip()))
    return result


def toast_fragment(component: str) -> str:
    marker = '{error && <div className="app-toast app-toast-surface"'
    start = component.find(marker)
    if start < 0:
        return ""
    end = component.find("</div>}", start)
    return component[start:end + len("</div>}")] if end >= 0 else ""


def check_style(style: str) -> int:
    cleaned = strip_comments(style)
    if re.search(r"\\|!\s*important\b|(?:^|[;{}])\s*content\s*:|\battr\s*\(|::[A-Za-z-]+|\burl\s*\(", cleaned, re.I):
        raise ValueError("CSS 包含转义、属性内容、伪元素、外部资源或 !important")
    if re.search(r"\b(?:transition|animation)\s*:\s*none\b|\b(?:transition|animation)(?:-duration|-delay)?\s*:\s*0(?:\.0+)?(?:ms|s)\b", cleaned, re.I):
        raise ValueError("CSS 使用了禁止的零时长或 none 动效")
    if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", cleaned, re.I):
        raise ValueError("CSS 包含硬编码颜色")
    for name in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", cleaned):
        if not name.startswith("--cpui-") and name not in ALLOWED_VARS:
            raise ValueError(f"样式使用未登记变量：{name}")
    for word in re.findall(r"(?<![-_A-Za-z])([A-Za-z]+)(?![-_A-Za-z])", cleaned.lower()):
        if word in NAMED_COLORS:
            raise ValueError(f"CSS 包含命名颜色：{word}")
    rules = parse_rules(cleaned)
    selectors = [selector for _, selector, _ in rules]
    expect(len(rules) == 9, "Toast 样式规则数量漂移")
    expect(all(selector in ALLOWED_SELECTORS for selector in selectors), "存在未限定在 Toast surface 内的选择器")
    expect(any(media == "@media (max-width: 640px)" for media, _, _ in rules), "缺少窄窗规则")
    expect(any(media == "@media (prefers-reduced-motion: reduce)" for media, _, _ in rules), "缺少减少动效规则")
    for token in REQUIRED_TOKENS:
        expect(token in cleaned, f"CSS 缺少 CPUI token：{token}")
    expect("transition-duration: 0.01ms" in cleaned, "减少动效必须使用精确 0.01ms")
    expect("transform: translateX(-50%)" in cleaned, "Toast 缺少居中位移")
    return 1 + len(REQUIRED_TOKENS) + 6


def check_style_mutations(style: str) -> int:
    mutations = (
        (
            style.replace(
                "transition: background var(--cpui-motion-fast), border-color var(--cpui-motion-fast), color var(--cpui-motion-fast);",
                "transition: none;",
                1,
            ),
            "transition: none",
        ),
        (
            style.replace("cursor: pointer;", "cursor: pointer;\n  animation: none;", 1),
            "animation: none",
        ),
    )
    for mutated, label in mutations:
        if mutated == style:
            raise ValueError(f"样式 mutation 基线缺失：{label}")
        try:
            check_style(mutated)
        except ValueError:
            continue
        raise ValueError(f"样式 mutation 未拒绝：{label}")
    return len(mutations)


def check_component(component: str, legacy: str, docs: str) -> int:
    fragment = toast_fragment(component)
    checks = (
        'import "./styles/app-toast.css";' in component,
        '<div className="app-toast app-toast-surface" role="alert">' in component,
        '<span>{error}</span>' in component,
        "!harnessUp && window.boss && <button onClick=" in component,
        'aria-label="关闭提示"' in component,
        "void reconnectHarness().then(status => {" in component and "noticeFromStatus(connectionRef, status)" in component,
        '`重新连接失败：${status.error || "本地内核仍未运行"}。请检查启动配置后重启应用。`' in component,
        "const owner = errorOwner.current ?? activeRef.current?.id ?? null;" in component and "sessionErrors.current.delete(owner);" in component and 'showError("");' in component,
        ".app-toast" not in legacy,
        "check_app_toast_visual.py" in docs,
        '{errorLoginRequired && loginEntryRef.current && <button onClick={() => { loginEntryRef.current?.(); }}>重新登录</button>}' in fragment,
        "reportSessionError(notice.threadId, message, isLoginPauseCode(params.code));" in component,
    )
    messages = (
        "缺少 Toast 样式导入", "缺少 Toast 根节点或 alert 角色", "错误文本节点漂移",
        "重连条件漂移", "关闭按钮无障碍名漂移", "重连状态处理漂移",
        "重连失败回退文案漂移", "关闭未清理错误所有者", "旧 Toast 样式未移除",
        "技术文档缺少 guard 说明",
        "Toast 缺少登录类暂停码的重新登录按钮",
        "会话错误未按登录类暂停码标记重新登录",
    )
    total = sum(expect(condition, message) for condition, message in zip(checks, messages))
    expect(fragment != "", "无法定位 Toast 片段")
    forbidden = ("fetch(", "ipcRenderer", "postMessage(", "XMLHttpRequest", ".invoke(", ".send(", "dangerouslySetInnerHTML", "innerHTML", "outerHTML", "createPortal", "autoFocus", "tabIndex")
    total += sum(expect(value not in fragment, f"Toast 片段新增危险能力：{value}") for value in forbidden)
    expect(fragment.count("window.boss") == 1, "Toast 片段重复读取 window.boss")
    expect(fragment.count("reconnectHarness()") == 1, "Toast 片段重复调用重连")
    expect(fragment.count("showError(") == 2, "Toast 片段改变错误清理调用")
    login_pause = read(LOGIN_PAUSE)
    total += expect("const LOGIN_PAUSE_CODE = /^(?:AUTH|LOGIN|TOKEN)_/;" in login_pause, "登录暂停码前缀定义漂移")
    total += expect("return typeof code === \"string\" && LOGIN_PAUSE_CODE.test(code);" in login_pause, "登录暂停码判定漂移")
    total += expect(login_pause.count("LOGIN_PAUSE_CODE.test(code)") == 1, "登录暂停码判定重复")
    shell = read(APP_SHELL)
    total += expect("loginEntryRef?: { current: (() => void) | null };" in shell, "AppShell 缺少登录入口引用")
    total += expect("if (props.loginEntryRef) props.loginEntryRef.current = window.boss ? () => { void loginEntry(); } : null;" in shell, "AppShell 未暴露登录入口")
    return total + 9


def main() -> int:
    try:
        component = read(COMPONENT)
        style = read(STYLE)
        legacy = read(LEGACY)
        docs = read(DOCS)
        structures = check_style(style)
        behaviors = check_component(component, legacy, docs) + check_style_mutations(style)
    except (OSError, ValueError) as error:
        print(f"AppToast visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"AppToast visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
