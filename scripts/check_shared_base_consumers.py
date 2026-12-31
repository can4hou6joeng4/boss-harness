#!/usr/bin/env python3
"""核对 page/dialog/popover 共享基座的消费者矩阵与 legacy 级联边界。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
from legacy_cascade import declaration_names, parse_rules, strip_comments  # noqa: E402

REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
APP = ROOT / "apps/desktop/src/renderer/src/styles/app.css"
SETTINGS = ROOT / "apps/desktop/src/renderer/src/styles/settings.css"
THREAD_CANVAS = ROOT / "apps/desktop/src/renderer/src/styles/thread-canvas.css"
LOGIN_SIDEBAR = ROOT / "apps/desktop/src/renderer/src/styles/login-sidebar.css"

TARGET_ROOTS = ("ui-popover", "page-", "dialog-")
MIGRATED_PAGE_HEADING_SELECTORS = frozenset((".page-heading", ".page-heading h1", ".page-heading p"))
MIGRATED_PAGE_SEARCH_SELECTORS = frozenset((".page-search", ".page-search input", ".page-search:focus-within"))
MIGRATED_PAGE_SECTION_SELECTORS = frozenset((
    ".page-section-title", ".page-section-title>span", ".page-section-head",
    ".page-section-head .page-section-title", ".page-tool-empty", ".page-empty-note",
))
MIGRATED_PAGE_EMPTY_SELECTORS = frozenset((
    ".page-empty", ".page-empty h2", ".page-empty h2:focus-visible", ".page-empty p",
    ".page-empty-action", ".page-empty-action p",
))

EXACT_RULES: dict[str, frozenset[str]] = {
    ".ui-popover": frozenset(("animation", "backdrop-filter", "border", "left", "max-width", "min-width", "padding", "position", "text-align", "top", "width", "z-index")),
    ".ui-popover.align-right": frozenset(("left", "right")),
    ".ui-popover.above": frozenset(("bottom", "top")),
    ".ui-popover>button": frozenset(("align-items", "background", "border", "border-radius", "cursor", "display", "font-size", "gap", "min-height", "padding", "text-align", "width")),
    ".ui-popover>button:hover": frozenset(("background",)),
    ".ui-popover>button:focus-visible": frozenset(("background",)),
    ".ui-popover>button:disabled": frozenset(("opacity",)),
    ".ui-popover>button.menu-danger": frozenset(("color",)),
    ".ui-popover small": frozenset(("color", "display", "font-size", "margin-top")),
    ".page-empty": frozenset(("align-items", "color", "display", "flex-direction", "gap", "justify-content", "min-height", "text-align")),
    ".page-empty h2": frozenset(("color", "font-family", "font-size", "font-weight")),
    ".page-empty h2:focus-visible": frozenset(("outline", "outline-offset")),
    ".page-empty p": frozenset(("color", "font-size", "line-height", "margin-bottom", "max-width")),
    ".page-section-title": frozenset(("font-size", "font-weight", "margin-bottom")),
    ".page-section-title>span": frozenset(("color", "font-size", "padding-left")),
    ".page-section-head": frozenset(("align-items", "display", "gap", "justify-content", "margin-bottom")),
    ".page-section-head .page-section-title": frozenset(("margin-bottom",)),
    ".page-tool-empty": frozenset(("color", "font-size", "line-height", "padding")),
    ".page-empty-note": frozenset(("color", "font-size", "line-height", "padding")),
    ".dialog-form": frozenset(("display", "flex-direction", "gap", "padding")),
    ".dialog-form label": frozenset(("color", "display", "flex-direction", "font-size", "gap")),
    ".dialog-form input": frozenset(("background", "border", "border-radius", "color", "font-size", "outline", "padding", "width")),
    ".dialog-form input:focus-visible": frozenset(("outline", "outline-offset")),
    ".dialog-form p": frozenset(("color", "font-size", "line-height")),
    ".dialog-form .solid-button": frozenset(("align-self",)),
    ".dialog-note": frozenset(("color", "font-size", "line-height")),
    ".dialog-actions": frozenset(("display", "gap", "justify-content", "margin-top")),
    ".dialog-form label.branch-summary-option": frozenset(("align-items", "color", "flex-direction", "gap")),
    ".dialog-form label.branch-summary-option input": frozenset(("width",)),
    '.dialog-form label.branch-summary-option input[type="radio"]': frozenset(("width",)),
    ".page-empty.recent-empty": frozenset(("min-height",)),
    ".page-empty-action": frozenset(("align-items", "display", "flex-direction", "gap")),
    ".page-empty-action p": frozenset(("margin",)),
    ".page-tool-empty .subtle-button": frozenset(("display", "margin-top", "width")),
}

KNOWN_COMMA_PRELUDES = frozenset((
    ".ui-popover>button:hover, .ui-popover>button:focus-visible",
    ".page-tool-empty, .page-empty-note",
))
TARGET_CLASSES = frozenset(
    match.group(1)
    for selector in EXACT_RULES
    for match in re.finditer(r"\.([A-Za-z_][A-Za-z0-9_-]*)", selector)
)
SHARED_TOKEN_CLASSES = frozenset(
    token for token in TARGET_CLASSES
    if token == "ui-popover" or token.startswith("page-") or token.startswith("dialog-")
) | frozenset(("page-heading",))

CONSUMERS = {
    "page": {
        "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx": ("page-search", "page-empty"),
        "apps/desktop/src/renderer/src/components/WorkspacePrimitives.tsx": ("page-heading",),
        "apps/desktop/src/renderer/src/components/WorkspaceSkills.tsx": ("page-search", "page-section-head", "page-tool-empty"),
        "apps/desktop/src/renderer/src/components/WorkspaceInstructionsSection.tsx": ("page-section-head", "page-tool-empty"),
        "apps/desktop/src/renderer/src/components/ConnectedToolsSection.tsx": ("page-section-title",),
    },
    "dialog": {
        "apps/desktop/src/renderer/src/components/SessionDialogs.tsx": ("dialog-form", "dialog-actions"),
        "apps/desktop/src/renderer/src/components/ProjectDialogs.tsx": ("dialog-form", "dialog-actions"),
        "apps/desktop/src/renderer/src/shell/QueuePanel.tsx": ("dialog-form", "dialog-actions"),
        "apps/desktop/src/renderer/src/shell/QueueInputDialog.tsx": ("dialog-form", "dialog-actions"),
        "apps/desktop/src/renderer/src/components/BranchDialog.tsx": ("dialog-form", "dialog-actions"),
        "apps/desktop/src/renderer/src/components/CockpitModal.tsx": ("dialog-note",),
        "apps/desktop/src/renderer/src/components/CreateSkillDialog.tsx": ("dialog-form",),
        "apps/desktop/src/renderer/src/components/DeleteSkillDialog.tsx": ("dialog-form",),
        "apps/desktop/src/renderer/src/components/EditSkillDialog.tsx": ("dialog-form",),
        "apps/desktop/src/renderer/src/components/ExportDialog.tsx": ("dialog-form",),
        "apps/desktop/src/renderer/src/components/KeyboardShortcutsModal.tsx": ("dialog-note",),
        "apps/desktop/src/renderer/src/components/RevertConfirmModal.tsx": ("dialog-form",),
        "apps/desktop/src/renderer/src/components/RewindOverlay.tsx": ("dialog-form",),
    },
    "popover": {
        "apps/desktop/src/renderer/src/components/Popover.tsx": ("ui-popover",),
        "apps/desktop/src/renderer/src/shell/Composer.tsx": ("Popover",),
        "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx": ("Popover",),
        "apps/desktop/src/renderer/src/shell/NavigationRail.tsx": ("Popover",),
        "apps/desktop/src/renderer/src/shell/TitleBar.tsx": ("Popover",),
        "apps/desktop/src/renderer/src/shell/HomeView.tsx": ("Popover",),
        "apps/desktop/src/renderer/src/shell/RightPanel.tsx": ("Popover",),
    },
}

FALLBACKS = {
    "replica.css": (
        ".with-summary .messages-container", "@media (min-width: 1800px)",
        "@media (max-width: 1399px)", "@media (max-width: 1199px)",
        "@media (max-width: 899px)", "@media (max-width: 699px)",
        "@media (prefers-reduced-motion: reduce)",
    ),
    "settings.css": (
        "html .composer-surface > textarea", "html[data-density=\"compact\"] .messages-inner",
        "html[data-density=\"compact\"] .msg-row-agent",
        "html[data-density=\"compact\"] .msg-row-user",
        "html[data-density=\"compact\"] .session-row",
        "html[data-density=\"compact\"] .sidebar-session",
        "html[data-density=\"compact\"] .sidebar-session .session-select",
    ),
    "thread-canvas.css": (".thread-canvas-surface .messages-inner",),
    "login-sidebar.css": (".conversation-pane", ".with-browser .main-canvas", "@keyframes loginPulse", ".login-status-symbol.is-loading"),
}

FORBIDDEN_STYLE = (
    re.compile(r"@font-face\b|\burl\s*\(|expression\s*\(|(?<!-)\bbehavior\s*:\s*|javascript\s*:|data\s*:\s*text/html", re.I),
)

ALLOWED_IMPORT = '"./tokens.css"'

def _danger_scan_css(css: str) -> str:
    """Strip explicitly registered compatibility fallbacks before scanning."""
    css = re.sub(r"@media\s*\(prefers-reduced-motion\s*:\s*reduce\s*\)\s*\{[^{}]*!important[^{}]*\}", "", css, flags=re.I)
    css = re.sub(r"html\[data-motion=\"reduced\"\][^{]*\{[^{}]*!important[^{}]*\}", "", css, flags=re.I)
    css = re.sub(r"!\s*important\b", "", css, flags=re.I)
    return css


def _has_shared_token(selector: str) -> bool:
    classes = re.findall(r"\.(-?[_a-zA-Z][\w-]*)", selector)
    return any(token in SHARED_TOKEN_CLASSES for token in classes)


def _raw_preludes(css: str) -> list[str]:
    text = strip_comments(css)
    result: list[str] = []
    for match in re.finditer(r"([^{}]+)\{", text):
        prelude = re.sub(r"\s+", " ", match.group(1)).strip()
        if prelude and not prelude.startswith("@"):
            result.append(prelude)
    return result


def validate_shared_css(css: str, filename: str) -> list[str]:
    errors: list[str] = []
    imports = re.findall(r"@import\s+([^;]+);", css, re.I)
    if filename == APP.name:
        if imports != [ALLOWED_IMPORT]:
            errors.append(f"{filename}: only tokens.css import is allowed")
    elif imports:
        errors.append(f"{filename}: unexpected @import")
    for pattern in FORBIDDEN_STYLE:
        if pattern.search(_danger_scan_css(css)):
            errors.append(f"{filename}: forbidden style construct")
    for prelude in _raw_preludes(css):
        if "\\" in prelude and re.search(r"(?:ui-popover|page|dialog)", prelude):
            errors.append(f"{filename}: escaped shared selector: {prelude}")
            continue
        if not _has_shared_token(prelude):
            continue
        if "," in prelude and prelude not in KNOWN_COMMA_PRELUDES:
            errors.append(f"{filename}: unregistered comma selector: {prelude}")
    try:
        rules = parse_rules(css)
    except ValueError as error:
        return errors + [f"{filename}: {error}"]
    for rule in rules:
        if rule.selector in MIGRATED_PAGE_HEADING_SELECTORS:
            errors.append(f"{filename}: migrated page heading selector returned to shared CSS: {rule.selector}")
            continue
        if rule.selector in MIGRATED_PAGE_SEARCH_SELECTORS:
            errors.append(f"{filename}: migrated page search selector returned to shared CSS: {rule.selector}")
            continue
        if rule.selector in MIGRATED_PAGE_SECTION_SELECTORS:
            errors.append(f"{filename}: migrated page section selector returned to shared CSS: {rule.selector}")
            continue
        if rule.selector in MIGRATED_PAGE_EMPTY_SELECTORS:
            errors.append(f"{filename}: migrated page empty selector returned to shared CSS: {rule.selector}")
            continue
        if not _has_shared_token(rule.selector):
            continue
        if rule.contexts:
            errors.append(f"{filename}: shared selector in non-root context: {rule.selector}")
        if rule.selector not in EXACT_RULES:
            errors.append(f"{filename}: unregistered shared selector: {rule.selector}")
            continue
        if any(token in rule.selector for token in (":is(", ":where(", ":has(", "\\", "::")):
            errors.append(f"{filename}: unsafe selector syntax: {rule.selector}")
        names = frozenset(declaration_names(rule.body))
        if names != EXACT_RULES[rule.selector]:
            errors.append(f"{filename}: declaration registry mismatch: {rule.selector}")
    return errors


def check_fallbacks() -> list[str]:
    errors: list[str] = []
    files = {
        "replica.css": REPLICA, "settings.css": SETTINGS,
        "thread-canvas.css": THREAD_CANVAS, "login-sidebar.css": LOGIN_SIDEBAR,
    }
    for name, needles in FALLBACKS.items():
        path = files[name]
        if not path.is_file():
            errors.append(f"missing fallback file: {name}")
            continue
        text = path.read_text()
        for needle in needles:
            normalized = re.sub(r"\s+", " ", text)
            if needle not in text and re.sub(r"\s+", "", needle) not in re.sub(r"\s+", "", text):
                errors.append(f"missing fallback: {name}:{needle}")
    return errors


def check_consumers() -> list[str]:
    errors: list[str] = []
    for group, entries in CONSUMERS.items():
        for relative, tokens in entries.items():
            path = ROOT / relative
            if not path.is_file():
                errors.append(f"missing {group} consumer: {relative}")
                continue
            text = path.read_text()
            if not any(token in text for token in tokens):
                errors.append(f"consumer marker missing: {relative}")
    return errors


def mutation_matrix() -> tuple[int, list[str]]:
    baseline = REPLICA.read_text()
    cases = {
        "ancestor": baseline.replace(".page-empty.recent-empty {", ".workspace .page-empty.recent-empty {", 1),
        "attribute": baseline.replace(".page-tool-empty .subtle-button {", ".page-tool-empty[data-kind=\"x\"] .subtle-button {", 1),
        "functional": baseline.replace(".dialog-note {", ".dialog-note:is(.x) {", 1),
        "pseudo-element": baseline.replace(".page-tool-empty .subtle-button {", ".page-tool-empty .subtle-button::before {", 1),
        "comma": baseline.replace(".page-empty.recent-empty {", ".page-empty.recent-empty, .page-empty-extra {", 1),
        "escape": baseline.replace(".dialog-note {", ".dialog\\-note {", 1),
        "similar-class": baseline.replace(".page-empty.recent-empty {", ".page-empty-extra {", 1),
        "unknown-declaration": baseline.replace(".page-tool-empty .subtle-button { margin-top:", ".page-tool-empty .subtle-button { padding-top:", 1),
        "family-substitution": baseline.replace(".page-tool-empty .subtle-button { margin-top:", ".page-tool-empty .subtle-button { background-color:", 1),
        "media-wrapper": baseline.replace(".page-empty.recent-empty {", "@media (max-width: 1px) { .page-empty.recent-empty {", 1),
        "migrated-page-heading": baseline + "\n.page-heading { display: flex; }",
        "migrated-page-search": baseline + "\n.page-search { display: flex; }",
        "migrated-page-section": baseline + "\n.page-section-head { display: flex; }",
        "migrated-page-empty": baseline + "\n.page-empty { display: flex; }",
    }
    failures: list[str] = []
    for name, sample in cases.items():
        errors = validate_shared_css(sample, name)
        if name == "similar-class":
            if errors:
                failures.append(f"safe mutation rejected: {name}")
        elif not errors:
            failures.append(f"mutation not rejected: {name}")
    return len(cases), failures


def main() -> int:
    structural = 0
    behavior = 0
    errors: list[str] = []
    for path in (REPLICA, APP, SETTINGS):
        errors.extend(validate_shared_css(path.read_text(), path.name))
        structural += 1
    errors.extend(check_fallbacks())
    structural += len(FALLBACKS)
    errors.extend(check_consumers())
    structural += sum(len(group) for group in CONSUMERS.values())
    matrix_count, matrix_errors = mutation_matrix()
    behavior += matrix_count
    errors.extend(matrix_errors)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(f"Shared base consumers: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
