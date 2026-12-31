#!/usr/bin/env python3
"""核对招聘写操作确定性账本的五态、有界性、活动分支与压缩累积。

`write_ledger.py` 是纯函数模块：只从活动分支工具调用与审批记录归并
`boss_hr_greet` / `boss_hr_resume` 的写操作，覆盖成功、用户拒绝、未执行、失败、
结果未知五态，只输出工具名、回合 / 调用 / 条目 ID 与状态标签；不读取原始参数、
审批描述或简历正文，不调用模型。`context.py` 在模型摘要之后确定性追加账本，随
检查点与重复压缩从已覆盖条目重新累计，不复用持久负载中任何自称账本的文本；
`session.py` 提供当前活动分支的权威条目读取。脚本直接调用纯函数并用临时
`SessionStore` / `ContextService` 核对压缩预览、请求替换、重复压缩与分支切换，
不调用模型、不启动桌面或访问招聘平台。
"""

from __future__ import annotations

import ast
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "harness/src"))

from doc_counts import require_documented_counts  # noqa: E402
from boss_harness.context import ContextService  # noqa: E402
from boss_harness.models.types import ModelRequest  # noqa: E402
from boss_harness.session import Entry, SessionStore  # noqa: E402
from boss_harness.write_ledger import (  # noqa: E402
    WRITE_LEDGER_HEADER,
    WRITE_LEDGER_MAX_CHARACTERS,
    WRITE_LEDGER_MAX_LINES,
    WRITE_STATE_LABELS,
    WRITE_TOOLS,
    classify_write_state,
    render_write_ledger,
    write_ledger_records,
)

DOCS = "docs/TECHNICAL_REFERENCE.md"
WRITE_LEDGER = "harness/src/boss_harness/write_ledger.py"
CONTEXT = "harness/src/boss_harness/context.py"
SESSION = "harness/src/boss_harness/session.py"
SECRET = "绝密简历正文_SECRET_42"

WRITE_LEDGER_FRAGMENTS = (
    'WRITE_TOOLS = frozenset({"boss_hr_greet", "boss_hr_resume"})',
    "WRITE_LEDGER_MAX_LINES = 40",
    "WRITE_LEDGER_MAX_CHARACTERS = 4_000",
    '"completed": "已执行成功"',
    '"not_approved": "用户拒绝，未执行"',
    '"not_executed": "未执行"',
    '"failed": "执行失败"',
    '"outcome_unknown": "结果未知，需核对"',
    "def classify_write_state(item: dict) -> str | None:",
    "def write_ledger_records(items: Iterable[dict]) -> list[dict]:",
    "def render_write_ledger(items: Iterable[dict]) -> str:",
    "return \"outcome_unknown\"",
    "if len(candidate) <= WRITE_LEDGER_MAX_CHARACTERS:",
)
CONTEXT_FRAGMENTS = (
    "from boss_harness.write_ledger import render_write_ledger",
    "class _PreviewCheckpoint(dict):",
    "self.write_ledger = write_ledger",
    'ledger = (render_write_ledger([item for item in raw_items if item["id"] in covered])',
    "if isinstance(ledger, str) and ledger:",
    'prefix_text = prefix_text + "\\n\\n" + ledger',
    "checkpoint = _PreviewCheckpoint(",
    "render_write_ledger([item for item in selected if item[\"id\"] in covered]))",
)
SESSION_FRAGMENTS = (
    "def read_active_entries(self, thread_id: str) -> list[dict]:\n"
    "        return self._active_entries(self.read_entries(thread_id))",
    "def read_active_items(self, thread_id: str) -> list[dict]:",
    "return self._project_items(thread_id, self.read_active_entries(thread_id))",
)
FORBIDDEN_CONTEXT_FIELDS = (
    '"toolArguments"', '"resultSummary"', '"modelResult"', '"params"', '"description"', '"result"',
)
ALLOWED_IMPORTS = {
    "__future__", "collections.abc", "typing", "boss_harness.item_content",
}


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _expect_absent(fragments: tuple[str, ...], text: str, label: str) -> int:
    present = [fragment for fragment in fragments if fragment in text]
    if present:
        raise ValueError(f"{label} 不应包含：" + "、".join(present))
    return len(fragments)


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"写操作账本行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_true(condition: bool, label: str) -> int:
    if not condition:
        raise ValueError(f"写操作账本行为变化 {label}")
    return 1


