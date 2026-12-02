#!/usr/bin/env python3
"""核对重启内核后的模型线路核对。

重启只保证内核进程重新启动，不保证保存的线路被内核解析或可用。`modelRouteCheck.ts`
保持纯函数：按保存的 provider 在 `model/list` 目录中查找同线路，区分生效、线路不可用、
内核未报告该线路与目录读取失败；`inherit` 报告内核当前线路，`none` 直接确认模型调用
已禁用。`ConnectionSettings.tsx` 在重启成功后读取模型目录并据此给出提示，读取失败不
覆盖重启结果。本脚本静态核对纯函数、设置页接线与反向约束，并用 Node 直接加载真实模块
覆盖六类行为。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ROUTE = "apps/desktop/src/renderer/src/data/modelRouteCheck.ts"
FORM = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

ROUTE_FRAGMENTS = (
    " * 重启内核后的模型线路核对。",
    "export function modelRouteCheck(input: {",
    'if (input.provider === "none") {',
    "const models = input.models;",
    "if (models === null) {",
    'if (input.provider === "inherit") {',
    "const matched = routeByName(models, input.provider);",
    "if (!current.available) {",
    "if (!matched.available) {",
    "内核已重启，模型配置已生效（",
)

# 重启回执必须经目录核对：读取模型目录后再决定提示，读取失败降级到驾驶舱核对；
# 只有最新一次核对可以改写提示（复用 attemptToken 的作废标记）。
VERIFY_FLOW = """    // 只接受最新一次核对：旧结论不能覆盖新提示、重启失败文案或保存回执。
    const mine = startAttempt(routeAttempt.current);
    let models: ModelDescriptor[] | null = null;
    try { models = await configuredModels(); }
    catch { models = null; }
    if (!mounted.current || !attemptCurrent(routeAttempt.current, mine)) return;
    const check = modelRouteCheck({ provider: modelView?.provider ?? "inherit", models });
    setModelNotice(check.text);
    setModelNoticeWarn(check.kind === "unavailable" || check.kind === "missing" || check.kind === "unreadable");"""

RESTART_FLOW = """        if (!status.running) {
          // 重启失败：在途核对（来自上一次重启）不能覆盖失败文案，失败提示使用警示样式。
          invalidateAttempts(routeAttempt.current);
          setModelNoticeWarn(true);
          setModelNotice(`内核重启失败：${status.error || "本地内核仍未运行"}。`);
          return;
        }
        // 内核已用保存的配置重新启动：模型服务测试从此反映新配置。
        onModelPendingRestartChange?.(false);
        void verifyKernelRoute();"""

# 重启请求异常同样作废在途核对并使用警示样式：失败文案不能被旧结论覆盖或淡化。
RESTART_ERROR_FLOW = """        // 重启请求异常：在途核对不能覆盖失败文案，失败提示使用警示样式。
        invalidateAttempts(routeAttempt.current);
        setModelNoticeWarn(true);
        setModelNotice(`内核重启失败：${harnessErrorText(cause)}。`);"""

RESTART_START_FLOW = """    // 新一次重启：作废上一次重启后仍在途的线路核对。
    invalidateAttempts(routeAttempt.current);
    setModelRestarting(true); setModelNotice(""); setModelNoticeWarn(false);"""

SAVE_INVALIDATE_FLOW = """        // 保存后配置尚未生效：在途的线路核对来自旧配置，不能覆盖保存回执。
        invalidateAttempts(routeAttempt.current);"""

# 保存被拒绝或请求失败同样作废在途核对：旧线路结论不能覆盖拒绝或失败说明。
SAVE_REJECT_FLOW = """        if (!result.ok) {
          // 保存被内核拒绝：在途核对不能覆盖拒绝说明，失败提示使用警示样式。
          invalidateAttempts(routeAttempt.current);
          setModelNoticeWarn(true);
          setModelNotice(result.message);
          return;
        }"""

SAVE_ERROR_FLOW = """        // 保存请求失败：在途核对不能覆盖失败提示，失败提示使用警示样式。
        invalidateAttempts(routeAttempt.current);
        setModelNoticeWarn(true);
        setModelNotice(`保存模型配置失败：${harnessErrorText(cause)}。`);"""

# 重新连接同样重建内核：发起前必须作废在途核对，成功分支随后核对新内核的线路。
RECONNECT_START_FLOW = """    // 重新连接会重建内核子进程：作废在途线路核对，旧内核的结论不能落到新连接或失败提示旁。
    invalidateAttempts(routeAttempt.current);"""

RECONNECT_FLOW = """      // 与「重启内核」同样核对新内核的线路：旧结论（含重启失败文案）不能留在这里。
      if (status.running) void verifyKernelRoute();"""

FORM_FRAGMENTS = (
    'import { attemptCurrent, createAttemptToken, invalidateAttempts, startAttempt } from "../data/attemptToken";',
    'import { harnessErrorText, connectionReport, configuredModels, harnessStatus, reconnectHarness } from "../data/harnessBridge";',
    'import { modelRouteCheck } from "../data/modelRouteCheck";',
    "const [modelNoticeWarn, setModelNoticeWarn] = useState(false);",
    "const routeAttempt = useRef(createAttemptToken());",
    "const verifyKernelRoute = async (): Promise<void> => {",
    VERIFY_FLOW,
    RESTART_FLOW,
    RESTART_ERROR_FLOW,
    RESTART_START_FLOW,
    SAVE_INVALIDATE_FLOW,
    SAVE_REJECT_FLOW,
    SAVE_ERROR_FLOW,
    RECONNECT_START_FLOW,
    RECONNECT_FLOW,
    'className={`settings-policy-status${modelNoticeWarn ? " is-error" : ""}`}',
)

NODE_ROUTE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { modelRouteCheck } = await import(pathToFileURL(process.argv[2]).href);
const model = (provider, id, available = true) => ({ provider, id, configured: true, available });
const checks = [
  modelRouteCheck({ provider: "openai", models: [model("openai", "gpt-5")] }),
  modelRouteCheck({ provider: "openai", models: [model("openai", "gpt-5", false)] }),
  modelRouteCheck({ provider: "anthropic", models: [model("openai", "gpt-5")] }),
  modelRouteCheck({ provider: "openai", models: null }),
  modelRouteCheck({ provider: "inherit", models: [model("openai", "gpt-5"), model("anthropic", "claude-sonnet-5-5")] }),
  modelRouteCheck({ provider: "none", models: null }),
  modelRouteCheck({ provider: "inherit", models: [] }),
  modelRouteCheck({ provider: "openai", models: [model("openai", "kernel-default")] }),
  modelRouteCheck({ provider: "inherit", models: [model("openai", "gpt-5", false)] }),
];
process.stdout.write(JSON.stringify(checks));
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
            raise ValueError("Node 线路核对用例超时") from None
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[:400]
        raise ValueError("Node 线路核对用例失败" + (f"：{detail}" if detail else ""))
    try:
        return json.loads(completed.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的线路核对结果") from None


def _check_structure() -> int:
    structure = _expect(ROUTE_FRAGMENTS, _read(ROUTE), ROUTE)
    structure += _expect(FORM_FRAGMENTS, _read(FORM), FORM)
    route_source = _read(ROUTE)
    for fragment in ("document.", "window.", "react", "electron"):
        if fragment in route_source:
            raise ValueError(f"{ROUTE} 不应依赖 {fragment}：判定必须保持纯函数")
    structure += 4
    form = _read(FORM)
    if 'setModelNotice(status.running ? "内核已重启，模型配置已生效。"' in form:
        raise ValueError(f"{FORM} 不得在未核对目录时声称配置已生效")
    if "void verifyKernelRoute();" not in form:
        raise ValueError(f"{FORM} 重启成功必须触发线路核对")
    verify_start = form.index("const verifyKernelRoute = async (): Promise<void> => {")
    verify_end = form.index("const cancelModelRestart = (): void => {")
    verify_body = form[verify_start:verify_end]
    if "configuredModels()" not in verify_body:
        raise ValueError(f"{FORM} 的线路核对必须读取内核模型目录")
    if "modelRouteCheck(" not in verify_body:
        raise ValueError(f"{FORM} 的线路核对必须经由纯函数判定")
    structure += 3
    if "attemptCurrent(routeAttempt.current, mine)" not in verify_body:
        raise ValueError(f"{FORM} 的线路核对必须只接受最新一次结果")
    save_start = form.index("const saveModel = (): void => {")
    save_end = form.index("const restartModelKernel = (): void => {")
    save_body = form[save_start:save_end]
    if save_body.index("invalidateAttempts(routeAttempt.current)") > save_body.index("setModelNotice(result.view.encryptionAvailable"):
        raise ValueError(f"{FORM} 的保存成功必须先作废在途线路核对再写回执")
    restart_body = form[form.index("const restartModelKernel = (): void => {"):verify_end]
    if save_body.count("setModelNoticeWarn(true)") != 2:
        raise ValueError(f"{FORM} 的保存失败路径都必须使用警示样式（当前 {save_body.count('setModelNoticeWarn(true)')} 处）")
    if restart_body.count("setModelNoticeWarn(true)") != 2:
        raise ValueError(f"{FORM} 的重启失败路径都必须使用警示样式（当前 {restart_body.count('setModelNoticeWarn(true)')} 处）")
    structure += 4
    return structure


def _check_behaviors() -> int:
    payload = _run_node(NODE_ROUTE_SCRIPT, [str(ROOT / ROUTE)], timeout=60)
    if not isinstance(payload, list) or len(payload) != 9:
        raise ValueError(f"线路核对用例数量不符：{payload!r}")
    active, unavailable, missing, unreadable, inherit, disabled, empty, kernel_model, inherit_unavailable = payload
    if active.get("kind") != "active" or active.get("text") != "内核已重启，模型配置已生效（openai · gpt-5）。":
        raise ValueError(f"生效用例不符：{active!r}")
    if unavailable.get("kind") != "unavailable" or "不可用" not in unavailable.get("text", ""):
        raise ValueError(f"线路不可用用例不符：{unavailable!r}")
    if missing.get("kind") != "missing" or "未报告该线路" not in missing.get("text", ""):
        raise ValueError(f"线路缺失用例不符：{missing!r}")
    if unreadable.get("kind") != "unreadable" or "读取失败" not in unreadable.get("text", ""):
        raise ValueError(f"目录读取失败用例不符：{unreadable!r}")
    if inherit.get("kind") != "inherit" or "当前线路为 openai · gpt-5" not in inherit.get("text", ""):
        raise ValueError(f"继承线路用例不符：{inherit!r}")
    if disabled.get("kind") != "disabled" or "已禁用" not in disabled.get("text", ""):
        raise ValueError(f"禁用线路用例不符：{disabled!r}")
    if empty.get("kind") != "missing" or "未报告任何模型线路" not in empty.get("text", ""):
        raise ValueError(f"空目录用例不符：{empty!r}")
    if kernel_model.get("kind") != "active" or "kernel-default" not in kernel_model.get("text", ""):
        raise ValueError(f"模型名以内核为准的用例不符：{kernel_model!r}")
    if inherit_unavailable.get("kind") != "unavailable" or "openai · gpt-5" not in inherit_unavailable.get("text", ""):
        raise ValueError(f"继承线路不可用用例不符：{inherit_unavailable!r}")
    return 9


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_model_route_check.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_model_route_check.py")
    if "[`check_model_route_check.py`](#check_model_route_checkpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_model_route_check.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_model_route_check.py 检查 {summary}")
    for fragment in ("modelRouteCheck", "model/list", "inherit", "不可用"):
        if fragment not in docs:
            raise ValueError(f"{DOCS} 的 check_model_route_check.py 小节缺少「{fragment}」说明")


def check_model_route_check() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_model_route_check()
    except (OSError, ValueError) as error:
        print(f"线路核对规则失败，{error}", file=sys.stderr)
        return 2
    print(f"线路核对规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
