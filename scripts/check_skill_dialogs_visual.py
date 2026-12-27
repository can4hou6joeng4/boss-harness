#!/usr/bin/env python3
"""核对技能弹窗三件套的 CPUI 纯视觉切片与既有提交/删除/关闭焦点契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

CREATE = "apps/desktop/src/renderer/src/components/CreateSkillDialog.tsx"
EDIT = "apps/desktop/src/renderer/src/components/EditSkillDialog.tsx"
DELETE = "apps/desktop/src/renderer/src/components/DeleteSkillDialog.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/skill-dialogs.css"
LEGACY_STYLE = "apps/desktop/src/renderer/src/styles/skill-editor.css"
REPLICA = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_skill_dialogs_visual.py"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
BASE_SELECTORS = frozenset((
    ".skill-dialog-surface",
    ".skill-dialog-surface .dialog-note",
    ".skill-dialog-surface .skill-editor-path",
    ".skill-dialog-surface .skill-editor-hint",
    ".skill-dialog-surface .skill-editor-path code",
    ".skill-dialog-surface label",
    ".skill-dialog-surface label input",
    ".skill-dialog-surface label input:focus-visible",
    ".skill-dialog-surface .skill-editor-path",
    ".skill-dialog-surface textarea",
    ".skill-dialog-surface textarea:focus-visible",
    ".skill-dialog-surface label input:disabled",
    ".skill-dialog-surface textarea:disabled",
    ".skill-dialog-surface .skill-editor-count",
    ".skill-dialog-surface .skill-editor-count.is-over",
    ".skill-dialog-surface .skill-editor-warning",
    ".skill-dialog-surface .skill-editor-error",
    ".skill-dialog-surface .dialog-actions",
    ".skill-dialog-surface .dialog-actions button",
    ".skill-dialog-surface .dialog-actions button:disabled",
    ".skill-dialog-surface .dialog-actions button:focus-visible",
))
NARROW_SELECTORS = frozenset((".skill-dialog-surface .dialog-actions",))
REDUCED_SELECTORS = frozenset((
    ".skill-dialog-surface",
    ".skill-dialog-surface textarea",
    ".skill-dialog-surface label input",
))
ALLOWED_MEDIA = {None: BASE_SELECTORS, NARROW: NARROW_SELECTORS, REDUCED: REDUCED_SELECTORS}
TOKENS = (
    "--cpui-surface", "--cpui-border", "--cpui-foreground", "--cpui-muted",
    "--cpui-warning", "--cpui-danger", "--cpui-space-1", "--cpui-space-2",
    "--cpui-space-3", "--cpui-control-height-sm", "--cpui-focus-ring-width",
    "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-motion-fast",
)
ALLOWED_VARS = frozenset(("--radius-sm",))
RUNTIME_PATTERNS = (
    re.compile(r"\b(?:fetch|setTimeout|setInterval|queueMicrotask|requestAnimationFrame|requestIdleCallback)\s*\(", re.I),
    re.compile(r"\b(?:window\.boss|window\.require|ipcRenderer|(?:ipc|rpc)\.invoke)\b", re.I),
    re.compile(r"\b(?:localStorage|sessionStorage|indexedDB)\b|document\.cookie", re.I),
    re.compile(r"navigator\.clipboard|document\.(?:querySelector|querySelectorAll|createElement|write|execCommand)", re.I),
    re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I),
    re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I),
    re.compile(r"\b(?:WebSocket|EventSource|XMLHttpRequest)\b|\bpostMessage\s*\(", re.I),
)
HEX_COLOR = re.compile(r"#[0-9a-f]{3,8}\b", re.I)
COLOR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\s*\(", re.I)
NAMED_COLORS = frozenset("red blue green white black yellow orange purple gray grey transparent".split())


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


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


def split_selectors(prelude: str) -> list[str]:
    parts: list[str] = []
    start = 0
    depth = 0
    for index, char in enumerate(prelude):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("selector 括号不匹配")
        elif char == "," and depth == 0:
            parts.append(prelude[start:index].strip())
            start = index + 1
    if depth:
        raise ValueError("selector 括号不匹配")
    parts.append(prelude[start:].strip())
    return parts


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
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            prelude = cleaned[cursor:opening].strip()
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude).strip()
                if media is not None or normalized not in (NARROW, REDUCED):
                    raise ValueError(f"不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, normalized)
            else:
                if "{" in body or "}" in body:
                    raise ValueError("禁止嵌套 CSS 规则")
                selectors = split_selectors(prelude)
                if any(selector not in ALLOWED_MEDIA.get(media, frozenset()) for selector in selectors):
                    raise ValueError(f"未允许 selector：{prelude}")
                result.extend((media, selector, body.strip()) for selector in selectors)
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
    base_motion: set[str] = set()
    reduced_motion: set[str] = set()
    for media, selector, body in rules:
        for declaration in (item.strip() for item in body.split(";") if item.strip()):
            if ":" not in declaration:
                problems.append("CSS 声明格式无效")
                continue
            name, value = (part.strip().lower() for part in declaration.split(":", 1))
            if name.startswith("--") and not name.startswith("--cpui-") and name not in ALLOWED_VARS:
                problems.append("未登记 CSS 变量")
            for variable in re.findall(r"var\(\s*(--[a-z0-9_-]+)", value):
                if not variable.startswith("--cpui-") and variable not in ALLOWED_VARS:
                    problems.append("未登记 CSS 变量")
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value) or set(re.findall(r"\b[a-z]+\b", value)) & NAMED_COLORS:
                problems.append("样式包含硬编码颜色")
            if re.search(r"(?:^|\s)0+(?:\.0+)?(?:s|ms)\b", value, re.I):
                problems.append("样式包含零时长动效")
            if name in ("transition", "animation") and value == "none":
                problems.append("禁止禁用动效")
            if name.startswith(("transition", "animation")):
                if media is None:
                    base_motion.add(name.split("-", 1)[0])
                elif media == REDUCED:
                    if name not in ("transition-duration", "animation-duration") or value != "0.01ms":
                        problems.append("减少动效必须使用 0.01ms 时长")
                    reduced_motion.add(name.split("-", 1)[0])
                elif media == NARROW:
                    problems.append("窄窗区块不得修改动效")
    if base_motion and not base_motion.issubset(reduced_motion):
        problems.append("基础动效缺少 reduced-motion 覆盖")
    return problems


def component_problems(source: str, *, delete: bool = False) -> list[str]:
    required = (
        'import "../styles/skill-dialogs.css";',
        'className="compact-dialog skill-dialog-surface"',
        "role=\"alert\"",
    )
    if delete:
        required += ('data-skill-delete-action="delete"',)
    problems = [f"组件缺少契约：{fragment}" for fragment in required if fragment not in source]
    if any(pattern.search(source) for pattern in RUNTIME_PATTERNS):
        problems.append("组件出现未登记 runtime 能力")
    return problems


def migration_problems(sources: tuple[str, str, str], style: str, replica: str) -> list[str]:
    problems: list[str] = []
    if any('import "../styles/skill-editor.css";' in source for source in sources):
        problems.append("组件仍导入旧 skill-editor.css")
    if (ROOT / LEGACY_STYLE).exists():
        problems.append("旧 skill-editor.css 仍存在")
    if ".skill-editor-form" in style or ".skill-editor-form" in replica:
        problems.append("旧 skill-editor-form 选择器仍残留")
    required = (
        (".skill-dialog-surface .skill-editor-path", "overflow-wrap: anywhere;"),
        (".skill-dialog-surface .skill-editor-hint", "margin-top: -8px;"),
        (".skill-dialog-surface textarea", "width: 100%;"),
        (".skill-dialog-surface textarea", "box-sizing: border-box;"),
        (".skill-dialog-surface textarea", "min-height: 140px;"),
        (".skill-dialog-surface textarea", "resize: vertical;"),
        (".skill-dialog-surface textarea", "padding: 10px;"),
        (".skill-dialog-surface textarea", "font: inherit;"),
        (".skill-dialog-surface textarea", "font-size: 12px;"),
        (".skill-dialog-surface textarea", "line-height: 1.6;"),
        (".skill-dialog-surface .skill-editor-count", "align-self: flex-end;"),
        (".skill-dialog-surface .skill-editor-warning", "background: var(--cpui-surface);"),
        (".skill-dialog-surface .skill-editor-error", "font-size: 12px;"),
        (".skill-dialog-surface .skill-editor-error", "overflow-wrap: anywhere;"),
    )
    rules = parse_rules(style)
    bodies = {(media, selector): body for media, selector, body in rules}
    for selector, declaration in required:
        if not any(selector == current and declaration in body for (_, current), body in bodies.items()):
            problems.append(f"迁移声明缺失：{selector} / {declaration}")
    return problems


def check() -> tuple[int, int]:
    create, edit, delete, style, docs, replica = (read(path) for path in (CREATE, EDIT, DELETE, STYLE, DOCS, REPLICA))
    migration_errors = migration_problems((create, edit, delete), style, replica)
    if migration_errors:
        raise ValueError("旧技能编辑样式迁移失败：" + "；".join(migration_errors))
    for label, source, is_delete in (("CreateSkillDialog", create, False), ("EditSkillDialog", edit, False), ("DeleteSkillDialog", delete, True)):
        errors = component_problems(source, delete=is_delete)
        if errors:
            raise ValueError(label + "：" + "；".join(errors))
    fragments = ("data-skill-submit", "skillMutationFailureNotice", "skillDialogCloseIntent", "shouldFocusSkillSubmit")
    structures = 0
    for fragment in fragments:
        structures += expect(all(fragment in source for source in (create, edit)), f"技能弹窗缺少 {fragment}")
    structures += expect("data-skill-delete-action=\"delete\"" in delete, "删除弹窗缺少删除 action")
    structures += expect(all(token in style for token in TOKENS), "CSS 缺少 CPUI token")
    structures += len(parse_rules(style))
    structures += 3
    errors = style_problems(style)
    if errors:
        raise ValueError("样式契约失败：" + "；".join(errors))
    if "check_skill_dialogs_visual.py" not in docs:
        raise ValueError("技术参考缺少 SkillDialogs guard 说明")
    behavior = 0
    component_mutations = (
        (create.replace('role="alert"', 'role="status"'), False),
        (create.replace('className="compact-dialog skill-dialog-surface"', 'className="compact-dialog"', 1), False),
        (create.replace('import "../styles/skill-dialogs.css";', "", 1), False),
        (create + "\nwindow.boss.request('x');", False),
        (delete.replace('data-skill-delete-action="delete"', 'data-skill-delete-action="other"', 1), True),
    )
    for mutation, is_delete in component_mutations:
        if not component_problems(mutation, delete=is_delete):
            raise ValueError("组件变异未拒绝")
        behavior += 1
    style_mutations = (
        style + "\nbody { color: var(--cpui-foreground); }",
        style.replace("background: var(--cpui-surface);", "background: #fff;", 1),
        style.replace("var(--cpui-surface)", "var(--legacy-surface)", 1),
        style.replace(NARROW, "@media (max-width: 700px)", 1),
        style.replace("transition-duration: 0.01ms;", "transition-duration: 0s;", 1),
        style + "\n.skill-dialog-surface * { color: var(--cpui-foreground); }",
        style + "\n.skill-dialog-surface { background-image: url(https://example.test/x); }",
        style + '\n.skill-dialog-surface .skill-editor-form textarea { width: 100%; }',
    )
    for mutation in style_mutations:
        if not style_problems(mutation):
            raise ValueError("样式变异未拒绝")
        behavior += 1
    migration_mutations = (
        ((create.replace('import "../styles/skill-dialogs.css";', 'import "../styles/skill-editor.css";', 1), edit, delete), style, replica),
        ((create, edit, delete), style.replace('overflow-wrap: anywhere;', '', 1), replica),
        ((create, edit, delete), style, replica + '\n.skill-editor-form textarea { width: 100%; }'),
    )
    for mutation_sources, mutation_style, mutation_replica in migration_mutations:
        if not migration_problems(mutation_sources, mutation_style, mutation_replica):
            raise ValueError("旧技能编辑样式迁移变异未拒绝")
        behavior += 1
    require_documented_counts(docs, DOCS, SCRIPT, structures, behavior)
    return structures, behavior


def main() -> int:
    try:
        structures, behavior = check()
    except (OSError, ValueError) as error:
        print(f"SkillDialogs visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"SkillDialogs visual: {structures} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
