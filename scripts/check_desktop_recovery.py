#!/usr/bin/env python3
"""核对桌面端启动恢复清单的接线、回执收敛与安全边界。

`recovery/list` 只读列出上次进程退出时中断的会话。桌面端在启动与重连后读取清单，
以「有 N 个会话因上次退出中断」提示用户，逐条提供查看 / 续接入口；续接仍必须回到
会话区走既有 `turn/continue` 显式确认，绝不自动发起模型请求。清单跨进程边界进入
渲染层，只允许展示会话标题（或标识）与固定原因码，回执中的消息正文、工具参数与
本机路径必须在收敛时丢弃。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

SECURITY = "apps/desktop/src/main/security.ts"
BRIDGE = "apps/desktop/src/renderer/src/data/harnessBridge.ts"
RECOVERY = "apps/desktop/src/renderer/src/data/recovery.ts"
APP = "apps/desktop/src/renderer/src/App.tsx"
SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
NOTICE = "apps/desktop/src/renderer/src/shell/RecoveryNotice.tsx"
SHARED = "packages/shared/src/index.ts"
REFERENCE = "docs/TECHNICAL_REFERENCE.md"
DESKTOP_GUIDE = "docs/DESKTOP_GUIDE.md"
IMPORT_LINE = 'import { codePointLength } from "@boss-harness/shared";\n'

NODE_SCRIPT = r"""
const E = "😀";
const C = "中";
const UNKNOWN = "恢复清单回执无法识别，已停止操作。";
const AUTO = "恢复清单声明允许自动续跑，已停止操作。";
const { recoveryListOf } = await import("./recovery.ts");
let passed = 0;
const expect = (label, actual, expected) => {
  const left = JSON.stringify(actual);
  const right = JSON.stringify(expected);
  if (left !== right) throw new Error(`${label}：期望 ${right}，实际 ${left}`);
  passed += 1;
};
const errorOf = fn => {
  try {
    fn();
    return "NO_ERROR";
  } catch (error) {
    return error instanceof Error ? error.message : String(error);
  }
};
const candidate = (overrides = {}) => ({
  threadId: "thread-1",
  sourceTurnId: "turn-1",
  eligible: true,
  autoResumeAllowed: false,
  title: " 会话标题 ",
  reasonCode: "CONTINUATION_REJECTED",
  reason: "消息正文 secret body",
  interruptedAt: "2026-01-01T00:00:00Z",
  boundary: "user_input",
  completedToolCalls: 3,
  path: "/Users/alice/secret",
  ...overrides,
});
const raw = (overrides = {}) => ({
  bootId: "boot-secret",
  unstable: false,
  autoResumeAllowed: false,
  warning: "warning text",
  candidates: [candidate()],
  truncated: false,
  truncatedCount: 0,
  decisions: [{ bootId: "boot-secret", threadId: "thread-1", sourceTurnId: "turn-1",
    decision: "continued", decidedAt: 1, reasonCode: "HIDDEN" }],
  ...overrides,
});

const clean = recoveryListOf(raw());
expect("根对象只保留白名单字段",
  Object.keys(clean).sort(),
  ["autoResumeAllowed", "candidates", "truncated", "truncatedCount", "unstable", "warning"]);
expect("候选只保留白名单字段",
  Object.keys(clean.candidates[0]).sort(),
  ["autoResumeAllowed", "eligible", "reasonCode", "sourceTurnId", "threadId", "title"]);
expect("候选标题去除首尾空白", clean.candidates[0].title, "会话标题");
expect("根对象 autoResumeAllowed 恒为 false", clean.autoResumeAllowed, false);
expect("候选 autoResumeAllowed 恒为 false", clean.candidates[0].autoResumeAllowed, false);
const serialized = JSON.stringify(clean);
expect("收敛结果不泄露正文、路径、启动标识或内部字段",
  ["secret", "alice", "boot-secret", "HIDDEN", "interruptedAt", "completedToolCalls", "boundary"]
    .some(token => serialized.includes(token)),
  false);
expect("原回执不被写回额外字段", Object.keys(recoveryListOf(raw({ unstable: true }))).includes("unstable"), true);

