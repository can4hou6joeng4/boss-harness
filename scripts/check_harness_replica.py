#!/usr/bin/env python3
"""核对会话恢复的删除抑制、条目 id 与失败提示边界。

删除通知到达后，目标会话的在途快照、正文与缓冲增量必须全部失效：迟到结果不能写回
已清理的缓存，当前连接内也不能重新读取。`HarnessReplica` 同时校验分页条目 id，
并把重复提示与恢复失败原因按 Unicode 码点收敛；这里继续固定删除后的抑制顺序，并在
临时目录加载真实模块，用模拟 Api 覆盖码点边界与既有错误处理。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REPLICA = "apps/desktop/src/renderer/src/data/harnessReplica.ts"
DATA = "apps/desktop/src/renderer/src/data"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

REPLICA_FRAGMENTS = (
    "private readonly deleted = new Set<string>();",
    'if (event.method === "thread/deleted") {',
    "const deletedId = (event.params as { deletedThreadId?: unknown } | undefined)?.deletedThreadId;",
    'if (typeof deletedId === "string" && deletedId) {',
    "this.deleted.add(deletedId);",
    "this.generations.delete(deletedId);",
    "this.loading.delete(deletedId);",
    "this.cursors.delete(deletedId);",
    "this.failures.delete(deletedId);",
    "for (const key of this.itemVersions.keys()) if (key.startsWith(`${deletedId}\\0`)) this.itemVersions.delete(key);",
    "if (id && this.deleted.has(id)) return;",
    "if (epoch !== this.epoch || (id && (this.deleted.has(id) || this.generations.get(id) !== generation)) ||",
    "if (this.deleted.has(threadId)) return Promise.resolve(null);",
    "this.deleted.clear();",
)

UNICODE_FRAGMENTS = (
    'import { codePointLength, formatCount, stripIpcErrorWrapper } from "@boss-harness/shared";',
    'import { throwIfHarnessRpcError } from "./harnessRpcErrors";',
    "const ITEM_ID_LIMIT = 200;",
    "const DUPLICATE_ID_PREVIEW_LIMIT = 40;",
    "const FAILURE_DETAIL_LIMIT = 300;",
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    "function threadItemId(value: unknown): string | null {",
    'if (typeof id !== "string") return null;',
    "const length = codePointLength(id);",
    "return length > 0 && length <= ITEM_ID_LIMIT ? id : null;",
    "throw new Error(`会话条目标识重复：${sliceCodePoints(id, DUPLICATE_ID_PREVIEW_LIMIT)}`);",
    "const detail = stale ?? (error instanceof Error",
    "? sliceCodePoints(stripIpcErrorWrapper(error.message), FAILURE_DETAIL_LIMIT)",
    ': "响应无效");',
    "const message = `读取会话内容失败：${detail}。已保留当前内容，请重新打开会话重试。`;",
)

# 全部回执消费必须经统一 request() 包装先解包 __harnessRpcError 再进形状校验：
# PRESERVED 方法（含未来把 thread/read、thread/resume、分页读加入清单）不得把
# 封装错误对象当成功回执误报为「快照响应无效」。
RPC_FRAGMENTS = (
    "private request<T>(method: string, params?: unknown): Promise<T> {",
    "return this.api.request<T>(method, params).then(throwIfHarnessRpcError);",
    'await this.request<ThreadReadResponse>("thread/resume", { threadId, excludeTurns: true, snapshot: true, view: "branch" });',
    'await this.request<ThreadReadResponse>("thread/read", { threadId, excludeTurns: true, view: "branch" });',
    'await this.request<ThreadReadResponse>("thread/read", { threadId, view: "branch" });',
    'await this.request<ThreadReadResponse>("thread/resume", { threadId, excludeTurns: true, snapshot: true }), threadId);',
    'await this.request<ThreadReadResponse>("thread/read", { threadId }), threadId);',
    'await this.request("thread/items/list", params(cursor));',
    'await this.request("event/list", { threadId, cursor, limit: 200 });',
    'await this.request<ItemContentReadResponse>("thread/item/content/read", {',
)
RPC_METHODS = (
    "thread/resume",
    "thread/read",
    "thread/items/list",
    "event/list",
    "thread/item/content/read",
)

REPORT_ORDERED = (
    "const stale = staleContentError(error);",
    "const detail = stale ?? (error instanceof Error",
    "? sliceCodePoints(stripIpcErrorWrapper(error.message), FAILURE_DETAIL_LIMIT)",
    ': "响应无效");',
    "const message = `读取会话内容失败：${detail}。已保留当前内容，请重新打开会话重试。`;",
    "if (threadId) this.failures.set(threadId, message);",
    'this.onEvent({ method: "session/error", params: { threadId, message } });',
)

NODE_SCRIPT = r"""
import { HarnessReplica } from "./harnessReplica.ts";

