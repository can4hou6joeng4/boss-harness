#!/usr/bin/env python3
"""核对项目侧栏会话徽标的跨文件纯展示契约。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SIDEBAR = ROOT / "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
BADGES = ROOT / "apps/desktop/src/renderer/src/components/ProjectSidebarSessionBadges.tsx"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
RUNTIME = (
    re.compile(r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource)\b", re.I),
    re.compile(r"\b(?:window|globalThis)\s*\.\s*(?:boss|require)\b|\bipcRenderer\b|\b(?:localStorage|sessionStorage|indexedDB)\b", re.I),
    re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame)\s*\(", re.I),
    re.compile(r"(?:dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|querySelector(?:All)?|createElement)", re.I),
    re.compile(r"\b(?:eval|Function|import)\s*\(", re.I),
)

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def main() -> int:
    sidebar, badges, docs = read(SIDEBAR), read(BADGES), read(DOCS)
    structures = 0
    structures += expect('import { ProjectSidebarSessionBadges } from "../components/ProjectSidebarSessionBadges";' in sidebar, "父层导入缺失")
    structures += expect(sidebar.count("<ProjectSidebarSessionBadges") == 1, "徽标组件接线必须唯一")
    structures += expect(badges.count("export interface ProjectSidebarSessionBadgesProps") == 1, "props 接口必须唯一")
    structures += expect(all(token in badges for token in ("session-hidden-badge", "session-archived-badge", "session-completed-badge", "session-approval-badge", "session-queue-badge", "session-failure-badge")), "六类徽标 class 缺失")
    order = tuple(badges.index(token) for token in ("session-hidden-badge", "session-archived-badge", "session-completed-badge", "session-approval-badge", "session-queue-badge", "session-failure-badge"))
    structures += expect(order == tuple(sorted(order)), "徽标顺序必须为隐藏、归档、完成、审批、队列、异常")
    structures += expect(all(token in badges for token in ("hidden", "archived", "completed", "approvalText", "approvalTitle", "queueText", "queueTitle", "queuePaused", "failed", "failureTitle")), "props 投影不完整")
    structures += expect("check_project_sidebar_session_badges_visual.py" in docs, "技术参考缺少守卫说明")
    behaviors = 0
    behaviors += expect(not any(pattern.search(badges) for pattern in RUNTIME), "徽标组件不得包含 runtime 或副作用")
    behaviors += expect("formatCount" not in badges and "SessionItem" not in badges, "徽标组件不得复制业务派生")
    behaviors += expect("approvalText &&" in badges and "queueText &&" in badges and "failed &&" in badges, "徽标显示门禁缺失")
    behaviors += expect("queuePaused ? \" has-paused\" : \"\"" in badges, "暂停队列 class 契约缺失")
    behaviors += expect("approvalTitle ?? undefined" in badges and "title={queueTitle}" in badges and "title={failureTitle}" in badges, "title 投影契约缺失")
    behaviors += expect("hidden={isHidden}" in sidebar and "approvalText={approvalBadge}" in sidebar and "queuePaused={queuePaused > 0}" in sidebar and "failed={failed}" in sidebar, "父层派生接线缺失")
    behaviors += expect("fetch(\"x\")" not in badges and not any(pattern.search(badges) for pattern in RUNTIME), "原始组件不得包含 runtime")
    print(f"ProjectSidebarSessionBadges visual: {structures} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"ProjectSidebarSessionBadges visual 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