expect("空回执被拒", errorOf(() => recoveryListOf(null)), UNKNOWN);
expect("数组回执被拒", errorOf(() => recoveryListOf([])), UNKNOWN);
expect("字符串回执被拒", errorOf(() => recoveryListOf("recovery")), UNKNOWN);
expect("根 autoResumeAllowed 缺失被拒", errorOf(() => recoveryListOf(raw({ autoResumeAllowed: undefined }))), UNKNOWN);
expect("根 autoResumeAllowed 非布尔被拒", errorOf(() => recoveryListOf(raw({ autoResumeAllowed: "false" }))), UNKNOWN);
expect("根 autoResumeAllowed 为 true 被拒", errorOf(() => recoveryListOf(raw({ autoResumeAllowed: true }))), AUTO);
expect("unstable 非布尔被拒", errorOf(() => recoveryListOf(raw({ unstable: "false" }))), UNKNOWN);
expect("warning 非字符串被拒", errorOf(() => recoveryListOf(raw({ warning: 3 }))), UNKNOWN);
expect("truncated 非布尔被拒", errorOf(() => recoveryListOf(raw({ truncated: "false" }))), UNKNOWN);
expect("truncatedCount 负数被拒", errorOf(() => recoveryListOf(raw({ truncatedCount: -1 }))), UNKNOWN);
expect("truncatedCount 小数被拒", errorOf(() => recoveryListOf(raw({ truncatedCount: 1.5 }))), UNKNOWN);
expect("truncatedCount 字符串被拒", errorOf(() => recoveryListOf(raw({ truncatedCount: "0" }))), UNKNOWN);
expect("truncatedCount 超安全整数被拒", errorOf(() => recoveryListOf(raw({ truncatedCount: 9007199254740992 }))), UNKNOWN);
expect("candidates 非数组被拒", errorOf(() => recoveryListOf(raw({ candidates: {} }))), UNKNOWN);
expect("candidates 超过上限被拒",
  errorOf(() => recoveryListOf(raw({ candidates: Array.from({ length: 201 }, (_, i) => candidate({ threadId: `t-${i}` })) }))),
  UNKNOWN);

expect("候选非对象被拒", errorOf(() => recoveryListOf(raw({ candidates: [null] }))), UNKNOWN);
expect("候选数组被拒", errorOf(() => recoveryListOf(raw({ candidates: [[]] }))), UNKNOWN);
expect("候选 autoResumeAllowed 为 true 被拒",
  errorOf(() => recoveryListOf(raw({ candidates: [candidate({ autoResumeAllowed: true })] }))), AUTO);
expect("候选 autoResumeAllowed 缺失被拒",
  errorOf(() => recoveryListOf(raw({ candidates: [candidate({ autoResumeAllowed: undefined })] }))), UNKNOWN);
expect("候选 threadId 为空被拒",
  errorOf(() => recoveryListOf(raw({ candidates: [candidate({ threadId: "" })] }))), UNKNOWN);
expect("候选 threadId 超长被拒",
  errorOf(() => recoveryListOf(raw({ candidates: [candidate({ threadId: "a".repeat(201) })] }))), UNKNOWN);
expect("候选 sourceTurnId 超长被拒",
  errorOf(() => recoveryListOf(raw({ candidates: [candidate({ sourceTurnId: E.repeat(201) })] }))), UNKNOWN);
expect("候选 eligible 非布尔被拒",
  errorOf(() => recoveryListOf(raw({ candidates: [candidate({ eligible: "true" })] }))), UNKNOWN);
expect("候选 title 非字符串被拒",
  errorOf(() => recoveryListOf(raw({ candidates: [candidate({ title: 1 })] }))), UNKNOWN);
expect("候选 reasonCode 非字符串被拒",
  errorOf(() => recoveryListOf(raw({ candidates: [candidate({ reasonCode: 1 })] }))), UNKNOWN);
expect("候选 reasonCode 小写被拒",
  errorOf(() => recoveryListOf(raw({ candidates: [candidate({ reasonCode: "continuation_rejected" })] }))), UNKNOWN);
expect("候选 reasonCode 路径被拒",
  errorOf(() => recoveryListOf(raw({ candidates: [candidate({ reasonCode: "/Users/alice/file" })] }))), UNKNOWN);
expect("候选 reasonCode 超长被拒",
  errorOf(() => recoveryListOf(raw({ candidates: [candidate({ reasonCode: "A".repeat(121) })] }))), UNKNOWN);

