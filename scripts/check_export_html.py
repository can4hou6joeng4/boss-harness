#!/usr/bin/env python3
"""核对会话导出 HTML 的转义与页面约束。

导出的 HTML 会让用户直接在浏览器里打开，会话标题、正文、工具参数与结果都来自模型
或招聘平台，必须全部经 `html.escape(..., quote=True)` 进入页面；页面只允许内联样式，
不得含脚本、事件属性、外链或帧。这里固定每个用户字段的转义入口与文档头约束，并直接
调用 `_h` 与 `_render_html` 核对转义结果和页面结构，避免后续改动把未转义文本拼进页面。
"""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXPORT = "harness/src/boss_harness/session_export.py"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.session import Entry, SessionStore  # noqa: E402
from boss_harness.session_export import (  # noqa: E402
    MIN_EXPORT_BYTES,
    _h,
    _render_html,
    export_thread,
)

EXPORT_FRAGMENTS = (
    "from html import escape",
    "def _h(value: Any) -> str:\n    return escape(str(value), quote=True)",
    "_h(meta['threadId'])",
    "_h(meta['title'])",
    "_h(meta['exportedAt'])",
    "_h(meta['serverVersion'])",
    "_h(meta['protocolVersion'])",
    "；回合 {meta['turnCount']:,} 个",
    '<h2>回合 {unit["index"]:,} ·',
    "_h(usage['source'])",
    "_h(_tokens(usage['totals']))",
    "_h(_tokens(usage['summaryTasks']))",
    "_h(_code_text('；'.join(_summary_job_facts(job))))",
    'extra.append(f"摘要任务 {_code_text(unit[\'summaryJobId\'])}")',
    "_h(issue['entryId'])",
    "_h(issue['reason'])",
    '_h(unit["turnId"])',
    "_h(status)",
    '_h(unit["usageLabel"])',
    '_h(unit["text"] or "（空）")',
    '_h(unit["text"] or "（无文本）")',
    'if kind == "harnessNotice":',
    '<div class="entry harness"><h3>Harness 失败或阻断提示（非模型输出，不会进入后续模型上下文）</h3>',
    '<pre>{_h(unit["text"] or "（无文本）")}</pre></div>',
    'if kind == "modelAttempt":',
    'class="entry harness model-attempt"><h3>模型尝试 {_h(number)} · {_h(label)}',
    '（Harness 审计投影，非模型输出）</h3>',
    "items.append(f\"模型：{_h(unit.get('provider') or '—')} / {_h(unit.get('model') or '—')}\")",
    'items.append("已观测输出：" + ("是" if unit["outputObserved"] else "否"))',
    "items.append(f\"停止原因：<code>{_h(unit['stopReason'])}</code>\")",
    "items.append(f\"耗时：{_h(_duration_text(unit['durationMs']))}（{unit['durationMs']} 毫秒）\")",
    "items.append(f\"助手条目：<code>{_h(unit['assistantItemId'])}</code>\")",
    "items.append(f\"全局事件：<code>{_h(unit['eventId'])}</code>\")",
    "items.append(f\"请求指纹：<code>{_h(unit['requestFingerprint'])}</code>\")",
    "items.append(f\"错误：{_h(unit['errorMessage'])}\")",
    'items.append("用量：" + _h("；".join(usage)))',
    ".entry.harness h3 { color: #b91c1c; }",
    ".entry.model-attempt h3 { color: #475569; }",
    "「Harness 提示 / 模型尝试审计」为内核生成的失败、阻断说明或模型尝试审计投影，不是模型输出；",
    '模型推理内容 {unit["thinkingCharacters"]:,} 字符，未导出。',
    '_h(a["mediaType"] or "未知类型")',
    '_h(a["bytes"] if a["bytes"] is not None else "?")',
    '_h(unit["toolName"])',
    '_h(execution["label"])',
    '_h(execution["state"])',
    '_h(unit["status"])',
    "_h(decision)",
    '_h(approval["decidedAt"])',
    '_h(approval["deadline"])',
    '_h(unit["errorCode"])',
    '_h(unit["recoveryAction"])',
    "_h(key)}={_h(value)",
    "\"；\".join(f\"{_h(key)}={_h(value)}\" for key, value in unit[\"source\"].items())",
    "_h(json.dumps(value, ensure_ascii=False))",
    '_h(result["text"])',
    '_h("；".join(_result_facts(result)))',
    '_h(unit["label"])',
    '_h(unit.get("createdAt") or "—")',
    "_h(extra_text)",
    '_h(item["queueId"])',
    "_h(kind)",
    "_h(fact)",
    '_h(item["input"] or "（空）")',
    'http-equiv="Content-Security-Policy"',
    '<meta name="referrer" content="no-referrer">',
    "<meta charset=\"utf-8\">",
    '<meta name="viewport" content="width=device-width, initial-scale=1">',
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
            f"导出 HTML 行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _meta(**overrides) -> dict:
    meta = {
        "view": "current",
        "usage": {
            "source": "provider",
            "totals": {"requests": 0},
            "summaryTasks": {"requests": 0},
            "summaryJobs": [],
            "summaryJobCount": 0,
        },
        "toolResults": "omitted",
        "threadId": "thread-1",
        "title": "会话标题",
        "exportedAt": "2026-11-22T00:00:00Z",
        "serverVersion": "0.2.0rc494",
        "protocolVersion": "0.2.0",
        "turnCount": 0,
    }
    meta.update(overrides)
    return meta


def _render(meta: dict | None = None, units=(), counts: dict | None = None,
            total_units: int = 0, max_bytes: int = 1024, queue: dict | None = None) -> str:
    return _render_html(
        meta or _meta(),
        list(units),
        counts or {"secrets": 0, "environment": 0, "paths": 0, "personalInfo": 0},
        total_units,
        max_bytes,
        queue or {"totalItems": 0, "items": []},
    )


def _behavior_checks() -> int:
    checked = _expect_value(
        _h('<a href="x">&\''), "&lt;a href=&quot;x&quot;&gt;&amp;&#x27;", "特殊字符转义")
    checked += _expect_value(_h(None), "None", "空值转义")
    checked += _expect_value(_h(5), "5", "数值转义")
    checked += _expect_value(_h("plain"), "plain", "安全文本")

    page = _render()
    checked += _expect_value(page.startswith("<!doctype html>"), True, "文档开头")
    checked += _expect_value("default-src 'none'" in page, True, "内容安全策略")
    checked += _expect_value(
        '<meta name="referrer" content="no-referrer">' in page, True, "来源策略")
    checked += _expect_value(page.endswith("</footer></body></html>\n"), True, "页脚闭合")
    checked += _expect_value(("<main>" in page, "</main>" in page), (True, True), "主体结构")

    hostile = _render(_meta(threadId="<script>alert(1)</script>",
                            title='"><img src=x onerror=1>'))
    checked += _expect_value("<script" in hostile, False, "脚本未注入")
    checked += _expect_value("<img" in hostile, False, "图片未注入")
    checked += _expect_value(
        "&lt;script&gt;alert(1)&lt;/script&gt;" in hostile, True, "会话 id 已转义")
    checked += _expect_value(
        "&quot;&gt;&lt;img src=x onerror=1&gt;" in hostile, True, "标题已转义")

    omitted = _render()
    checked += _expect_value("工具结果只保留结构与执行状态" in omitted, True, "省略提示")
    checked += _expect_value("未再做个人信息打码" in omitted, False, "省略不声明明文")
    included = _render(_meta(toolResults="included"))
    checked += _expect_value("未再做个人信息打码" in included, True, "明文提示")

    checked += _expect_value("视图：当前分支" in omitted, True, "当前分支视图")
    checked += _expect_value(
        "完整日志（含已切离分支）" in _render(_meta(view="log")), True, "日志视图")

    counted = _render(counts={"secrets": 1000, "environment": 2001, "paths": 3002, "personalInfo": 4003})
    checked += _expect_value(
        "凭据 / 令牌 1,000 处，环境变量 2,001 处，本机路径 3,002 处，个人信息 4,003 处" in counted,
        True, "脱敏统计")
    truncated = _render(total_units=2002)
    checked += _expect_value(
        ("已截断" in truncated, "仅包含前 0 / 2,002 个条目" in truncated,
         "超出导出上限 1,024 字节" in truncated),
        (True, True, True), "截断提示")
    checked += _expect_value(
        "另有 3,000 个条目无法归属到任何回合" in _render(_meta(orphanEntries=3000)),
        True, "孤立条目提示")
    checked += _expect_value("标题：—" in _render(_meta(title="")), True, "空标题回退")
    harness = _render(units=[
        ("turn-1", {"kind": "harnessNotice", "origin": "harness", "itemId": "notice-1",
                    "status": "failed", "text": '<b>模型调用失败</b>&"'}),
    ], total_units=1)
    checked += _expect_value('class="entry harness"' in harness, True, "Harness 提示样式")
    checked += _expect_value(
        "Harness 失败或阻断提示（非模型输出，不会进入后续模型上下文）" in harness,
        True, "Harness 提示标题")
    checked += _expect_value(
        "&lt;b&gt;模型调用失败&lt;/b&gt;&amp;&quot;" in harness, True, "Harness 提示转义")
    checked += _expect_value(
        "模型输出（模型判断，未经平台核实）" in harness, False, "Harness 提示不标模型输出")
    checked += _expect_value(
        "「Harness 提示 / 模型尝试审计」为内核生成的失败、阻断说明或模型尝试审计投影，不是模型输出；" in harness,
        True, "来源说明")
    empty_harness = _render(units=[
        ("turn-1", {"kind": "harnessNotice", "origin": "harness", "itemId": "notice-2",
                    "status": "failed", "text": ""}),
    ], total_units=1)
    checked += _expect_value(
        "<pre>（无文本）</pre>" in empty_harness, True, "Harness 提示空正文回退")

    attempt_page = _render(units=[
        ("turn-1", {
            "kind": "modelAttempt", "origin": "harness", "entryId": "attempt-1", "attempt": 2,
            "result": "error", "provider": "<p>", "model": "a&b", "stopReason": "error",
            "outputObserved": True, "durationMs": 1500, "requestFingerprint": "a" * 64,
            "assistantItemId": "item-1", "eventId": "event-2",
            "errorMessage": "<script>alert(1)</script> & 'q'",
            "usage": {"input": 1234, "output": 56, "cache_read": 0, "cache_write": 2},
        }),
        ("turn-1", {
            "kind": "modelAttempt", "origin": "harness", "entryId": "attempt-2", "attempt": None,
            "result": "unknown", "provider": None, "model": None, "stopReason": None,
            "outputObserved": False, "durationMs": None, "requestFingerprint": None,
            "assistantItemId": None, "eventId": None, "errorMessage": None, "usage": None,
        }),
    ], total_units=2)
    checked += _expect_value(
        '<div class="entry harness model-attempt"><h3>模型尝试 2 · 错误（Harness 审计投影，非模型输出）</h3><ul>'
        in attempt_page, True, "模型尝试样式与标题")
    checked += _expect_value(
        "<li>模型：&lt;p&gt; / a&amp;b</li><li>已观测输出：是</li>"
        "<li>停止原因：<code>error</code></li><li>耗时：2 秒（1500 毫秒）</li>"
        "<li>助手条目：<code>item-1</code></li><li>全局事件：<code>event-2</code></li>"
        "<li>请求指纹：<code>" + "a" * 64 + "</code></li>"
        "<li>错误：&lt;script&gt;alert(1)&lt;/script&gt; &amp; &#x27;q&#x27;</li>"
        "<li>用量：输入 1,234 token；输出 56 token；缓存读取 0 token；缓存写入 2 token</li>"
        in attempt_page, True, "模型尝试字段转义")
    checked += _expect_value(
        "<script" in attempt_page, False, "模型尝试不注入脚本")
    checked += _expect_value(
        "<h3>模型尝试 ? · 状态不明（Harness 审计投影，非模型输出）</h3><ul>"
        "<li>已观测输出：否</li></ul>" in attempt_page, True, "模型尝试缺省降级")
    checked += _expect_value(
        ".entry.model-attempt h3 { color: #475569; }" in attempt_page, True, "模型尝试样式")

    def turn(index: int) -> tuple[str, dict]:
        turn_id = f"turn-{index}"
        return turn_id, {
            "kind": "turn", "index": index, "turnId": turn_id, "status": "completed",
            "startedAt": "2026-01-01T00:00:00Z", "completedAt": "2026-01-01T00:00:01Z",
            "provider": None, "model": None, "onCurrentBranch": True, "failureCode": None,
            "compactionPolicy": {}, "skillIds": [], "usageLabel": "无模型请求记录",
        }

    turn_units = [turn(999), turn(1001)]
    turn_page = _render(_meta(turnCount=1001), units=turn_units, total_units=len(turn_units))
    checked += _expect_value(
        '<h2>回合 999 · <code>turn-999</code> <span class="badge">已完成</span></h2>' in turn_page,
        True, "三位回合标题")
    checked += _expect_value(
        '<h2>回合 1,001 · <code>turn-1001</code> <span class="badge">已完成</span></h2>' in turn_page,
        True, "四位回合标题")
    checked += _expect_value(
        "<h2>回合 1001 ·" in turn_page, False, "四位回合标题不再裸写")
    hostile = '<img src=x onerror=alert(1)>[x](https://e.test)`id`'
    compaction_turn = turn(1)[1]
    compaction_turn["compactionPolicy"] = {
        "enabled": True, "provider": "openai", "model": hostile, "effort": "high",
    }
    compaction_page = _render(units=[("turn-1", compaction_turn)], total_units=1)
    expected_compaction = (
        "摘要线路：openai / &lt;img src=x onerror=alert(1)&gt;[x](https://e.test)`id` · high")
    checked += _expect_value(
        expected_compaction in compaction_page, True, "自动压缩模型标识只转义一次")
    checked += _expect_value(
        ("<img src=x" in compaction_page, "&amp;lt;" in compaction_page),
        (False, False), "自动压缩模型标识无裸标签或二次转义")
    queue = {
        "totalItems": 1,
        "items": [{
            "queueId": "queue-1", "kind": "followUp", "status": "paused",
            "inputPersisted": None, "failureCode": None, "pausedReason": None,
            "deduplicated": False, "skillIds": [], "skillCount": 0,
            "autoCompaction": {"provider": "openai", "model": hostile},
            "input": "queued body",
        }],
    }
    queue_page = _render(queue=queue)
    checked += _expect_value(
        "<li>摘要线路：openai / &lt;img src=x onerror=alert(1)&gt;"
        "[x](https://e.test)`id`</li>" in queue_page,
        True, "队列自动压缩事实只转义一次")
    checked += _expect_value(
        ("<img src=x" in queue_page, "&amp;lt;" in queue_page),
        (False, False), "队列自动压缩事实无裸标签或二次转义")
    return checked


def _queue_budget_checks() -> int:
    checked = 0
    version = "0.0.0-check"
    skill = "技能" * 93 + "x"
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        empty_id = store.create("空队列")["id"]
        empty = export_thread(
            store, empty_id, branch=False, fmt="html", include_tool_results=False,
            max_bytes=MIN_EXPORT_BYTES, server_version=version)
        checked += _expect_value(
            (empty["truncated"], '<section class="queue">' not in empty["content"],
             empty["content"].endswith("</footer></body></html>\n")),
            (False, True, True), "空队列 HTML")
        budget_id = store.create("队列预算")["id"]
        for index in range(20):
            store.append(budget_id, Entry(
                type="queue",
                payload={"id": f"queue-{index:02d}", "status": "paused",
                         "kind": "followUp", "input": f"第 {index} 条输入",
                         "skillIds": [f"{skill}{skill_index}" for skill_index in range(10)]}))
        budget = export_thread(
            store, budget_id, branch=False, fmt="html", include_tool_results=False,
            max_bytes=MIN_EXPORT_BYTES, server_version=version)
        content = budget["content"]
        checked += _expect_value(
            (budget["truncated"], budget["bytes"] <= MIN_EXPORT_BYTES,
             0 < content.count('<div class="entry queue">') < 20,
             "共 20 个未形成回合的队列项" in content,
             "受导出上限限制仅列出" in content,
             "消息队列超出导出上限" in content,
             content.endswith("</footer></body></html>\n")),
            (True, True, True, True, True, True, True), "20 项 paused 队列 HTML 预算")
    return checked


def check_export_html() -> int:
    export = _read(EXPORT)
    checked = 0
    checked += _expect(EXPORT_FRAGMENTS, export, EXPORT)
    # 文档头：doctype → CSP → referrer → 标题，页脚闭合完整。
    checked += _ordered(
        (
            "'<!doctype html>'",
            '<meta http-equiv="Content-Security-Policy"',
            '<meta name="referrer" content="no-referrer">',
            "<title>BOSS Harness 会话导出</title>",
            "</footer></body></html>",
        ),
        export,
        EXPORT,
    )
    # 结果明文：只在 included 分支内转义后写入 pre。
    checked += _ordered(
        (
            "elif result[\"included\"]:\n            parts.append(f'<li>结果明文（平台事实；含个人信息，请勿外传）：</li></ul>'",
            '_h(result["text"])',
            'return "".join(parts) + "</div>"',
        ),
        export,
        EXPORT,
    )
    # 队列：id、事实与完整输入都经 _h 后写入。
    checked += _ordered(
        (
            "def _render_queue_html(queue: dict) -> str:",
            'parts.append(f"<p>共 {queue[\'totalItems\']:,} 个未形成回合的队列项，{limit} {len(items):,} 个（暂停项优先）。</p>")',
            '_h(item["queueId"])',
            "_h(fact)",
            '_h(item["input"] or "（空）")',
            'parts.append(f"<p><strong>已截断</strong>：消息队列超出导出上限 {max_bytes:,} 字节，仅列出 "',
        ),
        export,
        EXPORT,
    )
    # 反向断言：页面不得含脚本、事件属性、帧或外链资源。
    for forbidden in ("<script", "<iframe", "<object", "<embed", "onclick=", "onerror=", "javascript:", "src=", "href="):
        if forbidden in export:
            raise ValueError(f"{EXPORT} 的导出 HTML 不得包含 {forbidden}")
    if '<h2>回合 {unit["index"]} ·' in export:
        raise ValueError(f"{EXPORT} 的回合标题必须使用千分位")
    return checked + 1 + _behavior_checks() + _queue_budget_checks()


def main() -> int:
    try:
        checked = check_export_html()
    except ValueError as error:
        print(f"导出 HTML 转义核对失败，{error}", file=sys.stderr)
        return 2
    print(f"导出 HTML 转义一致：{checked} 项字段、文档头、页面防护与渲染行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
