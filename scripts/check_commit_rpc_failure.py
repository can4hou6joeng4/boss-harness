#!/usr/bin/env python3
"""核对提交型 RPC 的明确拒绝与结果未确认语义。

`rpcErrors.ts` 必须为主进程保留提交型方法的结构化错误；`harnessBridge.ts` 的
归档 / 恢复、分叉与队列改写必须经 `contextRequest()` 解包 `__harnessRpcError`，
不能把错误封装当成畸形成功回执。`commitFailure.ts` 把失败收敛成两条互斥路径：
只有内核明确拒绝才断言操作未生效；传输断开、超时、IPC 失败或回执无法解析时，
调用方显示「结果尚未确认」并重读会话列表、队列、技能目录或工作区说明。

这里静态固定主进程清单、渲染层解包与各调用方的重读接线，再把真实数据模块复制
到临时目录，由 Node 24 用可切换的假宿主核对成功、拒绝、丢失、超时与畸形回执。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RPC_ERRORS = "apps/desktop/src/main/rpcErrors.ts"
BRIDGE = "apps/desktop/src/renderer/src/data/harnessBridge.ts"
COMMIT = "apps/desktop/src/renderer/src/data/commitFailure.ts"
APP = "apps/desktop/src/renderer/src/App.tsx"
QUEUE_PANEL = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
QUEUE_EDIT = "apps/desktop/src/renderer/src/data/queueEditDrafts.ts"
CREATE_DIALOG = "apps/desktop/src/renderer/src/components/CreateSkillDialog.tsx"
EDIT_DIALOG = "apps/desktop/src/renderer/src/components/EditSkillDialog.tsx"
DELETE_DIALOG = "apps/desktop/src/renderer/src/components/DeleteSkillDialog.tsx"
SKILL_DIALOGS = "apps/desktop/src/renderer/src/components/WorkspaceSkillDialogs.tsx"
INSTRUCTIONS = "apps/desktop/src/renderer/src/components/WorkspaceInstructionsEditor.tsx"
DATA_DIR = "apps/desktop/src/renderer/src/data"
PROTOCOL = "packages/protocol/src/index.ts"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

PRESERVED_METHODS = (
    "thread/archive",
    "thread/unarchive",
    "thread/fork",
    "queue/update",
    "skills/create",
    "skills/write",
    "skills/delete",
    "context/instructions/write",
)

BRIDGE_FRAGMENTS = (
    "const response = await contextRequest<ThreadArchiveResponse>(method, { threadId });",
    "const response = await contextRequest<ThreadReadResponse>(ClientMethods.threadFork, { threadId, turnId });",
    "const response = await contextRequest<QueueItemResponse>(ClientMethods.queueUpdate, { threadId, queueId, input });",
)

COMMIT_FRAGMENTS = (
    "export interface CommitFailureNotice {",
    "rejected: boolean;",
    "notice: string;",
    "export function archiveFailureNotice(archived: boolean, error: unknown): CommitFailureNotice {",
    "export function renameFailureNotice(error: unknown): CommitFailureNotice {",
    "export function forkFailureNotice(error: unknown): CommitFailureNotice {",
    "export function queueUpdateFailureNotice(error: unknown): CommitFailureNotice {",
    'export function skillMutationFailureNotice(action: "create" | "write" | "delete", error: unknown): CommitFailureNotice {',
    "export function workspaceInstructionsFailureNotice(error: unknown): CommitFailureNotice {",
    "if (isHarnessRpcRejection(error)) {",
    "return failure(false,",
)

APP_FRAGMENTS = (
    "const refreshRef = useRef<(() => Promise<void>) | null>(null);",
    "refreshRef.current = refresh;",
    "const failure = archiveFailureNotice(archived, cause);",
    "const failure = renameFailureNotice(cause);",
    "const failure = forkFailureNotice(cause);",
)

QUEUE_FRAGMENTS = (
    "onUnconfirmed: () => { void refresh(); }",
    "const failure = queueUpdateFailureNotice(cause);",
    "if (!failure.rejected) options?.onUnconfirmed?.();",
)

SKILL_FRAGMENTS = (
    'const failure = skillMutationFailureNotice("create", cause);',
    'const failure = skillMutationFailureNotice("write", cause);',
    'const failure = skillMutationFailureNotice("delete", cause);',
    "if (!failure.rejected) props.onUnconfirmed?.();",
    "onUnconfirmed={onRefresh}",
    "onRefresh={() => setSkillRefresh(previous => previous + 1)}",
)

INSTRUCTIONS_FRAGMENTS = (
    "const failure = workspaceInstructionsFailureNotice(cause);",
    "const reconcileUnconfirmedSave = (payload: string, attempt: number) => {",
    "void readWorkspaceInstructions().then(value => {",
    'setNotice(parsed.content === payload',
)

NODE_SCRIPT = r"""
const bridge = await import("./harnessBridge.ts");
const commit = await import("./commitFailure.ts");
const { throwIfHarnessRpcError } = await import("./harnessRpcErrors.ts");
const { skillDescriptorOf } = await import("./skillCatalog.ts");
const { workspaceInstructionWriteOf } = await import("./workspaceInstructions.ts");
const { isQueueItem } = await import("./queueMapping.ts");

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

