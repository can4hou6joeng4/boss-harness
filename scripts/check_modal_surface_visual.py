#!/usr/bin/env python3
"""核对共享 ModalSurface 的 CPUI 视觉与可访问性契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/ModalSurface.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/modal-surface.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_modal_surface_visual.py"

BASE = frozenset((
    ".surface-backdrop",
    ".surface-dialog",
    ".surface-heading",
    ".surface-heading h2",
    ".surface-heading > .titlebar-btn:focus-visible",
    ".surface-dialog > .dialog-form",
    "html[data-motion=\"reduced\"] .surface-backdrop",
))
NARROW = "@media (max-width: 699px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
MOTION_ATTR = "html[data-motion=\"reduced\"]"
ALLOWED = {
    None: BASE,
    NARROW: frozenset((".surface-backdrop",)),
    REDUCED: frozenset((".surface-backdrop",)),
    MOTION_ATTR: frozenset(("html[data-motion=\"reduced\"] .surface-backdrop",)),
}
TOKENS = (
    "--cpui-scrim", "--cpui-motion-normal", "--cpui-space-6",
    "--cpui-space-5", "--cpui-space-4", "--cpui-space-3",
    "--cpui-space-2", "--cpui-modal-surface", "--cpui-border",
    "--cpui-foreground", "--cpui-focus-ring-width",
    "--cpui-focus-ring-color", "--cpui-focus-ring-offset",
)
ALLOWED_VARS = frozenset(("--radius-2xl", "--shadow-popup"))

RUNTIME_PATTERNS = (
    re.compile(r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestAnimationFrame|requestIdleCallback)\s*\(", re.I),
    re.compile(r"\b(?:window\.boss|window\.require|ipcRenderer|\b(?:ipc|rpc)\.invoke)\b", re.I),
    re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b|document\.cookie", re.I),
    re.compile(r"navigator\.clipboard|document\.(?:querySelector|querySelectorAll|getElementById|createElement|write|execCommand)", re.I),
    re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I),
    re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I),
    re.compile(r"\b(?:WebSocket|EventSource|XMLHttpRequest)\b|\bpostMessage\s*\(", re.I),
)
NEW_RUNTIME_PATTERNS = (
    re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(", re.I),
)

HEX_COLOR = re.compile(r"#[0-9a-f]{3,8}\b", re.I)
COLOR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\s*\(", re.I)


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def without_comments(css: str) -> str:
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
        elif char in ("'", '"'):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def parse_rules(css: str) -> list[tuple[str | None, str, str]]:
    cleaned = without_comments(css)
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
                raise ValueError("样式存在未闭合内容")
            prelude = cleaned[cursor:opening].strip()
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude).strip()
                if media is not None or normalized not in (NARROW, REDUCED):
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, normalized)
            else:
                if "{" in body or "}" in body:
                    raise ValueError("发现嵌套样式")
                if "," in prelude:
                    raise ValueError(f"禁止逗号分组 selector：{prelude}")
                selector = prelude.strip()
                if selector not in ALLOWED.get(media, frozenset()):
                    raise ValueError(f"未允许 selector：{selector}")
                result.append((media, selector, body.strip()))
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return result


def style_problems(css: str) -> list[str]:
    source = without_comments(css)
    problems: list[str] = []
    if re.search(r"!\s*important\b|@import\b|\burl\s*\(|\\", source, re.I):
        problems.append("样式包含外部资源、important 或 CSS 转义")
    try:
        rules = parse_rules(source)
    except ValueError as error:
        return [str(error)]
    seen: set[tuple[str | None, str]] = set()
    base_motion: set[str] = set()
    reduced_motion: set[str] = set()
    for media, selector, body in rules:
        key = (media, selector)
        if key in seen:
            problems.append(f"重复 selector：{selector}")
        seen.add(key)
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            name, value = (part.strip().lower() for part in declaration.split(":", 1))
            if name.startswith("--") and not name.startswith("--cpui-") and name not in ALLOWED_VARS:
                problems.append("未登记 CSS 变量")
            for variable in re.findall(r"var\(\s*(--[a-z0-9_-]+)", value):
                if not variable.startswith("--cpui-") and variable not in ALLOWED_VARS:
                    problems.append("未登记 CSS 变量")
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value):
                problems.append("样式包含硬编码颜色")
            if re.search(r"(?:^|\s)0+(?:\.0+)?(?:s|ms)\b", value, re.I):
                problems.append("样式包含零时长动效")
            if name in ("transition", "animation") and value == "none":
                problems.append("禁止禁用动效")
            if name.startswith("animation") or name.startswith("transition"):
                if media is None:
                    base_motion.add(name.split("-", 1)[0])
                elif media in (REDUCED, MOTION_ATTR):
                    if name not in ("animation-duration", "animation-iteration-count", "transition-duration"):
                        problems.append("减少动效区块只允许时长与迭代次数")
                    if name != "animation-iteration-count" and value != "0.01ms":
                        problems.append("减少动效必须使用 0.01ms")
                    reduced_motion.add(name.split("-", 1)[0])
                else:
                    problems.append("窄窗区块不得修改动效")
    if base_motion and not base_motion.issubset(reduced_motion):
        problems.append("基础动效缺少 reduced-motion 覆盖")
    return problems


def component_problems(component: str) -> list[str]:
    required = (
        'import "../styles/modal-surface.css";',
        'className="surface-backdrop"',
        'className={`surface-dialog ${className}`}',
        'role="dialog"',
        'aria-modal="true"',
        'aria-label={title}',
        'tabIndex={-1}',
        'ref={backdropRef}',
        'onMouseDown=',
        'pushModal(modalId.current, backdropRef.current)',
        'popModal(modalId.current)',
        'isTopModal(modalId.current)',
        'modalTriggerSource(',
    )
    problems = [f"组件缺少契约：{fragment}" for fragment in required if component.count(fragment) < 1]
    allowed_component_runtime = tuple(pattern for pattern in RUNTIME_PATTERNS if "fetch|setTimeout" not in pattern.pattern and "requestAnimationFrame" not in pattern.pattern)
    if any(pattern.search(component) for pattern in allowed_component_runtime) or any(pattern.search(component) for pattern in NEW_RUNTIME_PATTERNS):
        problems.append("组件出现未登记 runtime 能力")
    return problems


def check() -> tuple[int, int]:
    component, style, replica, docs = (read(path) for path in (COMPONENT, STYLE, REPLICA, DOCS))
    component_errors = component_problems(component)
    if component_errors:
        raise ValueError("；".join(component_errors))
    if any(selector in replica for selector in (".surface-backdrop", ".surface-dialog", ".surface-heading")):
        raise ValueError("replica.css 残留 ModalSurface 基础选择器")
    style_errors = style_problems(style)
    if style_errors:
        raise ValueError("样式契约失败：" + "；".join(style_errors))
    for token in TOKENS:
        if token not in style:
            raise ValueError(f"缺少 CPUI token：{token}")
    for fragment in (
        "background: color-mix(in srgb, var(--cpui-scrim) 40%, transparent);",
        "background: var(--cpui-modal-surface);",
        "max-height: 80vh;",
        "animation: fadeIn var(--cpui-motion-normal);",
        "animation-duration: 0.01ms;",
        "transition-duration: 0.01ms;",
    ):
        if fragment not in style:
            raise ValueError(f"样式缺少关键声明：{fragment}")
    rules = parse_rules(style)
    structure = len(TOKENS) + len(rules) + 10
    behavior = 0
    component_mutations = (
        component.replace('aria-modal="true"', 'aria-modal="false"', 1),
        component.replace('className="surface-backdrop"', 'className="backdrop"', 1),
        component.replace('import "../styles/modal-surface.css";', "", 1),
        component + "\nwindow.boss.request('x');",
        component + "\nsetTimeout(() => {}, 1);",
    )
    for mutation in component_mutations:
        if not component_problems(mutation):
            raise ValueError("组件变异未拒绝")
        behavior += 1
    style_mutations = (
        style + "\nbody { color: var(--cpui-foreground); }",
        style.replace("background: var(--cpui-modal-surface);", "background: #fff;", 1),
        style.replace("var(--cpui-modal-surface)", "var(--legacy-surface)", 1),
        style.replace(NARROW, "@media (max-width: 700px)", 1),
        style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1),
        style + "\n.surface-backdrop { background-image: url(https://example.test/x); }",
        style + "\n.surface-dialog body { color: var(--cpui-foreground); }",
    )
    for mutation in style_mutations:
        if not style_problems(mutation):
            raise ValueError("样式变异未拒绝")
        behavior += 1
    if f"`{SCRIPT}`" not in docs:
        raise ValueError("技术参考缺少守卫小节")
    require_documented_counts(docs, DOCS, SCRIPT, structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check()
    except (OSError, ValueError) as error:
        print(f"ModalSurface visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"ModalSurface visual: {structure} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
