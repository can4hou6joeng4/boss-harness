#!/usr/bin/env python3
"""核对 RightPanel 已退役重复样式，由 summary-panel.css 单一来源接管。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/RightPanel.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/summary-panel.css"
RETIRED = ROOT / "apps/desktop/src/renderer/src/styles/right-panel.css"
STYLES_DIR = STYLE.parent
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
CANONICAL_IMPORT = 'import "../styles/summary-panel.css";'
LEGACY_TOKENS = re.compile(r"var\(--(?:text|bg|border|btn|panel|accent)-", re.I)
SURFACE_TOKEN = re.compile(r"\.summary-panel-surface(?![\w-])")
RUNTIME_PATTERNS = (
    r"\bfetch\s*\(", r"ipcRenderer|window\.boss|\b(?:ipc|rpc)\.invoke",
    r"\b(?:localStorage|sessionStorage)\b",
    r"\b(?:setTimeout|setInterval|queueMicrotask|requestIdleCallback)\s*\(",
    r"\bpostMessage\s*\(",
    r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML",
    r"\b(?:querySelector|querySelectorAll|createElement)\s*\(",
    r"\b(?:WebSocket|EventSource)\s*\(", r"\b(?:eval|Function)\s*\(|\bimport\s*\(",
)
MIGRATED = (
    ("border: 1px solid var(--cpui-border);", "根边框"),
    ("min-height: var(--cpui-control-height-sm);", "控制行最小高度"),
    ("min-height: var(--cpui-control-height-md);", "640px 控制行最小高度"),
    (".summary-panel-surface .summary-diff-row:hover:not(:disabled)", "变更行 hover"),
    (".summary-panel-surface .summary-source:hover", "来源行 hover"),
    (".summary-panel-surface .summary-show-all:hover", "展开按钮 hover"),
    ("background: color-mix(in srgb, var(--cpui-foreground) 8%, transparent);", "CPUI hover 背景"),
    ("border-top: 1px solid var(--cpui-border);", "详情分隔线"),
    ("color-mix(in srgb, var(--cpui-ring) 28%, var(--cpui-background))", "source-icon ring 语义"),
)
CONTRACTS = (
    ('<aside className="summary-panel summary-panel-surface" aria-label="项目摘要">', "aside aria contract"),
    ("if (!isOpen) return null;", "closed panel early return"),
    ("syncSummaryPanelVisit(visit, isOpen)", "visit sync"),
    ("withSummaryPanelMenu(current, next)", "menu state"),
    ("withSummaryPanelExpanded(current, next)", "expanded state"),
    ("setExpanded(true); setMenu(false);", "expand all source action"),
    ("onReviewChanges", "review callback"),
    ("onOpenSettings", "settings callback"),
    ('aria-expanded={menu}', "menu expanded aria"),
    ('aria-expanded={expanded}', "source expanded aria"),
    ('summary ? <span><b className="diff-added">+{formatCount(summary.additions)}</b><b className="diff-deleted">−{formatCount(summary.deletions)}</b></span>', "diff summary projection"),
    ('preview ? "招聘工具 · 示例" : "本地招聘 Harness"', "preview source label"),
    ('tools.length ? tools.map(tool =>', "tool projection"),
    ('preview && <span className="summary-preview-label">示例会话</span>', "preview marker"),
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def legacy_token_errors(style: str) -> list[str]:
    return [match.group(0) for match in LEGACY_TOKENS.finditer(strip_comments(style))]


def surface_owners(styles: dict[str, str]) -> list[str]:
    owners: list[str] = []
    for name, css in sorted(styles.items()):
        if name == STYLE.name:
            continue
        if SURFACE_TOKEN.search(strip_comments(css)) is not None:
            owners.append(name)
    return owners


def contract_errors(component: str, style: str, retired_exists: bool, owners: list[str]) -> list[str]:
    errors: list[str] = []
    if component.count(CANONICAL_IMPORT) != 1:
        errors.append("canonical 样式导入必须唯一")
    if "right-panel.css" in component:
        errors.append("RightPanel 不得再导入退役样式")
    if retired_exists:
        errors.append("right-panel.css 必须退役")
    if owners:
        errors.append("重复 surface 定义：" + ", ".join(owners))
    legacy = legacy_token_errors(style)
    if legacy:
        errors.append("legacy 主题令牌回流：" + legacy[0])
    missing = [label for fragment, label in MIGRATED if fragment not in style]
    if missing:
        errors.append("RightPanel 独有样式迁移缺失：" + "、".join(missing))
    if "var(--cpui-accent) 18%" in style:
        errors.append("source-icon 冲突样式回流")
    return errors


def runtime_errors(source: str) -> list[str]:
    return [pattern for pattern in RUNTIME_PATTERNS if re.search(pattern, source, re.I)]


def rejects(component: str, style: str, retired_exists: bool, owners: list[str], expected: str) -> None:
    errors = contract_errors(component, style, retired_exists, owners)
    if not any(expected in error for error in errors):
        raise ValueError("mutation 未触发目标诊断：" + expected + "；诊断=" + str(errors))


def main() -> int:
    try:
        component, style, docs = read(COMPONENT), read(STYLE), read(DOCS)
        styles = {path.name: read(path) for path in sorted(STYLES_DIR.glob("*.css"))}
        owners = surface_owners(styles)
        retired_exists = RETIRED.exists()
        contract = contract_errors(component, style, retired_exists, owners)
        structures = 0
        structures += expect(component.count(CANONICAL_IMPORT) == 1, "canonical 样式导入必须唯一")
        structures += expect("right-panel.css" not in component and not retired_exists, "right-panel.css 必须退役")
        structures += expect(not owners, "不得存在重复 .summary-panel-surface 定义：" + str(owners))
        structures += expect(not legacy_token_errors(style), "summary-panel.css 不得回流 legacy 主题令牌")
        missing = [label for fragment, label in MIGRATED if fragment not in style]
        structures += expect(not missing, "RightPanel 独有样式迁移缺失：" + str(missing))
        structures += expect("var(--cpui-accent) 18%" not in style, "source-icon 冲突样式回流")
        structures += expect(not contract, "RightPanel 退役契约失败：" + str(contract))
        structures += expect(component.count('className="summary-panel summary-panel-surface"') == 1, "surface marker 必须唯一")
        behaviors = 0
        for fragment, label in CONTRACTS:
            behaviors += expect(fragment in component, label + " 契约缺失")
        behaviors += expect(not runtime_errors(component), "RightPanel 存在新增危险 runtime 能力")
        behaviors += expect("check_right_panel_visual.py" in docs, "技术参考缺少 guard 说明")
        legacy_component = component.replace(CANONICAL_IMPORT, CANONICAL_IMPORT + '\nimport "../styles/right-panel.css";', 1)
        rejects(legacy_component, style, retired_exists, owners, "RightPanel 不得再导入退役样式")
        behaviors += 1
        missing_import = component.replace(CANONICAL_IMPORT, "", 1)
        rejects(missing_import, style, retired_exists, owners, "canonical 样式导入必须唯一")
        behaviors += 1
        rejects(component, style, True, owners, "right-panel.css 必须退役")
        behaviors += 1
        rejects(component, style, retired_exists, ["evil.css"], "重复 surface 定义")
        behaviors += 1
        rejects(component, style + "\n.summary-panel-surface .x { color: var(--btn-ghost-hover); }\n", retired_exists, owners, "legacy 主题令牌回流")
        behaviors += 1
        for fragment, label in (("min-height: var(--cpui-control-height-sm);", "控制行最小高度"), (".summary-panel-surface .summary-source:hover", "来源行 hover"), ("border-top: 1px solid var(--cpui-border);", "详情分隔线")):
            rejects(component, style.replace(fragment, ""), retired_exists, owners, "RightPanel 独有样式迁移缺失：" + label)
            behaviors += 1
        rejects(component, style.replace("color-mix(in srgb, var(--cpui-ring) 28%, var(--cpui-background))", "color-mix(in srgb, var(--cpui-accent) 18%, transparent)", 1), retired_exists, owners, "source-icon 冲突样式回流")
        behaviors += 1
        for mutation, label in (("fetch(\"x\")", "fetch"), ("window.boss.request(\"x\")", "bridge"), ("setTimeout(() => {}, 1)", "timer"), ("postMessage(\"x\")", "postMessage"), ("document.querySelector(\"x\")", "DOM query"), ("new WebSocket(\"wss://x\")", "WebSocket"), ("eval(\"x\")", "eval"), ("import(\"x\")", "dynamic import")):
            behaviors += expect(bool(runtime_errors(component + mutation)), "runtime mutation 未拒绝：" + label)
    except (OSError, ValueError) as error:
        print("RightPanel visual 检查失败：" + str(error), file=sys.stderr)
        return 1
    print(f"RightPanel visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
