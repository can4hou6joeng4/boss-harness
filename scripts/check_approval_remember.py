#!/usr/bin/env python3
"""核对审批高风险标记的失败关闭，以及记住与自动批准的参数摘要作用域。

协议把 `consequential` 定义为必填布尔值，内核对每次审批都发出 `true`。桌面有
四处按这个标记做决定：实时审批卡、快照恢复的审批卡、写入「本次会话记住选择」
与自动批准。它们必须共用同一个判定：只有明确的布尔 `false` 才算可记住，缺省
或畸形值一律按必须逐次确认处理。这里的记住记录绑定 `(toolName, paramsDigest)`：
只有工具名与参数摘要都完全一致才自动批准，摘要缺失、畸形或不匹配都回到人工
审批。脚本固定这些接入与反向断言，并用 Node 加载真实模块核对同工具不同摘要
不自动批准、相同摘要才自动批准。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = "apps/desktop/src/renderer/src/data"
PROTOCOL = "packages/protocol/src/index.ts"
SHARED = "packages/shared/src/index.ts"
FIELDS = "apps/desktop/src/renderer/src/data/itemFields.ts"
BRIDGE = "apps/desktop/src/renderer/src/data/harnessBridge.ts"
EVENTS = "apps/desktop/src/renderer/src/data/harnessEvents.ts"
APP = "apps/desktop/src/renderer/src/App.tsx"
CONVERSATION = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"

FLAG = "consequential"
SHARED_READ = "approvalConsequential("
# 标记名在各文件出现的次数，以及其中经共享判定读取的次数。数据层与应用层的读取
# 必须全部经过共享判定；视图只读取已归一的卡片。新增任何一处都要回到这里核对。
FLAG_USES = (
    (BRIDGE, 2, 1),
    (EVENTS, 4, 2),
    (APP, 1, 1),
    (CONVERSATION, 3, 0),
)

FIELDS_FRAGMENTS = (
    "export function approvalConsequential(value: unknown): boolean {",
    "return value !== false;",
)

BRIDGE_FRAGMENTS = (
    'export function toApproval(state: ApprovalState): NonNullable<MessageItem["approval"]> {',
    "const value = plainRecord(state) ?? {};",
    "consequential: approvalConsequential(value.consequential),",
)

EVENTS_FRAGMENTS = (
    "consequential: approvalConsequential(params.consequential),",
    'const paramsDigest = typeof params.paramsDigest === "string" && params.paramsDigest ? params.paramsDigest : undefined;',
    "...(paramsDigest !== undefined ? { paramsDigest } : {}),",
    "export function autoApprovalTarget(",
    "event: HarnessEvent, remembered: ReadonlyMap<string, ReadonlySet<string>> | undefined,",
    "): { approvalId: string; toolName: string } | null {",
    'if (event.method !== "approval/requested" || !remembered) return null;',
    "if (approvalConsequential(params.consequential)) return null;",
    'const approvalId = typeof params.approvalId === "string" && params.approvalId ? params.approvalId : undefined;',
    'const toolName = typeof params.toolName === "string" && params.toolName ? params.toolName : undefined;',
    'const paramsDigest = typeof params.paramsDigest === "string" && params.paramsDigest ? params.paramsDigest : undefined;',
    "if (!approvalId || !toolName || !paramsDigest) return null;",
    "return remembered.get(toolName)?.has(paramsDigest) ? { approvalId, toolName } : null;",
    "export function autoApprovalFallback(previous: MessageItem[], event: HarnessEvent, delivery: ApprovalDelivery): MessageItem[] {",
    'if (delivery === "accepted") return previous;',
    "return hasApprovalDecision(previous, event.params?.approvalId) ? previous : reduceHarnessEvent(previous, event);",
    "export function hasApprovalDecision(previous: MessageItem[], approvalId?: string): boolean {",
    "message.approval.approvalId === approvalId && message.approval.decision !== undefined);",
)

APP_FRAGMENTS = (
    "const rememberedApprovals = useRef(new Map<string, Map<string, Set<string>>>());",
    'if (params.kind !== "userMessage" && params.turnId && turnIds.current.has(id) && turnIds.current.get(id) !== params.turnId) return;',
    "const autoApproval = autoApprovalTarget(event, rememberedApprovals.current.get(id));",
    "if (autoApproval) {",
    "void respondApproval(autoApproval.approvalId, true).then(outcome => {",
    'if (outcome.delivery === "accepted") return;',
    "const decided = hasApprovalDecision(cache.current.get(id) ?? [], autoApproval.approvalId);",
    "updateThread(id, previous => autoApprovalFallback(previous, event, outcome.delivery));",
    "const outcome = await respondApproval(approvalId, approved);",
    'if (outcome.delivery !== "accepted") {',
    "const approval = cache.current.get(targetThreadId)?.find(message => message.approval?.approvalId === approvalId)?.approval;",
    "if (remember && approved && approval && !approvalConsequential(approval.consequential)) {",
    "const paramsDigest = approval.paramsDigest;",
    "if (paramsDigest && approval.toolName) {",
    "const tools = rememberedApprovals.current.get(targetThreadId) ?? new Map<string, Set<string>>();",
    "const digests = tools.get(approval.toolName) ?? new Set<string>();",
    "digests.add(paramsDigest);",
    "tools.set(approval.toolName, digests);",
    "rememberedApprovals.current.set(targetThreadId, tools);",
)

CONVERSATION_FRAGMENTS = (
    "const remember = !approval.consequential && (approvalSubmission.remember[msgId] || false);",
    "disabled={Boolean(item.approval.consequential) || item.approval.onlineDecision === false}",
    '<span>{item.approval.consequential ? "敏感查看与需审批操作逐次确认" : "本次会话仅自动批准同工具同参数的重复调用"}</span>',
)

EVENTS_ORDERED = (
    # 自动批准判定：先看通知与记住集合，再看高风险标记，最后取标识与摘要并精确比对。
    (
        "export function autoApprovalTarget(",
        'if (event.method !== "approval/requested" || !remembered) return null;',
        "if (approvalConsequential(params.consequential)) return null;",
        'const approvalId = typeof params.approvalId === "string" && params.approvalId ? params.approvalId : undefined;',
        'const toolName = typeof params.toolName === "string" && params.toolName ? params.toolName : undefined;',
        'const paramsDigest = typeof params.paramsDigest === "string" && params.paramsDigest ? params.paramsDigest : undefined;',
        "if (!approvalId || !toolName || !paramsDigest) return null;",
        "return remembered.get(toolName)?.has(paramsDigest) ? { approvalId, toolName } : null;",
        "export function autoApprovalFallback(",
    ),
)

APP_ORDERED = (
    # 自动路径：其他回合的事件先丢弃，判定通过才提交，未受理时按回执时的缓存回退。
    (
        'if (params.kind !== "userMessage" && params.turnId && turnIds.current.has(id) && turnIds.current.get(id) !== params.turnId) return;',
        "const autoApproval = autoApprovalTarget(event, rememberedApprovals.current.get(id));",
        "if (autoApproval) {",
        "void respondApproval(autoApproval.approvalId, true).then(outcome => {",
        'if (outcome.delivery === "accepted") return;',
        "const decided = hasApprovalDecision(cache.current.get(id) ?? [], autoApproval.approvalId);",
        "updateThread(id, previous => autoApprovalFallback(previous, event, outcome.delivery));",
    ),
    # 记住写入：内核受理之后，才按缓存里的审批与共享判定写入记住集合。
    (
        "const outcome = await respondApproval(approvalId, approved);",
        'if (outcome.delivery !== "accepted") {',
        "return outcome;",
        "const approval = cache.current.get(targetThreadId)?.find(message => message.approval?.approvalId === approvalId)?.approval;",
        "if (remember && approved && approval && !approvalConsequential(approval.consequential)) {",
        "const paramsDigest = approval.paramsDigest;",
        "digests.add(paramsDigest);",
        "rememberedApprovals.current.set(targetThreadId, tools);",
    ),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _flag_uses(text: str, label: str, uses: int, shared: int) -> int:
    """标记名每多出现一次（含解构与类型判断）都算新的使用点，必须回到这里核对。"""
    found = text.count(FLAG)
    through = sum(text.count(f"{SHARED_READ}{owner}.{FLAG})") for owner in ("value", "params", "approval"))
    if found != uses or through != shared:
        raise ValueError(
            f"{label} 的高风险标记出现 {found} 处、经共享判定 {through} 处，应为 {uses} 处与 {shared} 处")
    return 1



NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const [bridgePath, eventsPath] = process.argv.slice(1);
const { toApproval } = await import(pathToFileURL(bridgePath).href);
const { reduceHarnessEvent, autoApprovalTarget } = await import(pathToFileURL(eventsPath).href);
const event = (digest, patch = {}) => ({
  method: "approval/requested",
  params: {
    approvalId: "approval-1", toolName: "boss_hr_greet", summary: "向候选人打招呼",
    params: { bossId: "b1" }, consequential: false,
    ...(digest === undefined ? {} : { paramsDigest: digest }), ...patch,
  },
});
const remembered = new Map([["boss_hr_greet", new Set(["digest-a"])]]);
const cases = {
  same: autoApprovalTarget(event("digest-a"), remembered),
  different: autoApprovalTarget(event("digest-b"), remembered),
  missing: autoApprovalTarget(event(undefined), remembered),
  empty: autoApprovalTarget(event(""), remembered),
  nonString: autoApprovalTarget(event(123), remembered),
  otherTool: autoApprovalTarget(event("digest-a", { toolName: "boss_hr_resume" }), remembered),
  consequential: autoApprovalTarget(event("digest-a", { consequential: true }), remembered),
  missingFlag: autoApprovalTarget(event("digest-a", { consequential: undefined }), remembered),
  noRemembered: autoApprovalTarget(event("digest-a"), undefined),
  otherMethod: autoApprovalTarget({ ...event("digest-a"), method: "approval/decided" }, remembered),
  emptyApprovalId: autoApprovalTarget(event("digest-a", { approvalId: "" }), remembered),
  badTool: autoApprovalTarget(event("digest-a", { toolName: 12 }), remembered),
  storeDigest: reduceHarnessEvent([], event("digest-a"))[0]?.approval?.paramsDigest,
  storeMissing: reduceHarnessEvent([], event(undefined))[0]?.approval?.paramsDigest ?? null,
  bridgeDigest: toApproval({ approvalId: "approval-1", toolName: "boss_hr_greet", description: "",
    params: {}, paramsDigest: "digest-a", consequential: false }).paramsDigest,
  bridgeMissing: toApproval({ approvalId: "approval-1", toolName: "boss_hr_greet", description: "",
    params: {}, consequential: false }).paramsDigest ?? null,
};
process.stdout.write(JSON.stringify(cases));
"""

