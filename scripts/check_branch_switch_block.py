#!/usr/bin/env python3
"""核对分支切换的界面侧阻断原因与判定顺序。

归档会话的提示不能只把用户指向默认关闭的「已归档」分组：分组未显示或侧栏收起时
入口并不存在。这里固定纯模块的阻断优先级、归档提示与排队判定，并用 Node 加载
真实模块覆盖各分支；同时核对 `useSessionBranches` 仍导出同名函数、`App.tsx` 两处
调用保持接线，避免实现与调用方漂移。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODULE = "apps/desktop/src/renderer/src/data/branchSwitchBlock.ts"
BRANCHES = "apps/desktop/src/renderer/src/data/useSessionBranches.ts"
APP = "apps/desktop/src/renderer/src/App.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

EXPECTED = 12

NODE_SCRIPT = """\
import { branchSwitchBlock } from "./branchSwitchBlock.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const base = { connected: true, archived: false, running: false, queueItems: [], compacting: false, switching: false };
expect("未连接优先于归档", branchSwitchBlock({ ...base, connected: false, archived: true })?.includes("本地内核未连接") === true);
const archived = branchSwitchBlock({ ...base, archived: true }) ?? "";
expect("归档说明恢复步骤", archived.includes("请先在侧栏恢复会话"));
expect("归档说明分组可能未显示", archived.includes("若侧栏未显示「已归档」分组"));
expect("归档提示指向显示选项", archived.includes("侧栏显示选项中开启"));
expect("归档提示保留内核原因", archived.includes("内核 -32004"));
expect("切换中阻断", branchSwitchBlock({ ...base, switching: true })?.includes("正在切换分支") === true);
expect("运行中阻断", branchSwitchBlock({ ...base, running: true })?.includes("回合运行中") === true);
expect("压缩中阻断", branchSwitchBlock({ ...base, compacting: true })?.includes("正在生成摘要") === true);
expect("排队项阻断", branchSwitchBlock({ ...base, queueItems: [{ id: "1", kind: "followUp", status: "queued" }] })?.includes("排队或投递中") === true);
expect("投递项阻断", branchSwitchBlock({ ...base, queueItems: [{ id: "1", kind: "followUp", status: "delivering" }] })?.includes("排队或投递中") === true);
expect("仅暂停项可切换", branchSwitchBlock({ ...base, queueItems: [{ id: "1", kind: "followUp", status: "paused" }] }) === null);
expect("干净状态可切换", branchSwitchBlock(base) === null);

console.log(`PASS ${passed}`);
"""

MODULE_FRAGMENTS = (
    "export interface BranchSwitchBlockOptions {",
    "connected: boolean;",
    "archived: boolean;",
    "running: boolean;",
    "queueItems: QueueItem[];",
    "compacting: boolean;",
    "switching: boolean;",
    "export function branchSwitchBlock(options: BranchSwitchBlockOptions): string | null {",
    "请先在侧栏恢复会话；若侧栏未显示「已归档」分组，可先在侧栏显示选项中开启",
    'item.status === "queued" || item.status === "delivering"',
)
BRANCHES_FRAGMENTS = (
    'export { branchSwitchBlock } from "./branchSwitchBlock";',
)
APP_FRAGMENTS = (
    'import { branchSupport, branchSwitchBlock, useSessionBranches } from "./data/useSessionBranches";',
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure(module: str, branches: str, app: str) -> int:
    checked = 0
    checked += _expect(MODULE_FRAGMENTS, module, MODULE)
    checked += _expect(BRANCHES_FRAGMENTS, branches, BRANCHES)
    checked += _expect(APP_FRAGMENTS, app, APP)
    # 反向断言：实现只保留在纯模块，调用方两处接线不能漂移，归档提示不能退回无条件指向分组。
    if "export function branchSwitchBlock(" in branches:
        raise ValueError(f"{BRANCHES} 不应保留 branchSwitchBlock 的第二份实现")
    if app.count("branchSwitchBlock({") != 2:
        raise ValueError(f"{APP} 的活动会话与弹窗目标都必须经过 branchSwitchBlock")
    if "请先在侧栏「已归档」中恢复会话" in module:
        raise ValueError(f"{MODULE} 的归档提示不得无条件声称「已归档」分组可见")
    return checked + 3


def _check_behaviors() -> int:
    source = _read(MODULE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "branchSwitchBlock.ts").write_text(source, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("分支切换阻断行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"分支切换阻断行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_branch_switch_block.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_branch_switch_block.py")
    if "共 15 项结构、12 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_branch_switch_block.py 检查 15 项结构、12 项行为")
    return 2


def check_branch_switch_block() -> tuple[int, int]:
    module = _read(MODULE)
    branches = _read(BRANCHES)
    app = _read(APP)
    structure = _check_structure(module, branches, app)
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_branch_switch_block()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"分支切换阻断核对失败，{error}", file=sys.stderr)
        return 2
    print(f"分支切换阻断一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