let mode = "success";
let payload: unknown = null;
let lastMethod = "";
let lastParams: unknown = null;
globalThis.window = {
  boss: {
    request: async (method: string, params: unknown) => {
      lastMethod = method;
      lastParams = params;
      if (mode === "rejection") {
        return { __harnessRpcError: { code: -32004, message: "内核拒绝", data: { code: "REJECTED" } } };
      }
      if (mode === "lost") throw new Error("connection lost after commit");
      if (mode === "timeout") throw new Error("request timed out");
      if (mode === "malformed") return { __harnessRpcError: { code: -32004 } };
      return payload;
    },
  },
};

const operations = [
  {
    name: "归档", method: "thread/archive",
    call: () => bridge.archiveThread("t1"),
    success: { thread: { id: "t1", archived: true } },
    valid: value => value === undefined,
  },
  {
    name: "恢复", method: "thread/unarchive",
    call: () => bridge.unarchiveThread("t1"),
    success: { thread: { id: "t1", archived: false } },
    valid: value => value === undefined,
  },
  {
    name: "重命名", method: "thread/name/set",
    call: () => bridge.renameThread("t1", "新名称"),
    success: { thread: { id: "t1", title: "新名称" } },
    valid: value => value?.id === "t1" && value.title === "新名称",
  },
  {
    name: "分叉", method: "thread/fork",
    call: () => bridge.forkThread("t1", "turn-1"),
    success: { thread: { id: "t2", title: "分支", updatedAt: "2026-12-19T00:00:00Z" } },
    valid: value => value?.id === "t2",
  },
  {
    name: "队列改写", method: "queue/update",
    call: () => bridge.updateQueuedItem("t1", "q1", "新正文"),
    success: { queueItem: { id: "q1", kind: "followUp", input: "新正文", status: "queued" } },
    valid: value => isQueueItem(value) && value.id === "q1" && value.input === "新正文",
  },
  {
    name: "新建技能", method: "skills/create",
    call: () => bridge.createSkill("s1", "content"),
    success: { skill: { id: "s1", name: "s1", description: "", digest: "d1", bytes: 7 } },
    valid: value => Boolean(skillDescriptorOf(value?.skill)) && value.skill.id === "s1",
  },
  {
    name: "修改技能", method: "skills/write",
    call: () => bridge.writeSkill("s1", "content", "d1"),
    success: { skill: { id: "s1", name: "s1", description: "", digest: "d2", bytes: 7 } },
    valid: value => Boolean(skillDescriptorOf(value?.skill)) && value.skill.digest === "d2",
  },
  {
    name: "删除技能", method: "skills/delete",
    call: () => bridge.deleteSkill("s1", "d1"),
    success: { id: "s1" },
    valid: value => value?.id === "s1",
  },
  {
    name: "保存工作区说明", method: "context/instructions/write",
    call: () => bridge.writeWorkspaceInstructions("正文", null),
    success: { path: "AGENTS.md", bytes: 6, status: "loaded", limitBytes: 32768,
      digest: "0123456789abcdef".repeat(4) },
    valid: value => workspaceInstructionWriteOf(value) !== null,
  },
];

