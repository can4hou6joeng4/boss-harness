#!/usr/bin/env python3
"""核对 SettingsDialog 数据管理分区的 CPUI scoped surface。"""
from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/settings-data.css"
SHARED_STYLE = ROOT / "apps/desktop/src/renderer/src/styles/settings.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCRIPT = "check_settings_data_visual.py"
SCOPE = ".settings-data-surface"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
OLD_VARS = re.compile(r"var\(\s*--(?:text|border|panel|bg-|btn-|accent-|shadow|font-size|ui-font(?!-size\b))", re.I)
FORBIDDEN = re.compile(r"!\s*important\b|@import\b|@font-face\b|@supports\b|@layer\b|@container\b|@keyframes\b|\burl\s*\(|#[0-9a-f]{3,8}\b|(?<![\w-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
REQUIRED_SELECTORS = (
    SCOPE, f"{SCOPE} .settings-intro", f"{SCOPE} .settings-static-value",
    f"{SCOPE} .settings-button", f"{SCOPE} .settings-button:hover",
    f"{SCOPE} .settings-button:focus-visible", f"{SCOPE} .settings-note",
    f"{SCOPE} .settings-note h3", f"{SCOPE} .settings-note p",
    f"{SCOPE} .settings-note code",
)

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def selectors(css: str) -> list[str]:
    result: list[str] = []
    for prelude in re.findall(r"([^{}]+)\{[^{}]*\}", css, re.S):
        prelude = prelude.strip()
        if prelude.startswith("@"):
            continue
        result.extend(part.strip() for part in prelude.split(",") if part.strip())
    return result

def css_problems(css: str) -> list[str]:
    problems: list[str] = []
    if OLD_VARS.search(css):
        problems.append("旧主题变量")
    if FORBIDDEN.search(css):
        problems.append("危险 CSS")
    for selector in selectors(css):
        if selector != SCOPE and not selector.startswith(f"{SCOPE} "):
            problems.append(f"越界 selector: {selector}")
    if "transition-duration: 0.01ms" not in css:
        problems.append("缺少 reduced-motion 近零时长")
    return problems

def component_problems(component: str) -> list[str]:
    problems: list[str] = []
    for fragment in (
        'import "../styles/settings-data.css";',
        'className="settings-data-surface"',
        'ref={preferencesFileRef}',
        'type="file"',
        'accept="application/json,.json"',
        'event.target.value = ""',
        'importPreferences(file)',
        'onClick={exportPreferences}',
        "PREFERENCE_FILE_MAX_BYTES",
        "parsePreferencesFile",
        "buildPreferencesFile",
        "URL.createObjectURL",
        "URL.revokeObjectURL",
        "indexHealth.ids.slice(0, 5)",
        "boss-harness --repair-state",
        "文件上限 64 KiB",
    ):
        if fragment not in component:
            problems.append(f"缺少契约: {fragment}")
    match = re.search(r'\{section === "data" && \(\s*<div className="settings-data-surface">(.*?)</div>\s*\)\}', component, re.S)
    if not match:
        problems.append("数据分区未由唯一 marker 包裹")
    else:
        block = match.group(1)
        for fragment in ("settings-intro", "settings-static-value", "settings-button", "settings-note"):
            if fragment not in block:
                problems.append(f"数据分区缺少 {fragment}")
        if "window.boss" in block or "fetch(" in block:
            problems.append("数据分区引入了新的运行时能力")
    return problems

def validate(component: str, css: str, shared: str, docs: str, manifest: str) -> tuple[int, int]:
    structures = 0
    behaviors = 0
    problems = css_problems(css)
    structures += expect(not problems, "数据分区 CSS 边界失败：" + "；".join(problems))
    structures += expect(all(selector in css for selector in REQUIRED_SELECTORS), "数据分区 scoped selector 缺失")
    structures += expect(NARROW in css and REDUCED in css, "数据分区缺少窄窗或 reduced-motion 规则")
    structures += expect(all(token in css for token in ("--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-surface", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-motion-fast", "--ui-font-size")), "数据分区 CPUI token 不完整")
    structures += expect(all(fragment in shared for fragment in (".settings-button", ".settings-note")), "settings.css 共享基座缺失")
    component_errors = component_problems(component)
    structures += expect(not component_errors, "；".join(component_errors))
    structures += expect(manifest.count(SCRIPT) == 1, "manifest 未唯一登记守卫")
    structures += expect(docs.count(SCRIPT) >= 1, "技术参考缺少守卫说明")
    mutations = (
        (css.replace(SCOPE, SCOPE + "-evil", 1), "scope"),
        (css.replace("var(--cpui-muted)", "var(--text-muted)", 1), "legacy token"),
        (css.replace("0.01ms", "0s", 1), "zero motion"),
        (css + "\nbody { color: var(--cpui-foreground); }", "body selector"),
        (css + "\n.settings-data-surface { color: #fff; }", "hardcoded color"),
    )
    for mutated, label in mutations:
        behaviors += expect(bool(css_problems(mutated)), f"CSS mutation 未拒绝: {label}")
    for mutated, label in (
        (component.replace('className="settings-data-surface"', 'className="settings-data-surface-evil"', 1), "marker"),
        (component.replace('event.target.value = ""', "event.target.value = file.name", 1), "clear-before-import"),
        (component.replace("importPreferences(file)", "removedImport(file)", 1), "import callback"),
        (component.replace("URL.createObjectURL", "URL.createBrokenObjectURL", 1), "export object URL"),
    ):
        behaviors += expect(bool(component_problems(mutated)), f"组件 mutation 未拒绝: {label}")
    return structures, behaviors

def main() -> int:
    try:
        structures, behaviors = validate(read(COMPONENT), read(STYLE), read(SHARED_STYLE), read(DOCS), read(MANIFEST))
    except (OSError, ValueError) as error:
        print(f"{SCRIPT}: FAIL: {error}")
        return 1
    print(f"{SCRIPT}: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