const omitted = recoveryListOf(raw({ candidates: [candidate({ title: null, reasonCode: null })] })).candidates[0];
expect("候选 null 标题与原因码按缺失处理", Object.keys(omitted).sort(),
  ["autoResumeAllowed", "eligible", "sourceTurnId", "threadId"]);
const blank = recoveryListOf(raw({ candidates: [candidate({ title: "  \n\t ", reasonCode: "  " })] })).candidates[0];
expect("候选空白标题与原因码按缺失处理", Object.keys(blank).sort(),
  ["autoResumeAllowed", "eligible", "sourceTurnId", "threadId"]);
expect("候选原因码去空白并保留固定码",
  recoveryListOf(raw({ candidates: [candidate({ reasonCode: "  CONTINUATION_REJECTED  " })] })).candidates[0].reasonCode,
  "CONTINUATION_REJECTED");
expect("候选原因码允许 120 码点",
  recoveryListOf(raw({ candidates: [candidate({ reasonCode: "A" + "B".repeat(119) })] })).candidates[0].reasonCode,
  "A" + "B".repeat(119));
expect("候选原因码允许数字与下划线",
  recoveryListOf(raw({ candidates: [candidate({ reasonCode: "A_1" })] })).candidates[0].reasonCode, "A_1");

expect("候选 ID 允许 200 码点",
  recoveryListOf(raw({ candidates: [candidate({ threadId: E.repeat(200), sourceTurnId: E.repeat(200) })] })).candidates[0].threadId,
  E.repeat(200));
expect("候选标题按 500 码点截断",
  recoveryListOf(raw({ candidates: [candidate({ title: "  " + E.repeat(501) + "  " })] })).candidates[0].title,
  E.repeat(500));
expect("候选标题按 500 个 CJK 码点截断",
  recoveryListOf(raw({ candidates: [candidate({ title: C.repeat(501) })] })).candidates[0].title,
  C.repeat(500));
expect("warning 按 2048 码点截断",
  Array.from(recoveryListOf(raw({ warning: E.repeat(2049) })).warning).length, 2048);
expect("warning 截断后仍是合法字符串",
  recoveryListOf(raw({ warning: E.repeat(2049) })).warning, E.repeat(2048));
expect("unstable 与截断计数保留",
  (() => { const result = recoveryListOf(raw({ unstable: true, truncated: true, truncatedCount: 7 })); return [result.unstable, result.truncated, result.truncatedCount]; })(),
  [true, true, 7]);
expect("候选上限 200 条被接受",
  recoveryListOf(raw({ candidates: Array.from({ length: 200 }, (_, i) => candidate({ threadId: `t-${i}` })) })).candidates.length,
  200);
expect("多条候选保持输入顺序",
  recoveryListOf(raw({ candidates: [candidate({ threadId: "a" }), candidate({ threadId: "b" })] })).candidates.map(item => item.threadId),
  ["a", "b"]);

console.log(JSON.stringify({ passed }));
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _between(source: str, start: str, end: str, label: str) -> str:
    begin = source.find(start)
    if begin < 0:
        raise ValueError(f"桌面恢复清单结构变化：缺少 {label}")
    begin += len(start)
    finish = source.find(end, begin)
    if finish < 0:
        raise ValueError(f"桌面恢复清单结构变化：{label} 未闭合")
    return source[begin:finish]


def _run_node() -> int:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        source = _read(RECOVERY)
        if IMPORT_LINE not in source:
            raise ValueError("恢复清单模块缺少 codePointLength 导入，无法在隔离目录中试算")
        shared_uri = (folder / "shared.ts").as_uri()
        copied = source.replace(
            IMPORT_LINE,
            f"import {{ codePointLength }} from {json.dumps(shared_uri)};\n",
            1,
        )
        (folder / "recovery.ts").write_text(copied, encoding="utf-8")
        harness = folder / "harness.mjs"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or "").strip()
            if len(detail) > 400:
                detail = detail[:397] + "…"
            raise ValueError(f"Node 恢复清单回执行为检查失败：{detail or error.returncode}") from None
    try:
        payload = json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as error:
        raise ValueError(f"Node 恢复清单回执输出无法解析：{result.stdout[:200]}") from None
    passed = payload.get("passed")
    if not isinstance(passed, int) or passed <= 0:
        raise ValueError("Node 恢复清单回执行为计数无效")
    return passed


