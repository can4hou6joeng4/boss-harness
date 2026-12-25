#!/usr/bin/env python3
"""核对任务队列的 live region 收窄。

队列面板条目多、操作按钮密集，整个 `<section>` 作为 live region 时任何条目或
按钮文案变化都会触发整段播报。这里固定 `queueLiveStatus` 的摘要文案：只在待处理
或可见数量变化时播报，截断时补充界面显示数量；面板用视觉隐藏的 `role="status"`
承载摘要，section 不再整体带 `aria-live`。行为侧把真实模块复制到临时目录，由 Node
直接加载核对 4 个用例。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
HELPER = "apps/desktop/src/renderer/src/data/queueLiveStatus.ts"
PANEL = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"

EXPECTED = 5

NODE_SCRIPT = """\
import { queueLiveStatus } from "./queueLiveStatus.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

expect("空队列", queueLiveStatus({ pending: 0, visible: 0, truncated: false }) === "队列：0 项待处理");
expect("未截断", queueLiveStatus({ pending: 3, visible: 3, truncated: false }) === "队列：3 项待处理");
expect("截断补充可见数", queueLiveStatus({ pending: 3, visible: 2, truncated: true }) === "队列：3 项待处理，界面显示 2 项");
expect("字段不互换", queueLiveStatus({ pending: 12, visible: 20, truncated: true }) === "队列：12 项待处理，界面显示 20 项");
expect("千分位", queueLiveStatus({ pending: 12000, visible: 200, truncated: true }) === "队列：12,000 项待处理，界面显示 200 项");

console.log(`PASS ${passed}`);
"""

HELPER_FRAGMENTS = (
    "export interface QueueLiveCounts {",
    "export function queueLiveStatus({ pending, visible, truncated }: QueueLiveCounts): string {",
    'const pendingText = formatCount(pending);',
    'const visibleText = formatCount(visible);',
    'return truncated ? `队列：${pendingText} 项待处理，界面显示 ${visibleText} 项` : `队列：${pendingText} 项待处理`;',
)

PANEL_FRAGMENTS = (
    'import { queueLiveStatus } from "../data/queueLiveStatus";',
    'const liveStatus = queueLiveStatus({ pending: pendingCount, visible: visibleItems.length, truncated: hiddenNote !== "" });',
    '<section className="turn-queue turn-queue-surface" aria-label="任务队列">',
    '<span className="visually-hidden" role="status">{liveStatus}</span>',
    '<p className="turn-queue-stale" role="status">',
    '<p className="turn-queue-note" role="status">',
    '<p className="turn-queue-error" role="status">',
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure(helper: str, panel: str) -> int:
    checked = 0
    checked += _expect(HELPER_FRAGMENTS, helper, HELPER)
    checked += _expect(PANEL_FRAGMENTS, panel, PANEL)
    # 反向断言：section 不再整体作为 live region，摘要节点内不得出现操作按钮。
    start = panel.find('<section className="turn-queue turn-queue-surface"')
    if start < 0:
        raise ValueError(f"{PANEL} 找不到任务队列 section")
    open_tag = panel[start:panel.find(">", start) + 1]
    if "aria-live" in open_tag:
        raise ValueError(f"{PANEL} 的任务队列 section 不得整体作为 live region")
    span = panel.find('<span className="visually-hidden" role="status">')
    end = panel.find("</span>", span) if span >= 0 else -1
    if span < 0 or end < 0:
        raise ValueError(f"{PANEL} 缺少队列摘要的 live region")
    if "<button" in panel[span:end]:
        raise ValueError(f"{PANEL} 的队列摘要 live region 不得包含操作按钮")
    return checked + 3


def _check_behaviors() -> int:
    source = _read(HELPER).replace(
        'import { formatCount } from "@boss-harness/shared";',
        'import { formatCount } from "./formatCount.ts";',
    )
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        # 临时目录没有工作区包；formatCount 只依赖这一份最小实现，摘要逻辑仍用真实模块。
        (folder / "formatCount.ts").write_text(
            'export function formatCount(value: number): string {\n'
            '  if (typeof value !== "number" || !Number.isFinite(value)) return "";\n'
            '  return value.toLocaleString("zh-CN");\n'
            '}\n',
            encoding="utf-8",
        )
        (folder / "queueLiveStatus.ts").write_text(source, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("队列播报摘要行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"队列播报摘要行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_queue_live_region.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_queue_live_region.py")
    if "(#check_queue_live_regionpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_queue_live_region.py 链接")
    if "共 15 项结构、5 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_live_region.py 检查 15 项结构、5 项行为")
    return 2


def check_queue_live_region() -> tuple[int, int]:
    helper = _read(HELPER)
    panel = _read(PANEL)
    structure = _check_structure(helper, panel)
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_queue_live_region()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"队列 live region 核对失败，{error}", file=sys.stderr)
        return 2
    print(f"队列 live region 一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
