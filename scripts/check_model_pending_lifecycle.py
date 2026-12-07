#!/usr/bin/env python3
"""核对待重启模型配置提示的生命周期。

保存应用内模型配置时内核仍用旧配置运行；保存回执记下当时内核连接的 generation。
此后内核被重建（手动重启、重新连接或崩溃后的自动恢复）时，主进程的模型环境
getter 让新进程以保存的配置启动，提示不再成立。`modelPendingLifecycle.ts` 保持
纯函数：保存时未拿到 generation、当前状态读取失败或值不可信时一律保持提示。
`AppShell` 在打开设置时读取内核状态并对比 generation，判定成立才清除。保存回执的
待重启通知写在挂载检查之前，设置页在回执返回前关闭也不会丢失；模型配置行在待重启
期间始终显示常驻横幅，不依赖模型服务行是否已有测试结果。
本脚本静态核对协议字段、主进程回执、纯函数与外壳接线，并用 Node 直接加载
真实模块覆盖边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LIFECYCLE = "apps/desktop/src/renderer/src/data/modelPendingLifecycle.ts"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
FORM = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
DIALOG = "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
MAIN = "apps/desktop/src/main/harness.ts"
PROTOCOL = "packages/protocol/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

LIFECYCLE_FRAGMENTS = (
    " * 待重启提示的生命周期判定。",
    "export function modelPendingStillApplies(",
    "  current: { generation?: unknown; running?: unknown } | null,",
    "  if (pendingGeneration === null) return true;",
    "  if (current === null || current.running !== true) return true;",
    '  if (typeof generation !== "number" || !Number.isSafeInteger(generation) || generation < 0) return true;',
    "  return generation <= pendingGeneration;",
)

PROTOCOL_FRAGMENTS = (
    "      /** 保存时内核连接的 generation：此后内核重建（手动重启、重新连接或自动恢复）即用保存的配置启动。 */",
    "      generation?: number;",
)

MAIN_FLOW = """      refreshModelEnv();
      refreshStartupCheckEnv();
      // 回执带保存时内核连接的 generation：此后内核重建（手动重启、重新连接或
      // 自动恢复）会用保存的配置启动，渲染层据此清除待重启提示。
      const generation = host?.status().generation;
      return typeof generation === "number" ? { ...result, generation } : result;"""

# 保存模型配置后自检环境被替换；自动自检必须在调用时读取最新目标，
# 否则与手动自检使用不同的模型环境，两个入口给出互相矛盾的结论。
AUTO_CHECK_FRAGMENTS = (
    "  startupCheckTarget = checkTarget;",
    "    (signal) => runStartupCheck(startupCheckTarget ?? checkTarget, signal),",
)

SHELL_FLOW = """  const handleModelPendingRestartChange = (pending: boolean, generation?: number): void => {
    if (!pending) {
      modelPendingGeneration.current = null;
      setModelPendingRestart(false);
      return;
    }
    modelPendingGeneration.current = typeof generation === "number" ? generation : null;
    setModelPendingRestart(true);
  };"""

COMPARE_FLOW = """  useEffect(() => {
    if (!settings || !modelPendingRestart) return;
    let cancelled = false;
    void harnessStatus().then(status => {
      if (cancelled || status === null) return;
      if (modelPendingStillApplies(modelPendingGeneration.current, status)) return;
      modelPendingGeneration.current = null;
      setModelPendingRestart(false);
    });
    return () => { cancelled = true; };
  }, [settings, modelPendingRestart, props.harnessUp]);"""

SHELL_FRAGMENTS = (
    'import { harnessStatus } from "../data/harnessBridge";\nimport { modelPendingStillApplies } from "../data/modelPendingLifecycle";',
    "  /** 保存回执中内核连接的 generation；内核重建（含崩溃后的自动恢复）后提示随之清除。 */\n  const modelPendingGeneration = useRef<number | null>(null);",
    SHELL_FLOW,
    COMPARE_FLOW,
    "onModelPendingRestartChange={handleModelPendingRestartChange}",
)

FORM_FRAGMENTS = (
    "onModelPendingRestartChange?: (next: boolean, generation?: number) => void; onModelDraftDirtyChange?: (dirty: boolean) => void }): JSX.Element {",
    # 通知先于挂载检查：设置页在保存回执返回前关闭时也要把待重启状态交给常驻外壳。
    "        if (result.ok) onModelPendingRestartChange?.(true, result.generation);\n        if (!mounted.current) return;",
    '{modelPendingRestart && <p className="settings-row-description connection-startup-warning" role="status" data-model-pending-restart>已保存的模型配置尚未生效；重启内核或重新连接后生效。</p>}',
    # 待重启时内核仍在用旧配置，概览不能声称「当前使用」已保存的配置。
    '{modelView.stored ? (modelPendingRestart ? "应用内已保存模型配置，等待重启生效。" : "当前使用应用内已保存配置。") : "当前使用启动环境中的模型配置。"}',
)

DIALOG_FRAGMENTS = (
    "  onModelPendingRestartChange?: (next: boolean, generation?: number) => void;",
)

NODE_LIFECYCLE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { modelPendingStillApplies } = await import(pathToFileURL(process.argv[2]).href);
const ready = (generation) => ({ generation, running: true });
process.stdout.write(JSON.stringify({
  same: modelPendingStillApplies(3, ready(3)),
  rebuilt: modelPendingStillApplies(3, ready(4)),
  older: modelPendingStillApplies(3, ready(2)),
  noPending: modelPendingStillApplies(null, ready(4)),
  noCurrent: modelPendingStillApplies(3, null),
  notNumber: modelPendingStillApplies(3, ready("4")),
  fractional: modelPendingStillApplies(3, ready(3.5)),
  negative: modelPendingStillApplies(3, ready(-1)),
  zeroToFirst: modelPendingStillApplies(0, ready(1)),
  notRunning: modelPendingStillApplies(3, { generation: 4, running: false }),
  missingRunning: modelPendingStillApplies(3, { generation: 4 }),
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
            raise ValueError("Node 提示生命周期用例超时") from None
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[:400]
        raise ValueError("Node 提示生命周期用例失败" + (f"：{detail}" if detail else ""))
    try:
        return json.loads(completed.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的提示生命周期结果") from None


def _check_structure() -> int:
    structure = _expect(LIFECYCLE_FRAGMENTS, _read(LIFECYCLE), LIFECYCLE)
    structure += _expect(PROTOCOL_FRAGMENTS, _read(PROTOCOL), PROTOCOL)
    structure += _expect((MAIN_FLOW,), _read(MAIN), MAIN)
    structure += _expect(AUTO_CHECK_FRAGMENTS, _read(MAIN), MAIN)
    structure += _expect(SHELL_FRAGMENTS, _read(SHELL), SHELL)
    structure += _expect(FORM_FRAGMENTS, _read(FORM), FORM)
    structure += _expect(DIALOG_FRAGMENTS, _read(DIALOG), DIALOG)
    lifecycle_source = _read(LIFECYCLE)
    for fragment in ("document.", "window.", "react", "electron"):
        if fragment in lifecycle_source:
            raise ValueError(f"{LIFECYCLE} 不应依赖 {fragment}：判定必须保持纯函数")
    structure += 4
    form = _read(FORM)
    if "modelPendingStillApplies" in form:
        raise ValueError(f"{FORM} 不得自行判定提示生命周期：判定由常驻外壳负责")
    if form.count("onModelPendingRestartChange?.(true, result.generation)") != 1:
        raise ValueError(f"{FORM} 只能在保存成功分支记录待重启，并带上回执的 generation")
    if form.count("data-model-pending-restart") != 1:
        raise ValueError(f"{FORM} 的待重启横幅必须唯一且不随模型测试结果隐藏")
    if '{modelView.stored ? "当前使用应用内已保存配置。" :' in form:
        raise ValueError(f"{FORM} 待重启时不得声称当前使用已保存配置")
    structure += 4
    return structure


def _check_behaviors() -> int:
    payload = _run_node(NODE_LIFECYCLE_SCRIPT, [str(ROOT / LIFECYCLE)], timeout=60)
    if not isinstance(payload, dict):
        raise ValueError("提示生命周期结果不是对象")
    expected = {
        "same": True, "rebuilt": False, "older": True, "noPending": True,
        "noCurrent": True, "notNumber": True, "fractional": True, "negative": True,
        "zeroToFirst": False, "notRunning": True, "missingRunning": True,
    }
    for key, want in expected.items():
        if payload.get(key) is not want:
            raise ValueError(f"{key} 判定不符：期望 {want}，实际 {payload.get(key)!r}")
    return len(expected)


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_model_pending_lifecycle.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_model_pending_lifecycle.py")
    if "[`check_model_pending_lifecycle.py`](#check_model_pending_lifecyclepy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_model_pending_lifecycle.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_model_pending_lifecycle.py 检查 {summary}")
    for fragment in ("modelPendingStillApplies", "generation", "自动恢复"):
        if fragment not in docs:
            raise ValueError(f"{DOCS} 的 check_model_pending_lifecycle.py 小节缺少「{fragment}」说明")


def check_model_pending_lifecycle() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_model_pending_lifecycle()
    except (OSError, ValueError) as error:
        print(f"提示生命周期规则失败，{error}", file=sys.stderr)
        return 2
    print(f"提示生命周期规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
