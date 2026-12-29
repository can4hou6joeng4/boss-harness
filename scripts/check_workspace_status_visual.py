#!/usr/bin/env python3
"""核对首页 workspace status 的 CPUI scoped 视觉边界。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/HomeView.tsx"
CHILD = ROOT / "apps/desktop/src/renderer/src/components/WorkspaceStatus.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/workspace-status.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = ".workspace-status-surface"
STATUS_MARKER = '<div className="workspace-status workspace-status-surface" role="status">'
ALLOWED_SELECTORS = frozenset((
    ".workspace-status-surface",
    ".workspace-status-surface > .status-dot",
    ".workspace-status-surface > .status-dot.preview",
    ".workspace-status-surface > .status-divider",
))
NAMED_COLORS = frozenset("aliceblue antiquewhite aqua aquamarine azure beige bisque black blue brown coral crimson cyan fuchsia gold goldenrod gray green grey indigo ivory khaki lavender lime magenta maroon navy olive orange orchid pink plum purple rebeccapurple red salmon silver tan teal tomato turquoise violet white yellow".split())
RUNTIME_PATTERNS = (
    (re.compile(r"\bfetch\s*\(", re.I), "fetch"),
    (re.compile(r"ipcRenderer|window\.boss|\b(?:ipc|rpc)\.invoke", re.I), "IPC/RPC"),
    (re.compile(r"\b(?:localStorage|sessionStorage)\b", re.I), "storage"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(", re.I), "timer"),
    (re.compile(r"\bpostMessage\s*\(", re.I), "postMessage"),
    (re.compile(r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML)", re.I), "HTML injection"),
    (re.compile(r"\b(?:querySelector|querySelectorAll|createElement)\s*\(", re.I), "DOM mutation/query"),
    (re.compile(r"\b(?:WebSocket|EventSource)\s*\(", re.I), "network socket"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I), "dynamic code"),
)
PURE_DISPLAY_PATTERNS = (
    (re.compile(r"\buse[A-Z]\w*\s*\(", re.I), "hook"),
    (re.compile(r"\bon[A-Z]\w*\s*=", re.I), "event handler"),
    (re.compile(r"\bref\s*=", re.I), "ref"),
    (re.compile(r"\b(?:window|document)\b", re.I), "DOM/global"),
    (re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I), "HTML injection"),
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
    depth = 0
    for char in prelude:
        if char in "([{": depth += 1
        elif char in ")]}":
            depth -= 1
            if depth < 0: raise ValueError("CSS selector 括号不匹配")
        if char == "," and depth == 0:
            result.append("".join(buffer).strip()); buffer = []
        else:
            buffer.append(char)
    if depth: raise ValueError("CSS selector 括号不匹配")
    result.append("".join(buffer).strip())
    return result

def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    for index in range(opening + 1, end):
        if text[index] == "{": depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0: return index
    return -1

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []
    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"): cursor += 1
            if cursor >= end: return
            opening = cleaned.find("{", cursor, end)
            if opening < 0: raise ValueError("CSS 花括号不完整")
            closing = matching_brace(cleaned, opening, end)
            if closing < 0: raise ValueError("CSS 花括号不完整")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                if not re.fullmatch(r"@media\s*\((?:max-width\s*:\s*699px|prefers-reduced-motion\s*:\s*reduce)\)", prelude, re.I):
                    raise ValueError("不允许的 at-rule：" + prelude)
                walk(opening + 1, closing, contexts + (re.sub(r"\s+", " ", prelude),))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError("越界或未登记 selector：" + prelude)
                if "{" in body or "}" in body: raise ValueError("CSS 规则体包含嵌套区块")
                result.append((prelude, body, contexts))
            cursor = closing + 1
    walk(0, len(cleaned), ())
    return result

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try: parsed = parse_rules(cleaned)
    except ValueError as error: return [str(error)]
    errors: list[str] = []
    if not parsed: errors.append("缺少样式规则")
    if re.search(r"@import\b|@font-face\b|\burl\s*\(|!\s*important\b", cleaned, re.I): errors.append("外部资源或 important")
    if re.search(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b[-+]?(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", cleaned, re.I): errors.append("无效动效时长")
    for _, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration: continue
            value = declaration.split(":", 1)[1]
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I): errors.append("硬编码颜色")
            if set(re.findall(r"(?<![-\w])([a-z]+)(?![-\w])", value, re.I)) & NAMED_COLORS: errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts): errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms\b", cleaned, re.I): errors.append("缺少 0.01ms")
    return errors

def runtime_diagnostics(source: str) -> list[str]:
    return [category for pattern, category in RUNTIME_PATTERNS if pattern.search(source)]

def pure_display_diagnostics(source: str) -> list[str]:
    return [category for pattern, category in PURE_DISPLAY_PATTERNS if pattern.search(source)]

def extract_status_block(source: str) -> str:
    start = source.find(STATUS_MARKER)
    if start < 0:
        raise ValueError("workspace status marker 缺失")
    end = source.find("</div>", start)
    if end < 0:
        raise ValueError("workspace status JSX 区块未闭合")
    return source[start:end + len("</div>")]

def inject_status_runtime(source: str, mutation: str) -> str:
    start = source.find(STATUS_MARKER)
    if start < 0:
        raise ValueError("workspace status marker 缺失")
    return source[:start] + source[start:].replace(STATUS_MARKER, STATUS_MARKER + mutation, 1)

def status_contract_ok(source: str) -> bool:
    try:
        block = extract_status_block(source)
    except ValueError:
        return False
    return (
        source.count(STATUS_MARKER) == 1
        and source.count("export interface WorkspaceStatusProps") == 1
        and source.count("preview: boolean") == 1
        and source.count("harnessUp: boolean") == 1
        and block.count('role="status"') == 1
        and block.count("<span") == 2
        and block.count('className="status-divider">·</span>') == 1
        and "界面预览 · 使用示例数据" in block
        and "已连接本地招聘 Harness" in block
        and "本地招聘 Harness 未连接" in block
        and "对外操作由你确认" in block
        and "新会话默认只读" in block
    )

def reject(style: str, expected: str, label: str) -> None:
    diagnostics = style_errors(style)
    if not any(expected in diagnostic for diagnostic in diagnostics):
        raise ValueError(f"mutation 未触发目标守卫：{label}；诊断={diagnostics}")

def main() -> int:
    try:
        component, child, style, docs = read(COMPONENT), read(CHILD), read(STYLE), read(DOCS)
        structures = 0
        structures += expect(component.count('import "../styles/workspace-status.css";') == 1, "样式导入必须唯一")
        structures += expect(component.count('import { WorkspaceStatus } from "../components/WorkspaceStatus";') == 1, "WorkspaceStatus import 必须唯一")
        structures += expect(component.count('<WorkspaceStatus preview={props.preview} harnessUp={props.harnessUp} />') == 1, "WorkspaceStatus 挂载必须唯一")
        structures += expect(component.count('className="workspace-status workspace-status-surface"') == 0, "HomeView 不得内联 workspace status")
        structures += expect(child.count(STATUS_MARKER) == 1 and status_contract_ok(child), "WorkspaceStatus 子组件契约不完整")
        structures += expect(len(parse_rules(style)) >= 4, "视觉规则过少")
        structures += expect(all(token in style for token in ("--cpui-muted", "--cpui-success", "--cpui-border", "--cpui-space-1", "--cpui-space-2", "--cpui-space-3")), "CPUI token 不完整")
        structures += expect("@media (max-width: 699px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败：" + str(style_errors(style)))
        behaviors = 0
        status = extract_status_block(child)
        contracts = (
            ('preview: boolean' in child, "preview props 缺失"),
            ('harnessUp: boolean' in child, "harnessUp props 缺失"),
            ('export function WorkspaceStatus({ preview, harnessUp }: WorkspaceStatusProps)' in child, "props 解构契约缺失"),
            ('preview ? "界面预览 · 使用示例数据"' in status, "preview 文案缺失"),
            ('harnessUp ? "已连接本地招聘 Harness" : "本地招聘 Harness 未连接"' in status, "Harness 三态文案缺失"),
            ('preview || !harnessUp ? "status-dot preview" : "status-dot"' in status, "status-dot preview 分支缺失"),
            ('<span className="status-divider">·</span>' in status, "status-divider 缺失"),
            ('role="status"' in status, "status role 缺失"),
        )
        for condition, message in contracts: behaviors += expect(condition, message)
        behaviors += expect(not runtime_diagnostics(status) and not pure_display_diagnostics(status), "组件存在危险 runtime 或交互能力")
        behaviors += expect("check_workspace_status_visual.py" in docs and "Harness 连接状态" in docs, "技术参考缺少 visual guard 说明")
        mutations = (
            (style.replace(".workspace-status-surface {", ".workspace-status-surface, body {", 1), "越界或未登记 selector", "逗号外部 selector"),
            (style.replace(".workspace-status-surface {", ".workspace-status-surface-evil {", 1), "越界或未登记 selector", "恶意前缀"),
            (style.replace(".workspace-status-surface > .status-divider {", ".workspace-status-surface > body {", 1), "越界或未登记 selector", "宽泛元素后代"),
            (style.replace("@media (max-width: 699px) {", "@media (orientation: portrait) {", 1), "不允许的 at-rule", "越界 media"),
            (style.replace("color: var(--cpui-muted);", "color: rgb(0,0,0);", 1), "硬编码颜色", "RGB color"),
            (style.replace("background: var(--cpui-success);", "background: rebeccapurple;", 1), "硬编码命名颜色", "named color"),
            (style.replace("transition-duration: 0.01ms;", "transition: none;", 1), "无效动效时长", "transition none"),
            (style.replace("transition-duration: 0.01ms;", "transition-duration: 0ms;", 1), "无效动效时长", "zero duration"),
            (style.replace("color: var(--cpui-muted);", "color: var(--cpui-muted) !IMPORTANT;", 1), "外部资源或 important", "important"),
            (style.replace("color: var(--cpui-muted);", "color: URL(https://example.test/a);", 1), "外部资源或 important", "URL"),
            (style.replace(".workspace-status-surface > .status-dot {", ".workspace-status-surface { & body {", 1), "CSS 花括号不完整", "nested CSS"),
        )
        for mutation, expected, label in mutations:
            reject(mutation, expected, label); behaviors += 1
        semantic_mutations = (
            (child.replace(' role="status"', "", 1), "缺少 status role"),
            (child.replace('<span className={preview || !harnessUp ? "status-dot preview" : "status-dot"} />', '<span className={preview || !harnessUp ? "status-dot preview" : "status-dot"} /><span />', 1), "状态点数量"),
            (child.replace("界面预览 · 使用示例数据", "固定文案", 1), "preview 文案"),
            (child.replace("preview: boolean", "preview: string", 1), "preview props 类型"),
        )
        for mutation, label in semantic_mutations:
            behaviors += expect(not status_contract_ok(mutation), "WorkspaceStatus 语义 mutation 未拒绝：" + label)
        for injected, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            mutated_status = extract_status_block(inject_status_runtime(child, injected))
            behaviors += expect(bool(runtime_diagnostics(mutated_status)), "runtime mutation 未拒绝：" + label)
        for injected, label in (("{useMemo(() => null)}", "hook"), (" onClick={() => null}", "event"), (" ref={null}", "ref"), (" dangerouslySetInnerHTML={{ __html: preview }}", "dynamic html")):
            mutated_status = extract_status_block(inject_status_runtime(child, injected))
            behaviors += expect(bool(pure_display_diagnostics(mutated_status)), "纯展示 mutation 未拒绝：" + label)
    except (OSError, ValueError) as error:
        print("Workspace status visual 检查失败：" + str(error), file=sys.stderr); return 1
    print("Workspace status visual: {} structural checks, {} behavior checks passed".format(structures, behaviors)); return 0

if __name__ == "__main__": raise SystemExit(main())