const E = "😀";
const C = "中";
const PREFIX = "读取会话内容失败：";
const SUFFIX = "。已保留当前内容，请重新打开会话重试。";
const STALE_NOTICE = "会话内容版本已变化，请重新打开会话并核对当前引用后查看";
const SNAPSHOT_ID = "a".repeat(32);

function makeError(message, extra = {}) {
  return Object.assign(new Error(message), extra);
}

async function attempt({ pages = [{ items: [], nextCursor: null }], resumeError = undefined, itemsError = undefined, resumeEnvelope = undefined } = {}) {
  const events = [];
  const snapshots = [];
  let calls = 0;
  const api = {
    async request(method) {
      if (method === "thread/resume") {
        if (resumeError !== undefined) throw resumeError;
        if (resumeEnvelope !== undefined) return structuredClone(resumeEnvelope);
        return { thread: { id: "t1" }, items: [], snapshotId: SNAPSHOT_ID, eventCursor: "0" };
      }
      if (method === "thread/items/list") {
        calls += 1;
        if (itemsError !== undefined) throw itemsError;
        const page = pages[calls - 1] ?? { items: [], nextCursor: null };
        return { items: structuredClone(page.items), nextCursor: page.nextCursor ?? null };
      }
      if (method === "event/list") return { events: [], hasMore: false, nextCursor: "0" };
      throw new Error(`unexpected ${method}`);
    },
  };
  const replica = new HarnessReplica(api, event => events.push(event), snapshot => snapshots.push(snapshot));
  const result = await replica.resume("t1");
  return { result, failure: replica.lastFailure("t1") ?? null, events, snapshots };
}

const one = items => [{ items, nextCursor: null }];
const success = outcome => ({
  ok: outcome.result !== null,
  failure: outcome.failure,
  eventCount: outcome.events.length,
  snapshotCount: outcome.snapshots.length,
  items: outcome.result ? outcome.snapshots[0].items.map(item => item.id) : null,
});
const failure = outcome => {
  const message = outcome.failure;
  const detail = typeof message === "string" && message.startsWith(PREFIX) && message.endsWith(SUFFIX)
    ? message.slice(PREFIX.length, -SUFFIX.length)
    : null;
  const event = outcome.events[0];
  const eventMatches = outcome.events.length === 1
    && event?.method === "session/error"
    && event.params?.threadId === "t1"
    && event.params?.message === message;
  return {
    failure: message,
    eventMatches,
    snapshotCount: outcome.snapshots.length,
    detail,
    detailCodePoints: detail === null ? null : Array.from(detail).length,
    detailUtf16: detail === null ? null : detail.length,
    wellFormed: detail === null ? null : detail.isWellFormed(),
    ellipsis: detail === null ? null : detail.endsWith("…"),
  };
};

const ids = [];
for (const id of [
  "a".repeat(200),
  "a".repeat(201),
  E.repeat(200),
  E.repeat(201),
  "a" + E.repeat(199),
  "a" + E.repeat(200),
  C.repeat(200),
  C.repeat(201),
]) {
  ids.push(success(await attempt({ pages: one([{ id }]) })));
}
ids.push(success(await attempt({
  pages: [
    { items: [{ id: "first" }], nextCursor: "p2" },
    { items: [{ id: E.repeat(200) }], nextCursor: null },
  ],
})));
ids.push(success(await attempt({ pages: one([{ id: "" }]) })));
ids.push(success(await attempt({ pages: one([{ id: 42 }]) })));
ids.push(success(await attempt({ pages: one([null]) })));
ids.push(success(await attempt({ pages: one([[]]) })));
ids.push(success(await attempt({ pages: one([{ id: "a".repeat(200) }, { id: E.repeat(200) }]) })));