TARGET = {"approvalId": "approval-1", "toolName": "boss_hr_greet"}
EXPECTED = {
    "same": TARGET, "different": None, "missing": None, "empty": None, "nonString": None,
    "otherTool": None, "consequential": None, "missingFlag": None, "noRemembered": None,
    "otherMethod": None, "emptyApprovalId": None, "badTool": None,
    "storeDigest": "digest-a", "storeMissing": None,
    "bridgeDigest": "digest-a", "bridgeMissing": None,
}


def _behavior_checks() -> int:
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        protocol_uri = (ROOT / PROTOCOL).as_uri()
        shared_uri = (ROOT / SHARED).as_uri()
        for path in (ROOT / DATA_DIR).glob("*.ts"):
            text = path.read_text(encoding="utf-8")
            text = re.sub(r'"\./([A-Za-z0-9_]+)"', r'"./\1.ts"', text)
            text = text.replace('"@boss-harness/protocol"', json.dumps(protocol_uri))
            text = text.replace('"@boss-harness/shared"', json.dumps(shared_uri))
            (folder / path.name).write_text(text, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT,
                 str(folder / "harnessBridge.ts"), str(folder / "harnessEvents.ts")],
                cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 参数摘要自动批准校验超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 参数摘要自动批准校验失败，请核对 Node.js 24+ 与数据模块"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的参数摘要自动批准结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回参数摘要自动批准结果对象")
    for key, expected in EXPECTED.items():
        if payload.get(key) != expected:
            raise ValueError(
                f"参数摘要自动批准用例 {key} 不符：期望 {expected!r}，实际 {payload.get(key)!r}")
    return len(EXPECTED)


