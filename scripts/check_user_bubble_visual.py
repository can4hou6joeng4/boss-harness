#!/usr/bin/env python3
"""核对用户消息视觉切片的 CPUI 作用域与交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/user-bubble.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
LEGACY_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".user-message-surface"
SKILL_GROUP_TAG = 'className="user-skill-chips"'
SKILL_GROUP_ROLE = 'role="group"'
SKILL_GROUP_LABEL = 'aria-label={`本回合技能：${names.join("、")}`}'
ALLOWED_SELECTORS = frozenset((
    ".user-message-surface .user-bubble",
    ".user-message-surface.is-focus-target .user-bubble",
    ".user-message-surface.is-find-current .user-bubble",
    ".user-message-surface .user-skill-chips-label",
    ".user-message-surface .user-skill-chip",
    ".user-message-surface button.user-skill-chip:hover",
    ".user-message-surface .context-edit-badge",
    ".user-message-surface .context-edit-badge.excluded",
    ".user-message-surface .context-edit-badge.replaced",
    ".user-message-surface .user-msg-action-btn",
    ".user-message-surface .user-msg-action-btn:hover",
    ".user-message-surface .user-msg-action-btn:focus-visible",
    ".user-message-surface button.user-skill-chip:focus-visible",
    ".user-message-surface .user-skill-chips",
))
NAMED_COLORS = frozenset("red blue green black white cyan yellow orange purple gray grey magenta lime navy teal olive maroon silver rebeccapurple".split())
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
    selectors.append("".join(buffer).strip())
    return selectors

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []

    def parse(source: str, contexts: tuple[str, ...]) -> None:
        index = 0
        buffer: list[str] = []
        while index < len(source):
            char = source[index]
            if char == "{":
                prelude = "".join(buffer).strip(); buffer = []
                depth = 1; end = index + 1
                while end < len(source) and depth:
                    if source[end] == "{": depth += 1
                    elif source[end] == "}": depth -= 1
                    end += 1
                if depth: raise ValueError("CSS 花括号不匹配")
                body = source[index + 1:end - 1]
                if prelude.startswith("@"):
                    if not re.fullmatch(r"@media\s*\((?:max-width\s*:\s*640px|prefers-reduced-motion\s*:\s*reduce)\)", prelude, re.I):
                        raise ValueError("不允许的 at-rule：" + prelude)
                    parse(body, contexts + (re.sub(r"\s+", " ", prelude),))
                else:
                    selectors = split_selectors(prelude)
                    prefix = re.compile(r"^" + re.escape(SCOPE) + r"(?=$|[\s.:#>+~])")
                    if not selectors or any(not selector or prefix.match(selector) is None for selector in selectors):
                        raise ValueError("越界 selector：" + prelude)
                    if any("*" in selector for selector in selectors):
                        raise ValueError("不允许宽泛 selector：" + prelude)
                    if any(selector not in ALLOWED_SELECTORS for selector in selectors):
                        raise ValueError("未登记 selector：" + prelude)
                    if any("*" in selector or re.search(r"(?:^|[ >+~])(?:body|html|main|section|article)(?=$|[ >+~.#:\[])", selector[len(SCOPE):], re.I) for selector in selectors):
                        raise ValueError("不允许宽泛 selector：" + prelude)
                    if "{" in body or "}" in body: raise ValueError("发现嵌套样式块")
                    result.append((prelude, body, contexts))
                index = end; continue
            if char == "}": raise ValueError("CSS 花括号不匹配")
            buffer.append(char); index += 1
        if "".join(buffer).strip(): raise ValueError("CSS 存在未闭合内容")
    parse(cleaned, ())
    return result

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try: parsed = parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    errors: list[str] = []
    if not parsed: errors.append("缺少样式规则")
    if re.search(r"@import|@font-face", cleaned, re.I): errors.append("不允许的外部资源规则")
    if re.search(r"\burl\s*\(", cleaned, re.I): errors.append("不允许 URL 资源")
    if re.search(r"!\s*important", cleaned, re.I): errors.append("不允许 important 覆写")
    if re.search(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b[-+]?(?:0+(?:\.0+)?|\.[0]+)\s*(?:s|ms)\b", cleaned, re.I): errors.append("无效动效时长")
    for _, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            value = declaration.split(":", 1)[1]
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I): errors.append("硬编码颜色")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS: errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts): errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms", cleaned): errors.append("缺少 0.01ms")
    return errors

def extract_user_row(source: str) -> str:
    marker = 'className={"msg-row-user user-message-surface"'
    marker_index = source.find(marker)
    if marker_index < 0: raise ValueError("用户消息 surface marker 缺失")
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
    return errors

def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]

def legacy_theme_errors(source: str) -> list[str]:
    errors = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", strip_comments(source)):
        selector, body = match.group(1).strip(), match.group(2)
        if selector.startswith("@"):
            continue
        declarations = {part.split(":", 1)[0].strip().lower() for part in body.split(";") if ":" in part}
        for item in split_selectors(selector):
            user_bubble = bool(re.search(r"(?:^|[\s>+~])\.user-bubble(?=$|[\s>+~:#.\[])", item))
            skill_label = bool(re.search(r"(?:^|[\s>+~])\.user-skill-chips-label(?=$|[\s>+~:#.\[])", item))
            skill_chip = bool(re.search(r"(?:^|[\s>+~])(?:button)?\.user-skill-chip(?=$|[\s>+~:#.\[])", item))
            skill_chip_hover = skill_chip and re.search(r"\.user-skill-chip:hover", item) is not None
            action_button = bool(re.search(r"(?:^|[\s>+~])\.user-msg-action-btn(?=$|[\s>+~:#.\[])", item))
            action_hover = action_button and re.search(r"\.user-msg-action-btn:hover", item) is not None
            blocked = set()
            if user_bubble: blocked.update({"background", "background-color", "color", "outline", "outline-color", "border", "border-color"})
            if skill_label: blocked.add("color")
            if skill_chip: blocked.update({"color", "border-color"})
            if skill_chip_hover: blocked.update({"color", "border-color"})
            if action_button: blocked.update({"color", "transition"})
            if action_hover: blocked.update({"background", "background-color"})
            if declarations.intersection(blocked): errors.append("旧 UserBubble 主题声明回流")
    return errors

def main() -> int:
    try:
        component, style, docs = read(COMPONENT), read(STYLE), read(DOCS)
        app_style, legacy_style = read(APP_STYLE), read(LEGACY_STYLE)
        structures = 0
        structures += expect(component.count('import "../styles/user-bubble.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count("msg-row-user user-message-surface") == 1, "消息 surface marker 必须唯一")
        structures += expect(component.count('id={"message-" + item.id}') == 2, "用户与助手消息 id 契约应各保留一次")
        structures += expect(component.count(SKILL_GROUP_TAG) == 1, "技能组根节点 marker 必须唯一")
        structures += expect(component.count(SKILL_GROUP_LABEL) == 1, "技能组无障碍标签必须唯一")
        parsed = parse_rules(style)
        structures += expect(len(parsed) >= 12, "视觉规则过少：" + str(len(parsed)))
        structures += expect(all(token in style for token in ("--cpui-accent", "--cpui-background", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CPUI token 不完整")
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        structures += expect(not legacy_theme_errors(app_style + "\n" + legacy_style), "app.css / replica.css 不得保留 UserBubble 主题声明")
        row = extract_user_row(component)
        behaviors = 0
        checks = (("消息 id 定位", 'id={"message-" + item.id}' in row), ("查找匹配状态", 'findMatch ? " is-find-match"' in row), ("当前查找状态", 'currentFindId === item.id ? " is-find-current"' in row), ("焦点闪现状态", 'focusFlash === item.id ? " is-focus-target"' in row), ("技能 chips 无障碍播报", "本回合技能：" in row and not skill_group_errors(row)), ("技能组 role=group", SKILL_GROUP_ROLE in row), ("技能组动态标签", SKILL_GROUP_LABEL in row), ("技能检查回调", "onInspectSkill(id)" in row), ("上下文编辑徽标状态", "context-edit-badge" in row and "item.contextEdit?.excluded" in row), ("消息编辑入口", 'aria-label="编辑消息"' in row and "requestMessageEdit(item.content || \"\")" in row), ("上下文编辑入口", "onOpenContextEdit?.(item.id)" in row), ("分支入口", "sessionBranches.onOpen(item.turnId)" in row and "data-restart-turn={item.turnId}" in row), ("回溯入口", "onClick={onOpenRewind}" in row), ("根节点同时承载查找/焦点状态", 'className={"msg-row-user user-message-surface" + (findMatch ? " is-find-match" : "") + (currentFindId === item.id ? " is-find-current" : "") + (focusFlash === item.id ? " is-focus-target" : "")}' in row), ("可选中文本", "user-select: text" in style and "white-space: pre-wrap" in style), ("禁止危险 DOM", not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", row)), ("禁止新 runtime 能力", not runtime_errors(row)))
        for label, condition in checks: behaviors += expect(condition, label + "契约缺失")
        behaviors += expect(not re.search(r"window\.boss|fetch\s*\(|ipcRenderer|localStorage|sessionStorage", style, re.I), "样式不得引入 runtime 能力")
        behaviors += expect(not re.search(r":has\s*\(", style, re.I), "样式不得依赖未登记的关系选择器")
        behaviors += expect("check_user_bubble_visual.py" in docs, "技术参考缺少守卫说明")
        mutation_selector = SCOPE + " .user-bubble"
        mutations = (
            (SCOPE + ", body { color: var(--cpui-muted); }", "逗号外部 selector", "越界 selector"),
            (SCOPE + "-evil { color: var(--cpui-muted); }", "前缀绕过", "越界 selector"),
            ("@media (max-width: 640px) { body { color: var(--cpui-muted); } }", "media 越界", "越界 selector"),
            ("@media (min-width: 641px) { " + SCOPE + " .user-bubble { color: var(--cpui-muted); } }", "未允许 media", "不允许的 at-rule"),
            (SCOPE + " * { color: var(--cpui-muted); }", "通配后代", "不允许宽泛 selector"),
            (mutation_selector + " { transition: all 0s ease; }", "transition 0s", "无效动效时长"),
            (mutation_selector + " { animation-duration: 0s; }", "animation 0s", "无效动效时长"),
            (mutation_selector + " { transition-duration: 0ms; }", "transition 0ms", "无效动效时长"),
            (mutation_selector + " { animation: spin 0ms linear; }", "animation 0ms", "无效动效时长"),
            (mutation_selector + " { animation: none; }", "animation none", "无效动效时长"),
            (mutation_selector + " { color: var(--cpui-muted) !IMPORTANT; }", "important", "不允许 important 覆写"),
            (mutation_selector + " { background: URL(https://example.test/a); }", "URL", "不允许 URL 资源"),
            (mutation_selector + " { color: RGB(0,0,0); }", "RGB", "硬编码颜色"),
            (mutation_selector + " { color: reD; }", "命名颜色", "硬编码命名颜色"),
            (".msg-row-user.is-focus-target .user-bubble { outline: 1px solid var(--cpui-focus-ring-color); }", "未作用域 parent-state selector", "越界 selector"),
            (SCOPE + ".is-focus-target .user-bubble, .msg-row-user.is-focus-target .user-bubble { outline: 1px solid var(--cpui-focus-ring-color); }", "逗号注入 parent-state selector", "越界 selector"),
        )
        for mutation, label, expected_error in mutations:
            errors = style_errors(style + "\n" + mutation)
            behaviors += expect(any(expected_error in error for error in errors), "mutation 诊断不匹配：{}，得到 {}，预期 {}".format(label, errors, expected_error))
        legacy_mutations = (
            (app_style + "\n.user-bubble { background: var(--user-bubble-bg); }", "bubble background"),
            (legacy_style + "\n.msg-row-user .user-bubble { border: 1px solid red; }", "bubble border shorthand"),
            (legacy_style + "\n.user-skill-chips-label { color: var(--text-muted); }", "skill label color"),
            (legacy_style + "\nbutton.user-skill-chip:hover { border-color: var(--text-muted); }", "skill chip hover"),
            (app_style + "\n.user-msg-action-btn:hover { color: var(--text-main); }", "action color"),
        )
        for mutation, label in legacy_mutations:
            behaviors += expect(bool(legacy_theme_errors(mutation)), "legacy cascade mutation 未拒绝：" + label)
        for mutation, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            behaviors += expect(bool(runtime_errors(row + mutation)), "runtime mutation 未拒绝：" + label)
        skill_group_mutations = (
            (row.replace(SKILL_GROUP_ROLE, "", 1), "缺少 role", "role=group"),
            (row.replace(SKILL_GROUP_ROLE, 'role="region"', 1), "错误 role", "role=group"),
            (row.replace(SKILL_GROUP_LABEL, "", 1), "缺少 aria-label", "动态 aria-label"),
            (row.replace(SKILL_GROUP_LABEL, 'aria-label="本回合技能"', 1), "静态 aria-label", "动态 aria-label"),
        )
        for mutation, label, expected_error in skill_group_mutations:
            errors = skill_group_errors(mutation)
            behaviors += expect(any(expected_error in error for error in errors), "skill group mutation 未拒绝：{}，得到 {}".format(label, errors))
        behaviors += expect(not skill_group_errors(row + '<div className="user-skill-chips-extra"></div>'), "相似 class 不得误报")
    except (OSError, ValueError) as error:
        print("UserBubble visual 检查失败：" + str(error), file=sys.stderr); return 1
    print("UserBubble visual: {} structural checks, {} behavior checks passed".format(structures, behaviors)); return 0

if __name__ == "__main__": raise SystemExit(main())