const duplicates = [];
for (const id of [
  "a".repeat(45),
  E.repeat(45),
  "a".repeat(39) + E.repeat(10),
  E.repeat(40),
  E.repeat(39) + "a",
  C.repeat(45),
  E.repeat(200),
]) {
  duplicates.push(failure(await attempt({ pages: one([{ id }, { id }]) })));
}
duplicates.push(failure(await attempt({
  pages: [
    { items: [{ id: "i1" }], nextCursor: "p2" },
    { items: [{ id: "i1" }], nextCursor: null },
  ],
})));

const failures = [];
for (const message of [
  E.repeat(300),
  E.repeat(301),
  "a".repeat(299) + E,
  "a".repeat(300) + E,
  "a".repeat(299) + E + "b",
  C.repeat(300),
  C.repeat(301),
  "a".repeat(300),
  "a".repeat(301),
  "Error invoking remote method 'boss-request': Error: " + E.repeat(300),
  "Error invoking remote method 'boss-request': Error: " + E.repeat(301),
  "Error invoking remote method 'boss-request': HarnessRpcError: " + E.repeat(301),
  "Error invoking remote method 'boss-request': Error: " + "a".repeat(299) + E + "b",
  "Error invoking remote method 'boss-request': Error: denied",
  "",
  "  spaced  ",
]) {
  failures.push(failure(await attempt({ resumeError: new Error(message) })));
}
for (const rejection of ["boom", 42, null, { message: E.repeat(301) }]) {
  failures.push(failure(await attempt({ resumeError: rejection })));
}
failures.push(failure(await attempt({ itemsError: new Error(E.repeat(301)) })));

const reference = {
  encoding: "text",
  sha256: "a".repeat(64),
  itemId: "i1",
  threadId: "abcdef123456",
  part: "text",
  characterLength: 3,
  byteLength: 3,
};
const staleError = (message, currentRef) => makeError(message, {
  name: "HarnessRpcError",
  code: -32011,
  data: { code: "STALE_CONTENT", currentRef },
  rpcError: true,
});
const stale = [
  failure(await attempt({ resumeError: staleError(E.repeat(301), reference) })),
  failure(await attempt({ resumeError: staleError(E.repeat(301), { ...reference, byteLength: 0 }) })),
  failure(await attempt({
    resumeError: staleError(E.repeat(301), { ...reference, snapshotId: "b".repeat(32), part: "thinking" }),
  })),
];

// PRESERVED 封装回执：__harnessRpcError 必须先解包再进形状校验，恢复提示报真实内核
// 原因而不是「快照响应无效」类误归因；解包后的 -32011 仍按 message 触发既有重试判定。
const KERNEL_MESSAGE = "会话分支指针已变化，该分支快照已失效；请重新 thread/resume snapshot=true view=branch";
const envelope = (code, message, data) => ({ __harnessRpcError: { code, message, data } });
const leafChanged = (message = KERNEL_MESSAGE, data = { code: "SNAPSHOT_LEAF_CHANGED" }) =>
  envelope(-32011, message, data);
const rpcFailures = [];
rpcFailures.push(failure(await attempt({ resumeEnvelope: leafChanged() })));
rpcFailures.push(failure(await attempt({ resumeEnvelope: envelope(-32004, E.repeat(301), { code: "RATE_LIMITED" }) })));
rpcFailures.push(failure(await attempt({ resumeEnvelope: envelope(-32004, "denied", null) })));
// 封装错误对象的 code / data.code / rpcError 必须随 Error 一起带出：解包路径与抛错路径形状一致。
const envelopeShape = { code: null, dataCode: null, rpcError: null };
try {
  (await import("./harnessRpcErrors.ts")).throwIfHarnessRpcError(leafChanged("boom", { code: "SNAPSHOT_LEAF_CHANGED" }));
} catch (error) {
  envelopeShape.code = error.code === -32011 ? "rpc" : error.code;
  envelopeShape.dataCode = error.data?.code === "SNAPSHOT_LEAF_CHANGED" ? "kept" : null;
  envelopeShape.rpcError = error.rpcError === true ? "flag" : null;
}
// 解包路径下 KernelError 的 data.code 保留：走统一包装的失败提示与直接抛错路径同构。
let unwrapKept = null;
{
  const replica = new HarnessReplica({
    async request(method) {
      if (method === "thread/resume") return structuredClone(leafChanged());
      throw new Error(`unexpected ${method}`);
    },
  }, () => {}, () => {});
  await replica.resume("t1");
  const detail = replica.lastFailure("t1") ?? "";
  unwrapKept = detail.includes(KERNEL_MESSAGE) ? "kept" : null;
}

