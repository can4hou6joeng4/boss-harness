#!/usr/bin/env python3
"""核对内联确认条卸载后的键盘焦点回退。

分支确认、首页替换 / 新任务确认与工作区离开确认原先只清空待确认状态。
取消按钮随确认条卸载后焦点落到 `body`，键盘用户失去当前位置。共用钩子在
确认条打开时记录触发控件，关闭时仅在焦点确实丢失后交还；页面导航导致触发
控件卸载时，分别回落到分支弹窗、首页输入框或技能编辑区。用户已把焦点移到
其它有效控件时不得抢占。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
HELPER = "apps/desktop/src/renderer/src/data/inlineConfirmFocus.ts"
HOOK = "apps/desktop/src/renderer/src/data/useInlineConfirmFocus.ts"
BRANCH = "apps/desktop/src/renderer/src/components/BranchDialog.tsx"
HOME = "apps/desktop/src/renderer/src/shell/HomeView.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
EDITOR = "apps/desktop/src/renderer/src/components/WorkspaceInstructionsEditor.tsx"

HELPER_FRAGMENTS = (
    " * 内联确认条关闭后的焦点回退。",
    'export type InlineConfirmFocusTarget = "trigger" | "fallback" | "none";',
    "export function inlineConfirmTrigger(active: HTMLElement | null): HTMLElement | null {",
    "return active === null || active === document.body ? null : active;",
    "export function inlineConfirmFocusTarget(",
    'if (!focusLost) return "none";',
    'if (triggerUsable) return "trigger";',
    'if (fallbackUsable) return "fallback";',
    'return "none";',
)

HOOK_FRAGMENTS = (
    'import { useLayoutEffect, useRef } from "react";',
    'import { inlineConfirmFocusTarget, inlineConfirmTrigger } from "./inlineConfirmFocus";',
    "function focusable(target: HTMLElement | null): target is HTMLElement {",
    "return target !== null",
    "&& target !== document.body",
    "&& target.isConnected",
    "&& target.getClientRects().length > 0",
    '&& !target.matches(":disabled,[aria-disabled=\'true\']")',
    '&& target.closest("[inert]") === null;',
    "export function useInlineConfirmFocus(",
    "const triggerRef = useRef<HTMLElement | null>(null);",
    "const wasOpen = useRef<string | null>(null);",
    "const fallbackRef = useRef(fallback); fallbackRef.current = fallback;",
    "const triggerAllowedRef = useRef(triggerAllowed); triggerAllowedRef.current = triggerAllowed;",
    "useLayoutEffect(() => {",
    "if (confirm !== null) {",
    "if (wasOpen.current === confirm) return;",
    "wasOpen.current = confirm;",
    "const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;",
    "const candidate = inlineConfirmTrigger(active);",
    "triggerRef.current = candidate !== null && triggerAllowedRef.current(candidate) ? candidate : null;",
    "if (wasOpen.current === null) return;",
    "wasOpen.current = null;",
    "const active = document.activeElement;",
    "const trigger = triggerRef.current;",
    "triggerRef.current = null;",
    "const focusLost = active === null || active === document.body || !active.isConnected;",
    "const triggerUsable = focusable(trigger);",
    "const fallbackTarget = focusLost && !triggerUsable ? fallbackRef.current() : null;",
    "const target = inlineConfirmFocusTarget(focusLost, triggerUsable, focusable(fallbackTarget));",
    'if (target === "trigger") trigger?.focus({ preventScroll: true });',
    'else if (target === "fallback") fallbackTarget?.focus({ preventScroll: true });',
)

COMPONENT_FRAGMENTS = {
    BRANCH: (
        'import { useInlineConfirmFocus } from "../data/useInlineConfirmFocus";',
        'useInlineConfirmFocus(target === null ? null : target.turnId ?? "root",',
        "() => refreshButtonRef.current,",
        'trigger => rootRef.current?.contains(trigger) === true && trigger.closest(".branch-confirm") === null);',
        '<button type="button" className="secondary-button" data-branch-switch="cancel" disabled={state.switching} onClick={() => setTarget(null)}>取消</button>',
    ),
    HOME: (
        'import { useInlineConfirmFocus } from "../data/useInlineConfirmFocus";',
        'const homeConfirm = pendingSuggestion !== null ? "suggestion" : props.pendingTemplate ? "template" : pendingNewTask ? "new-task" : null;',
        "useInlineConfirmFocus(homeConfirm, () => ref.current);",
        '<button type="button" onClick={() => setPendingSuggestion(null)}>取消</button>',
        '<button type="button" onClick={() => props.onResolveTemplate?.(false)}>取消</button>',
    ),
    SHELL: (
        'import { useInlineConfirmFocus } from "../data/useInlineConfirmFocus";',
        'useInlineConfirmFocus(pendingWorkspaceLeave !== null && page === "skills" ? pendingWorkspaceLeave.kind : null, () =>',
        'document.querySelector<HTMLElement>("#workspace-instructions-text:not(:disabled)")',
        '?? document.querySelector<HTMLElement>(".context-panel-instructions-editor")',
        "?? sidebarMainHeadingRef.current);",
        '<button type="button" onClick={() => setPendingWorkspaceLeave(null)}>知道了</button>',
        '<button type="button" onClick={() => resolveWorkspaceLeave(false)}>继续编辑</button>',
    ),
    EDITOR: (
        '<div className="context-panel-instructions-editor workspace-instructions-editor-surface" ref={rootRef} role="group" aria-label="工作区常驻说明编辑器" tabIndex={-1}>',
    ),
}

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { inlineConfirmFocusTarget, inlineConfirmTrigger } = await import(pathToFileURL(process.argv[1]).href);
const body = { id: "body" };
const trigger = { id: "trigger" };
globalThis.document = { body };
const id = value => value === null ? null : value.id;
const result = {
  triggers: [
    id(inlineConfirmTrigger(null)),
    id(inlineConfirmTrigger(body)),
    id(inlineConfirmTrigger(trigger)),
  ],
  targets: [
    inlineConfirmFocusTarget(false, true, true),
    inlineConfirmFocusTarget(false, false, false),
    inlineConfirmFocusTarget(true, true, true),
    inlineConfirmFocusTarget(true, false, true),
    inlineConfirmFocusTarget(true, false, false),
    inlineConfirmFocusTarget(true, true, false),
  ],
};
process.stdout.write(JSON.stringify(result));
"""

