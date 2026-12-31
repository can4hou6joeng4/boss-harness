#!/usr/bin/env python3
"""核对聊天工具块与思考块的 CPUI scoped 视觉边界和展开契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402
from legacy_cascade import parse_rules as parse_legacy_rules, selector_mentions_class  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
THINKING_BLOCK = ROOT / "apps/desktop/src/renderer/src/components/ThinkingBlock.tsx"
SOURCE_REFERENCE = ROOT / "apps/desktop/src/renderer/src/components/ToolSourceReference.tsx"
OUTCOME_META = ROOT / "apps/desktop/src/renderer/src/components/ToolOutcomeMeta.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/chat-blocks.css"
APP = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
LEGACY_FILES = (APP, REPLICA)
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCRIPT = "check_chat_blocks_visual.py"
THINKING = ".thinking-block-surface"
TOOL = ".tool-block-surface"
ROOTS = (THINKING, TOOL)
THINKING_ROOT_TAG = '<details className="thinking-block thinking-block-surface" onToggle={event => onToggle(event.currentTarget.open)}>'
THINKING_SUMMARY_TAG = '<summary className="thinking-summary">'
THINKING_ICON = '<IconSparkles size={12} style={{ color: "var(--accent-color)" }} />'
THINKING_TIME_TEXT = '<span>{timeText}</span>'
THINKING_CONTENT = '<div className="thinking-content">{content}</div>'
THINKING_PROPS = (
    "timeText: string;",
    "content?: string;",
    "onToggle: (open: boolean) => void;",
)
OUTCOME_META_PROPS = (
    "errorCode?: string;",
    "recoveryAction?: string;",
    "onLogin?: () => void;",
)
OUTCOME_META_ERROR = '<div className="tool-outcome-meta"><span>错误码</span><code>{errorCode}</code></div>'
OUTCOME_META_RECOVERY = '<div className="tool-outcome-meta"><span>恢复建议</span><span>{recoveryAction}</span></div>'
OUTCOME_META_LOGIN = '<button type="button" className="tool-login-action" onClick={onLogin}>重新登录</button>'
OUTCOME_META_LOGIN_GATE = "{onLogin && isLoginPauseCode(errorCode) && " + OUTCOME_META_LOGIN + "}"
OUTCOME_META_BODY = (
    "export function ToolOutcomeMeta({ errorCode, recoveryAction, onLogin }: ToolOutcomeMetaProps) {\n"
    "  return <>\n"
    "    {errorCode && " + OUTCOME_META_ERROR + "}\n"
    "    {recoveryAction && " + OUTCOME_META_RECOVERY + "}\n"
    "    " + OUTCOME_META_LOGIN_GATE + "\n"
    "  </>;\n"
    "}"
)
HOOKS_PATTERN = r"\b(?:useState|useReducer|useEffect|useRef|useMemo|useCallback|useLayoutEffect|useContext|useId|useSyncExternalStore|useTransition|useDeferredValue|useImperativeHandle|useDebugValue|useInsertionEffect|useOptimistic|useActionState|useFormStatus)\s*\("
NAMED_COLORS = frozenset("red blue green black white cyan yellow orange purple gray grey magenta lime navy teal olive maroon silver rebeccapurple".split())
RUNTIME_PATTERNS = (
    r"fetch\s*\(", r"ipcRenderer", r"window\.boss",
    r"(?:localStorage|sessionStorage)", r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(",
    r"postMessage\s*\(", r"(?:innerHTML|outerHTML|insertAdjacentHTML)",
    r"(?:querySelector|querySelectorAll|getElementById|getElementsByClassName|getElementsByTagName)\s*\(",
    r"\bdocument\.body\b", r"createElement\s*\(",
    r"WebSocket\s*\(", r"XMLHttpRequest", r"indexedDB",
    r"\beval\s*\(", r"\bnew\s+Function\s*\(", r"\bimport\s*\(",
)
LEGACY_CLASSES = (
    "thinking-block",
    "thinking-summary",
    "thinking-content",
    "tool-block",
    "tool-summary",
    "tool-outcome-badge",
    "tool-outcome-meta",
    "tool-code-preview",
)
LEGACY_ALLOWED: frozenset[str] = frozenset()
REQUIRED_DECLARATIONS = {
    (THINKING, ()): (
        ("background", "transparent"),
        ("border", "0"),
        ("border-bottom", "1px solid var(--cpui-border)"),
        ("border-radius", "0"),
        ("padding", "0 0 11px"),
        ("font-size", "12px"),
        ("color", "var(--cpui-muted)"),
    ),
    (THINKING + " .thinking-summary", ()): (
        ("padding", "0"),
        ("cursor", "pointer"),
        ("display", "flex"),
        ("align-items", "center"),
        ("gap", "var(--cpui-space-2)"),
        ("user-select", "none"),
        ("color", "var(--cpui-muted)"),
        ("font-size", "12px"),
        ("transition", "color var(--cpui-motion-fast)"),
    ),
    (THINKING + " .thinking-content", ()): (
        ("margin-top", "8px"),
        ("padding", "10px 0 0"),
        ("border", "0"),
        ("background", "transparent"),
        ("color", "var(--cpui-muted)"),
        ("font-size", "12px"),
        ("line-height", "1.8"),
        ("white-space", "pre-wrap"),
        ("font-family", "var(--font-mono)"),
    ),
    (TOOL, ()): (
        ("background", "var(--cpui-surface)"),
        ("border", "1px solid var(--cpui-border)"),
        ("border-radius", "var(--radius-md)"),
        ("padding", "8px 12px"),
        ("color", "var(--cpui-foreground)"),
        ("font-size", "12px"),
    ),
    (TOOL + " .tool-timing-surface + .tool-outcome-badge", ()): (
        ("margin-left", "0"),
    ),
}
ALLOWED_VARS = frozenset(("--font-mono", "--radius-sm", "--radius-md", "--radius-full"))

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def legacy_errors(app_css: str, replica_css: str) -> list[str]:
    errors: list[str] = []
    for name, css in (("app.css", app_css), ("replica.css", replica_css)):
        for rule in parse_legacy_rules(css):
            for token in LEGACY_CLASSES:
                if token in LEGACY_ALLOWED:
                    continue
                if selector_mentions_class(rule.selector, token):
                    errors.append(f"{name} 残留旧级联：{rule.selector}")
    return errors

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
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            result.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    result.append("".join(buffer).strip())
    return result

def selector_is_scoped(selector: str) -> bool:
    root = next((root for root in ROOTS if selector.startswith(root)), None)
    if root is None or selector == root:
        return selector in ROOTS
    remainder = selector[len(root):]
    if not remainder or remainder[0] not in " .:[]>+~#	":
        return False
    if re.search(r"(?:^|[ >+~])(?:body|html|main|section|article|button)(?=$|[ >+~.#:\[])", remainder, re.I):
        return False
    if re.search(r":(?:is|where|has)\s*\(", remainder, re.I):
        return False
    safe_elements = {"strong", "code", "span", "svg"}
    if re.search(r"\b(?:strong|code|span|svg)\b", remainder, re.I):
        remainder = re.sub(r"(?<![.#:])\b(?:strong|code|span|svg)\b", ".safe-element", remainder, flags=re.I)
    compounds = [part for part in re.split(r"\s*(?:>|\+|~|\s)\s*", remainder.strip()) if part]
    return all(compound and (compound[0] in ".:#[" or compound.lower() in safe_elements) for compound in compounds)

def matching_brace(text: str, opening: int) -> int:
    depth = 1
    for index in range(opening + 1, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1

def parse_rules(css: str) -> list[tuple[str, str, tuple[str, ...]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str, tuple[str, ...]]] = []

    def walk(start: int, end: int, contexts: tuple[str, ...]) -> None:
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
            if prelude.startswith("@"):
                if not re.fullmatch(r"@media\s*\((?:max-width\s*:\s*640px|prefers-reduced-motion\s*:\s*reduce)\)", prelude, re.I):
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, contexts + (re.sub(r"\s+", " ", prelude),))
            else:
                selectors = split_selectors(prelude)
                if not selectors or any(not selector_is_scoped(selector) for selector in selectors):
                    raise ValueError(f"越界 selector：{prelude}")
                if any("*" in selector for selector in selectors):
                    raise ValueError(f"禁止通配 selector：{prelude}")
                result.append((prelude, cleaned[opening + 1:closing], contexts))
            cursor = closing + 1

    walk(0, len(cleaned), ())
    return result

def style_errors(style: str) -> list[str]:
    cleaned = strip_comments(style)
    try:
        parsed = parse_rules(cleaned)
    except ValueError as error:
        return [str(error)]
    errors: list[str] = []
    if not parsed:
        errors.append("缺少样式规则")
    if re.search(r"@import|@font-face|\burl\s*\(|!\s*important", cleaned, re.I):
        errors.append("外部资源或 important")
    if re.search(r"(?:transition|animation)\s*:\s*none\b|(?:transition|animation)(?:-duration|-delay)?\s*:[^;{}]*\b[-+]?(?:0+(?:\.0+)?|\.[0]+)\s*(?:s|ms)\b", cleaned, re.I):
        errors.append("无效动效时长")
    for _, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            if re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", value, re.I):
                errors.append("硬编码颜色")
            if {word.lower() for word in re.findall(r"[A-Za-z-]+", value)} & NAMED_COLORS:
                errors.append("硬编码命名颜色")
    if not any("prefers-reduced-motion" in context for _, _, contexts in parsed for context in contexts):
        errors.append("缺少 reduced-motion")
    if not re.search(r"(?:transition|animation)-duration\s*:\s*0\.01ms", cleaned):
        errors.append("缺少 0.01ms")
    for _, body, _ in parsed:
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            value = declaration.split(":", 1)[1]
            for variable in re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", value):
                if variable.startswith("--cpui-") or variable in ALLOWED_VARS:
                    continue
                errors.append(f"未登记变量：{variable}")
    return errors

def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]


def thinking_block_errors(source: str) -> list[str]:
    errors: list[str] = []
    props = re.search(r"export interface ThinkingBlockProps\s*\{(.*?)\}", source, re.S)
    if not props or not all(field in props.group(1) for field in THINKING_PROPS):
        errors.append("思考块 props 契约缺失")
    if source.count(THINKING_ROOT_TAG) != 1:
        errors.append("思考块根节点或展开回调契约缺失或重复")
    if source.count(THINKING_SUMMARY_TAG) != 1:
        errors.append("思考块摘要契约缺失或重复")
    if source.count(THINKING_ICON) != 1:
        errors.append("思考块图标契约缺失或重复")
    if source.count(THINKING_TIME_TEXT) != 1:
        errors.append("思考块时间文本契约缺失或重复")
    if source.count("{content && (") != 1 or source.count(THINKING_CONTENT) != 1:
        errors.append("思考块内容门禁或容器契约缺失")
    return errors


def outcome_meta_errors(source: str) -> list[str]:
    errors: list[str] = []
    props = re.search(r"export interface ToolOutcomeMetaProps\s*\{(.*?)\}", source, re.S)
    if not props or not all(field in props.group(1) for field in OUTCOME_META_PROPS):
        errors.append("工具结果元数据 props 契约缺失")
    if OUTCOME_META_BODY not in source:
        errors.append("工具结果元数据 DOM 结构漂移")
    if source.count("{errorCode && " + OUTCOME_META_ERROR) != 1:
        errors.append("错误码元数据契约缺失或重复")
    if source.count("{recoveryAction && " + OUTCOME_META_RECOVERY) != 1:
        errors.append("恢复建议元数据契约缺失或重复")
    if 'import { isLoginPauseCode } from "../data/loginPause";' not in source:
        errors.append("登录暂停码导入缺失")
    if source.count(OUTCOME_META_LOGIN_GATE) != 1:
        errors.append("登录入口契约缺失或重复")
    recovery_index = source.find(OUTCOME_META_RECOVERY)
    login_index = source.find(OUTCOME_META_LOGIN)
    if recovery_index >= 0 and login_index >= 0 and login_index < recovery_index:
        errors.append("工具结果元数据顺序错误")
    error_index = source.find(OUTCOME_META_ERROR)
    recovery_index = source.find(OUTCOME_META_RECOVERY)
    if error_index >= 0 and recovery_index >= 0 and error_index > recovery_index:
        errors.append("工具结果元数据顺序错误")
    return errors


def declaration_errors(style: str) -> list[str]:
    parsed = parse_rules(style)
    errors: list[str] = []
    for (selector, contexts), expected in REQUIRED_DECLARATIONS.items():
        matching = [
            (body, rule_contexts)
            for prelude, body, rule_contexts in parsed
            if prelude == selector and rule_contexts == contexts
        ]
        if len(matching) != 1:
            errors.append(f"声明快照缺失或重复：{selector}")
            continue
        body, _ = matching[0]
        actual: list[tuple[str, str]] = []
        for chunk in body.split(";"):
            if ":" not in chunk:
                continue
            name, value = chunk.split(":", 1)
            actual.append((name.strip().lower(), " ".join(value.split())))
        if len(actual) != len(expected) or set(actual) != set(expected):
            errors.append(f"声明漂移：{selector}")
    return errors

def marker_block(component: str, marker: str) -> str:
    start = component.find(marker)
    if start < 0:
        raise ValueError(f"缺少 marker：{marker}")
    end = component.find("</details>", start)
    if end < 0:
        raise ValueError(f"marker 未闭合：{marker}")
    return component[start:end]

def main() -> int:
    try:
        component = read(COMPONENT)
        thinking_block_source = read(THINKING_BLOCK)
        source_reference = read(SOURCE_REFERENCE)
        outcome_meta_source = read(OUTCOME_META)
        chat_source = component + "\n" + thinking_block_source + "\n" + source_reference + "\n" + outcome_meta_source
        style = read(STYLE)
        app_css = read(APP)
        replica_css = read(REPLICA)
        docs = read(DOCS)
        manifest = read(MANIFEST)
        structures = 0
        structures += expect(component.count('import "../styles/chat-blocks.css";') == 1, "样式导入必须唯一")
        structures += expect('import { ThinkingBlock } from "../components/ThinkingBlock";' in component, "思考块组件导入缺失")
        structures += expect(component.count("<ThinkingBlock") == 1, "ThinkingBlock 挂载必须唯一")
        structures += expect(component.count("thinking-block thinking-block-surface") == 0, "旧思考块 JSX 应从父层移除")
        structures += expect(thinking_block_source.count("export interface ThinkingBlockProps") == 1, "ThinkingBlock props 接口必须唯一")
        structures += expect(thinking_block_source.count(THINKING_ROOT_TAG) == 1, "思考块 marker 必须唯一")
        structures += expect(component.count('className="tool-block tool-result-surface tool-block-surface"') == 1, "工具块 marker 必须唯一")
        structures += expect(component.count("<ToolSourceReference") == 1, "ToolSourceReference 挂载必须唯一")
        structures += expect(source_reference.count("export interface ToolSourceReferenceProps") == 1, "ToolSourceReference props 接口必须唯一")
        structures += expect(all(token in source_reference for token in ("tool-source-reference", "来源编号", "<code>{sourceRef}</code>", "查询于 {queriedAtText}")), "工具来源引用 DOM 契约缺失")
        structures += expect(not re.search(r"(?m)^\s*\.tool-source-reference(?:\s|[.{:#\[])", replica_css), "replica.css 残留工具来源引用旧规则")
        structures += expect('import { ToolOutcomeMeta } from "../components/ToolOutcomeMeta";' in component, "工具结果元数据组件导入缺失")
        structures += expect(component.count("<ToolOutcomeMeta") == 1, "ToolOutcomeMeta 挂载必须唯一")
        structures += expect(component.count('className="tool-outcome-meta"') == 0, "旧工具结果元数据 JSX 应从父层移除")
        structures += expect(outcome_meta_source.count("export interface ToolOutcomeMetaProps") == 1, "ToolOutcomeMeta props 接口必须唯一")
        parsed = parse_rules(style)
        structures += expect(len(parsed) >= 15, f"视觉规则过少：{len(parsed)}")
        structures += expect(all(token in style for token in ("--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted", "--cpui-warning", "--cpui-danger", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-motion-fast")), "CPUI token 不完整")
        structures += expect("@media (max-width: 640px)" in style and "@media (prefers-reduced-motion: reduce)" in style, "响应式或 reduced-motion 缺失")
        structures += expect(not style_errors(style), "样式安全边界失败")
        structures += expect(not legacy_errors(app_css, replica_css), "旧级联回流")
        structures += expect(not declaration_errors(style), "scoped 声明快照漂移")
        structures += expect(bool(declaration_errors(style.replace("margin-left: 0;", "margin-left: auto;", 1))), "tool-timing 桥接 mutation 未拒绝")
        structures += expect(
            f"Verify ChatBlocks visual contract  scripts/{SCRIPT}" in manifest,
            "manifest 未接线 ChatBlocks 守卫",
        )
        tool_block = marker_block(component, 'className="tool-block tool-result-surface tool-block-surface"')
        behaviors = 0
        for fragment, message in (("onToggle={open => rememberBlock(item.id, \"thinking\", open)}", "思考块展开记忆缺失"), ("rememberBlock(item.id, \"tool\", event.currentTarget.open)", "工具块展开记忆缺失"), ("reveal(\"details.thinking-block\", folded.thinking)", "思考块定位缺失"), ("reveal(\"details.tool-block\", folded.tool)", "工具块定位缺失"), ("querySelectorAll<HTMLDetailsElement>(\"details.tool-block, details.thinking-block\")", "折叠恢复扫描缺失"), ("<ToolTiming toolUse={item.toolUse} />", "ToolTiming 接线缺失"), ("<ToolResultDetails output={item.toolUse.output} resultRef={item.toolUse.resultRef} />", "ToolResultDetails 接线缺失"), ("item.toolUse.source", "来源元数据契约缺失"), ("<ToolSourceReference sourceRef={item.toolUse.source.ref} queriedAtText={sourceQueriedAt} />", "来源引用组件接线缺失"), ("<ToolOutcomeMeta errorCode={item.toolUse.errorCode} recoveryAction={item.toolUse.recoveryAction} onLogin={onLogin} />", "工具结果元数据组件接线缺失"), ("(item.toolUse.errorCode || item.toolUse.recoveryAction) && (", "工具结果元数据父层门禁缺失"), ("item.toolUse.result", "工具结果契约缺失")):
            behaviors += expect(fragment in component, message)
        behaviors += expect(not thinking_block_errors(thinking_block_source), "思考块展示契约缺失")
        behaviors += expect(not runtime_errors(thinking_block_source), "思考块新增危险 runtime")
        behaviors += expect(not re.search(r"\b(?:MessageItem|expansionMemory|rememberBlock|thinkingTime|thinkingContent)\b", thinking_block_source), "思考块组件不得接收业务对象或状态")
        behaviors += expect(not re.search(r"\b(?:useState|useReducer|useEffect|useRef|useMemo|useCallback|useLayoutEffect)\s*\(", thinking_block_source), "思考块组件不得使用状态 hooks")
        behaviors += expect("{item.thinkingTime && (" in component and "timeText={item.thinkingTime}" in component and "content={item.thinkingContent}" in component, "思考块父层门禁或数据投影缺失")
        behaviors += expect(not runtime_errors(tool_block), "工具块新增危险 runtime")
        behaviors += expect(not runtime_errors(source_reference), "来源引用组件新增危险 runtime")
        behaviors += expect(not outcome_meta_errors(outcome_meta_source), "工具结果元数据展示契约缺失")
        behaviors += expect(not runtime_errors(outcome_meta_source), "工具结果元数据组件新增危险 runtime")
        behaviors += expect(not re.search(r"\b(?:MessageItem|ToolUse|toolUse|item)\b", outcome_meta_source), "工具结果元数据组件不得接收业务对象或状态")
        behaviors += expect(not re.search(HOOKS_PATTERN, outcome_meta_source), "工具结果元数据组件不得使用状态 hooks")
        behaviors += expect(not re.search(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", chat_source), "新增危险 DOM")
        behaviors += expect(SCRIPT in docs, "技术参考缺少 ChatBlocks guard")
        legacy_mutations = (
            ("app.css", "\n.thinking-block { padding: 0; }", True, "app.css thinking 旧规则回流"),
            ("app.css", "\n.tool-block { padding: 8px 12px; }", True, "app.css tool 旧规则回流"),
            ("app.css", "\n.tool-outcome-badge { margin-left: auto; }", True, "app.css 徽标旧规则回流"),
            ("replica.css", "\n.thinking-content { padding: 10px 0 0; }", True, "replica.css thinking 旧规则回流"),
            ("replica.css", "\n.thinking-summary:hover { color: var(--cpui-foreground); }", True, "replica.css hover 回流"),
            ("replica.css", '\n[class~="tool-code-preview"] { padding: 6px; }', True, "属性 selector 回流"),
            ("replica.css", "\n:where(.tool-block) { padding: 8px 12px; }", True, ":where 回流"),
            ("app.css", "\n.tool-block-extra { padding: 8px 12px; }", False, "相似 class 不误报"),
            ("app.css", "\n.thinking-block-extra { padding: 0; }", False, "相似 thinking class 不误报"),
        )
        for name, addition, should_reject, label in legacy_mutations:
            mutated_app = app_css + addition if name == "app.css" else app_css
            mutated_replica = replica_css + addition if name == "replica.css" else replica_css
            rejected = bool(legacy_errors(mutated_app, mutated_replica))
            behaviors += expect(rejected == should_reject, f"旧级联 mutation 结果不符：{label}")
        style_mutations = (
            ("\n.thinking-block-surface { background: var(--cpui-surface); }", "thinking 背景漂移"),
            ("\n.tool-block-surface { border-color: var(--cpui-border); }", "tool 边框漂移"),
            ("\n.tool-block-surface .tool-timing-surface + .tool-outcome-badge { margin-left: auto; }", "tool-timing 桥接漂移"),
            ("\n.tool-block-surface .tool-outcome-badge { color: #fff; }", "硬编码颜色"),
            ("\n.tool-block-surface .tool-outcome-badge { color: var(--text-main); }", "旧变量"),
        )
        for mutation, label in style_mutations:
            mutated = style + mutation
            rejected = bool(style_errors(mutated) or declaration_errors(mutated))
            behaviors += expect(rejected, f"scoped mutation 未拒绝：{label}")
        for mutation, label in ((f"{THINKING}, body {{ color: var(--cpui-muted); }}", "逗号外部 selector"), (f"{TOOL}-evil {{ color: var(--cpui-muted); }}", "前缀绕过"), (f"@media (max-width: 640px) {{ body {{ color: var(--cpui-muted); }} }}", "media 越界"), (f"{TOOL} * {{ color: var(--cpui-muted); }}", "通配后代"), (f"{TOOL} {{ transition: all 0s ease; }}", "transition shorthand"), (f"{THINKING} {{ animation: spin 0ms linear; }}", "animation shorthand"), (f"{TOOL} {{ color: var(--cpui-muted) !IMPORTANT; }}", "important"), (f"{TOOL} {{ background: URL(https://example.test/a); }}", "URL"), (f"{TOOL} {{ color: RGB(0,0,0); }}", "RGB"), (f"{TOOL} {{ color: reD; }}", "named color")):
            behaviors += expect(bool(style_errors(mutation)), f"mutation 未拒绝：{label}")
        for mutation, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            behaviors += expect(bool(runtime_errors(mutation)), f"runtime mutation 未拒绝：{label}")
        thinking_block_mutations = (
            (thinking_block_source.replace(" onToggle={event => onToggle(event.currentTarget.open)}", "", 1), "展开回调", "根节点或展开回调"),
            (thinking_block_source.replace("timeText: string;", "message: MessageItem;", 1), "props 时间", "props 契约"),
            (thinking_block_source.replace("content?: string;", "content: unknown;", 1), "props 内容", "props 契约"),
            (thinking_block_source.replace("onToggle: (open: boolean) => void;", "onToggle: () => void;", 1), "props 回调", "props 契约"),
            (thinking_block_source.replace(THINKING_SUMMARY_TAG, '<div className="thinking-summary">', 1), "摘要", "摘要契约"),
            (thinking_block_source.replace(THINKING_ICON, "<IconSparkles size={12} />", 1), "图标", "图标契约"),
            (thinking_block_source.replace(THINKING_TIME_TEXT, "<span>{content}</span>", 1), "时间文本", "时间文本契约"),
            (thinking_block_source.replace("content && (", "true && (", 1), "内容门禁", "内容门禁或容器"),
            (thinking_block_source.replace(THINKING_CONTENT, '<div className="thinking-content-extra">{content}</div>', 1), "内容容器", "内容门禁或容器"),
        )
        for mutation, label, expected_error in thinking_block_mutations:
            errors = thinking_block_errors(mutation)
            behaviors += expect(any(expected_error in error for error in errors), f"思考块 mutation 未拒绝：{label}，得到 {errors}")
        outcome_meta_mutations = (
            (outcome_meta_source.replace("errorCode?: string;", "toolUse: unknown;", 1), "props 错误码", "props 契约"),
            (outcome_meta_source.replace("recoveryAction?: string;", "recoveryAction: unknown;", 1), "props 恢复建议", "props 契约"),
            (outcome_meta_source.replace("onLogin?: () => void;", "onLogin?: unknown;", 1), "props 登录回调", "props 契约"),
            (outcome_meta_source.replace(OUTCOME_META_LOGIN_GATE, "{onLogin && " + OUTCOME_META_LOGIN + "}", 1), "登录门禁", "登录入口契约"),
            (outcome_meta_source.replace("{errorCode && " + OUTCOME_META_ERROR + "}", OUTCOME_META_ERROR, 1), "错误码门禁", "错误码元数据"),
            (outcome_meta_source.replace("{recoveryAction && " + OUTCOME_META_RECOVERY + "}", OUTCOME_META_RECOVERY, 1), "恢复建议门禁", "恢复建议元数据"),
            (outcome_meta_source.replace("<span>恢复建议</span><span>{recoveryAction}</span>", "<span>恢复建议</span><code>{recoveryAction}</code>", 1), "恢复建议元素", "恢复建议元数据"),
            (outcome_meta_source.replace('className="tool-outcome-meta"><span>错误码', 'className="tool-outcome-meta-extra"><span>错误码', 1), "错误码 class", "错误码元数据"),
            (outcome_meta_source.replace("    {errorCode && " + OUTCOME_META_ERROR + "}\n", "", 1), "错误码缺失", "错误码元数据"),
            (outcome_meta_source.replace("  return <>\n", "  return <div>\n", 1).replace("  </>;", "  </div>;", 1), "额外包裹层", "DOM 结构漂移"),
            (outcome_meta_source.replace("  </>;", "    <span>额外</span>\n  </>;", 1), "额外节点", "DOM 结构漂移"),
        )
        for mutation, label, expected_error in outcome_meta_mutations:
            errors = outcome_meta_errors(mutation)
            behaviors += expect(any(expected_error in error for error in errors), f"工具结果元数据 mutation 未拒绝：{label}，得到 {errors}")
        swapped = outcome_meta_source.replace(
            "{errorCode && " + OUTCOME_META_ERROR + "}\n    " + "{recoveryAction && " + OUTCOME_META_RECOVERY + "}",
            "{recoveryAction && " + OUTCOME_META_RECOVERY + "}\n    " + "{errorCode && " + OUTCOME_META_ERROR + "}",
            1,
        )
        behaviors += expect(any("顺序错误" in error for error in outcome_meta_errors(swapped)), "工具结果元数据顺序 mutation 未拒绝")
        for mutation, label in (("document.getElementById(\"x\")", "getElementById"), ("document.body", "document.body"), ("new XMLHttpRequest()", "XHR"), ("indexedDB.open(\"x\")", "indexedDB"), ("new Function(\"x\")", "Function")):
            behaviors += expect(bool(runtime_errors(mutation)), f"runtime mutation 未拒绝：{label}")
        for mutation in ("useContext(Ctx)", "useId()"):
            behaviors += expect(bool(re.search(HOOKS_PATTERN, mutation)), f"hooks mutation 未拒绝：{mutation}")
        behaviors += expect(bool(runtime_errors(thinking_block_source + " fetch(\"x\")")), "runtime mutation matrix 缺失")
        require_documented_counts(docs, str(DOCS), SCRIPT, structures, behaviors)
    except (OSError, ValueError) as error:
        print(f"ChatBlocks visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ChatBlocks visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