process.stdout.write(JSON.stringify({ ids, duplicates, failures, stale, rpcFailures,
  envelope: { ...envelopeShape, unwrapKept } }));
"""

EMOJI = "😀"
CJK = "中"
MISSING_ID = "会话条目缺少有效标识"
DUPLICATE_ID = "会话条目标识重复："
STALE_CONTENT_NOTICE = "会话内容版本已变化，请重新打开会话并核对当前引用后查看"


def _full_failure(detail: str) -> str:
    return f"读取会话内容失败：{detail}。已保留当前内容，请重新打开会话重试。"


def _utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _success(item_ids: list[str]) -> dict:
    return {"ok": True, "failure": None, "eventCount": 0, "snapshotCount": 1, "items": item_ids}


def _id_rejection() -> dict:
    return {
        "ok": False,
        "failure": _full_failure(MISSING_ID),
        "eventCount": 1,
        "snapshotCount": 0,
        "items": None,
    }


def _failure(detail: str) -> dict:
    return {
        "failure": _full_failure(detail),
        "eventMatches": True,
        "snapshotCount": 0,
        "detail": detail,
        "detailCodePoints": len(detail),
        "detailUtf16": _utf16_length(detail),
        "wellFormed": True,
        "ellipsis": False,
    }


EXPECTED_IDS = (
    _success(["a" * 200]),
    _id_rejection(),
    _success([EMOJI * 200]),
    _id_rejection(),
    _success(["a" + EMOJI * 199]),
    _id_rejection(),
    _success([CJK * 200]),
    _id_rejection(),
    _success(["first", EMOJI * 200]),
    _id_rejection(),
    _id_rejection(),
    _id_rejection(),
    _id_rejection(),
    _success(["a" * 200, EMOJI * 200]),
)

EXPECTED_DUPLICATES = (
    _failure(DUPLICATE_ID + "a" * 40),
    _failure(DUPLICATE_ID + EMOJI * 40),
    _failure(DUPLICATE_ID + "a" * 39 + EMOJI),
    _failure(DUPLICATE_ID + EMOJI * 40),
    _failure(DUPLICATE_ID + EMOJI * 39 + "a"),
    _failure(DUPLICATE_ID + CJK * 40),
    _failure(DUPLICATE_ID + EMOJI * 40),
    _failure(DUPLICATE_ID + "i1"),
)

EXPECTED_FAILURES = (
    _failure(EMOJI * 300),
    _failure(EMOJI * 300),
    _failure("a" * 299 + EMOJI),
    _failure("a" * 300),
    _failure("a" * 299 + EMOJI),
    _failure(CJK * 300),
    _failure(CJK * 300),
    _failure("a" * 300),
    _failure("a" * 300),
    _failure(EMOJI * 300),
    _failure(EMOJI * 300),
    _failure(EMOJI * 300),
    _failure("a" * 299 + EMOJI),
    _failure("denied"),
    _failure(""),
    _failure("  spaced  "),
    _failure("响应无效"),
    _failure("响应无效"),
    _failure("响应无效"),
    _failure("响应无效"),
    _failure(EMOJI * 300),
)

EXPECTED_STALE = (
    _failure(STALE_CONTENT_NOTICE),
    _failure(EMOJI * 300),
    _failure(STALE_CONTENT_NOTICE),
)

KERNEL_MESSAGE = "会话分支指针已变化，该分支快照已失效；请重新 thread/resume snapshot=true view=branch"

EXPECTED_RPC_FAILURES = (
    _failure(KERNEL_MESSAGE),
    _failure(EMOJI * 300),
    _failure("denied"),
)

EXPECTED_ENVELOPE = {"code": "rpc", "dataCode": "kept", "rpcError": "flag", "unwrapKept": "kept"}

EXPECTED_GROUPS = (
    ("ids", EXPECTED_IDS, "条目 id"),
    ("duplicates", EXPECTED_DUPLICATES, "重复提示"),
    ("failures", EXPECTED_FAILURES, "失败详情"),
    ("stale", EXPECTED_STALE, "过期引用提示"),
    ("rpcFailures", EXPECTED_RPC_FAILURES, "RPC 解包提示"),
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
        index = text.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{label} 缺少或首次出现顺序变化：{fragment}")
        position = index
    return len(fragments)


def _brief(value: object) -> str:
    text = repr(value)
    return text if len(text) <= 160 else f"{text[:157]}…"


def _copy_module(folder: Path, name: str) -> None:
    source = _read(f"{DATA}/{name}")
    source = source.replace('from "@boss-harness/shared";', 'from "./shared.ts";')
    for module in ("harnessRpcErrors", "cursorChain", "snapshotShape"):
        source = source.replace(f'from "./{module}";', f'from "./{module}.ts";')
    (folder / name).write_text(source, encoding="utf-8")


def _node_matrix() -> dict:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        for name in ("harnessReplica.ts", "harnessRpcErrors.ts", "cursorChain.ts", "snapshotShape.ts"):
            _copy_module(folder, name)
        harness = folder / "harness.mjs"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 会话恢复试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 会话恢复试算失败，请核对 Node.js 24+ 与 harnessReplica.ts"
                + (f"：{detail[:400]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的会话恢复结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回会话恢复行为矩阵")
    return payload


def _compare(payload: dict, key: str, expected: tuple, label: str) -> int:
    actual = payload.get(key)
    if not isinstance(actual, list):
        raise ValueError(f"Node 未返回 {key} 列表")
    if len(actual) != len(expected):
        raise ValueError(f"会话恢复{label}用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, expected)):
        if got != want:
            raise ValueError(
                f"会话恢复{label}第 {index + 1} 个用例不符："
                f"期望 {_brief(want)}，实际 {_brief(got)}"
            )
    return len(expected)


def _check_behaviors(payload: dict) -> int:
    total = 0
    for key, expected, label in EXPECTED_GROUPS:
        total += _compare(payload, key, expected, label)
    return total


def _check_unicode_structure(replica: str) -> int:
    checked = _expect(UNICODE_FRAGMENTS, replica, REPLICA)
    if "safeSlice" in replica:
        raise ValueError(f"{REPLICA} 的恢复提示不得退回 safeSlice")
    checked += 1
    item_start = replica.find("function threadItemId(")
    item_end = replica.find("/** 冻结快照声明", item_start)
    if item_start < 0 or item_end < 0 or item_end <= item_start:
        raise ValueError(f"{REPLICA} 缺少 threadItemId 边界")
    if ".length" in replica[item_start:item_end]:
        raise ValueError(f"{REPLICA} 的 threadItemId 不得按 UTF-16 .length 判断")
    checked += 1
    report_start = replica.find("private reportFailure(")
    report_end = replica.find("private async readContent(", report_start)
    if report_start < 0 or report_end < 0 or report_end <= report_start:
        raise ValueError(f"{REPLICA} 缺少 reportFailure 边界")
    report = replica[report_start:report_end]
    if ".length" in report or "safeSlice" in report:
        raise ValueError(f"{REPLICA} 的 reportFailure 不得按 UTF-16 计数或退回 safeSlice")
    checked += 1
    checked += _ordered(REPORT_ORDERED, report, REPLICA)
    if replica.count("function sliceCodePoints(") != 1:
        raise ValueError(f"{REPLICA} 只应定义一处 sliceCodePoints")
    checked += 1
    return checked


def _check_deletion_structure(replica: str) -> int:
    checked = _expect(REPLICA_FRAGMENTS, replica, REPLICA)
    branch_start = replica.find('if (event.method === "thread/deleted") {')
    branch_end = replica.find("const id = event.params?.threadId;", branch_start)
    if branch_start < 0 or branch_end < 0:
        raise ValueError(f"{REPLICA} 缺少删除通知分支")
    branch = replica[branch_start:branch_end]
    # 删除分支：先登记记号，再按会话清理在读状态、游标与条目版本。
    checked += _ordered(
        (
            "this.deleted.add(deletedId);",
            "this.generations.delete(deletedId);",
            "this.loading.delete(deletedId);",
            "this.cursors.delete(deletedId);",
            "this.failures.delete(deletedId);",
            "for (const key of this.itemVersions.keys())",
        ),
        branch,
        REPLICA,
    )
    # 四处守卫：ingest 与 apply 丢弃增量，current 校验阻止迟到页面，resume 直接拒绝重读。
    for guard in (
        "if (id && this.deleted.has(id)) return;",
        "(id && (this.deleted.has(id) || this.generations.get(id) !== generation))",
        "if (this.deleted.has(threadId)) return Promise.resolve(null);",
    ):
        if replica.count(guard) < 1:
            raise ValueError(f"{REPLICA} 缺少删除后守卫：{guard}")
        checked += 1
    if replica.count("if (id && this.deleted.has(id)) return;") < 2:
        raise ValueError(f"{REPLICA} 的 ingest 与 apply 都要丢弃已删除会话的事件")
    # 反向断言：删除分支只清目标会话的条目版本，不整表清空；连接重置才清除删除记号。
    if ".itemVersions.clear()" in branch:
        raise ValueError(f"{REPLICA} 的删除分支不得整表清空条目版本")
    invalidate_start = replica.find("invalidate(")
    invalidate_end = replica.find("ingest(", invalidate_start)
    if invalidate_start < 0 or invalidate_end < 0:
        raise ValueError(f"{REPLICA} 缺少 invalidate 或 ingest")
    invalidate = replica[invalidate_start:invalidate_end]
    checked += _ordered(
        ("this.generations.clear();", "this.itemVersions.clear();", "this.deleted.clear();"),
        invalidate,
        REPLICA,
    )
    return checked


def _check_rpc_unwrap_structure(replica: str) -> int:
    checked = _expect(RPC_FRAGMENTS, replica, REPLICA)
    # 反向断言：除统一 request() 包装外不得再直接消费 api.request，杜绝遗漏点。
    wrapper_body = "return this.api.request<T>(method, params).then(throwIfHarnessRpcError);"
    if "private request<T>(method: string, params?: unknown): Promise<T> {" not in replica or wrapper_body not in replica:
        raise ValueError(f"{REPLICA} 缺少统一 request() 包装")
    checked += 1
    for line in replica.splitlines():
        if "this.api.request" in line and line.strip() != wrapper_body:
            raise ValueError(f"{REPLICA} 只允许统一 request() 包装内直接调用 api.request")
    checked += 1
    # 反向断言：类内其余位置不得再各自包一层 throwIfHarnessRpcError(await ...)。
    if "throwIfHarnessRpcError(await" in replica:
        raise ValueError(f"{REPLICA} 的回执解包必须收敛到统一 request() 包装")
    checked += 1
    for method in RPC_METHODS:
        if f'"{method}"' not in replica:
            raise ValueError(f"{REPLICA} 缺少方法引用：{method}")
        checked += 1
    return checked


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_harness_replica.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_harness_replica.py")
    if f"共 {structure} 项结构、{behavior} 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_harness_replica.py 检查 {structure} 项结构、{behavior} 项行为")


def _check_rpc_envelope_behavior(payload: dict) -> int:
    actual = payload.get("envelope")
    if actual != EXPECTED_ENVELOPE:
        raise ValueError(f"RPC 解包形状不符：期望 {_brief(EXPECTED_ENVELOPE)}，实际 {_brief(actual)}")
    return len(EXPECTED_ENVELOPE)


def check_harness_replica() -> tuple[int, int]:
    replica = _read(REPLICA)
    structure = _check_deletion_structure(replica) + _check_unicode_structure(replica) + _check_rpc_unwrap_structure(replica)
    payload = _node_matrix()
    behavior = _check_behaviors(payload) + _check_rpc_envelope_behavior(payload)
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_harness_replica()
    except (OSError, ValueError) as error:
        print(f"会话恢复规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"会话恢复规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