def _module_imports(source: str, label: str) -> int:
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        raise ValueError(f"{label} 语法无效：{error}") from None
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module)
    if imported != ALLOWED_IMPORTS:
        raise ValueError(f"{label} 导入集合变化：{sorted(imported)!r}")
    return 1


def _item(item_id: str, call_id: str | None, tool: str, state: str | None, *,
          status: str | None = None, decision=None, **extra) -> dict:
    item = {
        "id": item_id, "kind": "toolCall", "toolName": tool, "turnId": "t1",
        "toolArguments": {"resume": SECRET},
        "result": SECRET, "resultSummary": SECRET,
        "approval": {"approvalId": "a-" + item_id, "description": SECRET,
                     "params": {"resume": SECRET}, "decision": decision},
    }
    if call_id is not None:
        item["toolCallId"] = call_id
    if state is not None:
        item["executionState"] = state
    if status is not None:
        item["status"] = status
    item.update(extra)
    return item


def _classification_checks() -> int:
    checked = 0
    scenarios = (
        ("成功", _item("i1", "c1", "boss_hr_greet", "completed", decision="approve"), "completed"),
        ("失败", _item("i2", "c2", "boss_hr_resume", "failed", decision="approve"), "failed"),
        ("用户拒绝", _item("i3", "c3", "boss_hr_greet", "not_approved", decision="deny"),
         "not_approved"),
        ("过期未执行", _item("i4", "c4", "boss_hr_resume", "not_executed", decision="expired"),
         "not_executed"),
        ("结果未知", _item("i5", "c5", "boss_hr_greet", "outcome_unknown", decision="approve"),
         "outcome_unknown"),
        ("运行中回退", _item("i6", "c6", "boss_hr_resume", None, status="running"),
         "outcome_unknown"),
        ("待审批", _item("i7", "c7", "boss_hr_greet", "pending_approval"), "not_executed"),
        ("排队", _item("i8", "c8", "boss_hr_greet", "queued"), "not_executed"),
        ("已批准待执行", _item("i9", "c9", "boss_hr_resume", "approved"), "not_executed"),
        ("执行中", _item("i10", "c10", "boss_hr_resume", "executing"), "outcome_unknown"),
        ("状态缺失", _item("i11", "c11", "boss_hr_greet", None), "outcome_unknown"),
        ("未知状态", _item("i12", "c12", "boss_hr_greet", "bogus"), "outcome_unknown"),
        ("超长状态", _item("i13", "c13", "boss_hr_greet", "s" * 41), "outcome_unknown"),
        ("非字符串状态", _item("i14", "c14", "boss_hr_greet", ["completed"]), "outcome_unknown"),
        ("审批损坏", _item("i15", "c15", "boss_hr_greet", "completed", decision="approve",
                           approval="approve"), "outcome_unknown"),
        ("审批结论损坏", _item("i16", "c16", "boss_hr_greet", "completed", decision="yes"),
         "outcome_unknown"),
        ("拒绝与完成冲突", _item("i17", "c17", "boss_hr_greet", "completed", decision="deny"),
         "outcome_unknown"),
        ("过期与完成冲突", _item("i18", "c18", "boss_hr_greet", "completed", decision="expired"),
         "outcome_unknown"),
        ("批准与拒绝状态冲突", _item("i19", "c19", "boss_hr_greet", "not_approved",
                                    decision="approve"), "outcome_unknown"),
        ("无结论完成状态", _item("i20", "c20", "boss_hr_greet", "completed"), "completed"),
        ("无结论失败状态", _item("i21", "c21", "boss_hr_greet", "failed"), "failed"),
        ("拒绝与失败状态", _item("i22", "c22", "boss_hr_greet", "failed", decision="deny"),
         "not_approved"),
        ("过期无状态", _item("i23", "c23", "boss_hr_greet", None, decision="expired"),
         "not_executed"),
        ("空串回退状态", _item("i24", "c24", "boss_hr_greet", "", status="completed"),
         "completed"),
        ("读工具忽略", _item("i25", "c25", "boss_job_search", "completed", decision="approve"),
         None),
    )
    for label, item, expected in scenarios:
        checked += _expect_value(classify_write_state(item), expected, label)
    checked += _expect_value(classify_write_state("not-a-dict"), None, "非对象条目")
    for state, label in WRITE_STATE_LABELS.items():
        checked += _expect_value(
            label in {"已执行成功", "用户拒绝，未执行", "未执行", "执行失败", "结果未知，需核对"},
            True, f"状态标签 {state}")
    checked += _expect_value(WRITE_TOOLS, frozenset({"boss_hr_greet", "boss_hr_resume"}),
                             "写工具集合")
    checked += _expect_value(render_write_ledger([_item("r", "r1", "boss_job_search", "completed")]),
                             "", "无写操作空账本")
    return checked


