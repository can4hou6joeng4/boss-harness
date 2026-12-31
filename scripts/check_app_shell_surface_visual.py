#!/usr/bin/env python3
"""核对 AppShell 的 CPUI scoped 壳层边界与旧级联回退契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/AppShell.tsx"
MAIN = ROOT / "apps/desktop/src/renderer/src/main.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/shell-surface.css"
APP_CSS = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
LOGIN_SIDEBAR = ROOT / "apps/desktop/src/renderer/src/styles/login-sidebar.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_app_shell_surface_visual.py"

SELECTORS = frozenset((
    ".app-shell-surface.app-container",
    ".app-shell-surface.browser-window",
    ".app-shell-surface .workspace-layout",
    ".app-shell-surface .workspace-surface",
    ".app-shell-surface .main-canvas",
    ".app-shell-surface.with-browser .main-canvas",
    ".app-shell-surface.with-browser .conversation-pane",
    ".app-shell-surface.browser-expanded .conversation-pane",
))

REQUIRED_DECLARATIONS = {
    ".app-shell-surface.app-container": (
        ("display", "flex"), ("flex-direction", "column"),
        ("width", "100vw"), ("height", "100vh"),
        ("background", "var(--bg-app)"), ("font-size", "var(--ui-font-size, 13px)"),
        ("overflow", "hidden"), ("position", "relative"),
    ),
    ".app-shell-surface.browser-window": (("border", "1px solid var(--border-color)"), ("border-radius", "13px")),
    ".app-shell-surface .workspace-layout": (
        ("flex", "1"), ("display", "flex"),
        ("height", "calc(100vh - var(--height-titlebar))"),
        ("min-height", "0"),
        ("overflow", "hidden"), ("background", "var(--bg-app)"),
        ("padding", "0 4px 4px 0"), ("position", "relative"),
    ),
    ".app-shell-surface .workspace-surface": (
        ("display", "flex"), ("flex", "1"), ("min-width", "0"),
        ("overflow", "hidden"), ("border-radius", "16px 12px 12px 16px"),
        ("background", "var(--bg-window)"), ("border", "1px solid var(--border-color)"),
    ),
    ".app-shell-surface .main-canvas": (
        ("flex", "1"), ("height", "100%"),
        ("min-width", "0"), ("min-height", "0"),
        ("position", "relative"), ("overflow", "hidden"),
        ("background", "var(--bg-window)"), ("display", "flex"),
        ("flex-direction", "column"), ("border", "0"), ("border-radius", "0"),
    ),
    ".app-shell-surface.with-browser .main-canvas": (("flex-direction", "row"),),
    ".app-shell-surface.with-browser .conversation-pane": (("width", "auto"),),
    ".app-shell-surface.browser-expanded .conversation-pane": (("display", "none"),),
}

LEGACY_RULES = (
    ".app-container {", ".workspace-layout {", ".workspace-surface {", ".main-canvas {",
)
LEGACY_GEOMETRY = (
    (".workspace-layout", "height: calc(100vh - var(--height-titlebar));"),
    (".workspace-layout", "position: relative;"),
    (".main-canvas", "height: 100%;"),
)
LOGIN_RULES = (
    ".with-browser .main-canvas { flex-direction: row; }",
    ".with-browser .conversation-pane { width: auto; }",
    ".browser-expanded .conversation-pane { display: none; }",
    "@media (max-width:1199px) { .with-browser .project-sidebar { display: none; } }",
    "@media (max-width:859px) { .with-browser .conversation-pane { display: none; } }",
)
LOGIN_FALLBACK_SNAPSHOT = (
    (".with-browser .main-canvas", (), (("flex-direction", "row"),)),
    (".with-browser .conversation-pane", (), (("width", "auto"),)),
    (".with-browser .messages-container", (), (("padding", "32px 28px 12px"),)),
    (".with-browser .thread-composer-wrapper", (), (("padding", "12px 20px 16px"),)),
    (".with-browser .scroll-to-bottom-btn", (), (("left", "50%"),)),
    (".browser-expanded .conversation-pane", (), (("display", "none"),)),
    (".with-browser .project-sidebar", ("@media (max-width:1199px)",), (("display", "none"),)),
    (".with-browser .conversation-pane", ("@media (max-width:859px)",), (("display", "none"),)),
)
FORBIDDEN_STYLE = re.compile(
    r"(?:outline|pointer-events|user-select|z-index|transform|transition|animation)\s*:\s*"
    r"!\s*important|@import\b|\burl\s*\(", re.I
)
HARDCODED_COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def split_rules(css: str) -> list[tuple[str, str]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, str]] = []
    cursor = 0
    while cursor < len(cleaned):
        while cursor < len(cleaned) and cleaned[cursor].isspace():
            cursor += 1
        if cursor >= len(cleaned):
            break
        opening = cleaned.find("{", cursor)
        if opening < 0:
            raise ValueError("CSS 花括号不完整")
        prelude = cleaned[cursor:opening].strip()
        depth = 1
        closing = opening + 1
        while closing < len(cleaned) and depth:
            if cleaned[closing] == "{":
                depth += 1
            elif cleaned[closing] == "}":
                depth -= 1
            closing += 1
        if depth:
            raise ValueError("CSS 花括号不完整")
        if prelude.startswith("@"):
            raise ValueError("壳层首片不得包含媒体或其它 at-rule")
        result.append((prelude, cleaned[opening + 1:closing - 1]))
        cursor = closing
    return result


def declarations(body: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in body.split(";"):
        if ":" not in item:
            continue
        name, value = item.split(":", 1)
        result[name.strip()] = value.strip()
    return result


def selector_bodies(css: str, selector: str) -> list[str]:
    return [
        match.group("body")
        for match in re.finditer(
            rf"(?ms)^\s*{re.escape(selector)}\s*\{{(?P<body>.*?)\}}",
            strip_comments(css),
        )
    ]


def legacy_geometry_errors(app_css: str, replica: str) -> list[str]:
    errors: list[str] = []
    for selector, declaration in LEGACY_GEOMETRY:
        for path, css in (("app.css", app_css), ("replica.css", replica)):
            if any(declaration in body for body in selector_bodies(css, selector)):
                errors.append(f"{path} 不得保留已迁移几何声明：{selector} {declaration}")
    return errors


def scoped_declaration_errors(style: str) -> list[str]:
    errors: list[str] = []
    try:
        parsed = split_rules(style)
    except ValueError as error:
        return [str(error)]
    actual_rules = {selector: declarations(body) for selector, body in parsed}
    if set(actual_rules) != SELECTORS:
        errors.append("壳层 selector 集合发生漂移")
    for selector, expected_values in REQUIRED_DECLARATIONS.items():
        expected = dict(expected_values)
        actual = actual_rules.get(selector, {})
        if set(actual) != set(expected):
            errors.append(f"{selector} 的声明集合发生漂移")
        for name, value in expected.items():
            if actual.get(name) != value:
                errors.append(f"{selector} 的 {name} 值不匹配")
    return errors


def mutate_scoped_declaration(style: str, selector: str, name: str, value: str) -> str:
    rule = re.search(
        rf"(?ms)^(?P<prefix>\s*{re.escape(selector)}\s*\{{)(?P<body>.*?)(?P<suffix>\}})",
        style,
    )
    if not rule:
        raise ValueError(f"无法定位壳层 selector：{selector}")
    body = rule.group("body")
    declaration = re.search(rf"(?m)^(?P<prefix>\s*{re.escape(name)}\s*:\s*)[^;]+(?P<suffix>;)", body)
    if not declaration:
        raise ValueError(f"无法定位壳层声明：{selector} {name}")
    mutated_body = body[:declaration.start()] + declaration.group("prefix") + value + declaration.group("suffix") + body[declaration.end():]
    return style[:rule.start("body")] + mutated_body + style[rule.end("body"):]

def remove_scoped_declaration(style: str, selector: str, name: str) -> str:
    rule = re.search(
        rf"(?ms)^(?P<prefix>\s*{re.escape(selector)}\s*\{{)(?P<body>.*?)(?P<suffix>\}})",
        style,
    )
    if not rule:
        raise ValueError(f"无法定位壳层 selector：{selector}")
    body = rule.group("body")
    declaration = re.search(rf"(?m)^\s*{re.escape(name)}\s*:\s*[^;]+;\s*", body)
    if not declaration:
        raise ValueError(f"无法定位壳层声明：{selector} {name}")
    mutated_body = body[:declaration.start()] + body[declaration.end():]
    return style[:rule.start("body")] + mutated_body + style[rule.end("body"):]

def login_blocks(css: str) -> list[tuple[str, tuple[str, ...], dict[str, str]]]:
    cleaned = strip_comments(css)
    result: list[tuple[str, tuple[str, ...], dict[str, str]]] = []

    def walk(source: str, contexts: tuple[str, ...]) -> None:
        cursor = 0
        while cursor < len(source):
            while cursor < len(source) and source[cursor].isspace():
                cursor += 1
            if cursor >= len(source):
                return
            opening = source.find("{", cursor)
            if opening < 0:
                raise ValueError("login-sidebar.css 花括号不完整")
            prelude = source[cursor:opening].strip()
            depth = 1
            closing = opening + 1
            while closing < len(source) and depth:
                if source[closing] == "{":
                    depth += 1
                elif source[closing] == "}":
                    depth -= 1
                closing += 1
            if depth:
                raise ValueError("login-sidebar.css 花括号不完整")
            body = source[opening + 1:closing - 1]
            if prelude.startswith("@media"):
                walk(body, contexts + (re.sub(r"\s+", " ", prelude),))
            elif prelude.startswith("@"):
                cursor = closing
                continue
            elif re.search(r"(?<![A-Za-z0-9_-])\.(?:with-browser|browser-expanded)(?![A-Za-z0-9_-])", prelude) or re.search(r"\[\s*class[^]]*(?:with-browser|browser-expanded)", prelude, re.I):
                result.append((prelude, contexts, declarations(body)))
            cursor = closing

    walk(cleaned, ())
    return result

def login_fallback_errors(css: str) -> list[str]:
    try:
        blocks = login_blocks(css)
    except ValueError as error:
        return [str(error)]
    expected = {(selector, contexts): dict(values) for selector, contexts, values in LOGIN_FALLBACK_SNAPSHOT}
    actual = {(selector, contexts): values for selector, contexts, values in blocks}
    errors: list[str] = []
    if set(actual) != set(expected):
        errors.append(f"登录回退 selector/context 集合漂移：实际={sorted(actual)}")
    for key, values in expected.items():
        if actual.get(key) != values:
            errors.append(f"登录回退声明漂移：{key} 实际={actual.get(key)} 期望={values}")
    return errors


def unexpected_tab_index(component: str) -> bool:
    """主地标是唯一允许的 tabIndex={-1} 程序化焦点落点，其余壳层不得新增 tabIndex。"""
    return "tabIndex=" in re.sub(r"<main\b[^>]*\btabIndex=\{-1\}", "", component)


def component_contract_errors(component: str) -> list[str]:
    errors: list[str] = []
    marker_matches = re.findall(r"app-container\s+app-shell-surface(?![A-Za-z0-9_-])", component)
    if len(marker_matches) != 1:
        errors.append("AppShell marker 必须唯一")
    if "native-window" not in component or "browser-window" not in component:
        errors.append("窗口状态类缺失")
    if not re.search(r"(?<![A-Za-z0-9_-])with-browser(?![A-Za-z0-9_-])", component):
        errors.append("with-browser 状态类缺失")
    if not re.search(r"(?<![A-Za-z0-9_-])browser-expanded(?![A-Za-z0-9_-])", component):
        errors.append("browser-expanded 状态类缺失")
    if "with-summary" not in component:
        errors.append("with-summary 状态类缺失")
    if "role=\"application\"" in component or unexpected_tab_index(component):
        errors.append("壳层不得新增应用 role 或 tabIndex")
    return errors


def import_contract_errors(main: str) -> list[str]:
    import_index = main.find("import \"./styles/app.css\";")
    replica_index = main.find("import \"./styles/replica.css\";")
    shell_index = main.find("import \"./styles/shell-surface.css\";")
    if not (0 <= import_index < replica_index < shell_index):
        return ["shell-surface.css 必须在 app/replica 后导入"]
    return []


def validate() -> tuple[int, int]:
    component, main, style = read(COMPONENT), read(MAIN), read(STYLE)
    app_css, replica, sidebar, docs = read(APP_CSS), read(REPLICA), read(LOGIN_SIDEBAR), read(DOCS)
    baseline_component_errors = component_contract_errors(component)
    expect(not baseline_component_errors, "AppShell 组件基线契约失败：" + "；".join(baseline_component_errors))
    baseline_import_errors = import_contract_errors(main)
    expect(not baseline_import_errors, "AppShell 导入基线契约失败：" + "；".join(baseline_import_errors))
    structures = 0
    structures += expect(component.count("app-container app-shell-surface") == 1, "AppShell marker 必须唯一")
    structures += expect("native-window" in component and "browser-window" in component, "窗口状态类缺失")
    structures += expect("with-browser" in component and "browser-expanded" in component and "with-summary" in component, "壳层状态类缺失")
    structures += expect("role=\"application\"" not in component and not unexpected_tab_index(component), "壳层不得新增应用 role 或 tabIndex")
    import_index = main.find("import \"./styles/app.css\";")
    replica_index = main.find("import \"./styles/replica.css\";")
    shell_index = main.find("import \"./styles/shell-surface.css\";")
    structures += expect(0 <= import_index < replica_index < shell_index, "shell-surface.css 必须在 app/replica 后导入")
    parsed = split_rules(style)
    structures += expect(len(parsed) == len(SELECTORS), "壳层规则数量不符合登记范围")
    structures += expect({selector for selector, _ in parsed} == SELECTORS, "存在未登记或缺失壳层 selector")
    structures += expect(not FORBIDDEN_STYLE.search(style), "壳层样式包含交互或外部资源属性")
    structures += expect(not HARDCODED_COLOR.search(style), "壳层样式包含硬编码颜色")
    structures += expect(all(name.startswith(".app-shell-surface") for name, _ in parsed), "壳层 selector 未限定 surface")
    structures += expect(all(set(declarations(body)) == {name for name, _ in REQUIRED_DECLARATIONS[selector]} for selector, body in parsed), "壳层声明集合发生漂移")
    for selector, body in parsed:
        actual = declarations(body)
        for name, value in REQUIRED_DECLARATIONS[selector]:
            structures += expect(actual.get(name) == value, f"{selector} 的 {name} 值不匹配")
    structures += expect(all(rule in app_css or rule in replica for rule in LEGACY_RULES), "旧壳层规则未保留")
    legacy_errors = legacy_geometry_errors(app_css, replica)
    structures += expect(not legacy_errors, "旧壳层几何声明未收口：" + "；".join(legacy_errors))
    structures += expect(all(rule in sidebar for rule in LOGIN_RULES), "登录侧栏回退规则未保留")
    fallback_errors = login_fallback_errors(sidebar)
    structures += expect(not fallback_errors, "登录侧栏回退快照失败：" + "；".join(fallback_errors))
    structures += expect("@media (max-width:859px)" in sidebar and "@media (max-width:1199px)" in sidebar, "登录媒体断点未保留")
    structures += expect("@media" not in style and "640px" not in style, "首片不得迁移登录媒体断点")
    structures += expect("createPortal" in read(ROOT / "apps/desktop/src/renderer/src/components/ModalSurface.tsx"), "Portal 基座不可被壳层首片移除")

    behaviors = 0
    mutations = (
        (component.replace("app-shell-surface", "app-shell-surface-missing", 1), "marker 变异"),
        (component.replace("with-browser", "with-browser-missing", 1), "with-browser 状态变异"),
        (main.replace("import \"./styles/shell-surface.css\";", "", 1), "样式导入变异"),
    )
    for mutated, label in mutations:
        if label == "样式导入变异":
            mutation_errors = import_contract_errors(mutated)
        elif label == "marker 变异":
            mutation_errors = component_contract_errors(mutated)
        else:
            mutation_errors = component_contract_errors(mutated)
        behaviors += expect(bool(mutation_errors), "AppShell mutation 未触发守卫：" + label)
    for selector, body in parsed:
        mutated = style.replace(selector, selector + ", body", 1)
        mutated_rules = split_rules(mutated)
        if all(item in SELECTORS for item, _ in mutated_rules) and len(mutated_rules) == len(SELECTORS):
            raise ValueError(f"selector 越界变异未触发：{selector}")
        behaviors += 1
    for selector, name, value in (
        (".app-shell-surface .workspace-layout", "height", "calc(100vh - var(--height-titlebar))"),
        (".app-shell-surface .workspace-layout", "position", "relative"),
        (".app-shell-surface .main-canvas", "height", "100%"),
    ):
        mutated_style = mutate_scoped_declaration(style, selector, name, value + "-mutated")
        errors = scoped_declaration_errors(mutated_style)
        behaviors += expect(bool(errors), f"壳层声明变异未触发守卫：{selector} {name}")
        removed_style = remove_scoped_declaration(style, selector, name)
        errors = scoped_declaration_errors(removed_style)
        behaviors += expect(bool(errors), f"壳层声明删除未触发守卫：{selector} {name}")
    for selector, declaration in LEGACY_GEOMETRY:
        mutated_css = app_css + f"\n{selector} {{ {declaration} }}\n"
        errors = legacy_geometry_errors(mutated_css, replica)
        behaviors += expect(bool(errors), f"legacy 几何声明回流未触发守卫：{selector} {declaration}")
    behaviors += expect(".app-shell-surface.with-browser .main-canvas" in style and ".app-shell-surface.browser-expanded .conversation-pane" in style, "浏览器状态 scoped 规则缺失")
    behaviors += expect("with-summary" in component and "with-summary" not in style, "首片不得迁移 summary 断点")
    for mutation, label in (
        (".with-browser .messages-container { padding: 1px; }", "messages padding"),
        (".with-browser .thread-composer-wrapper { margin: 0; }", "composer wrapper property"),
        (".with-browser .scroll-to-bottom-btn { left: 0; }", "scroll button position"),
        (".browser-expanded .conversation-pane { display: flex; }", "expanded conversation display"),
        (".with-browser :is(.conversation-pane) { width: auto; }", "pseudo selector"),
        (".with-browser [class~=\"conversation-pane\"] { width: auto; }", "attribute selector"),
        (".shell .with-browser .main-canvas { flex-direction: row; }", "ancestor selector"),
        (".with-browser .main-canvas, body { flex-direction: row; }", "comma selector"),
        (".with-browser-extra .main-canvas { flex-direction: row; }", "similar class"),
    ):
        errors = login_fallback_errors(sidebar + "\n" + mutation)
        if label == "similar class":
            behaviors += expect(not errors, "相似登录 class 不应误报：" + label)
        else:
            behaviors += expect(bool(errors), "登录回退 mutation 未触发守卫：" + label)
    require_documented_counts(docs, DOCS, SCRIPT, structures, behaviors)
    return structures, behaviors


def main() -> int:
    try:
        structures, behaviors = validate()
    except (OSError, ValueError) as error:
        print(f"AppShell visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"AppShell surface visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
