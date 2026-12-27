#!/usr/bin/env python3
"""核对重启内核前的回合保护。

模型配置保存后需要重启内核生效，而重启会终止并重建内核子进程：正在生成的回合与
等待审批的工具调用都会中断；重新连接同样重建内核，保存、重启与重新连接三者互斥。
`modelRestartGuard.ts` 保持纯函数（确认判定与文案），
`ConnectionSettings.tsx` 在存在进行中的回合时让第一次点击只进入确认态，应用统一
维护的运行集合经 App → AppShell → SettingsDialog 显式传入。本脚本静态核对纯函数、
设置页接线与传参链，并用 Node 直接加载真实模块覆盖判定、归一化与文案。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
GUARD = "apps/desktop/src/renderer/src/data/modelRestartGuard.ts"
FORM = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
APP = "apps/desktop/src/renderer/src/App.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
DIALOG = "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/connection.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

GUARD_FRAGMENTS = (
    " * 重启内核前的回合保护。",
    "function runningCount(runningTurns: number): number {",
    "return Number.isSafeInteger(runningTurns) && runningTurns > 0 ? runningTurns : 0;",
    "export function modelRestartNeedsConfirm(runningTurns: number): boolean {",
    "return runningCount(runningTurns) > 0;",
    "export function modelRestartConfirmLabel(runningTurns: number): string {",
    "return `确认重启（将中断 ${runningCount(runningTurns)} 个进行中的回合）`;",
    "export function modelRestartRunningCount(runningTurns: number): number {",
    "return runningCount(runningTurns);",
)

# 确认守卫的控制流整段固定：中间插入、删除或重排语句（含提前 return）一律失配。
CONFIRM_FLOW = """    // 有进行中的回合时第一次点击只进入确认态：重启会终止并重建内核子进程，
    // 正在生成的回合与等待审批的工具调用都会中断。
    if (modelRestartNeedsConfirm(runningThreadCount) && !modelRestartArmed) {
      setModelRestartArmed(true); setModelNotice("");
      return;
    }
    setModelRestartArmed(false);
    modelFocus.current = { trigger: "restart", phase: "wait" };
    // 新一次重启：作废上一次重启后仍在途的线路核对。
    invalidateAttempts(routeAttempt.current);
    setModelRestarting(true); setModelNotice(""); setModelNoticeWarn(false);
    void reconnectHarness()"""

# 保存成功与回合归零后的确认态清除：确认回执不能跨保存或跨新回合复用。
SAVE_CLEAR_FLOW = """        setModelClear({ openai: false, anthropic: false });
        // 保存成功即离开重启确认态：之后再重启需要重新确认。
        setModelRestartArmed(false);"""

RESET_FLOW = """  // 回合全部结束后确认态彻底清除：之后开始的新回合需要重新确认，不复用旧回执。
  useLayoutEffect(() => {
    if (!modelRestartNeedsConfirm(runningThreadCount)) setModelRestartArmed(false);
  }, [runningThreadCount]);"""

FORM_FRAGMENTS = (
    "import { modelRestartConfirmLabel, modelRestartNeedsConfirm, modelRestartRunningCount } from \"../data/modelRestartGuard\";",
    "{ harnessUp: boolean; onLogin?: () => void; runningThreadCount?: number; modelPendingRestart?: boolean; onModelPendingRestartChange?: (next: boolean, generation?: number) => void; onModelDraftDirtyChange?: (dirty: boolean) => void }",
    "const [modelRestartArmed, setModelRestartArmed] = useState(false);",
    CONFIRM_FLOW,
    "const cancelModelRestart = (): void => {",
    "modelRestartButton.current?.focus();",
    SAVE_CLEAR_FLOW,
    RESET_FLOW,
    'data-model-action="restart"',
    "data-model-restart-cancel",
    "data-model-restart-guard",
    "modelRestartConfirmLabel(runningThreadCount)",
    "modelRestartRunningCount(runningThreadCount)",
    "disabled={modelRestarting || modelSaving || reconnecting || !window.boss?.saveModelSettings}",
    # 保存、重启与重新连接互斥：交错会让新内核在配置落盘前启动，命中待重启提示后又被清除。
    "if (!modelDraft || modelSaving || modelRestarting || reconnecting || !window.boss?.saveModelSettings) return;",
    "if (modelRestarting || modelSaving || reconnecting) return;",
    "if (reconnecting || modelSaving || modelRestarting) return;",
    'ref={actionRef("reconnect")} disabled={reconnecting || modelSaving || modelRestarting} onClick={reconnect}',
    "ref={modelSaveButton} disabled={modelSaving || modelRestarting || reconnecting} onClick={saveModel}",
)

CHAIN_FRAGMENTS = {
    APP: (
        "running={Boolean(activeSession && runningThreadIds.has(activeSession.id))} runningThreadCount={runningThreadIds.size}",
    ),
    SHELL: (
        "/** 任意会话中正在运行的回合数；设置页重启内核前据此要求确认。 */",
        "runningThreadCount?: number;",
        "runningThreadCount={props.runningThreadCount ?? 0}",
    ),
    DIALOG: (
        "/** 任意会话中正在运行的回合数；模型配置重启内核前据此要求确认。 */",
        "runningThreadCount?: number;",
        "runningThreadCount = 0",
        "<ConnectionSettings harnessUp={harnessUp} runningThreadCount={runningThreadCount} modelPendingRestart={modelPendingRestart} onModelPendingRestartChange={onModelPendingRestartChange} onLogin={onLogin ? requestLogin : undefined} onModelDraftDirtyChange={setModelDraftDirty} />",
    ),
}

NODE_GUARD_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { modelRestartNeedsConfirm, modelRestartConfirmLabel, modelRestartRunningCount } =
  await import(pathToFileURL(process.argv[2]).href);
process.stdout.write(JSON.stringify({
  needs: [0, 1, 3, -1, 1.5, NaN, Infinity].map(modelRestartNeedsConfirm),
  counts: [3, 0, -2, 2.5, NaN].map(modelRestartRunningCount),
  labels: [1, 4, -1, 0].map(modelRestartConfirmLabel),
}));
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _run_node(script: str, args: list[str], timeout: int = 120) -> object:
    with tempfile.TemporaryDirectory() as directory:
        harness = Path(directory) / "harness.mjs"
        harness.write_text(script, encoding="utf-8")
        try:
            completed = subprocess.run(
                ["node", "--no-warnings", str(harness), *args],
                cwd=ROOT, capture_output=True, text=True, timeout=timeout,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 重启保护用例超时") from None
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[:400]
        raise ValueError("Node 重启保护用例失败" + (f"：{detail}" if detail else ""))
    try:
        return json.loads(completed.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的重启保护结果") from None


def _check_structure() -> int:
    structure = _expect(GUARD_FRAGMENTS, _read(GUARD), GUARD)
    structure += _expect(FORM_FRAGMENTS, _read(FORM), FORM)
    for relative, fragments in CHAIN_FRAGMENTS.items():
        structure += _expect(fragments, _read(relative), relative)
    structure += _expect((
        ".connection-surface .connection-check-controls .settings-button.is-armed { border-color: var(--cpui-warning); color: var(--cpui-warning); }",
    ), _read(STYLES), STYLES)
    guard_source = _read(GUARD)
    for fragment in ("document.", "window.", "react", "electron"):
        if fragment in guard_source:
            raise ValueError(f"{GUARD} 不应依赖 {fragment}：判定必须保持纯函数")
    structure += 4
    form = _read(FORM)
    start = form.index("const restartModelKernel = (): void => {")
    end = form.index("const cancelModelRestart = (): void => {")
    restart_body = form[start:end]
    if "void reconnectHarness()" not in restart_body:
        raise ValueError(f"{FORM} 的重启函数缺少内核重启调用")
    if restart_body.index("modelRestartNeedsConfirm(runningThreadCount)") > restart_body.index("void reconnectHarness()"):
        raise ValueError(f"{FORM} 的确认判定必须在重启调用之前")
    if "onClick={() => void reconnectHarness()" in form:
        raise ValueError(f"{FORM} 不得绕过确认态直接绑定重启")
    # 确认态只在仍有进行中的回合时生效：回合归零后样式、按钮文案、取消入口与提示自动回到普通态。
    armed_checks = form.count("modelRestartArmed && modelRestartNeedsConfirm(runningThreadCount)")
    if armed_checks != 4:
        raise ValueError(f"{FORM} 的确认态必须同时约束样式、按钮文案、取消入口与提示（当前 {armed_checks} 处）")
    structure += 1
    return structure


def _check_behaviors() -> int:
    payload = _run_node(NODE_GUARD_SCRIPT, [str(ROOT / GUARD)], timeout=60)
    if not isinstance(payload, dict):
        raise ValueError("重启保护纯函数结果不是对象")
    needs = payload.get("needs")
    if needs != [False, True, True, False, False, False, False]:
        raise ValueError(f"确认判定不符：{needs!r}")
    counts = payload.get("counts")
    if counts != [3, 0, 0, 0, 0]:
        raise ValueError(f"回合数归一化不符：{counts!r}")
    labels = payload.get("labels")
    expected = [
        "确认重启（将中断 1 个进行中的回合）",
        "确认重启（将中断 4 个进行中的回合）",
        "确认重启（将中断 0 个进行中的回合）",
        "确认重启（将中断 0 个进行中的回合）",
    ]
    if labels != expected:
        raise ValueError(f"确认文案不符：{labels!r}")
    return 7 + 5 + 4


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_model_restart_guard.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_model_restart_guard.py")
    if "[`check_model_restart_guard.py`](#check_model_restart_guardpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_model_restart_guard.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_model_restart_guard.py 检查 {summary}")
    for fragment in ("确认态", "重启内核", "进行中的回合"):
        if fragment not in docs:
            raise ValueError(f"{DOCS} 的 check_model_restart_guard.py 小节缺少「{fragment}」说明")


def check_model_restart_guard() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_model_restart_guard()
    except (OSError, ValueError) as error:
        print(f"重启保护规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"重启保护规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
