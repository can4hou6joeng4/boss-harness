#!/usr/bin/env python3
"""核对 AppShell CPUI 壳层作用域与旧级联兼容契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/AppShell.tsx"
ENTRY = ROOT / "apps/desktop/src/renderer/src/main.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/shell-surface.css"
APP_CSS = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
LOGIN_SIDEBAR = ROOT / "apps/desktop/src/renderer/src/styles/login-sidebar.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCRIPT = "check_app_shell_visual.py"

EXPECTED = {
    ".app-shell-surface.app-container": {
        "display": "flex",
        "flex-direction": "column",
        "width": "100vw",
        "height": "100vh",
        "background": "var(--bg-app)",
        "font-size": "var(--ui-font-size, 13px)",
        "overflow": "hidden",
        "position": "relative",
    },
    ".app-shell-surface.browser-window": {
        "border": "1px solid var(--border-color)",
        "border-radius": "13px",
    },
    ".app-shell-surface .workspace-layout": {
        "flex": "1",
        "display": "flex",
        "min-height": "0",
        "overflow": "hidden",
        "background": "var(--bg-app)",
        "padding": "0 4px 4px 0",
    },
    ".app-shell-surface .workspace-surface": {
        "display": "flex",
        "flex": "1",
        "min-width": "0",
        "overflow": "hidden",
        "border-radius": "16px 12px 12px 16px",
        "background": "var(--bg-window)",
        "border": "1px solid var(--border-color)",
    },
    ".app-shell-surface .main-canvas": {
        "flex": "1",
        "min-width": "0",
        "min-height": "0",
        "position": "relative",
        "overflow": "hidden",
        "background": "var(--bg-window)",
        "display": "flex",
        "flex-direction": "column",
        "border": "0",
        "border-radius": "0",
    },
    ".app-shell-surface.with-browser .main-canvas": {
        "flex-direction": "row",
    },
    ".app-shell-surface.with-browser .conversation-pane": {
        "width": "auto",
    },
    ".app-shell-surface.browser-expanded .conversation-pane": {
        "display": "none",
    },
}

OLD_APP_SELECTORS = (".app-container", ".workspace-layout", ".main-canvas")
OLD_REPLICA_SELECTORS = (".app-container", ".workspace-layout", ".workspace-surface", ".main-canvas")
OLD_LOGIN_SELECTORS = (".with-browser .main-canvas", ".with-browser .conversation-pane", ".browser-expanded .conversation-pane")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def parse_rules(css: str) -> list[tuple[str, dict[str, str]]]:
    cleaned = strip_comments(css)
    rules: list[tuple[str, dict[str, str]]] = []
    cursor = 0
    while cursor < len(cleaned):
        while cursor < len(cleaned) and cleaned[cursor].isspace():
            cursor += 1
        if cursor >= len(cleaned):
            break
        opening = cleaned.find("{", cursor)
        if opening < 0:
            raise ValueError("shell-surface.css 存在未闭合规则")
        selector = cleaned[cursor:opening].strip()
        closing = cleaned.find("}", opening + 1)
        if closing < 0:
            raise ValueError("shell-surface.css 花括号不匹配")
        body = cleaned[opening + 1:closing]
        if selector.startswith("@") or "{" in body or "}" in body:
            raise ValueError("shell-surface.css 不得包含 at-rule 或嵌套规则")
        declarations: dict[str, str] = {}
        for item in body.split(";"):
            if not item.strip():
                continue
            if ":" not in item:
                raise ValueError(f"声明缺少冒号：{selector}")
            name, value = (part.strip() for part in item.split(":", 1))
            if not name or not value or name in declarations:
                raise ValueError(f"声明无效或重复：{selector}")
            declarations[name] = value
        rules.append((selector, declarations))
        cursor = closing + 1
    return rules


def check_style(style: str) -> int:
    if re.search(r"@import\b|\burl\s*\(|!\s*important\b|#[0-9a-f]{3,8}\b", style, re.I):
        raise ValueError("shell-surface.css 含外部资源、important 或硬编码颜色")
    rules = parse_rules(style)
    if [selector for selector, _ in rules] != list(EXPECTED):
        raise ValueError("shell-surface.css selector 集合或顺序不符合壳层契约")
    checks = 0
    for selector, expected in EXPECTED.items():
        actual = dict(rules[[item[0] for item in rules].index(selector)][1])
        checks += expect(actual == expected, f"{selector} 声明与壳层基线不一致")
    return checks + 2


def check_structure(component: str, entry: str, style: str, app: str, replica: str, login: str) -> int:
    checks = 0
    checks += expect("app-shell-surface" in component, "AppShell 缺少 app-shell-surface 根标记")
    for state_class in ("app-container", "native-window", "browser-window", "with-browser", "browser-expanded", "with-summary"):
        checks += expect(state_class in component, f"AppShell 缺少既有状态类：{state_class}")
    checks += expect('import "./styles/shell-surface.css";' in entry, "main.tsx 缺少 shell-surface.css 导入")
    checks += expect(entry.index('import "./styles/shell-surface.css";') > entry.index('import "./styles/replica.css";'), "shell-surface.css 必须在 replica.css 之后加载")
    checks += check_style(style)
    checks += expect(all(selector in app for selector in OLD_APP_SELECTORS), "app.css 旧壳层兼容规则被删除")
    checks += expect(all(selector in replica for selector in OLD_REPLICA_SELECTORS), "replica.css 旧壳层兼容规则被删除")
    checks += expect(all(selector in login for selector in OLD_LOGIN_SELECTORS), "login-sidebar.css 登录布局规则被删除")
    checks += expect("@media (max-width:1199px)" in login and "@media (max-width:859px)" in login, "登录侧栏断点未保留")
    return checks


def check_behavior(component: str, entry: str, style: str, app: str, replica: str, login: str) -> int:
    checks = 0
    mutations = (
        (component.replace("app-shell-surface", "app-shell-missing", 1), entry, style, app, replica, login, "组件作用域标记"),
        (component, entry.replace('import "./styles/shell-surface.css";\n', "", 1), style, app, replica, login, "样式导入"),
        (component, entry, style.replace(".app-shell-surface.app-container", ".app-shell-surfacex.app-container", 1), app, replica, login, "selector 前缀越界"),
        (component, entry, style + "\nbody { color: red; }", app, replica, login, "全局 selector"),
        (component, entry, style + "\n@media (max-width: 640px) { .app-shell-surface { display: flex; } }", app, replica, login, "新增媒体查询"),
        (component, entry, style + "\n@import url(https://example.invalid);", app, replica, login, "外部资源"),
        (component, entry, style, app.replace(".app-container", "", 1), replica, login, "app.css 旧规则"),
        (component, entry, style, app, replica.replace(".workspace-layout", "", 1), login, "replica.css 旧规则"),
        (component, entry, style, app, replica, login.replace(".with-browser .main-canvas", "", 1), "登录布局旧规则"),
    )
    for mutated_component, mutated_entry, mutated_style, mutated_app, mutated_replica, mutated_login, label in mutations:
        try:
            check_structure(mutated_component, mutated_entry, mutated_style, mutated_app, mutated_replica, mutated_login)
        except ValueError:
            checks += 1
        else:
            raise ValueError(f"行为变异未被拒绝：{label}")
    return checks


def main() -> int:
    try:
        component, entry, style, app, replica, login = (read(path) for path in (COMPONENT, ENTRY, STYLE, APP_CSS, REPLICA, LOGIN_SIDEBAR))
        structure = check_structure(component, entry, style, app, replica, login)
        behavior = check_behavior(component, entry, style, app, replica, login)
        require_documented_counts(read(DOCS), str(DOCS), SCRIPT, structure, behavior)
    except (OSError, ValueError) as error:
        print(f"AppShell visual 检查失败：{error}", file=sys.stderr)
        return 2
    print(f"AppShell visual: {structure} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
