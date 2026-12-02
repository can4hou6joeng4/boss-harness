#!/usr/bin/env python3
"""核对保存模型配置后的测试来源说明。

「测试模型」经运行中的内核执行，测试的是内核启动时解析的线路；应用内保存的配置
需要重启内核或重新连接才生效。`modelTestNotice.ts` 保持纯函数：只有已保存配置、
保存后尚未重启、且模型行已有检查结果时才返回说明文案。待重启状态由常驻的
`AppShell` 持有并经 `SettingsDialog` 传入，关闭设置再打开不会丢失；`ConnectionSettings.tsx`
在保存成功时记录，在重启或重新连接成功后清除，并把说明显示在模型服务行的检查
结果下。本脚本静态核对模块、三层传参链与接线，并用 Node 直接加载真实模块覆盖条件组合。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NOTICE = "apps/desktop/src/renderer/src/data/modelTestNotice.ts"
FORM = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
DIALOG = "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"
GUIDE = "docs/USER_GUIDE.md"

NOTICE_FRAGMENTS = (
    " * 模型服务测试结果的配置来源说明。",
    "export const MODEL_TEST_PENDING_RESTART_NOTE = ",
    "export function modelTestNotice(input: { stored: boolean; pendingRestart: boolean; hasResult: boolean }): string {",
    'return input.stored && input.pendingRestart && input.hasResult ? MODEL_TEST_PENDING_RESTART_NOTE : "";',
)

SAVE_FLOW = """        // 保存成功即离开重启确认态：之后再重启需要重新确认。
        setModelRestartArmed(false);
        // 新配置要等内核重启或重新连接才生效；在此之前模型服务测试仍是旧配置。
        // 回执中的 generation 用于识别此后的内核重建（含崩溃后的自动恢复）。
        onModelPendingRestartChange?.(true, result.generation);"""

RESTART_CLEAR_FLOW = """        // 内核已用保存的配置重新启动：模型服务测试从此反映新配置。
        onModelPendingRestartChange?.(false);
        void verifyKernelRoute();"""

RECONNECT_CLEAR_FLOW = """      // 重新连接同样重建内核子进程：应用内保存的模型配置随之生效。
      if (status.running) onModelPendingRestartChange?.(false);"""

SHELL_FRAGMENTS = (
    "  // 保存应用内模型配置后内核尚未重启：设置页关闭再打开也要说明测试结果来自旧配置。\n  const [modelPendingRestart, setModelPendingRestart] = useState(false);",
    "modelPendingRestart={modelPendingRestart} onModelPendingRestartChange={handleModelPendingRestartChange}",
)

DIALOG_FRAGMENTS = (
    "  /** 应用内模型配置已保存但内核尚未重启：测试结果仍来自运行中的旧配置。 */\n  modelPendingRestart?: boolean;\n  onModelPendingRestartChange?: (next: boolean, generation?: number) => void;",
    "modelPendingRestart = false, onModelPendingRestartChange,",
    "modelPendingRestart={modelPendingRestart} onModelPendingRestartChange={onModelPendingRestartChange}",
)

SAVE_NOTICE_FLOW = """        // 两种结果都要说明生效方式：端点与模型同样要等内核以新配置重启。
        setModelNotice(result.view.encryptionAvailable
          ? "模型配置已保存；重启内核后生效。"
          : "端点与模型已保存；系统加密不可用，凭据未保存；重启内核后生效。");"""

FORM_FRAGMENTS = (
    'import { MODEL_TEST_PENDING_RESTART_NOTE, modelTestNotice } from "../data/modelTestNotice";',
    "runningThreadCount = 0, modelPendingRestart = false, onModelPendingRestartChange, onModelDraftDirtyChange }:",
    SAVE_NOTICE_FLOW,
    SAVE_FLOW,
    RESTART_CLEAR_FLOW,
    RECONNECT_CLEAR_FLOW,
    '{row.target === "model" && modelTestNotice({ stored: modelView?.stored === true, pendingRestart: modelPendingRestart, hasResult: row.check !== undefined }) && <p className="settings-row-description connection-startup-warning" role="status" data-model-test-pending>{MODEL_TEST_PENDING_RESTART_NOTE}</p>}',
)

NODE_NOTICE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { modelTestNotice, MODEL_TEST_PENDING_RESTART_NOTE } = await import(pathToFileURL(process.argv[2]).href);
process.stdout.write(JSON.stringify({
  shown: modelTestNotice({ stored: true, pendingRestart: true, hasResult: true }),
  noResult: modelTestNotice({ stored: true, pendingRestart: true, hasResult: false }),
  restarted: modelTestNotice({ stored: true, pendingRestart: false, hasResult: true }),
  notStored: modelTestNotice({ stored: false, pendingRestart: true, hasResult: true }),
  nothing: modelTestNotice({ stored: false, pendingRestart: false, hasResult: false }),
  note: MODEL_TEST_PENDING_RESTART_NOTE,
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
            raise ValueError("Node 测试来源说明用例超时") from None
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[:400]
        raise ValueError("Node 测试来源说明用例失败" + (f"：{detail}" if detail else ""))
    try:
        return json.loads(completed.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的测试来源说明结果") from None


def _check_structure() -> int:
    structure = _expect(NOTICE_FRAGMENTS, _read(NOTICE), NOTICE)
    structure += _expect(SHELL_FRAGMENTS, _read(SHELL), SHELL)
    structure += _expect(DIALOG_FRAGMENTS, _read(DIALOG), DIALOG)
    structure += _expect(FORM_FRAGMENTS, _read(FORM), FORM)
    notice_source = _read(NOTICE)
    for fragment in ("document.", "window.", "react", "electron"):
        if fragment in notice_source:
            raise ValueError(f"{NOTICE} 不应依赖 {fragment}：判定必须保持纯函数")
    structure += 4
    form = _read(FORM)
    if "const [modelPendingRestart" in form:
        raise ValueError(f"{FORM} 不得自行持有待重启状态：关闭设置后必须仍由常驻外壳保留")
    if form.count("onModelPendingRestartChange?.(true, result.generation)") != 1:
        raise ValueError(f"{FORM} 只能在保存成功分支记录待重启")
    structure += 2
    return structure


def _check_behaviors() -> int:
    payload = _run_node(NODE_NOTICE_SCRIPT, [str(ROOT / NOTICE)], timeout=60)
    if not isinstance(payload, dict):
        raise ValueError("测试来源说明结果不是对象")
    note = payload.get("note")
    if not isinstance(note, str) or "运行中的内核配置" not in note or "重启内核" not in note:
        raise ValueError(f"说明文案缺少来源与重启提示：{note!r}")
    if payload.get("shown") != note:
        raise ValueError(f"已保存、待重启且有结果时应展示说明：{payload.get('shown')!r}")
    for key in ("noResult", "restarted", "notStored", "nothing"):
        if payload.get(key) != "":
            raise ValueError(f"{key} 不应展示说明：{payload.get(key)!r}")
    return 6


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_model_test_pending.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_model_test_pending.py")
    if "[`check_model_test_pending.py`](#check_model_test_pendingpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_model_test_pending.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_model_test_pending.py 检查 {summary}")
    for fragment in ("modelTestNotice", "待重启", "运行中的内核配置"):
        if fragment not in docs:
            raise ValueError(f"{DOCS} 的 check_model_test_pending.py 小节缺少「{fragment}」说明")
    guide = _read(GUIDE)
    if "结果旁会说明它来自尚未生效的旧配置" not in guide:
        raise ValueError(f"{GUIDE} 的模型配置小节缺少保存后测试来源说明")


def check_model_test_pending() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_model_test_pending()
    except (OSError, ValueError) as error:
        print(f"测试来源说明规则失败，{error}", file=sys.stderr)
        return 2
    print(f"测试来源说明规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
