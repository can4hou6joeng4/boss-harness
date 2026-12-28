#!/usr/bin/env python3
"""核对消息快捷工具栏的 CPUI scoped 视觉边界与交互契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
CHILD = ROOT / "apps/desktop/src/renderer/src/components/MessageActionToolbar.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/msg-toolbar.css"
APP_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".msg-toolbar-surface"
LEGACY_TOKENS = ("msg-action-toolbar", "msg-action-btn")
ALLOWED_LEGACY_SELECTORS = frozenset((".msg-row-agent:hover .msg-action-toolbar",))
TOOLBAR_MARKER = '<div className="msg-action-toolbar msg-toolbar-surface" role="group" aria-label="消息操作">'
SCOPE_PATTERN = re.compile(rf"^{re.escape(SCOPE)}(?=$|[\s.:#>+~])")
NAMED_COLORS = frozenset("red blue green black white cyan yellow orange purple gray grey magenta lime navy teal olive maroon silver rebeccapurple".split())
RUNTIME_PATTERNS = (
    r"fetch\s*\(", r"ipcRenderer", r"window\.boss", r"(?:localStorage|sessionStorage)",
    r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(", r"postMessage\s*\(",
    r"(?:innerHTML|outerHTML|insertAdjacentHTML)", r"(?:querySelector|querySelectorAll)\s*\(",
    r"createElement\s*\(", r"WebSocket\s*\(", r"\beval\s*\(", r"\bimport\s*\(",
)

if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from legacy_cascade import parse_rules as parse_legacy_rules, selector_mentions_class  # noqa: E402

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
                        raise ValueError(f"不允许的 at-rule：{prelude}")
                    parse(body, contexts + (re.sub(r"\s+", " ", prelude),))
                else:
                    selectors = split_selectors(prelude)
                    if not selectors or any(not selector or SCOPE_PATTERN.match(selector) is None for selector in selectors):
                        raise ValueError(f"越界 selector：{prelude}")
                    if any("*" in selector for selector in selectors):
                        raise ValueError(f"禁止通配 selector：{prelude}")
                    if "{" in body or "}" in body: raise ValueError("发现嵌套样式块")
                    result.append((prelude, body, contexts))
                index = end; continue
            if char == "}": raise ValueError("CSS 花括号不匹配")
            buffer.append(char); index += 1
        if "".join(buffer).strip(): raise ValueError("CSS 存在未闭合内容")
    parse(cleaned, ())
    return result

def declaration_colors(parsed: list[tuple[str, str, tuple[str, ...]]]) -> bool:
    for _, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            value = declaration.split(":", 1)[1]
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I): return True
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS: return True
    return False

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try: parsed = parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    errors: list[str] = []
    if not parsed: errors.append("缺少样式规则")
    if re.search(r"@import|@font-face|\burl\s*\(|!\s*important", cleaned, re.I): errors.append("外部资源或 important")
    if re.search(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b0\s*(?:s|ms)\b", cleaned, re.I): errors.append("无效动效时长")
    if declaration_colors(parsed): errors.append("硬编码颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts): errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms", cleaned): errors.append("缺少 0.01ms")
    return errors

def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]

def legacy_errors(css: str) -> list[str]:
    errors: list[str] = []
    for rule in parse_legacy_rules(css):
        if rule.selector in ALLOWED_LEGACY_SELECTORS:
            continue
        if any(selector_mentions_class(rule.selector, token) for token in LEGACY_TOKENS):
            errors.append(f"消息工具栏旧 selector 回流：{rule.selector}")
    return errors

def extract_toolbar_block(source: str) -> str:
    start = source.find(TOOLBAR_MARKER)
    if start < 0:
        raise ValueError("消息工具栏 marker 缺失")
    depth = 0
    tag_pattern = re.compile(r"</?div\b[^>]*>", re.I)
    for match in tag_pattern.finditer(source, start):
        if match.group(0).startswith("</"):
            depth -= 1
            if depth == 0:
                return source[start:match.end()]
        else:
            depth += 1
    raise ValueError("消息工具栏 JSX 区块未闭合")

def inject_toolbar_runtime(source: str, mutation: str) -> str:
    start = source.find(TOOLBAR_MARKER)
    if start < 0:
        raise ValueError("消息工具栏 marker 缺失")
    return source[:start] + source[start:].replace(TOOLBAR_MARKER, TOOLBAR_MARKER + mutation, 1)

def main() -> int:
    try:
        component, child, style, docs = read(COMPONENT), read(CHILD), read(STYLE), read(DOCS)
        app_style, replica_style = read(APP_STYLE), read(REPLICA_STYLE)
        structures = 0
        structures += expect(component.count('import "../styles/msg-toolbar.css";') == 1, "样式导入必须唯一")
        structures += expect(child.count(TOOLBAR_MARKER) == 1 and component.count("<MessageActionToolbar") == 1, "工具栏组件接线与 marker 必须唯一")
        toolbar = extract_toolbar_block(child)
        parsed = parse_rules(style)
        structures += expect(len(parsed) >= 10, f"视觉规则过少：{len(parsed)}")
        structures += expect(all(token in style for token in ("--cpui-muted-foreground", "--cpui-foreground", "--cpui-accent", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CPUI token 不完整")
        structures += expect(re.search(r"\bcolor\s*:\s*var\(--cpui-muted\)", style, re.I) is None, "消息工具栏文字颜色不得回退到兼容 muted")
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(".msg-toolbar-surface:focus-within" in style, "键盘聚焦时工具栏可见性缺失")
        structures += expect(re.search(r"\.msg-toolbar-surface:focus-within\s*\{[^}]*\bopacity\s*:\s*1\s*;", style, re.S) is not None, "键盘聚焦时工具栏必须恢复不透明")
        structures += expect(not style_errors(style), "样式安全边界失败")
        structures += expect(not legacy_errors(app_style + "\n" + replica_style), "app.css/replica.css 不得保留消息工具栏旧 selector")
        behaviors = 0
        behaviors += expect('role="group" aria-label="消息操作"' in toolbar, "工具栏分组语义缺失")
        checks = (("aria-label=\"复制\"", "复制无障碍名缺失"), ("aria-pressed={feedbackChoice === \"up\"}", "反馈按压语义缺失"), ("aria-pressed={feedbackChoice === \"down\"}", "反馈按压语义缺失"), ("role=\"status\"", "复制回执播报缺失"), ("textareaRef.current?.focus();", "引用焦点回填缺失"), ("disabled={retryBlocked !== null}", "重试禁用契约缺失"), ("onClick={() => onToggleFeedback(\"up\")}", "反馈回调缺失"), ("onClick={() => onToggleFeedback(\"down\")}", "反馈回调缺失"), ("onClick={onRetry}", "重试回调缺失"), ("onCopy", "复制回调缺失"))
        for fragment, message in checks: behaviors += expect(fragment in child or fragment in component, message)
        behaviors += expect(child.count('className="msg-action-btn"') + child.count("className={`msg-action-btn ") == 6, "图标按钮 class 契约变化")
        for mutation, label in ((TOOLBAR_MARKER.replace(' role="group" aria-label="消息操作"', ''), "缺少分组语义"), (TOOLBAR_MARKER.replace(' aria-label="消息操作"', ''), "缺少工具栏名称"), (TOOLBAR_MARKER.replace(' role="group"', ''), "缺少 group role")):
            mutated_component = child.replace(TOOLBAR_MARKER, mutation, 1)
            try:
                extract_toolbar_block(mutated_component)
            except ValueError:
                behaviors += 1
                continue
            raise ValueError(f"语义 mutation 未拒绝：{label}")
        mutations = ((f"{SCOPE}, body {{ color: var(--cpui-muted); }}", "逗号外部 selector"), (f"{SCOPE}-evil {{ color: var(--cpui-muted); }}", "前缀绕过"), (f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "media 越界"), (f"{SCOPE} * {{ color: var(--cpui-muted); }}", "通配后代"), (f"{SCOPE} {{ transition: all 0s ease; }}", "transition shorthand"), (f"{SCOPE} {{ animation: spin 0ms linear; }}", "animation shorthand"), (f"{SCOPE} {{ color: var(--cpui-muted) !IMPORTANT; }}", "important"), (f"{SCOPE} {{ background: URL(https://example.test/a); }}", "URL"), (f"{SCOPE} {{ color: RGB(0,0,0); }}", "RGB"), (f"{SCOPE} {{ color: reD; }}", "named color"))
        for mutation, label in mutations: behaviors += expect(bool(style_errors(mutation)), f"mutation 未拒绝：{label}")
        for mutation, label in (("{fetch(\"x\")}", "fetch"), ("{window.boss.request(\"x\")}", "bridge"), ("{setTimeout(() => {}, 1)}", "timer"), ("{postMessage(\"x\")}", "postMessage"), ("{document.querySelector(\"x\")}", "DOM query"), ("{new WebSocket(\"wss://x\")}", "WebSocket"), ("{eval(\"x\")}", "eval"), ("{import(\"x\")}", "dynamic import")):
            mutated_toolbar = extract_toolbar_block(inject_toolbar_runtime(child, mutation))
            behaviors += expect(bool(runtime_errors(mutated_toolbar)), f"真实工具栏 runtime mutation 未拒绝：{label}")
        legacy_mutations = (
            (app_style + "\n.msg-action-toolbar { opacity: .9; }", True),
            (replica_style + "\n.msg-action-btn { width: 27px; }", True),
            (app_style + "\n[class~=msg-action-toolbar] { opacity: 1; }", True),
            (replica_style + '\n[class*="msg-action-btn"] { width: 27px; }', True),
            (app_style + "\n:where(.msg-action-toolbar) { opacity: 1; }", True),
            (replica_style + r"\n.msg-action\2d btn { width: 27px; }", True),
            (app_style + "\n.msg-action-toolbar-extra { opacity: 1; }", False),
            (app_style + "\n.msg-row-agent:hover .msg-action-toolbar { opacity: 1; }", False),
        )
        for source, should_reject in legacy_mutations:
            if bool(legacy_errors(source)) != should_reject:
                raise ValueError("旧级联 selector mutation 未按预期处理")
            behaviors += 1
        behaviors += expect(not runtime_errors(toolbar) and "check_msg_toolbar_visual.py" in docs, "工具栏真实区块或技术文档契约失败")
    except (OSError, ValueError) as error:
        print(f"MsgToolbar visual 检查失败：{error}", file=sys.stderr); return 1
    print(f"MsgToolbar visual: {structures} structural checks, {behaviors} behavior checks passed"); return 0

if __name__ == "__main__": raise SystemExit(main())
