#!/usr/bin/env python3
"""核对 SettingsDialog 上下文分区的 CPUI scoped surface。"""
from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/settings-context.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCRIPT = "check_settings_context_visual.py"
SCOPE = ".settings-context-surface"
NARROW = "@media (max-width: 640px)"
REDUCED = "@media (prefers-reduced-motion: reduce)"
OLD_VARS = re.compile(r"var\(\s*--(?:text|border|panel|bg-|btn-|accent-|shadow|font-size|ui-font(?!-size\b))", re.I)
FORBIDDEN = re.compile(r"!\s*important\b|@import\b|@font-face\b|@supports\b|@layer\b|@container\b|@keyframes\b|\burl\s*\(|#[0-9a-f]{3,8}\b|(?<![\w-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)

REQUIRED_SELECTORS = (
    SCOPE, f"{SCOPE} .settings-intro", f"{SCOPE} .settings-note",
    f"{SCOPE} .settings-note h3", f"{SCOPE} .settings-static-value",
    f"{SCOPE} .settings-number-input", f"{SCOPE} .settings-number-input:focus-visible",
    f"{SCOPE} .settings-number-suffix", f"{SCOPE} .settings-policy-actions",
    f"{SCOPE} .settings-policy-status", f"{SCOPE} .settings-policy-status.is-error",
    f"{SCOPE} .settings-policy-status.is-saved", f"{SCOPE} .settings-button",
    f"{SCOPE} .settings-button:hover", f"{SCOPE} .settings-button:focus-visible",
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
        'import "../styles/settings-context.css";',
        'className="settings-context-surface"',
        'data-settings-compaction-save',
        'data-settings-compaction-reload',
        'data-settings-draft-dirty',
        'data-settings-draft-guard',
        'role="status"',
        'role="alert"',
        'saveCompaction()',
        'setCompactionReload(previous => previous + 1)',
    ):
        if fragment not in component:
            problems.append(f"缺少契约: {fragment}")
    match = re.search(r'\{section === "context" && \(\s*<div className="settings-context-surface">(.*?)</div>\s*\)\}', component, re.S)
    if not match:
        problems.append("上下文分区未由唯一 marker 包裹")
    else:
        block = match.group(1)
        for fragment in ("settings-intro", "settings-note", "settings-number-input", "settings-policy-status", "settings-policy-actions"):
            if fragment not in block:
                problems.append(f"上下文分区缺少 {fragment}")
        if "window.boss" in block or "fetch(" in block or "localStorage" in block:
            problems.append("上下文分区引入了新的运行时能力")
    return problems

def validate(component: str, css: str, docs: str, manifest: str) -> tuple[int, int]:
    structures = 0
    behaviors = 0
    problems = css_problems(css)
    structures += expect(not problems, "; ".join(problems))
    structures += expect(all(selector in css for selector in REQUIRED_SELECTORS), "上下文 scoped selector 缺失")
    structures += expect(NARROW in css and REDUCED in css, "上下文分区缺少窄窗或 reduced-motion 规则")
    structures += expect(all(token in css for token in ("--cpui-background", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-surface", "--cpui-warning", "--cpui-success", "--cpui-focus-ring-width", "--cpui-focus-ring-color", "--cpui-focus-ring-offset", "--cpui-motion-fast", "--ui-font-size")), "上下文分区 CPUI token 不完整")
    component_errors = component_problems(component)
    structures += expect(not component_errors, "; ".join(component_errors))
    structures += expect(manifest.count(SCRIPT) == 1, "manifest 未唯一登记守卫")
    structures += expect(docs.count(SCRIPT) >= 1, "技术参考缺少守卫说明")
    structures += 1
    behaviors += 1
    mutations = (
        (css.replace(SCOPE, SCOPE + "-evil", 1), "scope"),
        (css.replace("var(--cpui-muted)", "var(--text-muted)", 1), "legacy token"),
        (css.replace("0.01ms", "0s", 1), "zero motion"),
        (css + "\nbody { color: var(--cpui-foreground); }", "body selector"),
        (css + "\n.settings-context-surface { color: #fff; }", "hardcoded color"),
    )
    for mutated, label in mutations:
        behaviors += expect(bool(css_problems(mutated)), f"CSS mutation 未拒绝: {label}")
    for mutated, label in (
        (component.replace('className="settings-context-surface"', 'className="settings-context-surface-evil"', 1), "marker"),
        (component.replace('data-settings-compaction-save', 'data-settings-compaction-evil'), "save marker"),
        (component.replace('saveCompaction()', 'saveCompactionRemoved()', 1), "save callback"),
    ):
        behaviors += expect(bool(component_problems(mutated)), f"组件 mutation 未拒绝: {label}")
    return structures, behaviors

def main() -> int:
    try:
        structures, behaviors = validate(read(COMPONENT), read(STYLE), read(DOCS), read(MANIFEST))
    except (OSError, ValueError) as error:
        print(f"{SCRIPT}: FAIL: {error}")
        return 1
    print(f"{SCRIPT}: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