def _check_structures() -> int:
    checked = 0
    security = _read(SECURITY)
    methods = _between(security, "const RENDERER_METHODS = new Set([", "]);", "RENDERER_METHODS")
    if '"recovery/list"' not in methods:
        raise ValueError("桌面恢复清单结构变化：recovery/list 未进入渲染层白名单")
    checked += 1
    if (
        'if (payload.method === "recovery/list" && params && Reflect.ownKeys(params).length > 0) {' not in security
        or 'throw new Error("recovery list does not accept params");' not in security
    ):
        raise ValueError("桌面恢复清单结构变化：recovery/list 必须拒绝非空参数")
    checked += 1

    bridge = _read(BRIDGE)
    if (
        "export function recoveryList(): Promise<RecoveryListResponse> {" not in bridge
        or "return contextRequest(ClientMethods.recoveryList, undefined);" not in bridge
    ):
        raise ValueError("桌面恢复清单结构变化：渲染桥缺少无参 recoveryList()")
    checked += 1

    recovery = _read(RECOVERY)
    for forbidden in ("raw.reason", "raw.interruptedAt", "raw.boundary", "raw.completedToolCalls",
                      "raw.bootId", "raw.decisions", "raw.decidedAt"):
        if re.search(rf"{re.escape(forbidden)}\b", recovery):
            raise ValueError(f"桌面恢复清单结构变化：recovery.ts 不得读取 {forbidden}")
    checked += 1
    if "if (raw.autoResumeAllowed === true) invalidAutoResume();" not in recovery:
        raise ValueError("桌面恢复清单结构变化：回执必须拒绝 autoResumeAllowed=true")
    checked += 1
    candidate_interface = _between(recovery, "export interface RecoveryCandidateView {", "}", "候选视图接口")
    candidate_keys = set(re.findall(r"^\s+(\w+)\??:", candidate_interface, re.MULTILINE))
    if candidate_keys != {"threadId", "sourceTurnId", "eligible", "autoResumeAllowed", "title", "reasonCode"}:
        raise ValueError(f"桌面恢复清单结构变化：候选视图字段超出白名单 {sorted(candidate_keys)}")
    checked += 1
    view_interface = _between(recovery, "export interface RecoveryView {", "}", "恢复清单视图接口")
    view_keys = set(re.findall(r"^\s+(\w+)\??:", view_interface, re.MULTILINE))
    if view_keys != {"unstable", "autoResumeAllowed", "warning", "candidates", "truncated", "truncatedCount"}:
        raise ValueError(f"桌面恢复清单结构变化：恢复清单视图字段超出白名单 {sorted(view_keys)}")
    checked += 1
    for message in ("恢复清单回执无法识别，已停止操作。", "恢复清单声明允许自动续跑，已停止操作。"):
        if message not in recovery:
            raise ValueError(f"桌面恢复清单结构变化：缺少固定错误文案 {message}")
    checked += 1

    app = _read(APP)
    for fragment in (
        "recoveryList",
        "const [recovery, setRecovery] = useState<RecoveryView | null>(null);",
        "void recoveryList().then(raw => {",
        "const view = recoveryListOf(raw);",
        "setRecovery(view.candidates.length > 0 || view.unstable ? view : null);",
        "恢复清单读取失败：",
        "recovery={",
        "onRecoveryView={handleRecoveryView}",
        "onRecoveryContinue={handleRecoveryContinue}",
    ):
        if fragment not in app:
            raise ValueError(f"桌面恢复清单结构变化：App.tsx 缺少 {fragment}")
    ready_branch = _between(app, 'if (event.params?.state === "ready") {', "\n        }\n        else {", "连接就绪刷新分支")
    for fragment in (
        'const leftover = previous && !previous.running ? connectionNotice(previous) : "";',
        "showError(leftover);",
        "void refresh();",
    ):
        if fragment not in ready_branch:
            raise ValueError(f"桌面恢复清单结构变化：连接就绪分支缺少 {fragment}")
    checked += 1
    view_handler = _between(app, "const handleRecoveryView = useCallback(", "}, [", "查看入口")
    if "handleSelectSession(session)" not in view_handler:
        raise ValueError("桌面恢复清单结构变化：查看入口必须定位到会话")
    checked += 1
    continue_handler = _between(app, "const handleRecoveryContinue = useCallback(", "}, [", "续接入口")
    if "handleSelectSession(session)" not in continue_handler:
        raise ValueError("桌面恢复清单结构变化：续接入口必须定位到会话")
    checked += 1
    if "continueTurn(" in continue_handler or "readTurnContinuation(" in continue_handler:
        raise ValueError("桌面恢复清单结构变化：续接入口不得绕过会话区显式确认直接发起 RPC")
    checked += 1
    if "candidate.sourceTurnId !== check.sourceTurnId" not in app:
        raise ValueError("桌面恢复清单结构变化：续接成功后必须从清单移除对应候选")
    checked += 1
    if "sessionsLoaded ? recovery : null" not in app:
        raise ValueError("桌面恢复清单结构变化：会话列表加载前不得展示可点击的恢复清单")
    checked += 1

    shell = _read(SHELL)
    for fragment in (
        'import { RecoveryNotice } from "./RecoveryNotice";',
        'import type { RecoveryCandidateView, RecoveryView } from "../data/recovery";',
        "recovery?: RecoveryView | null;",
        "continuationSupported?: boolean;",
        "onRecoveryView?: (candidate: RecoveryCandidateView) => void;",
        "onRecoveryContinue?: (candidate: RecoveryCandidateView) => void;",
        "${props.recovery ? \"with-recovery \" : \"\"}",
        "{props.recovery && <RecoveryNotice recovery={props.recovery} continuationSupported={props.continuationSupported === true}",
    ):
        if fragment not in shell:
            raise ValueError(f"桌面恢复清单结构变化：AppShell.tsx 缺少 {fragment}")
    checked += 1

    notice = _read(NOTICE)
    for fragment in (
        'aria-label="上次退出中断的会话"',
        "本次启动处于崩溃—续跑风险，请核对下列会话后再决定是否续接。",
        "有 {formatCount(total)} 个会话因上次退出中断",
        "仅列出前 {formatCount(recovery.candidates.length)} 个",
        ">查看</button>",
        ">续接</button>",
        "disabled={!candidate.eligible || !continuationSupported}",
    ):
        if fragment not in notice:
            raise ValueError(f"桌面恢复清单结构变化：RecoveryNotice.tsx 缺少 {fragment}")
    checked += 1
    for forbidden in (r"candidate\.reason\b", r"candidate\.interruptedAt", r"candidate\.boundary",
                      r"candidate\.completedToolCalls", r"recovery\.decisions", r"recovery\.bootId",
                      r"recovery\.reason\b"):
        if re.search(forbidden, notice):
            raise ValueError(f"桌面恢复清单结构变化：RecoveryNotice.tsx 不得渲染 {forbidden}")
    checked += 1
    if "dangerouslySetInnerHTML" in notice or "innerHTML" in notice:
        raise ValueError("桌面恢复清单结构变化：RecoveryNotice.tsx 不得注入 HTML")
    checked += 1

    guide = _read(DESKTOP_GUIDE)
    for fragment in ("recovery/list", "有 N 个会话因上次退出中断", "查看", "续接", "重新加载"):
        if fragment not in guide:
            raise ValueError(f"DESKTOP_GUIDE.md 缺少桌面恢复说明：{fragment}")
    checked += 1
    reference = _read(REFERENCE)
    if "`recovery/list` 与 `context/compact` 一样属于宿主主进程方法" in reference:
        raise ValueError("TECHNICAL_REFERENCE.md 仍把 recovery/list 写成不进入渲染层白名单的旧结论")
    checked += 1
    return checked


def _check_documentation(structures: int, behaviors: int) -> None:
    reference = _read(REFERENCE)
    if "scripts/check_desktop_recovery.py" not in reference:
        raise ValueError("TECHNICAL_REFERENCE.md 缺少 check_desktop_recovery.py 的索引")
    require_documented_counts(reference, REFERENCE, "check_desktop_recovery.py", structures, behaviors)


def main() -> int:
    structures = _check_structures()
    behaviors = _run_node()
    _check_documentation(structures, behaviors)
    print(f"桌面恢复清单一致：{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as error:
        print(f"检查失败：{error}")
        raise SystemExit(1) from None
