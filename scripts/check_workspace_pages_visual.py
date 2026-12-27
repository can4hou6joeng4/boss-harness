#!/usr/bin/env python3
"""核对 WorkspacePages 共享壳层的 CPUI 作用域与跨文件级联。"""

from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/workspace-pages.css"
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"

ALLOWED_MEDIA = ("@media (max-width: 699px)", "@media (max-width: 1399px)", "@media (max-width: 899px)", "@media (prefers-reduced-motion: reduce)")
OLD_TOKENS = ("--text-", "--accent-", "--border-", "--panel-", "--btn-")
FORBIDDEN_RUNTIME = re.compile(r"(?:fetch|setTimeout|setInterval|requestAnimationFrame|window\s*\.\s*boss|ipcRenderer|localStorage|document\s*\.\s*cookie|postMessage|dangerouslySetInnerHTML|innerHTML|eval|new\s+Function|XMLHttpRequest|WebSocket|EventSource)")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def selectors(css: str) -> list[str]:
    result: list[str] = []
    for prelude in re.findall(r"(^|})\s*([^{}]+)\{", css):
        value = prelude[1].strip()
        if value.startswith("@"):
            if value not in ALLOWED_MEDIA:
                raise ValueError(f"at-rule 不在白名单: {value}")
            continue
        result.extend(part.strip() for part in value.split(","))
    return result


def expect(condition: bool, message: str, counts: list[int], behavior: bool = False) -> None:
    if not condition:
        raise ValueError(message)
    counts[1 if behavior else 0] += 1


def main() -> int:
    workspace = read(COMPONENT)
    style = read(STYLE)
    replica = read(REPLICA)
    counts = [0, 0]

    expect(workspace.count("workspace-pages-surface") == 3, "共享壳层 marker 必须只出现在三个页面根", counts)
    expect(workspace.count("className=\"workspace-page workspace-pages-surface recent-sessions-surface\"") == 1, "最近页 marker 契约缺失", counts)
    expect(workspace.count("className=\"workspace-page workspace-pages-surface\"") == 2, "资料库与技能页 marker 契约缺失", counts)
    expect(all(fragment in workspace for fragment in ("query", "libraryQuery", "recentsSearch", "librarySearch", "clearRecentsFilter", "clearLibraryFilter", "syncLibraryVisit", "withLibraryFile", "useClipboardCopy", "data-recents-empty", "data-library-empty", "file-detail-surface", "onInstructionsDirty", "onInstructionsSaving", "onRefreshSkills", "onRefreshTools")), "WorkspacePages 行为契约缺失", counts)
    parsed = selectors(style)
    expect(len(parsed) >= 20, "共享壳层视觉规则不足", counts)
    expect(all(selector.startswith(".workspace-pages-surface") and "*" not in selector for selector in parsed), "样式存在越界或通配选择器", counts, True)
    expect(all(token in style for token in ("--cpui-surface", "--cpui-foreground", "--cpui-muted", "--cpui-border", "--cpui-ring", "--cpui-focus-ring-color", "--cpui-motion-fast", "--cpui-space-")), "CPUI 令牌不完整", counts)
    expect("@media (max-width: 699px)" in style and "@media (prefers-reduced-motion: reduce)" in style and "transition-duration: 0.01ms" in style, "窄窗或 reduced-motion 契约缺失", counts)
    expect(".workspace-page" not in replica, "replica.css 仍残留壳层根规则", counts, True)
    expect(all(shared in replica for shared in (".page-tool-empty, .page-empty-note", ".page-empty.recent-empty", ".page-empty-action")), "共享空态规则被误删", counts)
    expect(not any(token in style for token in OLD_TOKENS), "新壳层样式残留旧主题变量", counts, True)
    expect(not re.search(r"#[0-9a-fA-F]{3,8}|\b(?:rgb|hsl)a?\s*\(", style), "新壳层样式包含硬编码颜色", counts, True)
    expect(".workspace-pages-surface.workspace-page:focus-visible" not in style, "不得改变页面根焦点模型", counts, True)
    expect(not FORBIDDEN_RUNTIME.search(workspace), "WorkspacePages 引入危险运行时", counts, True)
    print(f"Workspace shared shell visual: {counts[0]} structural checks, {counts[1]} behavior checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as error:
        raise SystemExit(str(error))