for (const operation of operations) {
  mode = "success";
  payload = operation.success;
  const value = await operation.call();
  expect(`${operation.name}成功回执`, operation.valid(value));
  expect(`${operation.name}方法`, lastMethod === operation.method);

  mode = "rejection";
  let rejection: any = null;
  try { await operation.call(); } catch (error) { rejection = error; }
  expect(`${operation.name}保留结构化拒绝`,
    rejection?.rpcError === true && rejection.code === -32004 && rejection.data?.code === "REJECTED");

  mode = "lost";
  let lost: any = null;
  try { await operation.call(); } catch (error) { lost = error; }
  expect(`${operation.name}响应丢失按未确认`, lost instanceof Error && lost.rpcError !== true);

  mode = "timeout";
  let timeout: any = null;
  try { await operation.call(); } catch (error) { timeout = error; }
  expect(`${operation.name}超时按未确认`, timeout instanceof Error && timeout.rpcError !== true);

  mode = "malformed";
  let malformed: any = null;
  let malformedValue: any = undefined;
  try { malformedValue = await operation.call(); } catch (error) { malformed = error; }
  expect(`${operation.name}畸形回执不得当成成功`,
    malformed !== null || !operation.valid(malformedValue));
  expect(`${operation.name}畸形回执按未确认`,
    malformed === null || malformed.rpcError !== true);
}

const rejectedError = { rpcError: true, code: -32004, message: "内核拒绝", data: { code: "REJECTED" } };
const lostError = new Error("connection lost after commit");
const timeoutError = new Error("request timed out");
const malformedError = new Error("某项响应无法识别");

const notices = [
  ["归档", commit.archiveFailureNotice(true, rejectedError), commit.archiveFailureNotice(true, lostError),
    commit.archiveFailureNotice(true, timeoutError), commit.archiveFailureNotice(true, malformedError), "聊天未归档"],
  ["恢复", commit.archiveFailureNotice(false, rejectedError), commit.archiveFailureNotice(false, lostError),
    commit.archiveFailureNotice(false, timeoutError), commit.archiveFailureNotice(false, malformedError), "聊天仍未恢复"],
  ["重命名", commit.renameFailureNotice(rejectedError), commit.renameFailureNotice(lostError),
    commit.renameFailureNotice(timeoutError), commit.renameFailureNotice(malformedError), "聊天名称保持不变"],
  ["分叉", commit.forkFailureNotice(rejectedError), commit.forkFailureNotice(lostError),
    commit.forkFailureNotice(timeoutError), commit.forkFailureNotice(malformedError), "创建分支失败"],
  ["队列改写", commit.queueUpdateFailureNotice(rejectedError), commit.queueUpdateFailureNotice(lostError),
    commit.queueUpdateFailureNotice(timeoutError), commit.queueUpdateFailureNotice(malformedError), "保存失败"],
  ["新建技能", commit.skillMutationFailureNotice("create", rejectedError), commit.skillMutationFailureNotice("create", lostError),
    commit.skillMutationFailureNotice("create", timeoutError), commit.skillMutationFailureNotice("create", malformedError), "创建技能失败"],
  ["修改技能", commit.skillMutationFailureNotice("write", rejectedError), commit.skillMutationFailureNotice("write", lostError),
    commit.skillMutationFailureNotice("write", timeoutError), commit.skillMutationFailureNotice("write", malformedError), "修改技能失败"],
  ["删除技能", commit.skillMutationFailureNotice("delete", rejectedError), commit.skillMutationFailureNotice("delete", lostError),
    commit.skillMutationFailureNotice("delete", timeoutError), commit.skillMutationFailureNotice("delete", malformedError), "删除技能失败"],
  ["保存工作区说明", commit.workspaceInstructionsFailureNotice(rejectedError), commit.workspaceInstructionsFailureNotice(lostError),
    commit.workspaceInstructionsFailureNotice(timeoutError), commit.workspaceInstructionsFailureNotice(malformedError), "保存失败"],
];

for (const [name, rejected, lost, timeout, malformed, definite] of notices) {
  expect(`${name}明确拒绝`, rejected.rejected === true && rejected.notice.includes(definite)
    && !rejected.notice.includes("结果尚未确认"));
  for (const [kind, failure] of [["丢失", lost], ["超时", timeout], ["畸形", malformed]]) {
    expect(`${name}${kind}按未确认`, failure.rejected === false
      && failure.notice.includes("结果尚未确认") && failure.notice.includes("重新读取")
      && !failure.notice.includes(definite));
  }
}

const envelope = { __harnessRpcError: { code: -32004, message: "内核拒绝", data: { code: "REJECTED" } } };
let envelopeError: any = null;
try { throwIfHarnessRpcError(envelope); } catch (error) { envelopeError = error; }
expect("结构化错误解包", envelopeError?.rpcError === true && envelopeError.code === -32004
  && envelopeError.data?.code === "REJECTED" && envelopeError.message === "内核拒绝");
