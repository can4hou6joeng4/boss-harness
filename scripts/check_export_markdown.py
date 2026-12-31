#!/usr/bin/env python3
"""核对会话导出 Markdown 的定界与代码围栏。

导出的 Markdown 会被用户放进工单、聊天或代码托管页面渲染。用户与模型正文可能包含
反引号、换行或整行围栏，元数据还可能包含平台返回的任意文本：正文只能走按最长反引号
动态加长的代码围栏，单行元数据必须经 `_inline_text` 转义链接、原生 HTML、强调与表格
定界符，标识符再包成行内代码。这里固定这些入口与围栏算法，并直接调用四个纯函数核对
替换结果，避免新增字段把可执行的 Markdown 拼进导出。
"""

from __future__ import annotations

from copy import deepcopy
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
EXPORT = "harness/src/boss_harness/session_export.py"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.session import Entry, SessionStore  # noqa: E402
from boss_harness.session_export import (  # noqa: E402
    MIN_EXPORT_BYTES,
    _approval_label,
    _code_text,
    _compaction_facts,
    _fence,
    _inline_code,
    _inline_text,
    _queue_facts,
    _render_markdown,
    _render_queue_markdown,
    _render_unit,
    _suggested_file_name,
    _turn_status_label,
    _usage_line,
    export_thread,
)