EXPECTED_TRIGGERS = (None, None, "trigger")
EXPECTED_TARGETS = ("none", "none", "trigger", "fallback", "none", "trigger")


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _node_matrix() -> dict:
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / "inlineConfirmFocus.ts"
        target.write_text(_read(HELPER), encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
                cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 内联确认焦点试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 内联确认焦点试算失败，请核对 Node.js 24+ 与 inlineConfirmFocus.ts"
                + (f"：{detail[:300]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的内联确认焦点结果") from None
    for key in ("triggers", "targets"):
        if not isinstance(payload.get(key), list):
            raise ValueError(f"Node 未返回 {key} 列表")
    return payload


def _compare(actual: list, expected: tuple, label: str) -> int:
    if actual != list(expected):
        raise ValueError(f"内联确认焦点{label}用例不符：期望 {list(expected)!r}，实际 {actual!r}")
    return len(expected)


def _check_behaviors() -> int:
    payload = _node_matrix()
    return _compare(payload["triggers"], EXPECTED_TRIGGERS, "触发控件") + _compare(
        payload["targets"], EXPECTED_TARGETS, "回退目标")


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_inline_confirm_focus.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_inline_confirm_focus.py")
    if "(#check_inline_confirm_focuspy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_inline_confirm_focus.py 链接")
    if f"共 {structure} 项结构、{behavior} 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_inline_confirm_focus.py 检查 {structure} 项结构、{behavior} 项行为")


def check_inline_confirm_focus() -> tuple[int, int]:
    structure = _expect(HELPER_FRAGMENTS, _read(HELPER), HELPER)
    structure += _expect(HOOK_FRAGMENTS, _read(HOOK), HOOK)
    for path, fragments in COMPONENT_FRAGMENTS.items():
        structure += _expect(fragments, _read(path), path)
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_inline_confirm_focus()
    except (OSError, ValueError) as error:
        print(f"内联确认焦点核对失败，{error}", file=sys.stderr)
        return 2
    print(f"内联确认焦点一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