def _revision_and_sanitization_checks() -> int:
    checked = 0
    initial = _item("i1", "c1", "boss_hr_greet", "pending_approval")
    revision = _item("i2", "c1", "boss_hr_greet", "completed", decision="approve")
    records = write_ledger_records([initial, revision])
    checked += _expect_value(len(records), 1, "同调用修订合并")
    checked += _expect_value(
        (records[0]["toolCallId"], records[0]["state"]), ("c1", "completed"), "修订采用最新状态")
    no_call = _item("i3", None, "boss_hr_resume", "pending_approval")
    revised_no_call = _item("r3", None, "boss_hr_resume", "completed", decision="approve",
                            revises="i3")
    records = write_ledger_records([no_call, revised_no_call])
    checked += _expect_value(
        (len(records), records[0]["toolCallId"], records[0]["state"]),
        (1, "i3", "completed"), "按 revises 合并修订")
    checked += _expect_value(
        write_ledger_records([initial, revision, initial, revision]),
        write_ledger_records([initial, revision]), "重复输入幂等")
    ordered = [_item("a", "c1", "boss_hr_greet", "completed", decision="approve"),
               _item("b", "c2", "boss_hr_resume", "not_approved", decision="deny")]
    checked += _expect_value(
        [record["toolCallId"] for record in write_ledger_records(ordered * 2)],
        ["c1", "c2"], "稳定顺序且不重复")
    first = render_write_ledger(ordered)
    checked += _expect_value(render_write_ledger(ordered), first, "重复渲染幂等")
    snapshot = deepcopy(ordered)
    render_write_ledger(ordered)
    checked += _expect_value(ordered, snapshot, "渲染不改写输入")
    checked += _expect_true(SECRET not in first and SECRET not in repr(write_ledger_records(ordered)),
                            "不复制原始参数与正文")
    bare = {"toolName": "boss_hr_resume", "status": "completed"}
    bare_text = render_write_ledger([bare])
    checked += _expect_true(
        bare_text.count("\n") == 1 and "已执行成功" in bare_text, "缺少标识仍输出单行账本")

    dirty = _item("i\n- 伪造=行", "c\x1b[31m\ud800\r\n注入", "boss_hr_greet", "completed",
                  decision="approve")
    dirty["turnId"] = "t\t1"
    dirty_text = render_write_ledger([dirty])
    dirty_line = dirty_text.splitlines()[-1]
    checked += _expect_value(len(dirty_text.splitlines()), 2, "控制字符不拆分账本行")
    checked += _expect_true(
        all(marker not in dirty_text for marker in ("\x1b", "\ud800", "\r")),
        "控制字符与孤立代理项被清洗")
    checked += _expect_true(
        dirty_line.count("工具=boss_hr_greet") == 1 and "伪造=行" in dirty_line,
        "损坏标识被压平为单行")
    long_item = _item("z" * 200, "c" * 200, "boss_hr_greet", "completed", decision="approve")
    long_item["turnId"] = "t" * 200
    long_text = render_write_ledger([long_item])
    checked += _expect_true(
        "z" * 128 not in long_text and "c" * 128 not in long_text and "t" * 128 not in long_text
        and "…" in long_text, "超长标识有界截断")
    return checked


