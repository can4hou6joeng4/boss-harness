#!/usr/bin/env python3
"""核对 app.css 已确认无消费者的旧规则已清理，并锁定保留规则。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
APP_CSS = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
RENDERER = ROOT / "apps/desktop/src/renderer/src"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
MANIFEST = ROOT / "scripts/check_manifest.txt"
SCRIPT = "check_app_css_dead_rules.py"

OLD_SELECTORS = (
    ".titlebar-model-wrapper", ".titlebar-model-btn", ".titlebar-model-btn:hover",
    ".titlebar-model-name", ".titlebar-model-dropdown", ".dropdown-section-title",
    ".dropdown-menu-item", ".dropdown-menu-item:hover", ".dropdown-menu-item.selected",
    ".model-badge", ".home-workspace", ".home-center-container",
    ".home-greeting-title", ".zcode-composer-card", ".zcode-composer-card:focus-within",
    ".composer-pills-row", ".composer-pill", ".composer-pill:hover",
    ".composer-pill.active", ".composer-bottom-bar", ".composer-left-actions",
    ".composer-right-actions", ".composer-circle-btn", ".composer-circle-btn:hover",
    ".composer-circle-btn:active", ".home-suggestions-grid", ".home-suggestion-card",
    ".home-suggestion-card:hover", ".home-suggestion-card:active",
    ".home-suggestion-title", ".home-suggestion-desc", ".home-chips-row",
    ".home-chip-item", ".home-chip-item:hover", ".home-chip-item.active",
    ".home-chip-item:active", ".home-hints-footer", ".home-hints-footer kbd",
    ".modal-overlay", ".modal-content-card", ".quick-actions-bar",
    ".quick-action-chip", ".quick-action-chip:hover", ".quick-action-chip:active",
)
RETAINED_SELECTORS = (".zcode-textarea", ".send-arrow-btn", ".profile-avatar", ".session-title")
CSS_SUFFIXES = frozenset({".css", ".tsx", ".ts", ".jsx", ".js"})


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def rule_present(css: str, selector: str) -> bool:
    return re.search(rf"(?m)^\s*{re.escape(selector)}\s*\{{", css) is not None


def source_texts() -> list[tuple[Path, str]]:
    files: list[tuple[Path, str]] = []
    for path in RENDERER.rglob("*"):
        if path.is_file() and path.suffix in CSS_SUFFIXES and path != APP_CSS:
            files.append((path, path.read_text(encoding="utf-8")))
    return files


def old_rule_errors(app_css: str) -> list[str]:
    return [selector for selector in OLD_SELECTORS if rule_present(app_css, selector)]


def consumer_errors(files: list[tuple[Path, str]]) -> list[str]:
    errors: list[str] = []
    for path, source in files:
        for selector in OLD_SELECTORS:
            if selector in source:
                errors.append(f"{path.relative_to(ROOT)}:{selector}")
    return errors


def validate_contract(app_css: str, files: list[tuple[Path, str]], docs: str, manifest: str) -> None:
    if old_rule_errors(app_css):
        raise ValueError("app.css 残留已清理旧规则")
    if consumer_errors(files):
        raise ValueError("渲染层残留旧 selector 消费者")
    for selector in RETAINED_SELECTORS:
        if not rule_present(app_css, selector):
            raise ValueError("指定保留规则缺失：" + selector)
    for animation in ("fadeIn", "popIn"):
        if f"@keyframes {animation}" not in app_css:
            raise ValueError("共享动画关键帧缺失：" + animation)
    if SCRIPT not in manifest:
        raise ValueError("manifest 未接线")
    if SCRIPT not in docs:
        raise ValueError("技术参考未接线")


def rejects(mutated: tuple[str, list[tuple[Path, str]], str, str]) -> bool:
    try:
        validate_contract(*mutated)
    except ValueError:
        return True
    return False


def check(app_css: str, files: list[tuple[Path, str]], docs: str, manifest: str) -> tuple[int, int]:
    structures = 0
    validate_contract(app_css, files, docs, manifest)
    structures += 1 + 1 + len(RETAINED_SELECTORS) + 2 + 1 + 1

    behavior = 0
    injected_old = app_css + "\n.old-dead-rule { color: red; }\n"
    behavior += expect(rejects((injected_old.replace(".old-dead-rule", OLD_SELECTORS[0]), files, docs, manifest)), "旧规则 mutation 未被拒绝")
    behavior += expect(rejects((app_css.replace(".send-arrow-btn {", ".send-arrow-removed {", 1), files, docs, manifest)), "保留规则 mutation 未被拒绝")
    behavior += expect(rejects((app_css.replace("@keyframes fadeIn", "@keyframes removedFadeIn", 1), files, docs, manifest)), "动画关键帧 mutation 未被拒绝")
    behavior += expect(rejects((app_css, files + [(ROOT / "synthetic.tsx", OLD_SELECTORS[0])], docs, manifest)), "消费者 mutation 未被拒绝")
    return structures, behavior


def main() -> int:
    try:
        app_css = APP_CSS.read_text(encoding="utf-8")
        files = source_texts()
        docs = DOCS.read_text(encoding="utf-8")
        manifest = MANIFEST.read_text(encoding="utf-8")
        structures, behavior = check(app_css, files, docs, manifest)
        from doc_counts import require_documented_counts
        require_documented_counts(docs, str(DOCS), SCRIPT, structures, behavior)
    except (OSError, ValueError) as error:
        print(f"app.css dead rules 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"app.css dead rules: {structures} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "scripts"))
    raise SystemExit(main())