def check_approval_remember() -> int:
    fields = _read(FIELDS)
    bridge = _read(BRIDGE)
    events = _read(EVENTS)
    app = _read(APP)
    conversation = _read(CONVERSATION)
    checked = 0
    checked += _expect(FIELDS_FRAGMENTS, fields, FIELDS)
    checked += _expect(BRIDGE_FRAGMENTS, bridge, BRIDGE)
    checked += _expect(EVENTS_FRAGMENTS, events, EVENTS)
    checked += _expect(APP_FRAGMENTS, app, APP)
    checked += _expect(CONVERSATION_FRAGMENTS, conversation, CONVERSATION)
    for group in EVENTS_ORDERED:
        checked += _ordered(group, events, EVENTS)
    for group in APP_ORDERED:
        checked += _ordered(group, app, APP)
    # 反向断言：标记的使用点数量固定，数据层与应用层的读取全部经过共享判定。
    sources = {BRIDGE: bridge, EVENTS: events, APP: app, CONVERSATION: conversation}
    for label, uses, shared in FLAG_USES:
        checked += _flag_uses(sources[label], label, uses, shared)
    # 应用层只有手动裁决与自动批准两处提交；写入记住集合只有一处。
    if app.count("respondApproval(") != 2:
        raise ValueError(f"{APP} 的审批提交只能有手动裁决与自动批准两处")
    if app.count("rememberedApprovals.current.set(") != 1 or app.count("digests.add(") != 1:
        raise ValueError(f"{APP} 的记住记录只能在受理后的一处写入")
    if "tools.add(toolName)" in app or "remembered.has(toolName)" in events:
        raise ValueError(f"{APP} 与 {EVENTS} 不得退回仅按工具名记住或自动批准")
    checked += _behavior_checks()
    return checked + 3


def main() -> int:
    try:
        checked = check_approval_remember()
    except ValueError as error:
        print(f"审批记住与自动批准核对失败，{error}", file=sys.stderr)
        return 2
    print(f"审批记住与自动批准一致：{checked} 项失败关闭判定与放行条件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