EXPORT_FRAGMENTS = (
    "def _code_text(value: Any) -> str:",
    '"""Neutralise backticks and line breaks for a code span or escaped HTML text."""',
    'return str(value).replace("`", "\'").replace("\\r", " ").replace("\\n", " ")',
    "_INLINE_ESCAPES = str.maketrans({",
    r'    "\\": "\\\\",',
    r'    "[": "\\[",',
    r'    "]": "\\]",',
    r'    "&": "&amp;",',
    r'    "<": "&lt;",',
    r'    ">": "&gt;",',
    r'    "*": "\\*",',
    r'    "_": "\\_",',
    r'    "~": "\\~",',
    r'    "|": "\\|",',
    '_SINGLE_LINE_CONTROLS = re.compile(r"[\\x00-\\x1f\\x7f-\\x9f\\u2028\\u2029]")',
    "def _inline_text(value: Any) -> str:",
    '"""Escape inline Markdown delimiters in a single line of platform/user-supplied text."""',
    'return _single_line_text(value).translate(_INLINE_ESCAPES)',
    "def _single_line_text(value: Any) -> str:",
    '"""Normalise code text to one printable line shared by Markdown inline forms."""',
    'return _SINGLE_LINE_CONTROLS.sub(" ", _code_text(value))',
    "def _inline_code(value: Any) -> str:",
    '"""A code span that cannot be broken by backticks, line breaks or control separators."""',
    'return "`" + _single_line_text(value) + "`"',
    "def _fence(text: str, language: str = \"text\") -> str:",
    'longest = max((len(run) for run in re.findall(r"`+|~+", text)), default=0)',
    'marker = "`" * max(3, longest + 1)',
    'return f"{marker}{language}\\n{text}\\n{marker}"',
    # 回合元数据：标识符走行内代码，其余单行文本经 _inline_text。
    "_inline_code(unit['turnId'])",
    "f\"开始：{_inline_text(unit['startedAt'] or '—')}\"",
    "f\"结束：{_inline_text(unit['completedAt'] or '—')}\"",
    "；回合 {meta['turnCount']:,} 个",
    "## 回合 {unit['index']:,} ·",
    "_inline_text(unit['provider'] or '—')",
    "_inline_text(unit['model'])",
    "_inline_code(unit['failureCode'])",
    '"、".join(_inline_code(item) for item in unit["skillIds"])',
    # 用户输入、模型输出与摘要正文：整段代码围栏。
    'parts = [title, "", _fence(unit["text"] or "（空）")]',
    '_inline_text(a[\'mediaType\'] or \'未知类型\')',
    '_inline_text(unit[\'status\'])',
    'parts = [f"### 模型输出（模型判断，未经平台核实）{status}", "", _fence(unit["text"] or "（无文本）")]',
    'if kind == "harnessNotice":',
    'return "\\n".join(["### Harness 失败或阻断提示（非模型输出，不会进入后续模型上下文）", "",',
    '_fence(unit["text"] or "（无文本）")])',
    'if kind == "modelAttempt":',
    'lines = [f"### 模型尝试 {number} · {label}（Harness 审计投影，非模型输出）", ""]',
    "facts.append(f\"模型：{_inline_text(unit.get('provider') or '—')} / \"",
    'facts.append("已观测输出：" + ("是" if unit["outputObserved"] else "否"))',
    "facts.append(f\"停止原因：{_inline_code(unit['stopReason'])}\")",
    "facts.append(f\"耗时：{_duration_text(unit['durationMs'])}（{unit['durationMs']} 毫秒）\")",
    "facts.append(f\"助手条目：{_inline_code(unit['assistantItemId'])}\")",
    "facts.append(f\"全局事件：{_inline_code(unit['eventId'])}\")",
    "facts.append(f\"请求指纹：{_inline_code(unit['requestFingerprint'])}\")",
    "facts.append(f\"错误：{_inline_text(unit['errorMessage'])}\")",
    'facts.append("用量：" + _inline_text("；".join(usage)))',
    "模型推理内容 {unit['thinkingCharacters']:,} 字符，未导出。",
    "「Harness 提示 / 模型尝试审计」为内核生成的失败、阻断说明或模型尝试审计投影，不是模型输出；",
    # 工具调用：名称、状态、错误码与来源全部经单行中和。
    "_inline_code(unit['toolName'])",
    "_inline_code(execution['state'])",
    "_inline_code(unit['status'])",
    "_inline_text(approval['decidedAt'])",
    "_inline_code(unit['errorCode'])",
    "_inline_text(unit['recoveryAction'])",
    'f"{key}={_inline_text(value)}"',
    'f"{_inline_text(key)}={_inline_text(json.dumps(value, ensure_ascii=False))}"',
    '_inline_text("；".join(facts))',
    # 结果明文：只在 included 分支以 json 围栏写入。
    'lines.append(_fence(result["text"], "json"))',
    # 摘要：生成时间、模型、任务 id 均为单行中和，正文走围栏。
    "_inline_text(unit['summaryModel'])",
    'extra += f"；摘要任务 {_inline_text(unit[\'summaryJobId\'])}"',
    "_inline_text(unit.get('createdAt') or '—')",
    '_fence(unit["text"] or "（空）")])',
    # 文档头：会话 id 为行内代码，标题中和后回退为破折号；摘要任务明细逐行中和。
    "_inline_code(meta['threadId'])",
    "_inline_text(meta['title']) or '—'",
    "header += [f\"  - {_inline_text('；'.join(_summary_job_facts(job)))}\" for job in shown]",
    "_inline_code(issue[\"entryId\"])",
    "_inline_text(issue['reason'])",
    # 队列：标题 id 行内代码，事实按 code 模式逐项中和，输入走围栏。
    'f"队列项 {_inline_code(item[\'queueId\'])} · "',
    'facts.append("失败码：" + (_inline_code(item["failureCode"]) if code else str(item["failureCode"])))',
    'values = [_inline_code(value) if code else value for value in item["skillIds"]]',
    "facts.extend(_inline_text(fact) if code else fact",
    '"； ".join(meta)',
    '"； ".join(facts)',
    'parts += [_fence(item["input"] or "（空）"), ""]',
)
LABEL_FRAGMENTS = (
    '_TURN_STATUS = {"completed": "已完成", "interrupted": "已中断", "blocked": "已阻断", "error": "出错",',
    '"running": "进行中（导出时尚未结束）"}',
    '_APPROVAL_DECISIONS = {"approve": "用户批准", "deny": "用户拒绝", "expired": "审批已失效",',
    '"cancelled": "审批已取消", "unavailable": "审批通道不可用"}',
    'return _TURN_STATUS.get(value, "状态不明") if isinstance(value, str) else "状态不明"',
    'return "等待审批"',
    'return _APPROVAL_DECISIONS.get(value, "状态不明") if isinstance(value, str) else "状态不明"',
    'return "无模型请求记录" if bucket is None else _tokens(bucket)',
    'if bucket["requests"] == 0:\n        return "无模型请求记录"',
    "parts.append(f\"输入 {bucket['promptTokens']:,} / 输出 {bucket['outputTokens']:,} token\")",
    'parts.append(f"provider 未上报用量 {unreported:,} 次（不按 0 计）")',
    'return f"boss-harness-session-{thread_id}-{view}.{extension}"',
    'if "enabled" in policy:',
    'details.append("开启" if policy["enabled"] else "关闭")',
    'if "triggerPercent" in policy:',
    "details.append(f\"阈值 {policy['triggerPercent']}%\")",
    'if "keepRecentTokens" in policy:',
    "details.append(f\"保留最近 {policy['keepRecentTokens']:,} token\")",
    'facts = ["自动压缩：" + " · ".join(details)] if details else []',
    'if any(key in policy for key in ("provider", "model", "effort")):',
    "line = f\"摘要线路：{policy.get('provider') or '—'} / {policy.get('model') or '—'}\"",
    "line += f\" · {policy['effort']}\"",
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


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(
            f"导出 Markdown 行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _behavior_checks() -> int:
    checked = 0

    checked += _expect_value(_code_text("a`b"), "a'b", "反引号归一")
    checked += _expect_value(_code_text("a\rb\nc"), "a b c", "换行归一")
    checked += _expect_value(_code_text("plain text"), "plain text", "安全文本")
    checked += _expect_value(_code_text(None), "None", "空值转文本")
    checked += _expect_value(_code_text(5), "5", "数值转文本")

    checked += _expect_value(_inline_text("a`b\nc"), "a'b c", "行内先归一")
    checked += _expect_value(_inline_text("\\"), "\\\\", "反斜杠转义")
    checked += _expect_value(
        _inline_text("[]<>*_~|"), "\\[\\]&lt;&gt;\\*\\_\\~\\|", "行内定界符")
    checked += _expect_value(
        _inline_text("a`b\r\nc[*]_~|<>"),
        "a'b  c\\[\\*\\]\\_\\~\\|&lt;&gt;", "行内组合")
    checked += _expect_value(
        _inline_text("& < > &lt;script&gt;"),
        "&amp; &lt; &gt; &amp;lt;script&amp;gt;", "实体字符只编码一次")
    checked += _expect_value(
        _inline_text("a\x00b\x07c\x1bd\x7fd\x85e\u2028f\u2029g\t"),
        "a b c d d e f g ", "行内控制字符归一")
    checked += _expect_value(_inline_text(None), "None", "行内空值")
    checked += _expect_value(_inline_text("plain"), "plain", "行内安全文本")

    checked += _expect_value(_inline_code("a`b\nc"), "`a'b c`", "行内代码归一")
    checked += _expect_value(_inline_code("a*b"), "`a*b`", "行内代码不转义")
    checked += _expect_value(
        _inline_code("a\x00b\x07c\x1bd\x7fd\x85e\u2028f\u2029g\t"),
        "`a b c d d e f g `", "行内代码控制字符归一")
    checked += _expect_value(
        _inline_code("a*b[]\\<tag>&"), "`a*b[]\\<tag>&`", "行内代码不套用正文转义")
    checked += _expect_value(_inline_code(None), "`None`", "行内代码空值")

    checked += _expect_value(_fence("abc"), "```text\nabc\n```", "默认围栏")
    checked += _expect_value(_fence("{}", "json"), "```json\n{}\n```", "语言围栏")
    checked += _expect_value(_fence("```"), "````text\n```\n````", "反引号围栏加长")
    checked += _expect_value(
        _fence("~~~~~"), "``````text\n~~~~~\n``````", "波浪线围栏加长")
    checked += _expect_value(
        _fence("````\n~~~~"), "`````text\n````\n~~~~\n`````", "混合围栏取最长")
    checked += _expect_value(_fence(""), "```text\n\n```", "空正文围栏")
    checked += _expect_value(_fence("a\nb"), "```text\na\nb\n```", "围栏保留换行")
    checked += _export_tool_argument_markdown_checks()
    checked += _branch_summary_issue_markdown_checks()
    checked += _label_checks()
    checked += _notice_checks()
    checked += _model_attempt_checks()
    checked += _turn_checks()
    checked += _compaction_markdown_checks()
    checked += _export_compaction_markdown_checks()
    return checked


def _notice_checks() -> int:
    # Harness 失败/阻断提示与真实模型部分输出在同一份 Markdown 中必须区分标题与归属。
    meta = {
        "view": "branch", "toolResults": "omitted", "threadId": "thread-1", "title": "会话标题",
        "exportedAt": "2026-01-01T00:00:00Z", "serverVersion": "0.0.0-check",
        "protocolVersion": "0.2.0", "turnCount": 1,
        "usage": {"source": "provider", "totals": {"requests": 0},
                  "summaryTasks": {"requests": 0}, "summaryJobs": [], "summaryJobCount": 0},
    }
    counts = {"secrets": 0, "environment": 0, "paths": 0, "personalInfo": 0}
    queue = {"totalItems": 0, "items": []}
    units = [
        ("turn-1", {"kind": "harnessNotice", "origin": "harness", "itemId": "notice-1",
                    "status": "failed", "text": "模型调用失败：超时"}),
        ("turn-1", {"kind": "modelOutput", "origin": "model", "itemId": "model-1",
                    "status": "failed", "text": "部分输出", "thinkingCharacters": 3}),
        ("turn-1", {"kind": "harnessNotice", "origin": "harness", "itemId": "notice-2",
                    "status": "failed", "text": ""}),
    ]
    rendered = _render_markdown(meta, units, counts, len(units), 4096, queue)
    checked = 0
    checked += _expect_value(
        "### Harness 失败或阻断提示（非模型输出，不会进入后续模型上下文）" in rendered,
        True, "Harness 提示标题")
    checked += _expect_value(
        "```text\n模型调用失败：超时\n```" in rendered, True, "Harness 提示正文围栏")
    checked += _expect_value(
        "### 模型输出（模型判断，未经平台核实）（状态：failed，可能不完整）\n\n```text\n部分输出\n```"
        in rendered, True, "模型部分输出仍标不完整")
    checked += _expect_value(
        rendered.count("### 模型输出（模型判断，未经平台核实）"), 1, "仅真实模型输出使用模型标题")
    checked += _expect_value("模型推理内容 3 字符，未导出。" in rendered, True, "模型推理字数")
    checked += _expect_value(
        rendered.count("### Harness 失败或阻断提示（非模型输出，不会进入后续模型上下文）"), 2,
        "Harness 提示数量")
    checked += _expect_value("\n```text\n（无文本）\n```" in rendered, True, "Harness 提示空正文回退")
    checked += _expect_value(
        "「Harness 提示 / 模型尝试审计」为内核生成的失败、阻断说明或模型尝试审计投影，不是模型输出；" in rendered,
        True, "来源说明")
    return checked


def _model_attempt_checks() -> int:
    meta = {
        "view": "branch", "toolResults": "omitted", "threadId": "thread-1", "title": "会话标题",
        "exportedAt": "2026-01-01T00:00:00Z", "serverVersion": "0.0.0-check",
        "protocolVersion": "0.2.0", "turnCount": 1,
        "usage": {"source": "provider", "totals": {"requests": 0},
                  "summaryTasks": {"requests": 0}, "summaryJobs": [], "summaryJobCount": 0},
    }
    counts = {"secrets": 0, "environment": 0, "paths": 0, "personalInfo": 0}
    queue = {"totalItems": 0, "items": []}
    full = {
        "kind": "modelAttempt", "origin": "harness", "entryId": "attempt-1", "attempt": 2,
        "result": "error", "provider": "openai", "model": "gpt*model", "stopReason": "error",
        "outputObserved": True, "durationMs": 1500, "requestFingerprint": "a" * 64,
        "assistantItemId": "item-1", "eventId": "event-2",
        "errorMessage": "失败 <tag> *x*",
        "usage": {"input": 1234, "output": 56, "cache_read": 0, "cache_write": 2},
    }
    minimal = {
        "kind": "modelAttempt", "origin": "harness", "entryId": "attempt-2", "attempt": None,
        "result": "unknown", "provider": None, "model": None, "stopReason": None,
        "outputObserved": False, "durationMs": None, "requestFingerprint": None,
        "assistantItemId": None, "eventId": None, "errorMessage": None, "usage": None,
    }
    rendered = _render_markdown(
        meta, [("turn-1", full), ("turn-1", minimal)], counts, 2, 8192, queue)
    checked = 0
    checked += _expect_value(
        "### 模型尝试 2 · 错误（Harness 审计投影，非模型输出）" in rendered,
        True, "模型尝试标题")
    checked += _expect_value(
        "- 模型：openai / gpt\\*model； 已观测输出：是； 停止原因：`error`；"
        " 耗时：2 秒（1500 毫秒）； 助手条目：`item-1`； 全局事件：`event-2`； "
        "请求指纹：`" + "a" * 64 + "`； 错误：失败 &lt;tag&gt; \\*x\\*； "
        "用量：输入 1,234 token；输出 56 token；缓存读取 0 token；缓存写入 2 token" in rendered,
        True, "模型尝试事实与转义")
    checked += _expect_value(
        "### 模型尝试 ? · 状态不明（Harness 审计投影，非模型输出）\n\n- 已观测输出：否"
        in rendered, True, "模型尝试缺省降级")
    checked += _expect_value(
        rendered.count("### 模型输出（模型判断，未经平台核实）"), 0, "模型尝试不标模型输出")
    return checked


def _turn_checks() -> int:
    # 回合标题与文首回合总数使用同一中文千分位口径；JSON 的 index 数值不受影响。
    meta = {
        "view": "branch", "toolResults": "omitted", "threadId": "thread-1", "title": "会话标题",
        "exportedAt": "2026-01-01T00:00:00Z", "serverVersion": "0.0.0-check",
        "protocolVersion": "0.2.0", "turnCount": 1001,
        "usage": {"source": "provider", "totals": {"requests": 0},
                  "summaryTasks": {"requests": 0}, "summaryJobs": [], "summaryJobCount": 0},
    }
    counts = {"secrets": 0, "environment": 0, "paths": 0, "personalInfo": 0}
    queue = {"totalItems": 0, "items": []}

    def turn(index: int) -> tuple[str, dict]:
        turn_id = f"turn-{index}"
        return turn_id, {
            "kind": "turn", "index": index, "turnId": turn_id, "status": "completed",
            "startedAt": "2026-01-01T00:00:00Z", "completedAt": "2026-01-01T00:00:01Z",
            "provider": None, "model": None, "onCurrentBranch": True, "failureCode": None,
            "compactionPolicy": {}, "skillIds": [], "usageLabel": _usage_line(None),
        }

    units = [turn(999), turn(1001)]
    rendered = _render_markdown(meta, units, counts, len(units), 4096, queue)
    checked = 0
    checked += _expect_value("回合 1,001 个" in rendered, True, "文首回合总数")
    checked += _expect_value(
        "## 回合 999 · `turn-999` · 已完成" in rendered, True, "三位回合标题")
    checked += _expect_value(
        "## 回合 1,001 · `turn-1001` · 已完成" in rendered, True, "四位回合标题")
    checked += _expect_value(
        "## 回合 1001 ·" in rendered, False, "四位回合标题不再裸写")
    hostile = {**turn(7)[1], "turnId": "turn-7\x00\u2028## 伪造"}
    hostile_rendered = _render_unit(hostile, False)
    hostile_lines = hostile_rendered.splitlines()
    checked += _expect_value(
        (hostile_lines[0], len(hostile_lines), "\x00" in hostile_rendered,
         "\u2028" in hostile_rendered),
        ("## 回合 7 · `turn-7  ## 伪造` · 已完成", 4, False, False),
        "行内代码控制字符不破坏回合标题")
    url_turn = {
        **turn(8)[1], "model": "https://x.test/",
        "skillIds": ["<img src=x onerror=alert(1)>"],
    }
    url_rendered = _render_unit(url_turn, True)
    url_meta = next(
        (line for line in url_rendered.splitlines() if line.startswith("- 开始：")), "")
    checked += _expect_value(
        "https://x.test/； 在当前分支：是； 本回合技能：`<img src=x onerror=alert(1)>`"
        in url_meta,
        True, "自动链接前的实际空白保护后续行内代码")
    return checked


def _compaction_markdown_checks() -> int:
    checked = 0
    policy = {
        "enabled": True,
        "provider": "openai",
        "model": '<img/src=x/onerror=alert(1)>[x](https://e.test)`id`\nnext\x00',
        "effort": "high",
    }
    unit = {
        "kind": "turn", "index": 1, "turnId": "turn-1", "status": "completed",
        "startedAt": "2026-01-01T00:00:00Z", "completedAt": "2026-01-01T00:00:01Z",
        "provider": "openai", "model": "gpt-5.2", "onCurrentBranch": True, "failureCode": None,
        "compactionPolicy": policy, "skillIds": [], "usageLabel": "无模型请求记录",
    }
    rendered = _render_unit(unit, False)
    meta_line = next((line for line in rendered.splitlines() if line.startswith("- 开始：")), "")
    expected = (
        "摘要线路：openai / &lt;img/src=x/onerror=alert(1)&gt;"
        "\\[x\\](https://e.test)'id' next ")
    checked += _expect_value(expected in meta_line, True, "自动压缩模型标识单行转义")
    checked += _expect_value(
        ("\x00" in rendered, "`id`" in rendered, "[x](" in rendered,
         "<" in meta_line, ">" in meta_line, "&amp;" in meta_line),
        (False, False, False, False, False, False), "自动压缩模型标识不含主动内容")
    checked += _expect_value(
        len(rendered.splitlines()), 4, "自动压缩模型标识不拆行")
    normal = {**unit, "compactionPolicy": {"provider": "openai", "model": "gpt-5.2"}}
    checked += _expect_value(
        "摘要线路：openai / gpt-5.2" in _render_unit(normal, False),
        True, "普通模型名保持原样")
    checked += _expect_value(
        _compaction_facts(policy)[-1], "摘要线路：openai / " + policy["model"] + " · high",
        "压缩事实内部不转义")
    queue_item = {
        "inputPersisted": None, "status": "queued", "failureCode": None, "pausedReason": None,
        "deduplicated": False, "skillIds": [], "skillCount": 0,
        "autoCompaction": {"model": "<img>[x]"},
    }
    checked += _expect_value(
        _queue_facts(queue_item, code=True)[-1], "摘要线路：— / &lt;img&gt;\\[x\\]",
        "队列路径只转义一次")
    queue = {
        "totalItems": 2,
        "items": [{
            **queue_item, "queueId": "queue-1", "kind": "followUp", "status": "paused",
            "failureCode": "TURN_START_FAILED", "skillIds": ["skill_a"], "skillCount": 1,
            "autoCompaction": {"provider": "openai", "model": "<img>[x]`id`"},
            "input": "queued body",
        }],
    }
    queue_text = _render_queue_markdown(queue)
    expected_queue = (
        "- 失败码：`TURN_START_FAILED`； 技能：`skill_a`； "
        "摘要线路：openai / &lt;img&gt;\\[x\\]'id'")
    checked += _expect_value(expected_queue in queue_text, True, "队列完整渲染只转义一次")
    checked += _expect_value(
        ("失败码：'TURN_START_FAILED'" in queue_text, "技能：'skill_a'" in queue_text,
         "&amp;lt;" in queue_text, "&amp;gt;" in queue_text, "queued body" in queue_text),
        (False, False, False, False, True), "队列完整渲染不二次转义且保留输入")
    url_unit = {**unit, "compactionPolicy": {
        "provider": "openai",
        "model": "https://x.test/<img\x07src=x\x07onerror=alert(1)\x07alt=x>",
    }}
    url_rendered = _render_unit(url_unit, False)
    url_meta = next(
        (line for line in url_rendered.splitlines() if line.startswith("- 开始：")), "")
    checked += _expect_value(
        ("摘要线路：openai / https://x.test/&lt;img src=x onerror=alert(1) alt=x&gt;"
         in url_meta, "<" in url_meta, ">" in url_meta, "&amp;" in url_meta),
        (True, False, False, False), "URL 前缀与控制字符归一后仍为实体文本")
    unit_before, policy_before, queue_before = deepcopy(unit), deepcopy(policy), deepcopy(queue)
    checked += _expect_value(
        (_render_unit(unit, False), unit == unit_before, policy == policy_before),
        (rendered, True, True), "Markdown 回合渲染稳定且不修改输入")
    checked += _expect_value(
        (_render_queue_markdown(queue), queue == queue_before),
        (queue_text, True), "队列渲染稳定且不修改输入")
    return checked


def _export_compaction_markdown_checks() -> int:
    checked = 0
    hostile = '<img/src=x/onerror=alert(1)>[x](https://e.test)`id`\x07'
    hostile_title = "https://x.test/<img\x07src=x\x07onerror=alert(1)\x07alt=x>"
    with tempfile.TemporaryDirectory() as directory, patch.dict(
        os.environ, {"HOME": directory}, clear=True
    ):
        store = SessionStore(Path(directory) / "sessions")
        thread_id = store.create(hostile_title)["id"]
        store.append(thread_id, Entry(type="turn", payload={
            "turnId": "turn-1", "status": "completed", "provider": "openai", "model": "gpt-5.2",
            "compactionPolicy": {
                "enabled": True, "triggerPercent": 80, "keepRecentTokens": 1000,
                "provider": "openai", "model": hostile, "effort": "high",
            },
        }))
        store.append(thread_id, Entry(type="turn", payload={
            "turnId": "turn-2", "status": "completed", "provider": "openai", "model": "gpt-5.2",
            "compactionPolicy": {"provider": "openai", "model": "gpt-5.2-mini"},
        }))
        document = export_thread(
            store, thread_id, branch=False, fmt="markdown", include_tool_results=False,
            max_bytes=MIN_EXPORT_BYTES, server_version="0.0.0-check")
        content = document["content"]
        expected = (
            "摘要线路：openai / &lt;img/src=x/onerror=alert(1)&gt;"
            "\\[x\\](https://e.test)'id' ")
        turn_meta = "\n".join(
            line for line in content.splitlines() if line.startswith("- 开始："))
        checked += _expect_value(expected in content, True, "真实导出压缩模型转义")
        checked += _expect_value(
            ("\x07" in content, "[x](https://e.test)" in content,
             "<" in turn_meta, ">" in turn_meta, "&amp;" in turn_meta),
            (False, False, False, False, False), "真实导出压缩模型无主动内容")
        checked += _expect_value(
            "摘要线路：openai / gpt-5.2-mini" in content, True, "真实导出普通模型保持原样")
        title_line = next(
            (line for line in content.splitlines() if line.startswith("- 会话：")), "")
        checked += _expect_value(
            ("标题：https://x.test/&lt;img src=x onerror=alert(1) alt=x&gt;" in title_line,
             "<" in title_line, ">" in title_line, "&amp;" in title_line),
            (True, False, False, False), "真实导出标题实体编码")
        checked += _expect_value(content.count("\n## 回合 "), 2, "真实导出回合结构保持")
    return checked


def _export_tool_argument_markdown_checks() -> int:
    checked = 0
    hostile_value = "[已省略]\n## 回合 77 <img src=x onerror=alert(1)>"
    arguments = {
        "query": "normal",
        "note": hostile_value,
        "unsafe": {
            "<img src=x onerror=alert(1)>": "v",
            "line\n## 回合 77": "x",
        },
    }
    with tempfile.TemporaryDirectory() as directory, patch.dict(
        os.environ, {"HOME": directory}, clear=True
    ):
        store = SessionStore(Path(directory) / "sessions")
        thread_id = store.create("参数导出")["id"]
        store.append(thread_id, Entry(type="turn", payload={
            "turnId": "turn-1", "status": "completed", "provider": "openai", "model": "gpt-5.2",
        }))
        store.append(thread_id, Entry(type="item", id="tool-1", payload={
            "kind": "toolCall", "turnId": "turn-1", "toolName": "boss_status",
            "status": "completed", "toolArguments": arguments,
        }))
        for include in (False, True):
            document = export_thread(
                store, thread_id, branch=False, fmt="markdown", include_tool_results=include,
                max_bytes=MIN_EXPORT_BYTES, server_version="0.0.0-check")
            content = document["content"]
            checked += _expect_value(
                ("<img" in content, "\n## 回合 77" in content,
                 content.count("\n## 回合 ") == 1, "参数：" in content,
                 "&lt;img src=x onerror=alert(1)&gt;" in content, 'query="normal"' in content,
                 "\\[已省略\\]（文本 " in content,
                 "\\[已省略\\]（对象（字段：" in content),
                (False, False, True, True, True, True, not include, not include),
                f"真实导出工具参数安全（include={include}）")
    return checked


def _branch_summary_issue_markdown_checks() -> int:
    meta = {
        "view": "branch", "toolResults": "omitted", "threadId": "thread-1", "title": "会话标题",
        "exportedAt": "2026-01-01T00:00:00Z", "serverVersion": "0.0.0-check",
        "protocolVersion": "0.2.0", "turnCount": 0,
        "usage": {"source": "provider", "totals": {"requests": 0},
                  "summaryTasks": {"requests": 0}, "summaryJobs": [], "summaryJobCount": 0},
        "branchSummaryIssueCount": 2,
        "branchSummaryIssues": [
            {"entryId": "first", "reason": "https://x.test/"},
            {"entryId": "<img src=x onerror=alert(1)>", "reason": "second"},
        ],
    }
    rendered = _render_markdown(
        meta, [], {"secrets": 0, "environment": 0, "paths": 0, "personalInfo": 0},
        0, 4096, {"totalItems": 0, "items": []})
    return _expect_value(
        "（https://x.test/）； `<img src=x onerror=alert(1)>`（second）" in rendered,
        True, "分支摘要问题列表保持自动链接与行内代码边界")


def _label_checks() -> int:
    # 标签降级：已知取值写固定文案，未知字符串与非字符串一律「状态不明」。
    checked = 0
    for value, expected in (("completed", "已完成"), ("interrupted", "已中断"),
                            ("blocked", "已阻断"), ("error", "出错"),
                            ("running", "进行中（导出时尚未结束）")):
        checked += _expect_value(_turn_status_label(value), expected, f"回合状态 {value}")
    for value in ("mystery", None, 42):
        checked += _expect_value(_turn_status_label(value), "状态不明", f"未知回合状态 {value!r}")
    checked += _expect_value(_approval_label(None), "等待审批", "审批等待")
    for value, expected in (("approve", "用户批准"), ("deny", "用户拒绝"),
                            ("expired", "审批已失效"), ("cancelled", "审批已取消"),
                            ("unavailable", "审批通道不可用")):
        checked += _expect_value(_approval_label(value), expected, f"审批结论 {value}")
    for value in ("unknown", 0, ["approve"]):
        checked += _expect_value(_approval_label(value), "状态不明", f"未知审批结论 {value!r}")
    # 用量行：缺省与零请求同一句式；已上报、未上报与无可验证分支按固定顺序拼接。
    checked += _expect_value(_usage_line(None), "无模型请求记录", "用量缺省")
    empty = {"requests": 0, "verifiedRequests": 0, "promptTokens": 0, "outputTokens": 0,
             "unverifiedRequests": 0, "unverifiedReasons": {}}
    checked += _expect_value(_usage_line(empty), "无模型请求记录", "零请求用量")
    verified = {"requests": 1002, "verifiedRequests": 1, "promptTokens": 1500,
                "outputTokens": 200, "unverifiedRequests": 0, "unverifiedReasons": {}}
    checked += _expect_value(_usage_line(verified),
                             "模型请求 1,002 次；输入 1,500 / 输出 200 token", "已验证用量行")
    unreported = {"requests": 1003, "verifiedRequests": 1, "promptTokens": 10, "outputTokens": 5,
                  "unverifiedRequests": 1002, "unreportedRequests": 1002, "unverifiedReasons": {}}
    checked += _expect_value(
        _usage_line(unreported),
        "模型请求 1,003 次；输入 10 / 输出 5 token；provider 未上报用量 1,002 次（不按 0 计）",
        "未上报用量行")
    unverified = {"requests": 1, "verifiedRequests": 0, "promptTokens": 0, "outputTokens": 0,
                  "unverifiedRequests": 0, "unverifiedReasons": {}}
    checked += _expect_value(_usage_line(unverified),
                             "模型请求 1 次；无可验证的 provider 用量", "无可验证用量行")
    # 默认文件名：只含固定前缀、会话 id、视图与扩展名。
    checked += _expect_value(_suggested_file_name("abc", "full", "md"),
                             "boss-harness-session-abc-full.md", "导出文件名")
    checked += _expect_value(_suggested_file_name("id-9", "branch", "html"),
                             "boss-harness-session-id-9-branch.html", "分支导出文件名")
    # 自动压缩事实：开关、阈值、保留量合成一行，线路与 effort 单独一行。
    for policy, expected in (
        ({}, []),
        ({"enabled": True}, ["自动压缩：开启"]),
        ({"enabled": False, "triggerPercent": 80, "keepRecentTokens": 1000},
         ["自动压缩：关闭 · 阈值 80% · 保留最近 1,000 token"]),
        ({"enabled": True, "keepRecentTokens": 12000},
         ["自动压缩：开启 · 保留最近 12,000 token"]),
        ({"provider": "anthropic", "model": "claude", "effort": "high"},
         ["摘要线路：anthropic / claude · high"]),
        ({"model": "m"}, ["摘要线路：— / m"]),
        ({"enabled": True, "provider": "openai"},
         ["自动压缩：开启", "摘要线路：openai / —"]),
    ):
        checked += _expect_value(_compaction_facts(policy), expected, f"压缩事实 {policy}")
    return checked


def _queue_budget_checks() -> int:
    checked = 0
    version = "0.0.0-check"
    skill = "技能" * 93 + "x"
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        empty_id = store.create("空队列")["id"]
        empty = export_thread(
            store, empty_id, branch=False, fmt="markdown", include_tool_results=False,
            max_bytes=MIN_EXPORT_BYTES, server_version=version)
        checked += _expect_value(
            (empty["truncated"], "## 消息队列" not in empty["content"],
             empty["bytes"] <= MIN_EXPORT_BYTES),
            (False, True, True), "空队列 Markdown")
        budget_id = store.create("队列预算")["id"]
        for index in range(20):
            store.append(budget_id, Entry(
                type="queue",
                payload={"id": f"queue-{index:02d}", "status": "paused",
                         "kind": "followUp", "input": f"第 {index} 条输入",
                         "skillIds": [f"{skill}{skill_index}" for skill_index in range(10)]}))
        budget = export_thread(
            store, budget_id, branch=False, fmt="markdown", include_tool_results=False,
            max_bytes=MIN_EXPORT_BYTES, server_version=version)
        content = budget["content"]
        checked += _expect_value(
            (budget["truncated"], budget["bytes"] <= MIN_EXPORT_BYTES,
             0 < content.count("### 队列项") < 20,
             "共 20 个未形成回合的队列项" in content,
             "受导出上限限制仅列出" in content,
             "消息队列超出导出上限" in content),
            (True, True, True, True, True, True), "20 项 paused 队列 Markdown 预算")
    return checked


def check_export_markdown() -> int:
    export = _read(EXPORT)
    checked = 0
    checked += _expect(EXPORT_FRAGMENTS, export, EXPORT)
    checked += _expect(LABEL_FRAGMENTS, export, EXPORT)
    # 辅助函数：先归一代码文本，再为正文转义行内定界符，最后按最长反引号计算围栏长度。
    checked += _ordered(
        (
            "def _code_text(value: Any) -> str:",
            'return str(value).replace("`", "\'").replace("\\r", " ").replace("\\n", " ")',
            "_INLINE_ESCAPES = str.maketrans({",
            r'    "&": "&amp;",',
            r'    "<": "&lt;",',
            r'    ">": "&gt;",',
            r'    "|": "\\|",',
            r'_SINGLE_LINE_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")',
            "def _inline_text(value: Any) -> str:",
            'return _single_line_text(value).translate(_INLINE_ESCAPES)',
            "def _single_line_text(value: Any) -> str:",
            'return _SINGLE_LINE_CONTROLS.sub(" ", _code_text(value))',
            "def _inline_code(value: Any) -> str:",
            'return "`" + _single_line_text(value) + "`"',
            "def _fence(text: str, language: str = \"text\") -> str:",
            'longest = max((len(run) for run in re.findall(r"`+|~+", text)), default=0)',
            'marker = "`" * max(3, longest + 1)',
            'return f"{marker}{language}\\n{text}\\n{marker}"',
        ),
        export,
        EXPORT,
    )
    # 用户输入与模型输出：正文围栏之前先写小标题，附件元数据逐项中和。
    checked += _ordered(
        (
            'if kind == "userInput":',
            'title = "### 用户输入" + ("（来自消息队列）" if unit["queued"] else "")',
            'parts = [title, "", _fence(unit["text"] or "（空）")]',
            '_inline_text(a[\'mediaType\'] or \'未知类型\')',
            'if kind == "modelOutput":',
            '_inline_text(unit[\'status\'])',
            '_fence(unit["text"] or "（无文本）")]',
            'if kind == "harnessNotice":',
            'return "\\n".join(["### Harness 失败或阻断提示（非模型输出，不会进入后续模型上下文）", "",',
            '_fence(unit["text"] or "（无文本）")])',
        ),
        export,
        EXPORT,
    )
    # 工具结果：明文只在 included 分支进入围栏，其余分支只写中和后的事实。
    checked += _ordered(
        (
            'elif result["included"]:',
            'lines.append("- 结果明文（平台事实；含候选人个人信息，请勿外传）：")',
            'lines.append(_fence(result["text"], "json"))',
            'lines.append("- 结果（仅结构与状态，明文已省略）：" + _inline_text("；".join(facts)))',
        ),
        export,
        EXPORT,
    )
    # 摘要正文：生成时间与来源中和后才写围栏。
    checked += _ordered(
        (
            'if kind in {"branchSummary", "compactionSummary"}:',
            "_inline_text(unit.get('createdAt') or '—')",
            '_fence(unit["text"] or "（空）")])',
        ),
        export,
        EXPORT,
    )
    # 队列：标题、事实、输入依次写入，事实在 code 模式下自行中和。
    checked += _ordered(
        (
            "def _render_queue_markdown(queue: dict) -> str:",
            'limit = "受导出上限限制仅列出" if queue.get("budgetTruncated") else "最多列出"',
            'parts += [f"- 共 {queue[\'totalItems\']:,} 个未形成回合的队列项，{limit} {len(items):,} 个（暂停项优先）。", ""]',
            'parts += [f"### {_queue_heading(item)}", ""]',
            "facts = _queue_facts(item, code=True)",
            'parts += ["- " + "； ".join(facts), ""]',
            'parts += [_fence(item["input"] or "（空）"), ""]',
            'footer.append(f"\\n**已截断**：消息队列超出导出上限 {max_bytes:,} 字节，仅列出 "',
        ),
        export,
        EXPORT,
    )
    # 反向断言：围栏不得退回固定三个反引号/波浪线，正文不得再经单行中和，
    # 行内代码不得改用会插入反斜杠的正文转义。
    for forbidden in ('marker = "```"', 'marker = "~~~"', 'return "```" +', "_inline_text(_fence",
                      '_inline_text(unit["text"]', 'return "`" + _inline_text(value) + "`"',
                      "## 回合 {unit['index']} ·", "startswith(OMITTED)"):
        if forbidden in export:
            raise ValueError(f"{EXPORT} 的 Markdown 渲染不得包含 {forbidden}")
    return checked + 1 + _behavior_checks() + _queue_budget_checks()


def main() -> int:
    try:
        checked = check_export_markdown()
    except ValueError as error:
        print(f"导出 Markdown 定界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"导出 Markdown 定界一致：{checked} 项中和入口、围栏算法、队列事实、导出标签与纯函数行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