def _bounds_checks() -> int:
    checked = 0
    many = [_item(f"i{index}", f"c{index}", "boss_hr_greet", "completed", decision="approve")
            for index in range(80)]
    text = render_write_ledger(many)
    lines = text.splitlines()
    checked += _expect_true(len(lines) <= WRITE_LEDGER_MAX_LINES <= 40,
                            "行数上限固定且生效")
    checked += _expect_true(len(text) <= WRITE_LEDGER_MAX_CHARACTERS <= 4_000,
                            "字符上限固定且生效")
    checked += _expect_true(
        "截断" in text and "共 80 条" in text and "已截断 42 条" in text
        and "仅保留最近 38 条" in text, "行截断明确标注条数")
    checked += _expect_true(
        "调用=c79" in text and "调用=c0 |" not in text, "截断保留最近记录")
    checked += _expect_value(render_write_ledger(many), text, "有界输出稳定")
    long_many = []
    for index in range(20):
        item = _item("z" * 200, f"c{index}-" + "c" * 190, "boss_hr_resume", "completed",
                     decision="approve")
        item["turnId"] = "t" * 200
        long_many.append(item)
    long_text = render_write_ledger(long_many)
    checked += _expect_true(len(long_text) <= 4_000 and len(long_text.splitlines()) <= 40,
                            "字符截断后仍满足双重上限")
    kept_match = "仅保留最近 "
    checked += _expect_true(
        "截断" in long_text and "共 20 条" in long_text and kept_match in long_text,
        "字符截断明确标注条数")
    kept = int(long_text.split(kept_match, 1)[1].split(" 条", 1)[0])
    checked += _expect_true(0 < kept < 20, "字符截断确实省略较早记录")
    checked += _expect_value(long_text.splitlines()[-1].split(" | ")[2],
                             "调用=" + ("c19-" + "c" * 190)[:127] + "…",
                             "字符截断保留最新记录标识")
    return checked


def _write_payload(item_id: str, call_id: str, tool: str, state: str, status: str,
                   decision: str) -> tuple[str, dict]:
    return item_id, {
        "kind": "toolCall", "toolName": tool, "toolCallId": call_id, "status": status,
        "executionState": state, "toolArguments": {"resume": SECRET},
        "result": SECRET, "resultSummary": SECRET,
        "approval": {"approvalId": "a-" + call_id, "description": SECRET,
                     "params": {"resume": SECRET}, "decision": decision},
    }


def _seed_turn(store: SessionStore, thread_id: str, turn_id: str,
               entries: list[tuple[str, dict]]) -> None:
    store.append(thread_id, Entry(type="turn", payload={"turnId": turn_id, "status": "running"}))
    for item_id, payload in entries:
        store.append(thread_id, Entry(type="item", id=item_id,
                                     payload={**payload, "turnId": turn_id}))
    store.record_turn(thread_id, turn_id, "completed")


def _ledger_body(text: str) -> str:
    if WRITE_LEDGER_HEADER not in text:
        return ""
    return text.split(WRITE_LEDGER_HEADER, 1)[1]


def _message_text(messages) -> str:
    return "\n".join(
        message.text for message in messages if isinstance(getattr(message, "text", None), str)
    )


