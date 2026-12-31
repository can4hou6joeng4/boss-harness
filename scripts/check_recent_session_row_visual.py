#!/usr/bin/env python3
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/components/RecentSessionRow.tsx"
PARENT = ROOT / "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def runtime_errors(source: str) -> list[str]:
    return [token for token in ("fetch(", "window.boss", "ipcRenderer", "localStorage", "sessionStorage", "setTimeout(", "setInterval(", "document.", "dangerouslySetInnerHTML", "createPortal(") if token in source]

def component_errors(component: str, parent: str) -> list[str]:
    required = (
        'import { IconChevronRight, IconHistory } from "./Icons";',
        'import { formatRelativeTime } from "@boss-harness/shared";',
        'import type { SessionItem } from "../data/mockData";',
        "export interface RecentSessionRowProps {",
        "session: SessionItem;",
        "project: string;",
        "now: number;",
        "onSelect: (session: SessionItem) => void;",
        "export function RecentSessionRow(",
        'className="recent-row recent-session-row-surface"',
        'className="recent-row-icon"',
        "formatRelativeTime(session.updatedAt, now)",
        "dateTime={session.updatedAt}",
        "onSelect(session)",
        "IconChevronRight size={14}",
    )
    errors: list[str] = []
    missing = [token for token in required if token not in component]
    if missing:
        errors.append("RecentSessionRow 缺少：" + "、".join(missing))
    dangerous = runtime_errors(component)
    if dangerous:
        errors.append("RecentSessionRow 引入危险运行时：" + "、".join(dangerous))
    if '<RecentSessionRow key={session.id}' not in parent:
        errors.append("WorkspacePages 缺少 RecentSessionRow 接线")
    if "recentRows.map(({ session, project }) => <button" in parent or 'className="recent-row"' in parent:
        errors.append("WorkspacePages 仍保留最近会话行内 JSX")
    if parent.count("<RecentSessionRow ") != 1:
        errors.append("WorkspacePages 必须唯一接线 RecentSessionRow")
    return errors

def main() -> int:
    component = read(COMPONENT)
    parent = read(PARENT)
    errors = component_errors(component, parent)
    if errors:
        raise SystemExit("RecentSessionRow 基线契约失败：" + "；".join(errors))
    for mutated, marker in (
        (parent.replace('<RecentSessionRow key={session.id}', '<RecentSessionRow key={session.title}', 1), "key=id"),
        (component.replace('onSelect(session)', 'onSelect(project as SessionItem)', 1), "onSelect session"),
        (component.replace('formatRelativeTime(session.updatedAt, now)', 'session.updatedAt', 1), "relative time"),
        (component.replace('className="recent-row-icon"', 'className="recent-icon"', 1), "icon marker"),
    ):
        mutated_component = mutated if marker != "key=id" else component
        mutated_parent = mutated if marker == "key=id" else parent
        mutation_errors = component_errors(mutated_component, mutated_parent)
        if not mutation_errors:
            raise SystemExit("RecentSessionRow mutation 未拒绝：" + marker)
    print("Recent session row visual: 17 structural checks, 4 behavior checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