expect("缺少消息的封装原样返回", throwIfHarnessRpcError({ __harnessRpcError: { code: -32004 } }) !== null);
expect("普通对象原样返回", throwIfHarnessRpcError({ ok: true })?.ok === true);
expect("空值原样返回", throwIfHarnessRpcError(null) === null);

console.log(`PASS ${passed}`);
"""

EXPECTED_BEHAVIOR = 103


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _check_structure() -> int:
    rpc_errors = _read(RPC_ERRORS)
    checked = 0
    for method in PRESERVED_METHODS:
        if f'"{method}"' not in rpc_errors:
            raise ValueError(f"{RPC_ERRORS} 未保留 {method} 的结构化错误")
        checked += 1
    bridge = _read(BRIDGE)
    checked += _expect(BRIDGE_FRAGMENTS, bridge, BRIDGE)
    for raw in ("api.request<ThreadArchiveResponse>", "api.request<ThreadReadResponse>",
                "api.request<QueueItemResponse>(ClientMethods.queueUpdate"):
        if raw in bridge:
            raise ValueError(f"{BRIDGE} 的提交型方法不得绕过 __harnessRpcError 解包")
        checked += 1
    checked += _expect(COMMIT_FRAGMENTS, _read(COMMIT), COMMIT)
    checked += _expect(APP_FRAGMENTS, _read(APP), APP)
    if _read(APP).count("void refreshRef.current?.();") != 3:
        raise ValueError(f"{APP} 的归档、重命名与分叉必须在结果未确认时各重读一次会话列表")
    checked += 1
    checked += _expect(QUEUE_FRAGMENTS, _read(QUEUE_PANEL) + _read(QUEUE_EDIT), "队列编辑")
    checked += _expect(SKILL_FRAGMENTS,
                       _read(CREATE_DIALOG) + _read(EDIT_DIALOG) + _read(DELETE_DIALOG)
                       + _read(SKILL_DIALOGS) + _read("apps/desktop/src/renderer/src/shell/AppShell.tsx"),
                       "技能编辑")
    checked += _expect(INSTRUCTIONS_FRAGMENTS, _read(INSTRUCTIONS), INSTRUCTIONS)
    if _read(CREATE_DIALOG).count("props.onUnconfirmed?.()") != 2:
        raise ValueError(f"{CREATE_DIALOG} 的拒绝与畸形回执都必须触发目录重读")
    if _read(EDIT_DIALOG).count("props.onUnconfirmed?.()") != 2:
        raise ValueError(f"{EDIT_DIALOG} 的拒绝与畸形回执都必须触发目录重读")
    if _read(DELETE_DIALOG).count("props.onUnconfirmed?.()") != 2:
        raise ValueError(f"{DELETE_DIALOG} 的拒绝与畸形回执都必须触发目录重读")
    checked += 3
    return checked


def _run_node() -> int:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        protocol_uri = (ROOT / PROTOCOL).as_uri()
        shared_uri = (ROOT / SHARED).as_uri()
        for path in (ROOT / DATA_DIR).glob("*.ts"):
            text = path.read_text(encoding="utf-8")
            text = re.sub(r'"\./([A-Za-z0-9_]+)"', r'"./\1.ts"', text)
            text = text.replace('"@boss-harness/protocol"', json.dumps(protocol_uri))
            text = text.replace('"@boss-harness/shared"', json.dumps(shared_uri))
            (folder / path.name).write_text(text, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=120,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("提交型 RPC 失败语义试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "提交型 RPC 失败语义试算失败，请核对 Node.js 24+ 与桌面数据模块"
                + (f"：{detail[:400]}" if detail else "")
            ) from None
    match = re.search(r"PASS (\d+)", result.stdout)
    if match is None:
        raise ValueError("Node 未返回提交型 RPC 行为用例数量")
    return int(match.group(1))


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_commit_rpc_failure.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_commit_rpc_failure.py")
    if "共 47 项结构、103 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_commit_rpc_failure.py 检查 47 项结构、103 项行为")


def check_commit_rpc_failure() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _run_node()
    if behavior != EXPECTED_BEHAVIOR:
        raise ValueError(f"提交型 RPC 行为用例数量变化：期望 {EXPECTED_BEHAVIOR}，实际 {behavior}")
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_commit_rpc_failure()
    except (OSError, ValueError) as error:
        print(f"提交型 RPC 失败语义核对失败，{error}", file=sys.stderr)
        return 2
    print(f"提交型 RPC 失败语义一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