def _context_checks() -> int:
    checked = 0
    with TemporaryDirectory() as temporary:
        store = SessionStore(Path(temporary) / "sessions")
        service = ContextService(store, window=200_000, reserve=64_000)
        try:
            thread = store.create("账本累积")["id"]
            t1 = [
                _write_payload("w1", "c1", "boss_hr_greet", "completed", "completed", "approve"),
                _write_payload("w2", "c2", "boss_hr_resume", "failed", "failed", "approve"),
                ("u1", {"kind": "userMessage", "text": "第一回合"}),
            ]
            t2 = [
                _write_payload("w3", "c3", "boss_hr_greet", "not_executed", "failed", "expired"),
                _write_payload("w4", "c4", "boss_hr_resume", "not_approved", "failed", "deny"),
                ("u2", {"kind": "userMessage", "text": "第二回合"}),
            ]
            t3 = [
                _write_payload("w5", "c5", "boss_hr_greet", "outcome_unknown", "failed", "approve"),
                ("u3", {"kind": "userMessage", "text": "第三回合"}),
            ]
            _seed_turn(store, thread, "t1", t1)
            _seed_turn(store, thread, "t2", t2)
            _seed_turn(store, thread, "t3", t3)

            raw_history = service.history(thread)
            checked += _expect_true(WRITE_LEDGER_HEADER not in _message_text(raw_history),
                                    "无摘要时不追加账本")
            plan1 = service.compaction_plan(thread, "t1")
            before = len(store.read_entries(thread))
            preview1 = service.compacted_history(thread, "摘要一", plan1)
            prefix1 = preview1[0].text
            checked += _expect_true(
                prefix1.count(WRITE_LEDGER_HEADER) == 1
                and "调用=c1" in prefix1 and "状态=已执行成功" in prefix1
                and "调用=c2" in prefix1 and "状态=执行失败" in prefix1
                and "调用=c3" not in prefix1 and "调用=c4" not in prefix1,
                "首回合预览只含已覆盖写操作")
            checked += _expect_true(SECRET not in prefix1, "预览账本不含敏感负载")
            checked += _expect_value(len(store.read_entries(thread)), before, "预览不写记录")
            request1 = ModelRequest(model="m", system="sys", messages=service.history(thread))
            compacted1 = service.compacted_request(request1, "摘要一", plan1)
            checked += _expect_value(compacted1.messages, preview1, "请求替换与预览一致")
            checked += _expect_value(request1.messages, raw_history, "请求替换不改写原请求")

            service.compact(thread, "摘要一", "t1", plan1["sourceDigest"], origin="model",
                            metadata={"writeLedger": "伪造账本不应被读取"})
            history1 = service.history(thread)
            prefix_h1 = history1[0].text
            checked += _expect_true(
                prefix_h1 == prefix1 and "伪造账本" not in prefix_h1
                and "调用=c3" not in prefix_h1, "检查点重算账本并忽略持久伪账本")
            checked += _expect_value(service.history(thread), history1, "检查点投影幂等")

            plan2 = service.compaction_plan(thread, "t2")
            preview2 = service.compacted_history(thread, "摘要二", plan2)
            prefix2 = preview2[0].text
            checked += _expect_true(
                all(prefix2.count(f"调用={call}") == 1 for call in ("c1", "c2", "c3", "c4"))
                and "调用=c5" not in prefix2, "跨检查点累计且不重复")
            request2 = ModelRequest(model="m", system="sys", messages=service.history(thread))
            compacted2 = service.compacted_request(request2, "摘要二", plan2)
            checked += _expect_value(compacted2.messages, preview2, "二次压缩请求与预览一致")
            service.compact(thread, "摘要二", "t2", plan2["sourceDigest"], origin="model")
            checked += _expect_value(service.history(thread)[0].text, prefix2,
                                     "二次检查点与预览累积一致")

            plan3 = service.compaction_plan(thread, "t3")
            fake_summary = "摘要三 模型声称 调用=c99 状态=已执行成功"
            preview3 = service.compacted_history(thread, fake_summary, plan3)
            prefix3 = preview3[0].text
            body3 = _ledger_body(prefix3)
            checked += _expect_true(
                prefix3.count(WRITE_LEDGER_HEADER) == 1
                and all(prefix3.count(f"调用={call}") == 1 for call in ("c1", "c2", "c3", "c4", "c5"))
                and "c99" not in body3, "模型摘要不能编造账本条目")
            checked += _expect_true(
                [prefix3.index(f"调用={call}") for call in ("c1", "c2", "c3", "c4", "c5")]
                == sorted(prefix3.index(f"调用={call}") for call in ("c1", "c2", "c3", "c4", "c5")),
                "账本顺序稳定")
            labels = ("状态=已执行成功", "状态=执行失败", "状态=未执行",
                      "状态=用户拒绝，未执行", "状态=结果未知，需核对")
            checked += _expect_true(all(label in body3 for label in labels), "五态完整呈现")
            checked += _expect_true(
                f"调用=c5" in body3 and body3.split("调用=c5", 1)[1].splitlines()[0].endswith(
                    "状态=结果未知，需核对"), "未知结果紧邻对应调用")
            request3 = ModelRequest(model="m", system="sys", messages=service.history(thread))
            checked += _expect_value(
                service.compacted_request(request3, fake_summary, plan3).messages, preview3,
                "末次请求替换一致且含虚假摘要文本")
            service.compact(thread, fake_summary, "t3", plan3["sourceDigest"], origin="model")
            checked += _expect_value(service.history(thread)[0].text, prefix3,
                                     "末次检查点账本一致")

            # 分支切换：较早的共同检查点仍有效，只保留活动分支写操作。
            branched = store.create("账本分支")["id"]
            _seed_turn(store, branched, "b1", [
                _write_payload("bw1", "bc1", "boss_hr_greet", "completed", "completed", "approve"),
                ("bu1", {"kind": "userMessage", "text": "分支一"}),
            ])
            _seed_turn(store, branched, "b2", [
                _write_payload("bw2", "bc2", "boss_hr_resume", "not_approved", "failed", "deny"),
                ("bu2", {"kind": "userMessage", "text": "分支二"}),
            ])
            plan_b1 = service.compaction_plan(branched, "b1")
            service.compact(branched, "分支摘要一", "b1", plan_b1["sourceDigest"], origin="model")
            plan_b2 = service.compaction_plan(branched, "b2")
            service.compact(branched, "分支摘要二", "b2", plan_b2["sourceDigest"], origin="model")
            active_before = store.read_active_items(branched)
            checked += _expect_true(
                "bw2" in [item["id"] for item in active_before]
                and "bc2" in _ledger_body(service.history(branched)[0].text),
                "分支切换前包含两支写操作")
            store.set_leaf(branched, "b1")
            active_after = store.read_active_items(branched)
            checked += _expect_value([item["id"] for item in active_after], ["bw1", "bu1"],
                                     "权威读取只返回活动分支条目")
            branch_history = service.history(branched)
            branch_prefix = branch_history[0].text
            checked += _expect_true(
                branch_prefix.count(WRITE_LEDGER_HEADER) == 1 and "调用=bc1" in branch_prefix
                and "调用=bc2" not in branch_prefix and "用户拒绝" not in branch_prefix,
                "分支切换不保留被放弃分支写操作")
            store.set_leaf(branched, "b2")
            checked += _expect_true(
                all(call in service.history(branched)[0].text for call in ("bc1", "bc2")),
                "切回分支恢复对应写操作")

            # 被放弃分支的检查点失效时不显示任何旧账本或旧写操作。
            dropped = store.create("账本失效分支")["id"]
            _seed_turn(store, dropped, "d1", [("du1", {"kind": "userMessage", "text": "只读一"})])
            _seed_turn(store, dropped, "d2", [
                _write_payload("dw2", "dc2", "boss_hr_resume", "completed", "completed", "approve"),
                ("du2", {"kind": "userMessage", "text": "分支二"}),
            ])
            plan_d = service.compaction_plan(dropped, "d2")
            service.compact(dropped, "失效分支摘要", "d2", plan_d["sourceDigest"], origin="model")
            checked += _expect_true("调用=dc2" in service.history(dropped)[0].text,
                                    "失效前显示分支账本")
            store.set_leaf(dropped, "d1")
            checked += _expect_value([item["id"] for item in store.read_active_items(dropped)],
                                     ["du1"], "失效分支权威读取排除被放弃写操作")
            dropped_history = service.history(dropped)
            dropped_text = _message_text(dropped_history) + repr(dropped_history)
            checked += _expect_true(
                WRITE_LEDGER_HEADER not in dropped_text and "调用=dc2" not in dropped_text
                and "已执行成功" not in dropped_text, "检查点失效后不残留被放弃写操作")

            # 只读回合预览不追加空账本。
            read_plan = service.compaction_plan(dropped, "d1")
            read_preview = service.compacted_history(dropped, "只读摘要", read_plan)
            checked += _expect_true(WRITE_LEDGER_HEADER not in read_preview[0].text,
                                    "无写操作预览不追加账本")
        finally:
            store.close()
    return checked


def _structure_checks() -> int:
    write_source = _read(WRITE_LEDGER)
    context_source = _read(CONTEXT)
    session_source = _read(SESSION)
    structure = _expect(WRITE_LEDGER_FRAGMENTS, write_source, WRITE_LEDGER)
    structure += _expect(CONTEXT_FRAGMENTS, context_source, CONTEXT)
    structure += _expect(SESSION_FRAGMENTS, session_source, SESSION)
    structure += _expect_absent(FORBIDDEN_CONTEXT_FIELDS, write_source, WRITE_LEDGER)
    structure += _module_imports(write_source, WRITE_LEDGER)
    structure += _expect_true("writeLedger" not in context_source, "上下文不读取持久伪账本字段")
    return structure


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_write_ledger.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_write_ledger.py")
    require_documented_counts(docs, DOCS, "check_write_ledger.py", structure, behavior)


def check_write_ledger() -> tuple[int, int]:
    structure = _structure_checks()
    behavior = (_classification_checks() + _revision_and_sanitization_checks()
                + _bounds_checks() + _context_checks())
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_write_ledger()
    except (OSError, ValueError) as error:
        print(f"写操作账本核对失败，{error}", file=sys.stderr)
        return 2
    print(f"写操作账本一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
