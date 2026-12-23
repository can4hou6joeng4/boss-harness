#!/usr/bin/env python3
"""核对会话导出的默认脱敏、请求边界与脱敏行为。

静态扫描固定导出格式、字节上限、请求字段白名单、脱敏标记与管线顺序；行为对照直接
构造 Redactor 并调用敏感信息 / 个人信息 / 文本接口，核对凭据、环境变量、路径与候选人
信息的替换结果、计数以及路径延续、短文本与状态文本的边界。端到端对照再用临时
SessionStore 调用 export_thread，核对三种格式的投影、文件名、预算截断、脱敏接线、
参数拒绝与只读约束。任一放宽都可能让本机数据进入导出文件。不访问网络、模型或招聘平台。
"""

from __future__ import annotations

import ast
from html import unescape
import json
import os
from pathlib import Path
import random
import re
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
EXPORT_MODULE = "harness/src/boss_harness/session_export.py"
APPLICATION_MODULE = "harness/src/boss_harness/application.py"
SECURITY_MODULE = "apps/desktop/src/main/security.ts"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
IDENTIFIER_PERSONAL_METHODS = (
    "_job_identifier", "_identifier", "_status", "_skill_ids", "_scrub_usage", "_tool", "queue",
)
PERSISTED_TOOL_PERSONAL_FIELDS = (
    'status["state"] = self._identifier(status["state"], 40)',
    'decided_at = self._identifier(approval.get("decidedAt"), 64)',
    'error_code = (self.redactor.personal(self.redactor.sensitive(error.get("code")))',
    '"code": error_code,',
)
PERSISTED_QUEUE_PERSONAL_FIELDS = (
    'failure_code = (self.redactor.personal(self.redactor.sensitive(failure))',
    '"queueId": self._identifier(queue_id, 120),',
    '"failureCode": failure_code,',
)
MODEL_ATTEMPT_PAYLOAD_KEYS = frozenset({
    "attempt", "result", "stopReason", "durationMs", "requestFingerprint", "usage",
    "provider", "model", "outputObserved", "assistantItemId", "eventId", "errorMessage",
})
MODEL_ATTEMPT_USAGE_KEYS = frozenset({"input", "output", "cache_read", "cache_write", "reasoning"})

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.session import Entry, SessionStore  # noqa: E402
from boss_harness.session_export import (  # noqa: E402
    DEFAULT_EXPORT_BYTES,
    ENV_MARK,
    EXPORT_SCHEMA,
    MAX_EXPORT_BYTES,
    MAX_PII_VALUES,
    MAX_TEXT_CHARS,
    MIN_EXPORT_BYTES,
    PATH_MARK,
    PII_MARK,
    SECRET_MARK,
    Redactor,
    _Exporter,
    _continues_path,
    _harness_notice,
    _known_paths,
    _known_secrets,
    _last_path_segment,
    _normalize_key,
    _path_end,
    _short_text,
    _status_text,
    _bounded_queue,
    _wire_bytes,
    export_thread,
)
DESKTOP_EXPORT = re.compile(r"const EXPORT_MAX_BYTES = (\d+(?:\s*\*\s*\d+)*);")
DESKTOP_EXPORT_CHECK = 'Buffer.byteLength(value.content, "utf8") > EXPORT_MAX_BYTES'
EXPECTED_FORMATS = ("markdown", "json", "html")
REQUEST_BOUNDARY = (
    'if not set(params) <= {"threadId", "view", "format", "includeToolResults", "maxBytes"}:'
)
DEFAULT_REDACTION = 'include_tool_results=params.get("includeToolResults", False)'
REDACTION_FRAGMENTS = (
    "from boss_harness.models.secret import redact_secrets",
    'SECRET_MARK = "[已脱敏:凭据]"',
    'ENV_MARK = "[已脱敏:环境变量]"',
    'PATH_MARK = "[已脱敏:本机路径]"',
    'PII_MARK = "[已打码:候选人信息]"',
    "redact_secrets(",
    # 结构性不变量：单元、元数据与队列在渲染前统一再脱敏一次。
    "return [(turn_id, self._scrub_json(unit, personal=False)) for turn_id, unit in units]",
    # 摘要任务标识与用量明细中的任务/回合标识同样打码个人信息，与 entryId 等一致。
    "return self.redactor.personal(self.redactor.sensitive(identifier))",
    "out[key] = self.redactor.personal(self.redactor.sensitive(value))[:128]",
)
PATH_SEGMENT_FRAGMENTS = (
    # 末段提取同时剥离两种分隔符，否则 Windows 路径的尾分隔符会把末段判为空。
    r'return re.split(r"[/\\]", value.rstrip("/\\"))[-1]',
)
WIRE_BYTES_FRAGMENTS = (
    # 预算按转义后的传输拼写计字节；孤立代理项先降级，不能抛 UnicodeEncodeError。
    'return len(json.dumps(wire_text(text), ensure_ascii=False).encode("utf-8"))',
)
EXPORT_THREAD_FRAGMENTS = (
    # 入口参数：格式、布尔与上限按固定文案拒绝，布尔不得当作整数接受。
    'if fmt not in EXPORT_FORMATS:\n        raise ValueError("format 必须是 markdown、json 或 html")',
    'if type(include_tool_results) is not bool:\n        raise ValueError("includeToolResults 必须是布尔值")',
    "if type(max_bytes) is not int or not MIN_EXPORT_BYTES <= max_bytes <= MAX_EXPORT_BYTES:",
    # 已知凭据与路径必须在构造脱敏器时归一化后接入，不能空着传给渲染。
    "redactor = Redactor(secrets=_known_secrets(secrets), paths=_known_paths(paths))",
    # 预算按传输拼写同时收窄回合与队列，导出的回合数只统计保留的单位。
    "def queue_at(limit: int) -> dict:",
    "return _bounded_queue(queue, limit)",
    "def render_meta(meta_value: dict, unit_count: int, queue_count: int) -> str:",
    "def size(unit_count: int, queue_count: int) -> int:",
    "queue_total = len(queue[\"items\"])",
    "keep, keep_queue = len(units), queue_total",
    "base = size(0, 0)",
    "if base > max_bytes:",
    "if size(keep, keep_queue) > max_bytes:",
    "history_budget = available * history_bytes // (history_bytes + queue_bytes)",
    "keep = largest(lambda count: size(count, keep_queue) <= max_bytes,",
    "content = wire_text(render_meta(meta, keep, keep_queue))",
    "def _bounded_queue(queue: dict, limit: int) -> dict:",
    'bounded = {**queue, "items": selected}',
    'if len(selected) < queue["totalItems"]:',
    '"truncated": True,',
    '"budgetTruncated": len(selected) < len(items)})',
    'exported_turns = sum(1 for _, unit in units[:keep] if unit["kind"] == "turn")',
    # 返回值：截断标注、字节数按 UTF-8、视图与文件名同源。
    '"truncated": keep < len(units) or queue_view.get("budgetTruncated", False),',
    '"turnCount": len(exporter.turns), "exportedTurnCount": exported_turns,',
    '"content": content, "bytes": len(content.encode("utf-8")), "maxBytes": max_bytes,',
    '"suggestedFileName": _suggested_file_name(thread_id, meta["view"], extension),',
    '"createdAt": self._identifier(self.thread.get("createdAt"), 64), "view": "branch" if self.branch else "log",',
)
FORBIDDEN_WRITES = (
    "write_text(",
    "write_bytes(",
    "open(",
    "os.replace(",
    "unlink(",
    "mkdir(",
)
SENSITIVE_PIPELINE = (
    "self.secrets = sorted({value for value in secrets if isinstance(value, str) and len(value) >= 6}",
    "self.paths = sorted({value.rstrip(\"/\\\\\") for value in paths",
    'self.counts = {"secrets": 0, "environment": 0, "paths": 0, "personalInfo": 0}',
    "if depth > 32 or len(self.pii_values) >= MAX_PII_VALUES:",
    "if _normalize_key(key) in _PII_KEYS:",
    "if 2 <= len(text) <= 4_000 and text not in self.pii_values:",
    "self.pii_values.sort(key=len, reverse=True)",
    "self.counts[counter] += count",
    'self.counts["paths"] += count',
    "if value in text:",
    'self.counts["secrets"] += text.count(value)',
    "text = text.replace(value, SECRET_MARK)",
    "scrubbed = redact_secrets(text, extra=tuple(self.secrets))",
    'scrubbed.count("<redacted>")',
    'scrubbed.replace("<redacted>", SECRET_MARK)',
    "text = self._sub(_TOKEN_PATTERNS[0], SECRET_MARK, text, \"secrets\")",
    "text = self._sub(_TOKEN_PATTERNS[1],",
    "text = self._sub(_TOKEN_PATTERNS[2],",
    "text = self._sub(_KEY_PATTERN, SECRET_MARK, text, \"secrets\")",
    "text = self._sub(_URL_USERINFO,",
    "text = self._redact_environment(text)",
    "def _redact_env_value(text: str, start: int, line_end: int) -> tuple[int, bool]:",
    "if _marker_tail_is_safe(tail):",
    "return _paragraph_end(text, start) - start, True",
    'self.counts["environment"] += count',
    'text = self._redact_path_marker_tails(text)',
    "for pattern in self.path_patterns:",
    "text = self._sub_paths(_ABSOLUTE_PATH, text)",
    "text = self._sub_paths(_SINGLE_SEGMENT_PATH, text)",
    "return self._sub(_TOKEN_PATTERNS[3], SECRET_MARK, text, \"secrets\")",
    "for value in self.pii_values:",
    'self.counts["personalInfo"] += text.count(value)',
    "text = text.replace(value, PII_MARK)",
    "text = self._sub_emails(text)",
    "text = self._sub(_PII_PATTERNS[1], PII_MARK, text, \"personalInfo\")",
    "text = self._sub(_PII_PATTERNS[2], PII_MARK, text, \"personalInfo\")",
    "return self._sub(_PII_PATTERNS[3],",
    "return _clip(self.personal(self.sensitive(value)), limit)",
    "_PII_KEYS = frozenset({",
    "_PII_PATTERNS = (",
    "_EMAIL_RUN = re.compile(r\"[^\\s@]+\")",
    "def _sub_emails(self, text: str) -> str:",
    "local = _EMAIL_RUN.match(text, position)",
    "if end == length or text[end] != \"@\":",
    "match = pattern.match(text, position)",
    "_TOKEN_PATTERNS = (",
    '_SENSITIVE_ENV = re.compile(r"(?i)(key|token|secret|password|passwd|cookie|auth|credential|session)")',
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _module_assignment(tree: ast.Module, name: str) -> ast.AST:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        if any(
            isinstance(target, ast.Name) and target.id == name for target in targets
        ):
            return node.value
    raise ValueError(f"session_export.py 缺少 {name}")


def _int_constant(node: ast.AST, name: str) -> int:
    if isinstance(node, ast.Constant) and type(node.value) is int and node.value > 0:
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return _int_constant(node.left, name) * _int_constant(node.right, name)
    raise ValueError(f"session_export.py 的 {name} 必须是正整数常量表达式")


def _ts_product(literal: str) -> int:
    value = 1
    for part in literal.split("*"):
        value *= int(part.strip())
    return value


TOOL_PROJECTION = (
    '_SAFE_ARGUMENTS = frozenset({"keyword", "query", "page", "city", "salary", "experience", "education", "action"})',
    "MAX_SCRUB_DEPTH = 64",
    'DEPTH_MARK = "[嵌套层级超出显示上限]"',
    'if _depth > MAX_SCRUB_DEPTH:',
    "for key, value in list(arguments.items())[:40]:",
    "name = str(key)",
    "elif key in _SAFE_ARGUMENTS and (isinstance(value, (int, float, bool)) or value is None",
    'out[name] = f"{OMITTED}（{_describe_value(value, self.redactor)}）"',
    'return f"列表 {len(value):,} 项"',
    'return f"文本 {len(value):,} 字符"',
    'return redactor.personal(redactor.sensitive(str(key)))[:40]',
    'shape["fields"] = {name(key): _describe_value(value, redactor) for key, value in list(data.items())[:24]}',
    "scrubbed = self._scrub_json(out, personal=not self.include)",
    "return {name[:64]: value for name, value in scrubbed.items()}",
    "self.redactor.personal(self.redactor.sensitive(str(key))) if personal",
    "else self.redactor.sensitive(str(key))):",
    'redactor.collect_personal(result.get("data"))',
    'redactor.collect_personal(result.get("error"))',
    'redactor.collect_personal(item.get("toolArguments"))',
    'if self.include:',
    'text = json.dumps(self._scrub_json(body, personal=False), ensure_ascii=False, indent=2,',
    'unit["result"] = {"included": True, "text": _clip(text, MAX_RESULT_CHARS)}',
    '"data": _structure(result.get("data"), self.redactor),',
    '"pagination": _pagination(result.get("pagination"), self.redactor),',
    '"hintCount": len(result["hints"]) if isinstance(result.get("hints"), list) else 0,',
    "return _wire_bytes(render_meta(meta, unit_count, queue_count))",
    "if size(keep, keep_queue) > max_bytes:",
    "if fits(middle):",
    'raise ValueError("会话导出头部超出大小上限")',
    'extension = {"markdown": "md", "json": "json", "html": "html"}[fmt]',
)


def _check_tool_projection(tree: ast.Module, source: str) -> int:
    missing = [fragment for fragment in TOOL_PROJECTION if fragment not in source]
    if missing:
        raise ValueError("会话导出工具数据边界缺少：" + "、".join(missing))
    arguments = _method_source(tree, source, "_arguments")
    safe = arguments.find("elif key in _SAFE_ARGUMENTS")
    omitted = arguments.find('out[name] = f"{OMITTED}')
    if safe < 0 or omitted < 0 or safe > omitted:
        raise ValueError("_arguments() 必须先在安全白名单外以省略摘要替代")
    scrub = _method_source(tree, source, "_scrub_json")
    depth = scrub.find("if _depth > MAX_SCRUB_DEPTH:")
    for fragment in ("self.redactor.sensitive(value)", "self.redactor.personal(text) if personal else text"):
        position = scrub.find(fragment)
        if position < 0 or (depth >= 0 and position < depth):
            raise ValueError("_scrub_json() 必须先检查递归上限再脱敏字符串")
    key_personal = scrub.find("self.redactor.personal(self.redactor.sensitive(str(key))) if personal")
    if key_personal < 0 or (depth >= 0 and key_personal < depth):
        raise ValueError("_scrub_json() 必须先检查递归上限再对字典键名脱敏并按需打码个人信息")
    args_scrub = arguments.find("scrubbed = self._scrub_json(out, personal=not self.include)")
    args_clip = arguments.find("return {name[:64]: value for name, value in scrubbed.items()}")
    if args_scrub < 0 or args_clip < 0 or args_scrub > args_clip:
        raise ValueError("_arguments() 必须先完整清理键名再截断到 64 字符")
    tool = _method_source(tree, source, "_tool")
    included = tool.find('unit["result"] = {"included": True')
    structured = tool.find('"data": _structure(result.get("data"), self.redactor),')
    if included < 0 or structured < 0 or included > structured:
        raise ValueError("_tool() 的默认分支必须只导出结构与状态")
    return len(TOOL_PROJECTION) + 5


def _check_identifier_personal(tree: ast.Module, source: str) -> int:
    """标识打码必须在方法体内同时保留，避免片段被挪到别处后检查仍通过。"""
    for method in IDENTIFIER_PERSONAL_METHODS:
        body = _method_source(tree, source, method)
        for fragment in ("self.redactor.sensitive(", "self.redactor.personal("):
            if fragment not in body:
                raise ValueError(f"会话导出的 {method}() 必须同时脱敏并打码个人信息")
    for method, steps in (
        ("_tool", PERSISTED_TOOL_PERSONAL_FIELDS),
        ("queue", PERSISTED_QUEUE_PERSONAL_FIELDS),
    ):
        _ordered_steps(_method_source(tree, source, method), steps, f"{method}()")
    return (len(IDENTIFIER_PERSONAL_METHODS)
            + len(PERSISTED_TOOL_PERSONAL_FIELDS)
            + len(PERSISTED_QUEUE_PERSONAL_FIELDS))


def _method_source(tree: ast.Module, source: str, method_name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "_Exporter":
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name == method_name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == method_name:
            segment = ast.get_source_segment(source, node)
            if segment is not None:
                return segment
    raise ValueError(f"session_export.py 缺少 Redactor.{method_name}")


def _ordered_steps(body: str, steps: tuple[str, ...], name: str) -> None:
    positions = [body.find(fragment) for fragment in steps]
    missing = [fragment for fragment, position in zip(steps, positions) if position < 0]
    if missing:
        raise ValueError(f"{name} 缺少脱敏步骤：" + "、".join(missing))
    if positions != sorted(positions):
        raise ValueError(f"{name} 的脱敏步骤顺序被改变")


def _check_sensitive_pipeline(tree: ast.Module, source: str) -> int:
    _ordered_steps(_method_source(tree, source, "sensitive"), (
        "if value in text:",
        "scrubbed = redact_secrets(text, extra=tuple(self.secrets))",
        "text = self._sub(_TOKEN_PATTERNS[0],",
        "text = self._redact_environment(text)",
        "text = self._redact_path_marker_tails(text)",
        "for pattern in self.path_patterns:",
        "text = self._sub_paths(_ABSOLUTE_PATH, text)",
        "return self._sub(_TOKEN_PATTERNS[3],",
    ), "sensitive()")
    _ordered_steps(_method_source(tree, source, "personal"), (
        "for value in self.pii_values:",
        "text = text.replace(value, PII_MARK)",
        "text = self._sub_emails(text)",
        "return self._sub(_PII_PATTERNS[3],",
    ), "personal()")
    missing = [fragment for fragment in SENSITIVE_PIPELINE if fragment not in source]
    if missing:
        raise ValueError("会话导出脱敏管线缺少：" + "、".join(missing))
    return len(SENSITIVE_PIPELINE) + 2


def _check_model_attempt_projection(tree: ast.Module, source: str) -> int:
    """模型尝试导出必须只读取固定字段，并对标识、错误与 usage 做有界清理。"""
    body = _method_source(tree, source, "_model_attempt")
    payload_keys = set(re.findall(r'payload\.get\("([A-Za-z0-9_]+)"\)', body))
    if payload_keys != set(MODEL_ATTEMPT_PAYLOAD_KEYS):
        raise ValueError(
            "模型尝试导出字段白名单变化："
            f"期望 {sorted(MODEL_ATTEMPT_PAYLOAD_KEYS)}，实际 {sorted(payload_keys)}")
    if "payload[" in body:
        raise ValueError("模型尝试导出不得绕过白名单直接索引 payload")
    entry_keys = set(re.findall(r'entry\.get\("([A-Za-z0-9_]+)"\)', body))
    if entry_keys != {"id"}:
        raise ValueError("模型尝试导出只能读取 entry.id 作为条目标识")
    usage_match = re.search(r"for key in \(([^)]*)\)", body)
    usage_keys = set(re.findall(r'"([a-z_]+)"', usage_match.group(1))) if usage_match else set()
    if usage_keys != set(MODEL_ATTEMPT_USAGE_KEYS):
        raise ValueError(
            "模型尝试 usage 字段白名单变化："
            f"期望 {sorted(MODEL_ATTEMPT_USAGE_KEYS)}，实际 {sorted(usage_keys)}")
    fragments = (
        '"provider": self._identifier(payload.get("provider"), 64)',
        '"model": self.redactor.text(payload.get("model"), limit=200) or None',
        '"assistantItemId": self._identifier(payload.get("assistantItemId"), 200)',
        '"eventId": self._identifier(payload.get("eventId"), 128)',
        '"errorMessage": self.redactor.text(payload.get("errorMessage"), limit=300) or None',
        're.fullmatch(r"[a-f0-9]{64}", fingerprint)',
        'type(raw_usage.get(key)) is int and 0 <= raw_usage[key] <= 2**53 - 1',
        'type(duration) is int and 0 <= duration <= 2**53 - 1',
        'result if isinstance(result, str) and result in _MODEL_ATTEMPT_RESULTS else "unknown"',
        'stop_reason if isinstance(stop_reason, str)\n            and stop_reason in _MODEL_ATTEMPT_STOP_REASONS else None',
    )
    missing = [fragment for fragment in fragments if fragment not in body]
    if missing:
        raise ValueError("模型尝试导出缺少隐私防护：" + "、".join(missing))
    return 1 + 2 + len(fragments) + 2


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(
            f"会话导出隐私行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _known_secrets_check() -> int:
    token_name = "BOSS_HARNESS_PROBE_TOKEN"
    label_name = "BOSS_HARNESS_PROBE_LABEL"
    previous = {name: os.environ.get(name) for name in (token_name, label_name)}
    try:
        os.environ[token_name] = "probe-token-value"
        os.environ[label_name] = "probe-label-value"
        values = _known_secrets(["explicit-value", ""])
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    checked = _expect_value("explicit-value" in values, True, "显式凭据保留")
    checked += _expect_value("" in values, False, "空凭据忽略")
    checked += _expect_value("probe-token-value" in values, True, "环境凭据收集")
    checked += _expect_value("probe-label-value" in values, False, "非敏感环境忽略")
    return checked


def _known_paths_check() -> int:
    values = _known_paths(["/tmp/session-export-probe", ""])
    checked = _expect_value("/tmp/session-export-probe" in values, True, "显式路径保留")
    checked += _expect_value("" in values, False, "空路径忽略")
    checked += _expect_value(str(Path.home()) in values, True, "主目录路径收集")
    return checked


def _bounded_queue_checks() -> int:
    items = [{
        "queueId": f"q{index}",
        "status": "paused" if index in (1, 4, 5) else "queued",
        "kind": "followUp", "input": "", "skillCount": 0, "skillIds": [],
        "failureCode": None, "pausedReason": None, "inputPersisted": True,
        "deduplicated": False, "autoCompaction": None,
    } for index in range(6)]
    full = {"items": items, "totalItems": 6, "maxItems": 20}
    limited = _bounded_queue(full, 4)
    checked = _expect_value(
        ([item["queueId"] for item in limited["items"]], limited["totalItems"],
         limited["exportedItems"], limited["truncated"], limited["budgetTruncated"]),
        (["q1", "q3", "q4", "q5"], 6, 4, True, True), "队列预算裁剪暂停优先")
    limited = _bounded_queue(full, 0)
    checked += _expect_value(
        (limited["items"], limited["totalItems"], limited["exportedItems"],
         limited["truncated"], limited["budgetTruncated"]),
        ([], 6, 0, True, True), "队列预算裁剪到零")
    limited = _bounded_queue(full, 6)
    checked += _expect_value(
        (list(limited), [item["queueId"] for item in limited["items"]],
         "exportedItems" in limited, "truncated" in limited, "budgetTruncated" in limited),
        (["items", "totalItems", "maxItems"],
         ["q0", "q1", "q2", "q3", "q4", "q5"], False, False, False),
        "完整队列保持旧三键结构")
    empty = _bounded_queue({"items": [], "totalItems": 0, "maxItems": 20}, 0)
    checked += _expect_value(
        (list(empty), empty["items"], "exportedItems" in empty, "truncated" in empty),
        (["items", "totalItems", "maxItems"], [], False, False), "空队列保持旧三键结构")
    projected = _bounded_queue({"items": items[:3], "totalItems": 6, "maxItems": 20}, 3)
    checked += _expect_value(
        (projected["exportedItems"], projected["truncated"], projected["budgetTruncated"]),
        (3, True, False), "队列投影截断不算预算截断")
    colliding = {
        "items": [{**items[0], "queueId": "same"}, {**items[1], "queueId": "same"}],
        "totalItems": 2, "maxItems": 20}
    collided = _bounded_queue(colliding, 1)
    checked += _expect_value(
        (len(collided["items"]), collided["items"][0] is colliding["items"][1],
         collided.get("exportedItems"), collided.get("truncated"),
         collided.get("budgetTruncated")),
        (1, True, 1, True, True), "脱敏后相同 queueId 不扩大选择")
    return checked


LEGACY_EMAIL = re.compile(r"[^\s@]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
EMAIL_CORPUS = (
    "a.b@ex.com",
    "user+tag@sub.example.co.uk",
    "中文 foo@bar.com",
    "联系 a.b+c@example.co 谢谢",
    '"quoted" <x@y.com>',
    "a@b@c.d",
    "a@b.c@d.e",
    "a@b.co+foo@ex.com",
    "x" * 64 + "@ex.com",
    "x" * 65 + "@ex.com",
    "x" * 300 + "@ex.com",
    "a@" + "b" * 200,
    "a@" + "b" * 200 + ".c",
    "a@b.",
    "@a.b",
    "a.b@c",
    "混合@例子.中国",
    "  spaced@ex.com  ",
    "a@b.com a@b.com a@b.com",
    "1@2.3",
    "no-at-sign " * 20,
)


def _email_linear_checks() -> int:
    """邮箱脱敏必须与旧 ``subn`` 逐字等价，且对长无空白串保持线性。"""
    corpus = list(EMAIL_CORPUS)
    rng = random.Random(20251222)
    alphabet = "abz-_+:@. \t\"'<>中（），"
    corpus.extend(
        "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 60)))
        for _ in range(300)
    )
    for text in corpus:
        redactor = Redactor(secrets=[], paths=[])
        expected, count = LEGACY_EMAIL.subn(PII_MARK, text)
        actual = redactor.personal(text)
        if actual != expected or redactor.counts["personalInfo"] != count:
            raise ValueError(
                f"邮箱脱敏与旧实现不一致：{text!r} 期望 {expected!r}/{count}，"
                f"实际 {actual!r}/{redactor.counts['personalInfo']}"
            )
    checked = 1
    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.personal("x" * 300 + "@ex.com"), PII_MARK, "超长邮箱本地部完整打码")
    payload = "x" * 64_000
    redactor = Redactor(secrets=[], paths=[])
    started = time.perf_counter()
    scrubbed = redactor.personal(payload)
    elapsed = time.perf_counter() - started
    checked += _expect_value(
        (scrubbed == payload, redactor.counts["personalInfo"], elapsed < 0.5),
        (True, 0, True), "64KB 无空白串线性打码")
    return checked


def _behavior_checks() -> int:
    checked = 0

    redactor = Redactor(secrets=["abcdef", "abcde", 5, None, "abcdef", "abcdefgh"], paths=[])
    checked += _expect_value(redactor.secrets, ["abcdefgh", "abcdef"], "凭据归一化")
    redactor = Redactor(secrets=[], paths=["/Users/x/", "/Users/x", "/a/", "", 3])
    checked += _expect_value(redactor.paths, ["/Users/x", "/a"], "路径归一化")
    checked += _expect_value(
        redactor.counts,
        {"secrets": 0, "environment": 0, "paths": 0, "personalInfo": 0}, "计数初值")
    checked += _expect_value(redactor.pii_values, [], "个人信息初值")

    redactor = Redactor(secrets=["secret-token"], paths=[])
    checked += _expect_value(
        redactor.sensitive("a secret-token b secret-token"),
        f"a {SECRET_MARK} b {SECRET_MARK}", "已知凭据替换")
    checked += _expect_value(redactor.counts["secrets"], 2, "已知凭据计数")

    variant_secret = 'abc"def+ghi/jkl=='
    redactor = Redactor(secrets=[variant_secret], paths=[])
    checked += _expect_value(
        redactor.sensitive('escaped abc\\"def+ghi/jkl== encoded abc%22def%2Bghi%2Fjkl%3D%3D'),
        f"escaped {SECRET_MARK} encoded {SECRET_MARK}", "已知凭据转义与编码")
    checked += _expect_value(redactor.counts["secrets"], 2, "已知凭据变体计数")

    redactor = Redactor(secrets=["abc"], paths=[])
    checked += _expect_value(redactor.sensitive("abc"), "abc", "短凭据忽略")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("Authorization: Bearer abc12345"),
        f"Authorization: {SECRET_MARK}", "Bearer 头")
    checked += _expect_value(redactor.counts["secrets"], 2, "Bearer 头计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("Authorization: Basic " + "dXNlcjpwYXNz" + "d29yZA=="),
        f"Authorization: {SECRET_MARK}", "Basic 头")
    checked += _expect_value(redactor.counts["secrets"], 2, "Basic 头计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("Cookie: session=abc123; theme=dark"),
        f"Cookie: {SECRET_MARK}", "Cookie 头")
    checked += _expect_value(redactor.counts["secrets"], 2, "Cookie 头计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("Set-Cookie: sid=abc123; Path=/; HttpOnly"),
        f"Set-Cookie: {SECRET_MARK}", "Set-Cookie 头")
    checked += _expect_value(redactor.counts["secrets"], 2, "Set-Cookie 头计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('password="correct horse battery"'),
        f'password="{SECRET_MARK}"', "赋值引号空格")
    checked += _expect_value(redactor.counts["secrets"], 1, "赋值引号空格计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("client_secret=abcdefgh"),
        f"client_secret={SECRET_MARK}", "复合键名")
    checked += _expect_value(redactor.counts["secrets"], 1, "复合键名计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('"client_secret": "correct horse"'),
        f'"client_secret": "{SECRET_MARK}"', "复合键 JSON 引号空格")
    checked += _expect_value(redactor.counts["secrets"], 1, "复合键 JSON 引号计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('db_passphrase="correct horse"'),
        f'db_passphrase="{SECRET_MARK}"', "复合键 passphrase 引号空格")
    checked += _expect_value(redactor.counts["secrets"], 1, "复合键 passphrase 计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("apiSecret=abcdefgh"),
        f"apiSecret={SECRET_MARK}", "驼峰 apiSecret")
    checked += _expect_value(redactor.counts["secrets"], 1, "驼峰 apiSecret 计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("AccountKey=abcdef1234567890"),
        f"AccountKey={SECRET_MARK}", "AccountKey")
    checked += _expect_value(redactor.counts["secrets"], 1, "AccountKey 计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("JSESSIONID=abcdef123456"),
        f"JSESSIONID={ENV_MARK}", "JSESSIONID")
    checked += _expect_value(redactor.counts["secrets"], 1, "JSESSIONID 凭据计数")
    checked += _expect_value(redactor.counts["environment"], 1, "JSESSIONID 环境计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("X-Amz-Signature=abcdef123456"),
        f"X-Amz-Signature={SECRET_MARK}", "Amz 签名")
    checked += _expect_value(redactor.counts["secrets"], 1, "Amz 签名计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("connect.sid=s%3Aabcdef123456"),
        f"connect.sid={SECRET_MARK}", "connect.sid")
    checked += _expect_value(redactor.counts["secrets"], 1, "connect.sid 计数")

    redactor = Redactor(secrets=[], paths=[])
    base64_key = "api" + "_key"
    base64_value = "YWJj" + "ZGVm+Z2hp/w=="
    checked += _expect_value(
        redactor.sensitive(f"{base64_key}={base64_value}"),
        f"{base64_key}={SECRET_MARK}", "base64 裸赋值")
    checked += _expect_value(redactor.counts["secrets"], 1, "base64 裸赋值计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('Cookie: a="1"; session=abc123'),
        f"Cookie: {SECRET_MARK}", "Cookie 引号片段后续")
    checked += _expect_value(redactor.counts["secrets"], 2, "Cookie 引号片段计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('Authorization: Digest username="u", response=abc123'),
        f"Authorization: {SECRET_MARK}", "Digest 头")
    checked += _expect_value(redactor.counts["secrets"], 2, "Digest 头计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("Authorization: token abcdefgh"),
        f"Authorization: {SECRET_MARK}", "Token scheme")
    checked += _expect_value(redactor.counts["secrets"], 2, "Token scheme 计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("Authorization: SSWS abcdefgh"),
        f"Authorization: {SECRET_MARK}", "自定义 scheme 头")
    checked += _expect_value(redactor.counts["secrets"], 2, "自定义 scheme 头计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive(
            "Authorization: AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20261130, "
            "SignedHeaders=host, Signature=abcdef1234567890"),
        f"Authorization: {SECRET_MARK}", "自定义 scheme 参数尾部")
    checked += _expect_value(redactor.counts["secrets"], 2, "自定义 scheme 参数尾部计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('"Authorization": "SSWS abcdefgh"'),
        f'"Authorization": "{SECRET_MARK}"', "引号认证头")
    checked += _expect_value(redactor.counts["secrets"], 2, "引号认证头计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('Authorization: Bearer "abcdefgh123456"'),
        f"Authorization: {SECRET_MARK}", "引号 Bearer 令牌")
    checked += _expect_value(redactor.counts["secrets"], 2, "引号 Bearer 令牌计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('"Authorization": "Basic ' + "dXNlcjpwYXNz" + 'd29yZA=="'),
        f'"Authorization": "{SECRET_MARK}"', "Authorization JSON 引号")
    checked += _expect_value(redactor.counts["secrets"], 2, "Authorization JSON 引号计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("key sk-abcdefgh1234 end"),
        f"key {SECRET_MARK} end", "sk 前缀")
    checked += _expect_value(redactor.counts["secrets"], 1, "sk 前缀计数")

    # 云厂商密钥短于通用长令牌阈值，导出路径必须靠 redact_secrets 先行抹除。
    vendor_keys = (
        ("AWS access key", "AKIA" + "IOSFODNN7EXAMP" + "LE"),
        ("Google API key", "AIza" + "Abc123_-" * 4 + "Xyz"),
        ("HuggingFace token", "hf_" + "c" * 30),
        ("GitLab token", "glpat-" + "f" * 20),
        ("GitLab runner token", "glrt-" + "n" * 20),
        ("Terraform Cloud token", "atlasv1." + "o" * 20),
        ("Stripe webhook secret", "whsec_" + "q" * 16),
        ("Google OAuth token", "ya29." + "r" * 20),
        ("DigitalOcean token", "dop_v1_" + "s" * 32),
        ("Supabase token", "sbp_" + "t" * 20),
        ("npm token", "npm_" + "g" * 30),
        ("PyPI token", "pypi-" + "h" * 20),
        ("Slack app token", "xapp-" + "i" * 10),
        ("Docker token", "dckr_pat_" + "j" * 20),
        ("SendGrid key", "SG." + "k" * 20 + "." + "m" * 20),
    )
    for label, key in vendor_keys:
        redactor = Redactor(secrets=[], paths=[])
        checked += _expect_value(
            redactor.sensitive(f"key {key} end"), f"key {SECRET_MARK} end", label)
        checked += _expect_value(redactor.counts["secrets"], 1, f"{label} 计数")

    redactor = Redactor(secrets=[], paths=[])
    body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQ"
    pem = f"-----BEGIN {'RSA PRIVATE KEY'}-----\n{body}\n-----END {'RSA PRIVATE KEY'}-----"
    checked += _expect_value(
        redactor.sensitive(f"key {pem} end"), f"key {SECRET_MARK} end", "PEM 私钥整体")
    checked += _expect_value(redactor.counts["secrets"], 1, "PEM 私钥计数")

    redactor = Redactor(secrets=[], paths=[])
    # 运行时拼出测试用 JWT 形态，避免仓库里出现可被密钥扫描误判的完整令牌字面量。
    jwt = ".".join(("e" + "yJhbGciOiJIUzI1NiJ9", "e" + "yJzdWIiOiIxMjM0NTY3ODkwIn0",
                    "c2lnbmF0dXJl"))
    checked += _expect_value(
        redactor.sensitive(f"jwt {jwt} end"), f"jwt {SECRET_MARK} end", "JWT")
    checked += _expect_value(redactor.counts["secrets"], 1, "JWT 计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("__zp_token=abc123def; x=1"),
        f"__zp_token={SECRET_MARK}; x=1", "招聘 Cookie")
    checked += _expect_value(redactor.counts["secrets"], 2, "招聘 Cookie 计数")

    # JSON 键值形式的平台凭据（#4748）：双引号、单引号、冒号分隔与可选空白都要脱敏。
    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('{"wt2":"S3CRETVALUE12345","__zp_stoken__":"ZPTOKEN12345"}'),
        f'{{"wt2":"{SECRET_MARK}","__zp_stoken__":"{SECRET_MARK}"}}', "招聘凭据 JSON 双引号")
    checked += _expect_value(redactor.counts["secrets"], 2, "招聘凭据 JSON 双引号计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("{'wt2':'SQVAL1234567'}"),
        f"{{'wt2':'{SECRET_MARK}'}}", "招聘凭据 JSON 单引号")
    checked += _expect_value(redactor.counts["secrets"], 1, "招聘凭据 JSON 单引号计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('{"wbg": "SPACEDVAL123", "bst":"Y"}'),
        f'{{"wbg": "{SECRET_MARK}", "bst":"{SECRET_MARK}"}}', "招聘凭据 冒号与空白")
    checked += _expect_value(redactor.counts["secrets"], 2, "招聘凭据 冒号与空白计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('{"wt2":"a\\"b"}'),
        f'{{"wt2":"{SECRET_MARK}"}}', "招聘凭据 转义引号值")
    checked += _expect_value(redactor.counts["secrets"], 1, "招聘凭据 转义引号值计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('{"wbg":"w"} 后记'),
        f'{{"wbg":"{SECRET_MARK}"}} 后记', "招聘凭据 引号值后正文保留")
    checked += _expect_value(redactor.counts["secrets"], 1, "招聘凭据 引号值后正文保留计数")

    # 反例：普通 JSON 字段名不得被平台凭据规则误伤，正文里的关键词不带分隔符也不脱敏。
    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive('{"note":"hello world","keyword":"python"}'),
        '{"note":"hello world","keyword":"python"}', "普通 JSON 不误伤")
    checked += _expect_value(redactor.counts["secrets"], 0, "普通 JSON 不计数")
    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("the wbg is not a credential here"),
        "the wbg is not a credential here", "正文关键词不误伤")
    checked += _expect_value(redactor.counts["secrets"], 0, "正文关键词不计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("value " + "A1" * 20 + " end"),
        f"value {SECRET_MARK} end", "长 token")
    checked += _expect_value(redactor.counts["secrets"], 1, "长 token 计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("https://user:pass@example.test/x"),
        f"https://{SECRET_MARK}@example.test/x", "URL 用户信息")
    checked += _expect_value(redactor.counts["secrets"], 1, "URL 用户信息计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("REGION=us-east-1"), f"REGION={ENV_MARK}", "环境变量赋值")
    checked += _expect_value(redactor.counts["environment"], 1, "环境变量计数")
    checked += _expect_value(redactor.counts["secrets"], 0, "环境变量不计凭据")

    redactor = Redactor(secrets=[], paths=[])
    escaped_double = 'FOO="a\\"correct horse battery"'
    escaped_single = "FOO='a\\'correct horse battery'"
    checked += _expect_value(
        (redactor.sensitive(escaped_double), redactor.sensitive(escaped_single)),
        (f"FOO={ENV_MARK}", f"FOO={ENV_MARK}"), "环境变量转义引号")
    checked += _expect_value(redactor.counts["environment"], 2, "环境变量转义引号计数")
    checked += _expect_value(
        redactor.sensitive(f"FOO={ENV_MARK}"), f"FOO={ENV_MARK}", "环境变量二次脱敏幂等")
    checked += _expect_value(redactor.counts["environment"], 2, "环境变量二次脱敏不重复计数")

    redactor = Redactor(secrets=[], paths=[])
    newline_assignments = (
        redactor.sensitive("FOO=\ncorrect-horse-battery"),
        redactor.sensitive('FOO=\n"correct horse battery"'),
        redactor.sensitive('ZONE\n="alpha bravo"'),
    )
    checked += _expect_value(
        newline_assignments,
        (f"FOO={ENV_MARK}", f"FOO={ENV_MARK}", f"ZONE={ENV_MARK}"),
        "环境变量换行赋值")
    checked += _expect_value(
        redactor.counts["environment"], 3, "环境变量换行赋值计数")
    checked += _expect_value(
        tuple(redactor.sensitive(output) for output in newline_assignments),
        newline_assignments, "环境变量换行赋值二次脱敏幂等")
    checked += _expect_value(
        redactor.counts["environment"], 3, "环境变量换行赋值不重复计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        (redactor.sensitive(f"REGION={ENV_MARK}correct-horse-battery"),
         redactor.sensitive(f"REGION={ENV_MARK}"),
         redactor.sensitive(f"REGION={ENV_MARK}, keep this"),
         redactor.sensitive("普通 REGION 环境变量说明")),
        (f"REGION={ENV_MARK}", f"REGION={ENV_MARK}", f"REGION={ENV_MARK}, keep this",
         "普通 REGION 环境变量说明"),
        "环境变量标记前缀与完整标记")
    checked += _expect_value(redactor.counts["environment"], 1, "环境变量标记前缀计数")

    redactor = Redactor(secrets=[], paths=[])
    marker_tails = (
        f"REGION={ENV_MARK}\"correct horse battery\"",
        f"REGION={ENV_MARK}'correct horse battery'",
        f"REGION={ENV_MARK}, \"correct horse battery\"",
        f"REGION={ENV_MARK}; 'correct horse battery'",
        f"REGION={ENV_MARK}，“correct horse battery”",
        f"REGION={ENV_MARK},\u00a0correct horse battery",
        f"REGION={ENV_MARK};\tcorrect horse battery",
        f"REGION={ENV_MARK}\u00a0correct horse battery",
        f"REGION={ENV_MARK}\u2003correct horse battery",
        f"REGION={ENV_MARK}\u3000correct horse battery",
        f"REGION={ENV_MARK}\tcorrect horse battery",
        f"REGION={ENV_MARK}x",
    )
    marker_outputs = tuple(redactor.sensitive(text) for text in marker_tails)
    checked += _expect_value(
        marker_outputs, (f"REGION={ENV_MARK}",) * len(marker_tails),
        "环境变量标记前缀尾段失败关闭")
    checked += _expect_value(
        redactor.counts["environment"], len(marker_tails), "环境变量标记前缀尾段计数")
    checked += _expect_value(
        any("correct horse battery" in output or "correct-horse-battery" in output
            for output in marker_outputs),
        False, "环境变量标记前缀不泄漏明文")

    redactor = Redactor(secrets=[], paths=[])
    safe_marker_tails = (
        f"REGION={ENV_MARK},correct horse battery",
        f"REGION={ENV_MARK},keep this",
        f"REGION={ENV_MARK};keep this",
        f"REGION={ENV_MARK}. Keep this",
        f"REGION={ENV_MARK}，继续说明",
        f"REGION={ENV_MARK}。请查收",
        f"REGION={ENV_MARK}`",
    )
    safe_marker_outputs = tuple(redactor.sensitive(text) for text in safe_marker_tails)
    checked += _expect_value(
        safe_marker_outputs, safe_marker_tails, "环境变量标记普通尾段保留")
    checked += _expect_value(
        redactor.counts["environment"], 0, "环境变量标记普通尾段不计数")
    checked += _expect_value(
        tuple(redactor.sensitive(output) for output in safe_marker_outputs),
        safe_marker_outputs, "环境变量标记普通尾段二次脱敏幂等")

    redactor = Redactor(secrets=[], paths=[])
    multiline = (
        redactor.sensitive('API_KEY="line1\nline2secret"'),
        redactor.sensitive("API_KEY='line1\nline2secret'"),
    )
    checked += _expect_value(
        multiline, (f"API_KEY={ENV_MARK}", f"API_KEY={ENV_MARK}"),
        "环境变量跨行引号值失败关闭")
    checked += _expect_value(redactor.counts["environment"], 2, "环境变量跨行引号值计数")

    redactor = Redactor(secrets=[], paths=[])
    single_backslash = "DIR='C:\\Users\\bob\\'\n后续正文第一行\n后续正文第二行"
    single_backslash_output = redactor.sensitive(single_backslash)
    checked += _expect_value(
        single_backslash_output,
        f"DIR={ENV_MARK}\n后续正文第一行\n后续正文第二行",
        "单引号末尾反斜杠不吞后续正文")
    checked += _expect_value(
        redactor.sensitive(single_backslash_output), single_backslash_output,
        "单引号末尾反斜杠二次脱敏幂等")
    checked += _expect_value(
        redactor.counts["environment"], 1, "单引号末尾反斜杠计数")

    redactor = Redactor(secrets=[], paths=[])
    unclosed = redactor.sensitive('FOO="unterminated\nnext\n\n后续正文')
    checked += _expect_value(
        unclosed, f"FOO={ENV_MARK}\n\n后续正文", "未闭合引号只消费当前段落")
    checked += _expect_value(
        redactor.sensitive(unclosed), unclosed, "未闭合引号段落边界二次脱敏幂等")
    checked += _expect_value(
        redactor.counts["environment"], 1, "未闭合引号段落边界计数")

    redactor = Redactor(secrets=[], paths=[])
    attached_multiline = redactor.sensitive('FOO="a\nb"xxx\nnext')
    checked += _expect_value(
        attached_multiline, f"FOO={ENV_MARK}\nnext", "跨行引号闭合行粘连文本")
    checked += _expect_value(
        redactor.sensitive(attached_multiline), attached_multiline,
        "跨行引号闭合行粘连文本二次脱敏幂等")
    checked += _expect_value(
        redactor.counts["environment"], 1, "跨行引号闭合行粘连文本计数")

    redactor = Redactor(secrets=[], paths=[])
    separator_tails = (
        f"REGION={ENV_MARK}, \u00a0correct-horse-battery",
        f"REGION={ENV_MARK}, \u2003correct-horse-battery",
        f"REGION={ENV_MARK}; \u3000correct-horse-battery",
        f'REGION={ENV_MARK}, "correct-horse-battery"',
        f'REGION={ENV_MARK}, \\"correct-horse-battery\\"',
        f"REGION={ENV_MARK}, \\u00a0correct-horse-battery",
    )
    separator_outputs = tuple(redactor.sensitive(text) for text in separator_tails)
    checked += _expect_value(
        separator_outputs, (f"REGION={ENV_MARK}",) * len(separator_tails),
        "环境变量分隔符后 Unicode 空白与转义引号失败关闭")
    checked += _expect_value(
        redactor.counts["environment"], len(separator_tails), "环境变量分隔符尾段计数")
    checked += _expect_value(
        any("correct-horse-battery" in output for output in separator_outputs),
        False, "环境变量分隔符尾段不泄漏明文")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        (redactor.sensitive(f"REGION={ENV_MARK}  "),
         redactor.sensitive(f"REGION={ENV_MARK} is set"),
         redactor.sensitive(f"REGION={ENV_MARK}, keep this"),
         redactor.sensitive(f"REGION={ENV_MARK};keep this")),
        (f"REGION={ENV_MARK}  ", f"REGION={ENV_MARK} is set",
         f"REGION={ENV_MARK}, keep this", f"REGION={ENV_MARK};keep this"),
        "环境变量完整标记尾随空格与普通正文幂等")
    checked += _expect_value(redactor.counts["environment"], 0, "环境变量完整标记普通正文不计数")

    redactor = Redactor(secrets=[], paths=[])
    long_line = " ".join(f"K{i}=value{i}" for i in range(3000))
    long_output = redactor.sensitive(long_line)
    checked += _expect_value(
        (long_output.count(ENV_MARK), "value2999" in long_output),
        (2990, False), "环境变量多字段长行线性扫描")
    checked += _expect_value(
        (redactor.counts["environment"], redactor.sensitive(long_output) == long_output,
         redactor.counts["environment"]),
        (2990, True, 2990), "环境变量多字段长行二次脱敏幂等")

    redactor = Redactor(secrets=[], paths=[])
    quoted_outputs = (
        redactor.sensitive('ZONE_DOUBLE="alpha bravo", keep this'),
        redactor.sensitive("ZONE_SINGLE='charlie delta';keep this"),
        redactor.sensitive("ZONE_COMMA='echo foxtrot',keep this"),
        redactor.sensitive("ZONE_DOT='golf hotel'. Keep this"),
        redactor.sensitive("ZONE_CN='india juliet'，继续说明"),
    )
    checked += _expect_value(
        quoted_outputs,
        (f"ZONE_DOUBLE={ENV_MARK}, keep this", f"ZONE_SINGLE={ENV_MARK};keep this",
         f"ZONE_COMMA={ENV_MARK},keep this", f"ZONE_DOT={ENV_MARK}. Keep this",
         f"ZONE_CN={ENV_MARK}，继续说明"),
        "环境变量引号值保留尾随标点")
    checked += _expect_value(redactor.counts["environment"], 5, "环境变量引号值尾随标点计数")
    checked += _expect_value(
        any(token in output for output in quoted_outputs for token in (
            "alpha bravo", "charlie delta", "echo foxtrot", "golf hotel", "india juliet")),
        False, "环境变量引号值不泄漏明文")
    checked += _expect_value(
        tuple(redactor.sensitive(output) for output in quoted_outputs), quoted_outputs,
        "环境变量引号值尾随标点二次脱敏幂等")
    checked += _expect_value(
        redactor.counts["environment"], 5, "环境变量引号值尾随标点不重复计数")

    redactor = Redactor(secrets=[], paths=[])
    quoted = redactor.sensitive('ZONE_DOUBLE="alpha bravo", keep this')
    checked += _expect_value(
        redactor.sensitive(quoted), quoted, "环境变量引号值二次脱敏幂等")
    checked += _expect_value(redactor.counts["environment"], 1, "环境变量引号值不重复计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        (redactor.sensitive('{"FOO": "alpha bravo charlie"}'),
         redactor.sensitive("FOO: alpha bravo charlie")),
        ('{"FOO": "alpha bravo charlie"}', "FOO: alpha bravo charlie"),
        "JSON/YAML 不按环境变量赋值")
    checked += _expect_value(redactor.counts["environment"], 0, "JSON/YAML 环境变量不计数")

    redactor = Redactor(secrets=[], paths=["/Users/alice/secret"])
    checked += _expect_value(
        redactor.sensitive("见 /Users/alice/secret/resume.pdf 完"),
        f"见 {PATH_MARK} 完", "已知路径尾段")
    checked += _expect_value(redactor.counts["paths"], 1, "已知路径计数")

    redactor = Redactor(secrets=[], paths=["/Users/alice/My Documents"])
    checked += _expect_value(
        redactor.sensitive("/Users/alice/My Documents/file.pdf"),
        PATH_MARK, "含空格已知路径")

    redactor = Redactor(secrets=[], paths=["/Users/alice/secret"])
    checked += _expect_value(
        redactor.sensitive("目录 /Users/alice/secret"), f"目录 {PATH_MARK}", "已知路径本身")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("打开 /Users/unknown/Documents/report.pdf"),
        f"打开 {PATH_MARK}", "通用绝对路径")
    checked += _expect_value(redactor.counts["paths"], 1, "通用绝对路径计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("/Users/unknown/Job Search/resume.pdf"),
        PATH_MARK, "空格延续路径")

    checked += _expect_value(
        (_continues_path("Ꟛ Search", previous_upper=True),
         _continues_path("Ᲊ Search", previous_upper=True)),
        (False, False), "路径延续只认 ASCII 大写")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("/Users/unknown/Job Ꟛ Search"),
        f"{PATH_MARK} Ꟛ Search", "非 ASCII 大写不延续")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("/Users/unknown/Ꟛ Search"),
        f"{PATH_MARK} Search", "非 ASCII 大写末段不延续")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("/Users/unknown/Job search notes"),
        f"{PATH_MARK} search notes", "正文不吞并")

    # #4775：含空格、中文与花括号切分的整段路径以文件名收尾时完整脱敏。
    rewound_paths = (
        "/Users/x/my secret folder/candidates.csv",
        "/Users/x/我的 私密 文件夹/secret.txt",
        "/Users/x/project{secret}/resume.pdf",
        "C:\\Users\\x\\my secret folder\\candidates.csv",
        "附件在 /Users/x/my secret folder/candidates.csv 里",
        "/Users/x/我的 私密 文件夹/secret.txt 附件",
    )
    rewound_outputs = tuple(
        (lambda r: r.sensitive(text))(Redactor(secrets=[], paths=[]))
        for text in rewound_paths)
    checked += _expect_value(
        rewound_outputs,
        (PATH_MARK, PATH_MARK, PATH_MARK, PATH_MARK,
         f"附件在 {PATH_MARK} 里", f"{PATH_MARK} 附件"),
        "切分路径整段脱敏")
    checked += _expect_value(
        any("secret folder" in output or "私密" in output or "secret}" in output
            for output in rewound_outputs),
        False, "切分路径不泄漏尾段")

    # #4775 反例：无路径收尾证据的普通正文不被过度吞并。
    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        (redactor.sensitive("见 /Users/x/my 的说明"),
         redactor.sensitive("/Users/x/my secret 已确认"),
         redactor.sensitive("目录 /tmp/a 里的文件"),
         redactor.sensitive("使用 {secret} 变量保存配置")),
        (f"见 {PATH_MARK} 的说明", f"{PATH_MARK} secret 已确认",
         f"目录 {PATH_MARK} 里的文件", "使用 {secret} 变量保存配置"),
        "无证据正文不吞并")

    # #4990：目录词总跨度超过旧 128 字符窗口时，证据 token 仍须落在行内窗口内，
    # 文件名与目录词不得残留，counts['paths'] 与实际脱敏范围一致。
    overflow_dirs = " ".join(["a"] * 60)
    overflow_path = f"/Users/me/b {overflow_dirs} secretfile.pdf"
    redactor = Redactor(secrets=[], paths=[])
    overflow_out = redactor.sensitive(overflow_path)
    checked += _expect_value(overflow_out, PATH_MARK, "超长空格路径整段脱敏")
    checked += _expect_value(
        ("secretfile.pdf" in overflow_out, "a a a" in overflow_out),
        (False, False), "超长空格路径不泄漏文件名与目录词")
    checked += _expect_value(redactor.counts["paths"], 1, "超长空格路径计数一致")
    # 临界点：17 段 6 字符目录词（folder）使文件名距匹配末 ≥ 120 字符，
    # 旧窗口下会残留；行内窗口下仍完整脱敏。
    boundary_dirs = " ".join(["folder"] * 17)
    boundary_path = f"/Users/me/b {boundary_dirs} secretfile.pdf"
    redactor = Redactor(secrets=[], paths=[])
    boundary_out = redactor.sensitive(boundary_path)
    checked += _expect_value(boundary_out, PATH_MARK, "临界超长空格路径整段脱敏")
    checked += _expect_value(redactor.counts["paths"], 1, "临界超长空格路径计数一致")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("配置见/etc。"), f"配置见{PATH_MARK}。", "单段根路径")
    checked += _expect_value(redactor.sensitive("/help 可用"), "/help 可用", "正文斜杠词")
    checked += _expect_value(redactor.counts["paths"], 1, "正文斜杠词不计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("C:\\Users\\bob\\file.txt"), PATH_MARK, "Windows 路径")
    checked += _expect_value(redactor.counts["paths"], 1, "Windows 路径计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive(r"\\server\share\file.txt"), PATH_MARK, "UNC 路径")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        (redactor.sensitive(f"{PATH_MARK}correct-horse-battery"),
         redactor.sensitive(f"{PATH_MARK}/Users/alice/marker-tail.pdf")),
        (PATH_MARK, PATH_MARK), "路径标记前缀不跳过紧邻文本")
    checked += _expect_value(redactor.counts["paths"], 2, "路径标记前缀紧邻文本计数")

    redactor = Redactor(secrets=[], paths=[])
    path_marker_tails = (
        f"{PATH_MARK}\u00a0correct-horse-battery",
        f"{PATH_MARK}\u2003correct-horse-battery",
        f"{PATH_MARK}\u3000correct-horse-battery",
        f"{PATH_MARK}\tcorrect-horse-battery",
        f"{PATH_MARK},\u00a0correct-horse-battery",
        f"{PATH_MARK};\tcorrect-horse-battery",
        f"{PATH_MARK}x",
    )
    path_marker_outputs = tuple(redactor.sensitive(text) for text in path_marker_tails)
    checked += _expect_value(
        path_marker_outputs, (PATH_MARK,) * len(path_marker_tails),
        "路径标记前缀 Unicode 空白尾段失败关闭")
    checked += _expect_value(
        redactor.counts["paths"], len(path_marker_tails), "路径标记前缀 Unicode 空白计数")
    checked += _expect_value(
        any("correct-horse-battery" in output for output in path_marker_outputs),
        False, "路径标记前缀 Unicode 空白不泄漏明文")

    redactor = Redactor(secrets=[], paths=[])
    safe_path_marker_tails = (
        f"{PATH_MARK}。correct-horse-battery",
        f"{PATH_MARK},keep this",
        f"{PATH_MARK};keep this",
        f"{PATH_MARK}. Keep this",
        f"{PATH_MARK}，继续说明",
        f"{PATH_MARK}。请查收",
        f"`{PATH_MARK}`",
        f"'{PATH_MARK}'",
        f'"{PATH_MARK}"',
    )
    safe_path_marker_outputs = tuple(redactor.sensitive(text) for text in safe_path_marker_tails)
    checked += _expect_value(
        safe_path_marker_outputs, safe_path_marker_tails, "路径标记普通尾段保留")
    checked += _expect_value(redactor.counts["paths"], 0, "路径标记普通尾段不计数")
    checked += _expect_value(
        tuple(redactor.sensitive(output) for output in safe_path_marker_outputs),
        safe_path_marker_outputs, "路径标记普通尾段二次脱敏幂等")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        (redactor.sensitive(f"{PATH_MARK}, keep this"), redactor.sensitive(PATH_MARK)),
        (f"{PATH_MARK}, keep this", PATH_MARK), "路径完整标记保留尾随正文")
    checked += _expect_value(redactor.counts["paths"], 0, "路径完整标记不计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        (redactor.sensitive(f"见 {PATH_MARK} 后的普通正文"),
         redactor.sensitive(f"见 {PATH_MARK}, 后的普通正文"),
         redactor.sensitive(f"见 {PATH_MARK}。后的普通正文")),
        (f"见 {PATH_MARK} 后的普通正文", f"见 {PATH_MARK}, 后的普通正文",
         f"见 {PATH_MARK}。后的普通正文"),
        "路径完整标记后的普通正文不吞并")
    checked += _expect_value(redactor.counts["paths"], 0, "路径普通正文不计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        (redactor.sensitive(r"C:\Users\O'Brien\resume.pdf"),
         redactor.sensitive("C:/Users/O'Brien/resume.pdf"),
         redactor.sensitive(r"\\server\share\O'Brien\resume.pdf"),
         redactor.sensitive("O'Brien 不是路径")),
        (PATH_MARK, PATH_MARK, PATH_MARK, "O'Brien 不是路径"),
        "Windows / UNC 撇号路径")
    checked += _expect_value(redactor.counts["paths"], 3, "Windows / UNC 撇号路径计数")

    redactor = Redactor(secrets=[], paths=[])
    quoted_paths = (
        redactor.sensitive("'C:\\Users\\bob'"),
        redactor.sensitive('"C:\\Users\\bob"'),
        redactor.sensitive("'C:\\Users\\O'Brien\\resume.pdf'"),
    )
    checked += _expect_value(
        quoted_paths,
        (f"'{PATH_MARK}'", f'"{PATH_MARK}"', f"'{PATH_MARK}'"),
        "单引号与双引号包裹的 Windows 路径")
    checked += _expect_value(redactor.counts["paths"], 3, "引号包裹路径计数")
    checked += _expect_value(
        tuple(redactor.sensitive(output) for output in quoted_paths), quoted_paths,
        "引号包裹路径二次脱敏幂等")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("file:///Users/bob/x.txt"), PATH_MARK, "file URL")

    redactor = Redactor(secrets=[], paths=[])
    path_tails = (
        redactor.sensitive("/Users/x/report.pdf。请查收"),
        redactor.sensitive("/Users/x/report.pdf;keep this"),
        redactor.sensitive("/Users/x/report.pdf,keep this"),
        redactor.sensitive("/Users/x/report.pdf. Keep this"),
        redactor.sensitive("/Users/x/report.pdf，继续说明"),
        redactor.sensitive("`/Users/x/report.pdf`"),
    )
    checked += _expect_value(
        path_tails,
        (f"{PATH_MARK}。请查收", f"{PATH_MARK} this", f"{PATH_MARK} this",
         f"{PATH_MARK} Keep this", f"{PATH_MARK}，继续说明", f"`{PATH_MARK}`"),
        "路径后接普通正文与 Markdown 行内代码（ASCII 标点后续词按路径一并脱敏）")
    checked += _expect_value(redactor.counts["paths"], 6, "路径后接普通正文计数")
    checked += _expect_value(
        tuple(redactor.sensitive(output) for output in path_tails), path_tails,
        "路径后接普通正文二次脱敏幂等")
    checked += _expect_value(redactor.counts["paths"], 6, "路径后接普通正文不重复计数")

    redactor = Redactor(secrets=[], paths=[])
    punctuation_paths = (
        redactor.sensitive("/Users/alice/My,Secret/resume.pdf"),
        redactor.sensitive("/Users/alice/My;Secret/resume.pdf"),
        redactor.sensitive("/Users/alice/My:Secret/resume.pdf"),
        redactor.sensitive("/Users/alice/../secret/resume.pdf"),
        redactor.sensitive("/Users/alice/My,Secret"),
        redactor.sensitive("/Users/alice/O''Brien/resume.pdf"),
        redactor.sensitive(r"C:\Users\alice\My,Secret\resume.pdf"),
        redactor.sensitive(r"C:\Users\alice\..\secret\resume.pdf"),
        redactor.sensitive("/Users/alice/My!Secret/resume.pdf"),
        redactor.sensitive("/Users/alice/My?Secret/resume.pdf"),
        redactor.sensitive(r"C:\Users\alice\file.txt:SENTINEL"),
        redactor.sensitive(r"C:\Users\alice\secret-?.pdf"),
        redactor.sensitive(r"C:\Users\alice\*.pdf"),
        redactor.sensitive(r"C:\Users\alice\a:b\c.pdf"),
        redactor.sensitive(r"\\server\share\a:b\c.pdf"),
    )
    checked += _expect_value(
        punctuation_paths, (PATH_MARK,) * 15, "路径内部标点与上级目录不截断")
    checked += _expect_value(
        redactor.counts["paths"], 15, "路径内部标点与上级目录计数")
    checked += _expect_value(
        tuple(redactor.sensitive(output) for output in punctuation_paths),
        punctuation_paths, "路径内部标点与上级目录二次脱敏幂等")

    redactor = Redactor(secrets=[], paths=[])
    apostrophe_tail_paths = (
        redactor.sensitive("/Users/alice/O'Brien'/SENTINEL.pdf"),
        redactor.sensitive(r"C:\Users\alice\O'Brien'\SENTINEL.pdf"),
        redactor.sensitive("/Users/alice/O' Secret/resume.pdf"),
        redactor.sensitive("/Users/alice/O'Brien' SENTINEL.pdf"),
        redactor.sensitive(r"C:\Users\alice\O' Secret\resume.pdf"),
        redactor.sensitive(r"C:\Users\alice\O'Brien' SENTINEL.pdf"),
    )
    checked += _expect_value(
        apostrophe_tail_paths, (PATH_MARK,) * 6,
        "路径段尾撇号完整脱敏")
    checked += _expect_value(
        redactor.counts["paths"], 6, "路径段尾撇号计数")
    checked += _expect_value(
        tuple(redactor.sensitive(output) for output in apostrophe_tail_paths),
        apostrophe_tail_paths, "路径段尾撇号二次脱敏幂等")

    redactor = Redactor(secrets=[], paths=[])
    quoted_path_punctuation = (
        redactor.sensitive("'C:\\Users\\bob', next"),
        redactor.sensitive("'C:\\Users\\bob'; next"),
        redactor.sensitive("'C:\\Users\\bob'. next"),
        redactor.sensitive("'/Users/alice/report.pdf', next"),
    )
    quoted_path_expected = (
        f"'{PATH_MARK}', next",
        f"'{PATH_MARK}'; next",
        f"'{PATH_MARK}'. next",
        f"'{PATH_MARK}', next",
    )
    checked += _expect_value(
        quoted_path_punctuation, quoted_path_expected,
        "引号包裹路径保留闭合引号与后续 ASCII 标点")
    checked += _expect_value(
        redactor.counts["paths"], 4, "引号包裹路径标点计数")
    checked += _expect_value(
        tuple(redactor.sensitive(output) for output in quoted_path_punctuation),
        quoted_path_expected, "引号包裹路径标点二次脱敏幂等")

    redactor = Redactor(secrets=[], paths=[])
    quoted_continuations = (
        redactor.sensitive("'C:\\Users\\bob', SENTINEL.pdf"),
        redactor.sensitive("'/Users/alice/report.pdf', SENTINEL.pdf"),
    )
    checked += _expect_value(
        quoted_continuations, (f"'{PATH_MARK}",) * 2,
        "引号包裹路径后的敏感延续 token 一并脱敏")
    checked += _expect_value(
        (redactor.counts["paths"],
         any("SENTINEL" in output for output in quoted_continuations)),
        (2, False), "引号包裹路径延续 token 不泄漏")

    redactor = Redactor(secrets=[], paths=[])
    punctuated_continuations = (
        redactor.sensitive("'C:\\Users\\bob', SENTINEL.pdf, next"),
        redactor.sensitive("'C:\\Users\\bob', SENTINEL.pdf."),
        redactor.sensitive("'C:\\Users\\bob', (SENTINEL.pdf)"),
        redactor.sensitive("'/Users/alice/report.pdf', SENTINEL.pdf;"),
        redactor.sensitive(r"C:\Users\alice\bob SENTINEL.pdf, next"),
        redactor.sensitive("'/Users/alice/O' secret.pdf'"),
        redactor.sensitive("'/Users/alice/O'/ sentinel.pdf'"),
    )
    punctuated_expected = (
        f"'{PATH_MARK} next",
        f"'{PATH_MARK}",
        f"'{PATH_MARK}",
        f"'{PATH_MARK}",
        f"{PATH_MARK} next",
        f"'{PATH_MARK}",
        f"'{PATH_MARK}",
    )
    checked += _expect_value(
        punctuated_continuations, punctuated_expected,
        "带尾部标点与撇号的小写路径延续一并脱敏")
    checked += _expect_value(
        (redactor.counts["paths"],
         any(any(token in output for token in (
             "SENTINEL", "secret.pdf", "sentinel.pdf"))
             for output in punctuated_continuations)),
        (7, False), "带标点路径延续计数且不泄漏")
    checked += _expect_value(
        tuple(redactor.sensitive(output) for output in punctuated_continuations),
        punctuated_expected, "带标点路径延续二次脱敏幂等")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.sensitive("/Users/alice/" + "'" * 40_000 + "a"),
        PATH_MARK, "长撇号串路径完整脱敏")

    redactor = Redactor(secrets=[], paths=[])
    multiline_env = (
        redactor.sensitive("FOO=\n\nSENTINEL_ENV"),
        redactor.sensitive("FOO\n\n=SENTINEL_ENV"),
    )
    checked += _expect_value(
        multiline_env, (f"FOO={ENV_MARK}", f"FOO={ENV_MARK}"),
        "多换行环境变量赋值")
    checked += _expect_value(
        redactor.counts["environment"], 2, "多换行环境变量赋值计数")

    redactor = Redactor(secrets=[], paths=[])
    redactor.collect_personal({"data": {
        "name": "张三", "mobile_phone": "13900139000",
        "Geek_Name": "李四", "email": "a@b.co"}})
    redactor.finalize()
    checked += _expect_value(
        redactor.pii_values, ["13900139000", "a@b.co", "张三", "李四"], "个人信息收集")

    redactor = Redactor(secrets=[], paths=[])
    redactor.collect_personal({"name": True, "geek_name": "张",
                               "realname": " 王五 ", "nickname": "王五"})
    redactor.finalize()
    checked += _expect_value(redactor.pii_values, ["王五"], "个人信息值边界")

    redactor = Redactor(secrets=[], paths=[])
    redactor.collect_personal({"phone": 13800138000, "wechat": 1.5})
    redactor.finalize()
    checked += _expect_value(redactor.pii_values, ["13800138000", "1.5"], "数值个人信息")

    redactor = Redactor(secrets=[], paths=[])
    redactor.collect_personal({"name": "x" * 4_000})
    redactor.collect_personal({"name": "x" * 4_001})
    checked += _expect_value(
        [len(value) for value in redactor.pii_values], [4_000], "个人信息长度上限")

    redactor = Redactor(secrets=[], paths=[])
    redactor.collect_personal({"name": "张三"}, depth=33)
    checked += _expect_value(redactor.pii_values, [], "个人信息深度上限")

    redactor = Redactor(secrets=[], paths=[])
    for index in range(MAX_PII_VALUES + 1):
        redactor.collect_personal({"name": f"v{index:04d}"})
    checked += _expect_value(len(redactor.pii_values), MAX_PII_VALUES, "个人信息总量上限")
    checked += _expect_value("v3999" in redactor.pii_values, True, "上限内保留")
    checked += _expect_value("v4000" in redactor.pii_values, False, "上限外丢弃")

    redactor = Redactor(secrets=[], paths=[])
    redactor.collect_personal({"name": "张三"})
    redactor.collect_personal({"name": "张三丰"})
    redactor.finalize()
    checked += _expect_value(
        redactor.personal("张三丰 的简历"), f"{PII_MARK} 的简历", "长值优先")
    checked += _expect_value(redactor.counts["personalInfo"], 1, "长值优先计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.personal("联系 a.b+c@example.co 谢谢"),
        f"联系 {PII_MARK} 谢谢", "邮箱")
    checked += _expect_value(redactor.personal("+86 138-0013-8000"), PII_MARK, "手机号区号")
    checked += _expect_value(
        redactor.personal("电话 138 0013 8000"), f"电话 {PII_MARK}", "手机号空格")
    # 生成标识（十六进制 id）里的连续数字不能被当成手机号截断；手机号紧邻 ASCII 字母时
    # 也不按手机号处理，但标点或空白边界仍应整段打码。
    identifier_redactor = Redactor(secrets=[], paths=[])
    for identifier in ("a13733949122", "c13800138000x", "deadbeef13733949122"):
        checked += _expect_value(
            identifier_redactor.personal(identifier), identifier, "标识内数字不按手机号打码")
    checked += _expect_value(
        identifier_redactor.personal("tel:13800138000"), f"tel:{PII_MARK}", "标点边界手机号")
    checked += _expect_value(identifier_redactor.counts["personalInfo"], 1, "标识手机号计数")
    checked += _expect_value(
        redactor.personal("身份证 110101199003071234 完"),
        f"身份证 {PII_MARK} 完", "身份证号")
    # Unicode 16.0 新增数字（U+10D44）在 3.14 属于 \d / \w；数字类与词边界固定 ASCII 后，
    # 新增数字构成的串不再按手机号 / 身份证脱敏，紧邻新增数字的凭据仍完整脱敏。
    unicode_redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(unicode_redactor.personal("13\U00010D4412345678"),
                             "13\U00010D4412345678", "非 ASCII 手机号")
    checked += _expect_value(unicode_redactor.personal("\U00010D44" * 18),
                             "\U00010D44" * 18, "非 ASCII 身份证")
    checked += _expect_value(unicode_redactor.personal("abc\U00010D44@example.com"),
                             PII_MARK, "含新增数字的邮箱")
    checked += _expect_value(unicode_redactor.counts["personalInfo"], 1, "新增字符个人信息计数")
    checked += _expect_value(unicode_redactor.sensitive("\U00010D44sk-abcdefgh1234"),
                             f"\U00010D44{SECRET_MARK}", "新增数字前缀 sk")
    checked += _expect_value(unicode_redactor.sensitive("\U00010D44" + "A" * 39 + "1"),
                             f"\U00010D44{SECRET_MARK}", "新增数字前缀长 token")
    checked += _expect_value(unicode_redactor.counts["secrets"], 2, "新增字符凭据计数")
    checked += _expect_value(
        redactor.personal("微信号：abc_12345"), f"微信号：{PII_MARK}", "微信号")
    checked += _expect_value(
        redactor.personal("微信号 12345678"), f"微信号 {PII_MARK}", "数字开头微信号")
    checked += _expect_value(
        redactor.personal("wx: 1234567"), f"wx: {PII_MARK}", "数字开头微信短号")
    checked += _expect_value(
        redactor.personal("订单号 2026122312345"), "订单号 2026122312345", "无前缀数字串不打码")
    checked += _expect_value(redactor.counts["personalInfo"], 7, "个人信息计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(redactor.text(None), "", "空值文本")
    checked += _expect_value(redactor.text(123), "", "数值文本")

    redactor = Redactor(secrets=[], paths=[])
    redactor.collect_personal({"name": "张三"})
    redactor.finalize()
    checked += _expect_value(
        redactor.text("张三 联系 a@b.co，sk-abcdefgh1234"),
        f"{PII_MARK} 联系 {PII_MARK}，{SECRET_MARK}", "文本组合管线")
    checked += _expect_value(redactor.counts["secrets"], 1, "文本组合凭据计数")
    checked += _expect_value(redactor.counts["personalInfo"], 2, "文本组合个人信息计数")

    redactor = Redactor(secrets=[], paths=[])
    checked += _expect_value(
        redactor.text("x" * 20, limit=10),
        "x" * 10 + "\n…（本段已截断：原长 20 字符，仅保留前 10 字符）", "文本截断")
    checked += _expect_value(redactor.text("x" * 10, limit=10), "x" * 10, "截断边界")

    redactor = Redactor(secrets=[], paths=[])
    clipped = redactor.text("y" * (MAX_TEXT_CHARS + 1))
    checked += _expect_value(
        (clipped.startswith("y" * MAX_TEXT_CHARS),
         clipped.endswith(
             f"原长 {MAX_TEXT_CHARS + 1:,} 字符，仅保留前 {MAX_TEXT_CHARS:,} 字符）")),
        (True, True), "默认截断上限")

    checked += _expect_value(
        (_continues_path("resume.pdf", previous_upper=False),
         _continues_path("文件.txt", previous_upper=False),
         _continues_path("x/y", previous_upper=False),
         _continues_path("Search", previous_upper=True),
         _continues_path("search", previous_upper=True),
         _continues_path("Search", previous_upper=False)),
        (True, True, True, True, False, False), "路径延续判定")

    checked += _expect_value(
        (_last_path_segment("/Users/Alice/resume.pdf"),
         _last_path_segment("/Users/Alice/"),
         _last_path_segment("resume.pdf")),
        ("resume.pdf", "Alice", "resume.pdf"), "POSIX 末段")
    checked += _expect_value(
        (_last_path_segment("C:\\Users\\Alice\\resume.pdf"),
         _last_path_segment("C:\\Users\\Alice\\"),
         _last_path_segment("a/b\\c")),
        ("resume.pdf", "Alice", "c"), "Windows 末段")
    checked += _expect_value(
        (_last_path_segment("/"), _last_path_segment("//"), _last_path_segment(""),
         _last_path_segment("C:\\")),
        ("", "", "", "C:"), "退化末段")

    checked += _expect_value(
        (_wire_bytes("abc"), _wire_bytes("汉"), _wire_bytes('"'), _wire_bytes("\\"),
         _wire_bytes("\ud800"), _wire_bytes("😀")),
        (5, 5, 4, 4, 5, 6), "传输字节计量")

    checked += _expect_value(
        _path_end("/etc 只是单段根", 0, 4), 4, "路径正文停止")
    continued = "/tmp/a" + "".join(f" /x{index}" for index in range(10))
    checked += _expect_value(_path_end(continued, 0, 6), 6 + 8 * 4, "路径续接上限")

    checked += _expect_value(
        (_short_text("abc", 5), _short_text("", 5), _short_text("abcdef", 5),
         _short_text(5, 5), _short_text("ab", 2)),
        ("abc", None, None, None, "ab"), "短文本边界")

    checked += _expect_value(
        (_status_text("ok", default="missing"), _status_text(None, default="missing"),
         _status_text("", default="missing"), _status_text("x" * 65, default="missing"),
         _status_text("x" * 64, default="missing")),
        ("ok", "missing", "unknown", "unknown", "x" * 64), "状态文本边界")

    checked += _expect_value(
        (_normalize_key("Geek_Name"), _normalize_key("手机 号"),
         _normalize_key("EMAIL"), _normalize_key(5)),
        ("geekname", "手机号", "email", "5"), "字段归一化")

    checked += _known_secrets_check()
    checked += _known_paths_check()
    checked += _bounded_queue_checks()
    return checked


def _tree_snapshot(root: Path) -> list[tuple[str, int]]:
    return sorted(
        (path.relative_to(root).as_posix(), path.stat().st_size)
        for path in root.rglob("*")
        if path.is_file()
    )


def _expect_export_error(call, expected: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != expected:
            raise ValueError(
                f"会话导出隐私行为变化 {label}：错误文案 {str(error)!r}，期望 {expected!r}"
            ) from None
        return 1
    raise ValueError(f"会话导出隐私行为变化 {label}：未抛出 ValueError")


def _export_thread_checks() -> int:
    # 端到端只读对照：真实 SessionStore 走完 export_thread，核对投影、脱敏、
    # 截断、参数拒绝与“导出前后目录清单不变”。
    checked = 0
    version = "0.0.0-check"
    # 该值不被通用令牌模式命中，只能经显式凭据接入被替换，才能验证接线。
    secret = "knownsecret42"
    path = "/Users/Alice/resume.pdf"
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        store = SessionStore(root / "sessions")
        thread_id = store.create("导出探针")["id"]
        store.append(thread_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        store.append(thread_id, Entry(
            type="item", id="item-1",
            payload={"kind": "userMessage", "turnId": "turn-1",
                     "text": f"你好 {secret}，附件见 {path}"}))
        store.append(thread_id, Entry(
            type="item", id="item-2",
            payload={"kind": "agentMessage", "turnId": "turn-1",
                     "status": "completed", "text": "收到。"}))
        before = _tree_snapshot(root)
        document = export_thread(
            store, thread_id, branch=False, fmt="json", include_tool_results=True,
            max_bytes=MIN_EXPORT_BYTES, server_version=version,
            secrets=(secret,), paths=(path,))
        checked += _expect_value(
            (document["threadId"], document["format"], document["view"],
             document["mediaType"], document["toolResults"]),
            (thread_id, "json", "log", "application/json", "included"), "JSON 投影")
        checked += _expect_value(
            document["suggestedFileName"],
            f"boss-harness-session-{thread_id}-log.json", "JSON 文件名")
        checked += _expect_value(
            (document["turnCount"], document["exportedTurnCount"], document["truncated"]),
            (1, 1, False), "回合计数")
        checked += _expect_value(
            (document["bytes"], document["maxBytes"]),
            (len(document["content"].encode("utf-8")), MIN_EXPORT_BYTES), "字节计量")
        checked += _expect_value(
            json.loads(document["content"])["schema"], EXPORT_SCHEMA, "导出 schema")
        checked += _expect_value(
            (secret in document["content"], SECRET_MARK in document["content"]),
            (False, True), "凭据不落文")
        checked += _expect_value(
            (path in document["content"], PATH_MARK in document["content"]),
            (False, True), "路径不落文")
        checked += _expect_value(
            (document["redactions"]["secrets"] >= 1,
             document["redactions"]["paths"] >= 1,
             document["redactions"]["environment"] == 0),
            (True, True, True), "脱敏计数")
        branch = export_thread(
            store, thread_id, branch=True, fmt="markdown", include_tool_results=False,
            max_bytes=DEFAULT_EXPORT_BYTES, server_version=version)
        checked += _expect_value(
            (branch["view"], branch["mediaType"], branch["toolResults"]),
            ("branch", "text/markdown", "omitted"), "Markdown 投影")
        checked += _expect_value(
            branch["suggestedFileName"],
            f"boss-harness-session-{thread_id}-branch.md", "Markdown 文件名")
        checked += _expect_value(
            branch["content"].startswith("# BOSS Harness 会话导出"), True, "Markdown 标题")
        page = export_thread(
            store, thread_id, branch=False, fmt="html", include_tool_results=False,
            max_bytes=MIN_EXPORT_BYTES, server_version=version)
        checked += _expect_value(
            (page["mediaType"], page["suggestedFileName"].endswith(".html")),
            ("text/html", True), "HTML 投影")
        checked += _expect_value(
            page["content"].startswith("<!doctype html>"), True, "HTML 声明")
        checked += _expect_value(_tree_snapshot(root), before, "导出只读")
    # JSON 形式的平台凭据（#4748）在三种默认导出格式中都不落原值、计数递增。
    with tempfile.TemporaryDirectory() as directory:
        json_cred_id = "S3CRETVALUE12345"
        zp_token_value = "ZPTOKEN12345"
        store = SessionStore(Path(directory) / "sessions")
        json_cred_thread = store.create("JSON 凭据探针")["id"]
        json_cred_text = (
            f'请求头 {{\"wt2\":\"{json_cred_id}\",\"__zp_stoken__\":\"{zp_token_value}\"}} 已发出'
        )
        store.append(json_cred_thread, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        store.append(json_cred_thread, Entry(
            type="item", id="item-cred",
            payload={"kind": "userMessage", "turnId": "turn-1", "text": json_cred_text}))
        before_cred = _tree_snapshot(Path(directory))
        for fmt in ("markdown", "json", "html"):
            exported = export_thread(
                store, json_cred_thread, branch=False, fmt=fmt, include_tool_results=False,
                max_bytes=MIN_EXPORT_BYTES, server_version=version)
            visible = (unescape(exported["content"]) if fmt == "html"
                       else exported["content"])
            counted = (json.loads(exported["content"])["redaction"]["counts"]
                       if fmt == "json" else exported["redactions"])
            checked += _expect_value(
                (json_cred_id in visible, zp_token_value in visible,
                 visible.count(SECRET_MARK)),
                (False, False, 2 if fmt != "json" else 3),
                f"JSON 凭据不落原值（{fmt}）")
            # 条目正文与渲染前的元数据兜底各脱敏一次，两个凭据各计 2 处。
            checked += _expect_value(
                counted["secrets"], 4, f"JSON 凭据计数（{fmt}）")
        checked += _expect_value(_tree_snapshot(Path(directory)), before_cred,
                                 "JSON 凭据导出只读")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        tail_id = store.create("尾段脱敏")["id"]
        tail_text = "\n".join([
            r"path_control: C:\Users\bob-control\resume-control.pdf",
            r"path_backslash: C:\Users\O'Brien\resume.pdf",
            r"path_forward: C:/Users/O'Brien/resume.pdf",
            r"path_unc: \\server\share\O'Brien\resume.pdf",
            'env_control: BAR="alpha bravo charlie"',
            'env_double: FOO="a\\"correct horse battery"',
            "env_single: BAZ='a\\'correct horse battery'",
            'env_quoted_comma: ZONE_DOUBLE="zulu yankee xray", keep this',
            "env_quoted_semicolon: ZONE_SINGLE='zulu yankee xray';keep this",
            "env_quoted_dot: ZONE_DOT='zulu yankee xray'. Keep this",
            "env_quoted_chinese: ZONE_CN='zulu yankee xray'，继续说明",
            'env_multiline: API_KEY="line1\nline2secret"',
            "path_chinese_tail: /Users/alice/report.pdf，继续说明",
            "path_semicolon_tail: /Users/alice/report.pdf;keep this",
            "path_dot_tail: /Users/alice/report.pdf. Keep this",
            "path_chinese_period_tail: /Users/alice/report.pdf。请查收",
            "path_markdown: `/Users/alice/report.pdf`",
            "plain: O'Brien still appears",
            'json: {"FOO": "alpha bravo charlie"}',
            "yaml: FOO: alpha bravo charlie",
            "regression_comma: /Users/alice/My,Secret/resume.pdf",
            "regression_semicolon: /Users/alice/My;Secret/resume.pdf",
            "regression_parent: /Users/alice/../secret/resume.pdf",
            r"regression_win_comma: C:\Users\alice\My,Secret\resume.pdf",
            "regression_env_multiline: FOO=\n\nSENTINEL_ENV",
            "regression_posix_bang: /Users/alice/My!Secret/resume.pdf",
            "regression_posix_question: /Users/alice/My?Secret/resume.pdf",
            r"regression_win_colon: C:\Users\alice\file.txt:SENTINEL",
            r"regression_win_question: C:\Users\alice\secret-?.pdf",
            r"regression_win_wildcard: C:\Users\alice\*.pdf",
            r"regression_win_colon_segment: C:\Users\alice\a:b\c.pdf",
            r"regression_unc_colon: \\server\share\a:b\c.pdf",
            "regression_apostrophe_tail: /Users/alice/O'Brien'/SENTINEL.pdf",
            r"regression_win_apostrophe_tail: C:\Users\alice\O'Brien'\SENTINEL.pdf",
            "regression_apostrophe_space: /Users/alice/O' Secret/resume.pdf",
            "regression_apostrophe_literal: /Users/alice/O'Brien' SENTINEL.pdf",
            r"regression_win_apostrophe_space: C:\Users\alice\O' Secret\resume.pdf",
            "regression_quoted_comma: 'C:\\Users\\bob', next",
            "regression_quoted_semicolon: 'C:\\Users\\bob'; next",
            "regression_quoted_dot: 'C:\\Users\\bob'. next",
            "regression_quoted_continuation: 'C:\\Users\\bob', /SENTINEL.pdf",
            "regression_quoted_continuation_punct: 'C:\\Users\\bob', SENTINEL.pdf, next",
            "regression_apostrophe_lowercase: '/Users/alice/O' secret.pdf'",
            r"regression_unquoted_continuation_punct: C:\Users\alice\bob SENTINEL.pdf, next",
        ])
        store.append(tail_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        store.append(tail_id, Entry(
            type="item", id="item-tail",
            payload={"kind": "userMessage", "turnId": "turn-1", "text": tail_text}))
        tail_exports = {
            fmt: export_thread(
                store, tail_id, branch=False, fmt=fmt, include_tool_results=False,
                max_bytes=DEFAULT_EXPORT_BYTES, server_version=version)
            for fmt in ("markdown", "json", "html")
        }
        expected_tail_counts = {"secrets": 0, "environment": 9, "paths": 32, "personalInfo": 0}
        for fmt, exported in tail_exports.items():
            if fmt == "json":
                tail_document = json.loads(exported["content"])
                visible = tail_document["turns"][0]["entries"][0]["text"]
                counted = tail_document["redaction"]["counts"]
            else:
                visible = unescape(exported["content"]) if fmt == "html" else exported["content"]
                counted = exported["redactions"]
            checked += _expect_value(counted, expected_tail_counts, f"尾段脱敏计数（{fmt}）")
            checked += _expect_value(
                (counted["paths"], counted["environment"]),
                (visible.count(PATH_MARK), visible.count(ENV_MARK)),
                f"尾段脱敏计数与可见标记一致（{fmt}）")
            checked += _expect_value(
                any(token in visible for token in (
                    "bob-control", "resume-control.pdf", "Brien\\resume.pdf",
                    "Brien/resume.pdf", "correct horse battery", "zulu yankee xray",
                    "line2secret", "/Users/alice/report.pdf", "My,Secret", "My;Secret",
                    "secret/resume.pdf", "..\\secret\\resume.pdf", "SENTINEL_ENV",
                    "SENTINEL", "My!Secret", "My?Secret", "secret-?", "*.pdf",
                    "file.txt:SENTINEL", "a:b", "bob", "secret.pdf", "sentinel.pdf")),
                False, f"尾段不泄漏（{fmt}）")
            checked += _expect_value(
                all(token in visible for token in (
                    "plain: O'Brien still appears",
                    f"env_quoted_comma: ZONE_DOUBLE={ENV_MARK}, keep this",
                    f"env_quoted_semicolon: ZONE_SINGLE={ENV_MARK};keep this",
                    f"env_quoted_dot: ZONE_DOT={ENV_MARK}. Keep this",
                    f"env_quoted_chinese: ZONE_CN={ENV_MARK}，继续说明",
                    f"path_chinese_tail: {PATH_MARK}，继续说明",
                    f"path_semicolon_tail: {PATH_MARK} this",
                    f"path_dot_tail: {PATH_MARK} Keep this",
                    f"path_chinese_period_tail: {PATH_MARK}。请查收",
                    f"path_markdown: `{PATH_MARK}`",
                    'json: {"FOO": "alpha bravo charlie"}',
                    "yaml: FOO: alpha bravo charlie",
                    f"regression_posix_bang: {PATH_MARK}",
                    f"regression_posix_question: {PATH_MARK}",
                    f"regression_win_colon: {PATH_MARK}",
                    f"regression_win_question: {PATH_MARK}",
                    f"regression_win_wildcard: {PATH_MARK}",
                    f"regression_win_colon_segment: {PATH_MARK}",
                    f"regression_unc_colon: {PATH_MARK}",
                    f"regression_apostrophe_tail: {PATH_MARK}",
                    f"regression_win_apostrophe_tail: {PATH_MARK}",
                    f"regression_apostrophe_space: {PATH_MARK}",
                    f"regression_apostrophe_literal: {PATH_MARK}",
                    f"regression_win_apostrophe_space: {PATH_MARK}",
                    f"regression_quoted_comma: '{PATH_MARK}', next",
                    f"regression_quoted_semicolon: '{PATH_MARK}'; next",
                    f"regression_quoted_dot: '{PATH_MARK}'. next",
                    f"regression_quoted_continuation: '{PATH_MARK}",
                    f"regression_quoted_continuation_punct: '{PATH_MARK} next",
                    f"regression_apostrophe_lowercase: '{PATH_MARK}",
                    f"regression_unquoted_continuation_punct: {PATH_MARK} next")),
                True, f"非路径与非赋值正文保留（{fmt}）")
        marker_id = store.create("既有标记尾段")["id"]
        marker_text = "\n".join([
            f"env_marker_prefix: REGION={ENV_MARK}correct-horse-battery",
            f"env_marker_only: REGION={ENV_MARK}",
            f"env_marker_comma_keep: REGION2={ENV_MARK}, keep this",
            f"env_marker_comma_join: REGION3={ENV_MARK},keep this",
            f"env_marker_semicolon_join: REGION4={ENV_MARK};keep this",
            f"env_marker_dot_keep: REGION5={ENV_MARK}. Keep this",
            f'env_marker_quote: REGION6={ENV_MARK}"correct horse battery"',
            f'env_marker_comma_quote: REGION7={ENV_MARK}, "correct horse battery"',
            f"env_marker_unicode_quote: REGION8={ENV_MARK}，“correct horse battery”",
            f"env_marker_nbsp: REGION9={ENV_MARK}\u00a0correct horse battery",
            f"env_marker_em_space: REGION10={ENV_MARK}\u2003correct horse battery",
            f"env_marker_ideographic_space: REGION11={ENV_MARK}\u3000correct horse battery",
            f"env_marker_tab: REGION12={ENV_MARK}\tcorrect horse battery",
            f"env_marker_sep_nbsp: REGION13={ENV_MARK}, \u00a0correct horse battery",
            f"path_marker_prefix: {PATH_MARK}correct-horse-battery",
            f"path_marker_absolute: {PATH_MARK}/Users/alice/marker-tail.pdf",
            f"path_marker_nbsp: {PATH_MARK}\u00a0correct-horse-battery",
            f"path_marker_em_space: {PATH_MARK}\u2003correct-horse-battery",
            f"path_marker_ideographic_space: {PATH_MARK}\u3000correct-horse-battery",
            f"path_marker_tab: {PATH_MARK}\tcorrect-horse-battery",
            f"path_marker_period_keep: {PATH_MARK}。请查收",
            f"path_marker_comma_keep: {PATH_MARK}, keep this",
            f"path_marker_semicolon_join: {PATH_MARK};keep this",
            f"path_marker_markdown: `{PATH_MARK}`",
        ])
        store.append(marker_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        store.append(marker_id, Entry(
            type="item", id="item-marker",
            payload={"kind": "userMessage", "turnId": "turn-1", "text": marker_text}))
        marker_export = export_thread(
            store, marker_id, branch=False, fmt="json", include_tool_results=False,
            max_bytes=DEFAULT_EXPORT_BYTES, server_version=version)
        marker_document = json.loads(marker_export["content"])
        marker_visible = marker_document["turns"][0]["entries"][0]["text"]
        marker_counts = marker_document["redaction"]["counts"]
        checked += _expect_value(
            marker_counts, {"secrets": 0, "environment": 9, "paths": 6, "personalInfo": 0},
            "既有标记仅对失败关闭尾段计数")
        checked += _expect_value(
            (marker_visible.count(ENV_MARK), marker_visible.count(PATH_MARK)),
            (14, 10), "既有标记全部保留")
        checked += _expect_value(
            all(token in marker_visible for token in (
                f"env_marker_only: REGION={ENV_MARK}",
                f"env_marker_comma_keep: REGION2={ENV_MARK}, keep this",
                f"env_marker_comma_join: REGION3={ENV_MARK},keep this",
                f"env_marker_semicolon_join: REGION4={ENV_MARK};keep this",
                f"env_marker_dot_keep: REGION5={ENV_MARK}. Keep this",
                f"path_marker_period_keep: {PATH_MARK}。请查收",
                f"path_marker_comma_keep: {PATH_MARK}, keep this",
                f"path_marker_semicolon_join: {PATH_MARK};keep this",
                f"path_marker_markdown: `{PATH_MARK}`")),
            True, "既有标记普通尾段保留")
        checked += _expect_value(
            any(token in marker_visible for token in (
                "correct-horse-battery", "correct horse battery", "marker-tail.pdf")),
            False, "既有标记失败关闭尾段不泄漏")
        marker_idempotent = Redactor(secrets=[], paths=[])
        checked += _expect_value(
            (marker_idempotent.sensitive(marker_visible), marker_idempotent.counts),
            (marker_visible, {"secrets": 0, "environment": 0, "paths": 0, "personalInfo": 0}),
            "既有标记导出二次脱敏幂等")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        tool_id = store.create("工具结果 JSON 尾段")["id"]
        store.append(tool_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        store.append(tool_id, Entry(
            type="item", id="tool-json",
            payload={"kind": "toolCall", "turnId": "turn-1", "toolName": "boss_geek",
                     "status": "completed", "toolArguments": {"query": "x"},
                     "result": {"ok": True, "data": {
                         "summary": '配置见/Users/alice/secret"引号后文',
                         "tail": 'ZONE="alpha bravo";keep this',
                         "posix_apostrophe": "/Users/alice/O'Brien'/SENTINEL.pdf",
                         "posix_apostrophe_space": "/Users/alice/O' Secret/resume.pdf",
                         "windows_apostrophe": r"C:\Users\alice\O'Brien'\SENTINEL.pdf",
                         "windows_question": r"C:\Users\alice\secret-?.pdf",
                         "windows_wildcard": r"C:\Users\alice\*.pdf",
                         "windows_colon": r"C:\Users\alice\a:b\c.pdf",
                         "unc_colon": r"\\server\share\a:b\c.pdf",
                         "quoted_windows": "'C:\\Users\\bob', next",
                         "quoted_continuation": "'C:\\Users\\bob', /SENTINEL.pdf",
                         "punctuated_continuation":
                             "'C:\\Users\\bob', SENTINEL.pdf, next",
                     }}}))
        exported = export_thread(
            store, tool_id, branch=False, fmt="json", include_tool_results=True,
            max_bytes=MIN_EXPORT_BYTES, server_version=version)
        document = json.loads(exported["content"])
        inner_text = document["turns"][0]["entries"][0]["result"]["text"]
        inner = json.loads(inner_text)
        checked += _expect_value(
            inner["data"],
            {"summary": f'配置见{PATH_MARK}"引号后文',
             "tail": f"ZONE={ENV_MARK};keep this",
             "posix_apostrophe": PATH_MARK,
             "posix_apostrophe_space": PATH_MARK,
             "windows_apostrophe": PATH_MARK,
             "windows_question": PATH_MARK,
             "windows_wildcard": PATH_MARK,
             "windows_colon": PATH_MARK,
             "unc_colon": PATH_MARK,
             "quoted_windows": f"'{PATH_MARK}', next",
             "quoted_continuation": f"'{PATH_MARK}",
             "punctuated_continuation": f"'{PATH_MARK} next"},
            "工具结果内层 JSON 尾段脱敏后仍可解析")
        checked += _expect_value(
            any(token in exported["content"] for token in (
                "/Users/alice/secret", "alpha bravo", "SENTINEL", "secret-?",
                "*.pdf", "a:b", "bob", "O' Secret")),
            False, "工具结果内层 JSON 不泄漏明文")
        checked += _expect_value(
            (exported["redactions"]["paths"], inner_text.count(PATH_MARK)),
            (11, 11), "工具结果单次脱敏覆盖尾段撇号与 Windows 路径字符")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        empty_id = store.create("空会话")["id"]
        empty_exports = {
            fmt: export_thread(
                store, empty_id, branch=False, fmt=fmt, include_tool_results=False,
                max_bytes=MIN_EXPORT_BYTES, server_version=version)
            for fmt in ("markdown", "json", "html")
        }
        empty = empty_exports["json"]
        checked += _expect_value(
            (empty["turnCount"], empty["exportedTurnCount"], empty["truncated"],
             empty["redactions"]),
            (0, 0, False,
             {"secrets": 0, "environment": 0, "paths": 0, "personalInfo": 0}), "空会话")
        checked += _expect_value(
            tuple(document["truncated"] for document in empty_exports.values()),
            (False, False, False), "空队列三种格式未截断")
        empty_document = json.loads(empty["content"])
        checked += _expect_value(
            (empty_document["queue"]["totalItems"], empty_document["queue"]["items"],
             "exportedItems" in empty_document["queue"],
             "truncated" in empty_document["queue"],
             "budgetTruncated" in empty_document["queue"]),
            (0, [], False, False, False), "空队列保持旧三键快照")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        budget_id = store.create("队列预算")["id"]
        skill = "技能" * 93 + "x"
        for index in range(20):
            store.append(budget_id, Entry(
                type="queue",
                payload={"id": f"queue-{index:02d}", "status": "paused",
                         "kind": "followUp", "input": f"第 {index} 条输入",
                         "skillIds": [f"{skill}{skill_index}" for skill_index in range(10)]}))
        queue_exports = {
            fmt: export_thread(
                store, budget_id, branch=False, fmt=fmt, include_tool_results=False,
                max_bytes=MIN_EXPORT_BYTES, server_version=version)
            for fmt in ("markdown", "json", "html")
        }
        checked += _expect_value(
            tuple((document["bytes"] <= MIN_EXPORT_BYTES, document["truncated"])
                  for document in queue_exports.values()),
            ((True, True), (True, True), (True, True)), "队列预算三种格式均截断且不超限")
        queue_document = json.loads(queue_exports["json"]["content"])
        queue = queue_document["queue"]
        checked += _expect_value(
            (queue["totalItems"], 0 < len(queue["items"]) < 20,
             queue["truncated"], queue["budgetTruncated"],
             queue_document["truncated"], queue_document["exportedEntries"]),
            (20, True, True, True, True, 0), "队列预算 JSON 截断标记")
        checked += _expect_value(
            {item["status"] for item in queue["items"]}, {"paused"}, "队列预算保留暂停状态")
        checked += _expect_value(
            ("消息队列超出导出上限" in queue_exports["markdown"]["content"],
             "受导出上限限制仅列出" in queue_exports["markdown"]["content"],
             "消息队列超出导出上限" in queue_exports["html"]["content"],
             queue_exports["html"]["content"].endswith("</footer></body></html>\n")),
            (True, True, True, True), "队列预算 Markdown / HTML 标记")
        queue_default = {
            fmt: export_thread(
                store, budget_id, branch=False, fmt=fmt, include_tool_results=False,
                max_bytes=DEFAULT_EXPORT_BYTES, server_version=version)
            for fmt in ("markdown", "json", "html")
        }
        checked += _expect_value(
            tuple((document["truncated"], document["bytes"] > MIN_EXPORT_BYTES)
                  for document in queue_default.values()),
            ((False, True), (False, True), (False, True)), "队列默认预算不回归")
        default_document = json.loads(queue_default["json"]["content"])
        checked += _expect_value(
            (len(default_document["queue"]["items"]),
             "exportedItems" in default_document["queue"],
             "truncated" in default_document["queue"],
             "budgetTruncated" in default_document["queue"]),
            (20, False, False, False), "队列默认预算保持旧三键快照")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        mixed_id = store.create("历史与队列")["id"]
        store.append(mixed_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        for index in range(60):
            store.append(mixed_id, Entry(
                type="item", id=f"item-{index}",
                payload={"kind": "agentMessage", "turnId": "turn-1",
                         "status": "completed", "text": f"{index:03d} " + "x" * 900}))
        for index in range(20):
            store.append(mixed_id, Entry(
                type="queue",
                payload={"id": f"mixed-{index:02d}",
                         "status": "paused" if index < 8 else "queued",
                         "kind": "followUp", "input": f"第 {index} 条输入",
                         "skillIds": [f"{skill}{skill_index}" for skill_index in range(10)]}))
        mixed = export_thread(
            store, mixed_id, branch=False, fmt="json", include_tool_results=False,
            max_bytes=MIN_EXPORT_BYTES, server_version=version)
        mixed_document = json.loads(mixed["content"])
        checked += _expect_value(
            (mixed["bytes"] <= MIN_EXPORT_BYTES, mixed["truncated"],
             mixed_document["exportedEntries"] < mixed_document["totalEntries"],
             len(mixed_document["queue"]["items"]) < mixed_document["queue"]["totalItems"],
             mixed_document["queue"]["budgetTruncated"],
             any(item["status"] == "paused" for item in mixed_document["queue"]["items"])),
            (True, True, True, True, True, True), "历史与队列混合时两侧同时裁剪")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        long_id = store.create("长会话")["id"]
        store.append(long_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        for index in range(120):
            store.append(long_id, Entry(
                type="item", id=f"item-{index}",
                payload={"kind": "agentMessage", "turnId": "turn-1",
                         "status": "completed", "text": f"{index:03d} " + "x" * 900}))
        clipped = export_thread(
            store, long_id, branch=False, fmt="json", include_tool_results=False,
            max_bytes=MIN_EXPORT_BYTES, server_version=version)
        clipped_document = json.loads(clipped["content"])
        checked += _expect_value(
            (clipped["truncated"], clipped["bytes"] <= MIN_EXPORT_BYTES,
             clipped["exportedTurnCount"] <= clipped["turnCount"]),
            (True, True, True), "预算截断")
        checked += _expect_value(
            (clipped_document["truncated"],
             clipped_document["exportedEntries"] < clipped_document["totalEntries"]),
            (True, True), "截断标注")
        checked += _expect_export_error(
            lambda: export_thread(
                store, long_id, branch=False, fmt="pdf", include_tool_results=False,
                max_bytes=MIN_EXPORT_BYTES, server_version=version),
            "format 必须是 markdown、json 或 html", "格式校验")
        checked += _expect_export_error(
            lambda: export_thread(
                store, long_id, branch=False, fmt="json", include_tool_results=1,
                max_bytes=MIN_EXPORT_BYTES, server_version=version),
            "includeToolResults 必须是布尔值", "布尔校验")
        for max_bytes in (0, True, MAX_EXPORT_BYTES + 1):
            checked += _expect_export_error(
                lambda max_bytes=max_bytes: export_thread(
                    store, long_id, branch=False, fmt="json", include_tool_results=False,
                    max_bytes=max_bytes, server_version=version),
                f"maxBytes 必须是 {MIN_EXPORT_BYTES} 到 {MAX_EXPORT_BYTES} 的整数",
                f"上限校验 {max_bytes!r}")
        with tempfile.TemporaryDirectory() as directory:
            store = SessionStore(Path(directory) / "sessions")
            ident_id = store.create("标识脱敏")["id"]
            store.append(ident_id, Entry(
                type="turn", payload={"turnId": "turn-1", "status": "completed",
                                      "provider": f"lane-{secret}",
                                      "startedAt": f"start-{secret}",
                                      "completedAt": f"done-{secret}",
                                      "skillIds": [f"skill-{secret}"],
                                      "compactionPolicy": {"enabled": True,
                                                           "model": f"m-{secret}",
                                                           "triggerPercent": 80}}))
            store.append(ident_id, Entry(
                type="item", id=f"item-{secret}",
                payload={"kind": "userMessage", "turnId": "turn-1",
                         "text": "附件",
                         "attachments": [{"mediaType": f"text/{secret}", "bytes": 3}]}))
            store.append(ident_id, Entry(
                type="item", id="item-tool",
                payload={"kind": "toolCall", "turnId": "turn-1",
                         "toolName": f"boss_{secret}", "status": f"weird-{secret}",
                         "errorCode": f"ERR_{secret}",
                         "source": {"ref": f"ref-{secret}", "queriedAt": "2026-01-01T00:00:00Z"},
                         "toolArguments": {"query": "x"}, "result": {"error": "boom"}}))
            store.append(ident_id, Entry(
                type="branch_summary", id=f"entry-{secret}", timestamp=f"ts-{secret}",
                payload={"summary": "摘要", "abandonedTurnIds": [], "targetTurnId": "turn-1"}))
            store.append(ident_id, Entry(
                type="queue",
                payload={"id": f"queue-{secret}", "status": "paused", "kind": "steering",
                         "input": "排队", "failureCode": f"QF-{secret}",
                         "skillIds": [f"qskill-{secret}"]}))
            identifiers = export_thread(
                store, ident_id, branch=False, fmt="json", include_tool_results=True,
                max_bytes=MIN_EXPORT_BYTES, server_version=version, secrets=(secret,))
            checked += _expect_value(
                (secret in identifiers["content"], identifiers["redactions"]["secrets"]),
                (False, 16), "标识、时间、技能与策略字段脱敏（16 处）")
            name = "王小明"
            store.append(ident_id, Entry(
                type="turn", payload={"turnId": "turn-2", "status": "completed",
                                      "provider": f"lane-{name}",
                                      "skillIds": [f"skill-{name}"]}))
            store.append(ident_id, Entry(
                type="item", id=f"item-{name}",
                payload={"kind": "toolCall", "turnId": "turn-2", "toolName": "boss_geek",
                         "status": "completed", "toolArguments": {"query": "x"},
                         "result": {"data": {"name": name}}}))
            pii = export_thread(
                store, ident_id, branch=False, fmt="json", include_tool_results=False,
                max_bytes=MIN_EXPORT_BYTES, server_version=version)
            checked += _expect_value(
                (name in pii["content"], pii["redactions"]["personalInfo"]),
                (False, 3), "标识字段个人信息打码（3 处）")
            store.append(ident_id, Entry(
                type="item", id="item-struct",
                payload={"kind": "toolCall", "turnId": "turn-2", "toolName": "boss_geek",
                         "status": "completed", "toolArguments": {"query": "x"},
                         "result": {"data": {"name": name, name: 1},
                                    "pagination": {"total_kind": f"kind-{name}"}}}))
            structure = export_thread(
                store, ident_id, branch=False, fmt="json", include_tool_results=False,
                max_bytes=MIN_EXPORT_BYTES, server_version=version)
            checked += _expect_value(
                (name in structure["content"], structure["redactions"]["personalInfo"]),
                (False, 6), "结构投影个人信息打码（6 处）")
            store.append(ident_id, Entry(
                type="branch_summary",
                payload={"summary": "摘要", "abandonedTurnIds": ["turn-x"],
                         "targetTurnId": "turn-2", "summaryJobId": f"job-{name}"}))
            store.append(ident_id, Entry(
                type="context_checkpoint",
                payload={"summary": "压缩摘要", "throughTurnId": "turn-2",
                         "origin": "model", "summaryJobId": f"job-{name}"}))
            store.append(ident_id, Entry(
                type="context_summary_usage",
                payload={"provider": "anthropic", "model": "m", "jobId": f"job-{name}",
                         "usage": {"input": 1, "output": 1, "cache_read": 0,
                                   "cache_write": 0}}))
            jobs = export_thread(
                store, ident_id, branch=False, fmt="json", include_tool_results=False,
                max_bytes=MIN_EXPORT_BYTES, server_version=version)
            checked += _expect_value(
                (name in jobs["content"], jobs["redactions"]["personalInfo"]),
                (False, 9), "摘要任务标识个人信息打码（3 处）")
            boundary_pii = "候选" * 30 + "13800138000"
            pii_keys = {
                name: "x",
                "13800138000": "y",
                "candidate@example.com": "z",
                boundary_pii: "w",
            }
            store.append(ident_id, Entry(
                type="item", id="item-pii-keys",
                payload={"kind": "toolCall", "turnId": "turn-2", "toolName": "boss_hr_greet",
                         "status": "failed", "toolArguments": pii_keys,
                         "result": {"ok": False, "error": {"code": "INVALID_PARAM", "message": "bad"}}}))
            key_redacted = export_thread(
                store, ident_id, branch=False, fmt="json", include_tool_results=False,
                max_bytes=MIN_EXPORT_BYTES, server_version=version)
            key_entries = json.loads(key_redacted["content"])["turns"][1]["entries"]
            key_arguments = next(entry["arguments"] for entry in key_entries
                                 if entry.get("itemId") == "item-pii-keys")
            checked += _expect_value(
                (name in key_redacted["content"], "13800138000" in key_redacted["content"],
                 "candidate@example.com" in key_redacted["content"],
                 set(key_arguments), max(len(key) for key in key_arguments)),
                (False, False, False, {PII_MARK, "候选" * 30 + PII_MARK[:4]}, 64),
                "参数键名个人信息先打码再截断")
            checked += _expect_value(
                key_redacted["redactions"]["personalInfo"],
                jobs["redactions"]["personalInfo"] + 4,
                "参数键名个人信息计数（4 处）")
            key_included = export_thread(
                store, ident_id, branch=False, fmt="json", include_tool_results=True,
                max_bytes=MIN_EXPORT_BYTES, server_version=version)
            key_included_entries = json.loads(key_included["content"])["turns"][1]["entries"]
            key_included_arguments = next(entry["arguments"] for entry in key_included_entries
                                          if entry.get("itemId") == "item-pii-keys")
            checked += _expect_value(
                set(key_included_arguments),
                {name, "13800138000", "candidate@example.com", boundary_pii[:64]},
                "包含明文时保留工具参数键名不打码个人信息的既有口径")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        personal_id = store.create("工具与队列字段个人信息")["id"]
        personal_name = "王小明"
        personal_phone = "13800138000"
        store.append(personal_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        store.append(personal_id, Entry(
            type="item", id="collect-personal",
            payload={"kind": "toolCall", "turnId": "turn-1", "toolName": "boss_geek",
                     "status": "completed", "toolArguments": {"query": "x"},
                     "result": {"ok": True, "data": {"name": personal_name}}}))
        store.append(personal_id, Entry(
            type="item", id="personal-fields",
            payload={"kind": "toolCall", "turnId": "turn-1", "toolName": "boss_hr_greet",
                     "status": "completed", "executionState": personal_name,
                     "approval": {"decision": "approve", "decidedAt": personal_phone,
                                  "description": "ok"},
                     "toolArguments": {"query": "x"},
                     "result": {"ok": False, "error": {"code": personal_phone,
                                                       "message": "bad"}}}))
        store.append(personal_id, Entry(
            type="item", id="normal-fields",
            payload={"kind": "toolCall", "turnId": "turn-1", "toolName": "boss_geek",
                     "status": "completed", "executionState": "completed",
                     "approval": {"decision": "approve",
                                  "decidedAt": "2026-01-01T00:00:00Z",
                                  "description": "ok"},
                     "toolArguments": {"query": "x"},
                     "result": {"ok": False, "error": {"code": "", "message": "bad"}}}))
        store.append(personal_id, Entry(
            type="queue",
            payload={"id": personal_name, "status": "paused", "kind": "steering",
                     "input": "排队", "failureCode": personal_phone,
                     "pausedReason": "TURN_NOT_COMPLETED"}))
        store.append(personal_id, Entry(
            type="queue",
            payload={"id": "queue-limit", "status": "paused", "kind": "steering",
                     "input": "边界失败码", "failureCode": "Y" * 120,
                     "pausedReason": "TURN_NOT_COMPLETED"}))
        store.append(personal_id, Entry(
            type="queue",
            payload={"id": "queue-long", "status": "paused", "kind": "steering",
                     "input": "超长失败码", "failureCode": "Z" * 121,
                     "pausedReason": "TURN_NOT_COMPLETED"}))
        exported_formats = {
            fmt: export_thread(
                store, personal_id, branch=False, fmt=fmt, include_tool_results=False,
                max_bytes=DEFAULT_EXPORT_BYTES, server_version=version)
            for fmt in ("json", "markdown", "html")
        }
        for fmt, exported in exported_formats.items():
            checked += _expect_value(
                (personal_name in exported["content"], personal_phone in exported["content"],
                 exported["redactions"]["personalInfo"], PII_MARK in exported["content"]),
                (False, False, 5, True), f"工具与队列字段个人信息打码（{fmt}）")
        document = json.loads(exported_formats["json"]["content"])
        entries = document["turns"][0]["entries"]
        personal_entry = next(entry for entry in entries if entry.get("itemId") == "personal-fields")
        normal_entry = next(entry for entry in entries if entry.get("itemId") == "normal-fields")
        queue_items = {item["queueId"]: item for item in document["queue"]["items"]}
        checked += _expect_value(
            (personal_entry["status"], personal_entry["execution"]["state"],
             personal_entry["approval"]["decidedAt"],
             personal_entry["result"]["error"]["code"],
             queue_items[PII_MARK]["failureCode"]),
            ("completed", PII_MARK, PII_MARK, PII_MARK, PII_MARK),
            "工具与队列字段个人信息替换结果")
        checked += _expect_value(
            (normal_entry["execution"]["state"], normal_entry["execution"]["label"],
             normal_entry["approval"]["decidedAt"],
             normal_entry["result"]["error"]["code"],
             queue_items["queue-limit"]["failureCode"],
             queue_items["queue-long"]["failureCode"]),
            ("completed", "已执行成功", "2026-01-01T00:00:00Z", "",
             "Y" * 120, None),
            "工具与队列字段正常值与长度边界")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        notice_id = store.create("提示分类")["id"]
        store.append(notice_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "error"}))
        store.append(notice_id, Entry(
            type="item", id="model-stream",
            payload={"kind": "agentMessage", "text": "", "status": "running",
                     "turnId": "turn-1"}))
        store.append(notice_id, Entry(
            type="item", id="model-partial",
            payload={"kind": "agentMessage", "text": "已输出片段", "thinking": "推理",
                     "revises": "model-stream", "status": "failed", "turnId": "turn-1"}))
        store.append(notice_id, Entry(
            type="item", id="notice-failed",
            payload={"kind": "agentMessage", "text": f"模型调用失败：{secret}",
                     "status": "failed", "turnId": "turn-1"}))
        store.append(notice_id, Entry(
            type="item", id="model-completed",
            payload={"kind": "agentMessage", "text": "正常完成回复", "status": "completed",
                     "turnId": "turn-1"}))
        store.append(notice_id, Entry(
            type="item", id="legacy-message",
            payload={"kind": "agentMessage", "text": "旧的无状态回复", "turnId": "turn-1"}))
        exports = {
            fmt: export_thread(
                store, notice_id, branch=False, fmt=fmt, include_tool_results=False,
                max_bytes=DEFAULT_EXPORT_BYTES, server_version=version, secrets=(secret,))
            for fmt in ("json", "markdown", "html")
        }
        notice_document = json.loads(exports["json"]["content"])
        entries = notice_document["turns"][0]["entries"]
        checked += _expect_value(
            [(entry["kind"], entry["origin"], entry["status"]) for entry in entries],
            [("modelOutput", "model", "failed"), ("harnessNotice", "harness", "failed"),
             ("modelOutput", "model", "completed"), ("modelOutput", "model", "completed")],
            "提示分类投影")
        checked += _expect_value(
            notice_document["origins"].get("harness"),
            "Harness 审计投影、失败或阻断提示（非模型输出）", "提示来源说明")
        checked += _expect_value(
            (entries[1]["text"], secret in exports["json"]["content"],
             exports["json"]["redactions"]["secrets"]),
            ("模型调用失败：[已脱敏:凭据]", False, 1), "提示正文默认脱敏")
        checked += _expect_value(
            "### Harness 失败或阻断提示（非模型输出，不会进入后续模型上下文）\n\n"
            "```text\n模型调用失败：[已脱敏:凭据]\n```" in exports["markdown"]["content"],
            True, "Markdown 提示标题与脱敏")
        checked += _expect_value(
            "### 模型输出（模型判断，未经平台核实）（状态：failed，可能不完整）\n\n"
            "```text\n已输出片段\n```" in exports["markdown"]["content"],
            True, "Markdown 部分输出保持模型输出")
        checked += _expect_value(
            '<div class="entry harness"><h3>Harness 失败或阻断提示（非模型输出，不会进入后续模型上下文）</h3>'
            '<pre>模型调用失败：[已脱敏:凭据]</pre></div>' in exports["html"]["content"],
            True, "HTML 提示标记")
        checked += _expect_value(
            '<div class="entry model"><h3>模型输出（模型判断，未经平台核实）（状态：failed，可能不完整）</h3>'
            '<pre>已输出片段</pre>' in exports["html"]["content"],
            True, "HTML 部分输出保持模型输出")
        # 运行中的模型输出经恢复结算后带 revises，仍属于模型输出而不是 Harness 提示。
        recovery_id = store.create("中断模型输出")["id"]
        store.append(recovery_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "running"}))
        store.append(recovery_id, Entry(
            type="item", id="stream-abandoned",
            payload={"kind": "agentMessage", "text": "半截回复", "status": "running",
                     "turnId": "turn-1"}))
        store.settle_abandoned_turn(recovery_id, "turn-1")
        recovered = json.loads(export_thread(
            store, recovery_id, branch=False, fmt="json", include_tool_results=False,
            max_bytes=MIN_EXPORT_BYTES, server_version=version)["content"])
        checked += _expect_value(
            [(entry["kind"], entry["origin"], entry["status"])
             for entry in recovered["turns"][0]["entries"]],
            [("modelOutput", "model", "failed")], "恢复结算的模型输出保持模型类型")
        checked += _expect_value(
            (_harness_notice({"kind": "agentMessage", "status": "failed"}),
             _harness_notice({"kind": "agentMessage", "status": "completed"}),
             _harness_notice({"kind": "agentMessage", "status": "failed", "revises": "r1"}),
             _harness_notice({"kind": "agentMessage", "status": "failed", "thinking": ""}),
             _harness_notice({"kind": "agentMessage", "status": "failed", "toolBatchId": "b1"}),
             _harness_notice({"kind": "agentMessage", "text": "旧记录"}),
             _harness_notice({"kind": "userMessage", "status": "failed"})),
            (True, False, False, False, False, False, False), "提示判定边界")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        redaction_id = store.create("键名脱敏")["id"]
        store.append(redaction_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        url_key = "k" * 50 + "https://alice:s3cr3t@example.test/x"
        pem_key = "k" * 40 + "-----BEGIN RSA PRIVATE KEY-----\n" + "M" * 64 + "\n-----END RSA PRIVATE KEY-----"
        store.append(redaction_id, Entry(
            type="item", id="item-keys",
            payload={"kind": "toolCall", "turnId": "turn-1", "toolName": "boss_geek",
                     "status": "completed", "toolArguments": {url_key: "a", pem_key: "b"},
                     "result": {"ok": True}}))
        for include in (False, True):
            exported = export_thread(
                store, redaction_id, branch=False, fmt="json", include_tool_results=include,
                max_bytes=MIN_EXPORT_BYTES, server_version=version)
            arguments = json.loads(exported["content"])["turns"][0]["entries"][0]["arguments"]
            checked += _expect_value(
                (any("alice" in key for key in arguments), "PRIVATE KEY" in exported["content"],
                 any(len(key) > 64 for key in arguments)),
                (False, False, False), f"参数键名先脱敏再截断（includeToolResults={include}）")
            checked += _expect_value(
                (exported["redactions"]["secrets"], "[已脱敏:凭据]" in exported["content"]),
                (2, True), f"参数键名脱敏计数（includeToolResults={include}）")
        exporter = _Exporter(store, redaction_id, branch=False, include_tool_results=False,
                             redactor=Redactor(secrets=[], paths=[]))
        long_url = "j" * 112 + "https://alice:s3cr3t@example.test/x"
        long_pem = "z" * 140 + "-----BEGIN RSA PRIVATE KEY-----\n" + "M" * 64 + "\n-----END RSA PRIVATE KEY-----"
        scrubbed = exporter._scrub_usage(
            {"jobId": long_pem, "turnId": long_url, "throughTurnId": "turn-1"})
        checked += _expect_value(
            (scrubbed["jobId"], scrubbed["turnId"], scrubbed["throughTurnId"]),
            ("z" * 128, "[已打码:候选人信息]/x", "turn-1"),
            "用量标识先脱敏再截断")
        checked += _expect_value(
            (len(scrubbed["jobId"]), "PRIVATE KEY" in scrubbed["jobId"], "alice" in scrubbed["turnId"],
             exporter.redactor.counts["secrets"], exporter.redactor.counts["personalInfo"]),
            (128, False, False, 2, 1), "用量标识长度与脱敏计数")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        attempt_id = store.create("模型尝试导出")["id"]
        store.append(attempt_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        long_error = f"Authorization: Bearer {secret} 13800138000 " + "错" * 400
        store.append(attempt_id, Entry(
            type="model_attempt",
            payload={
                "turnId": "turn-1", "attempt": 2, "result": "error", "provider": secret,
                "model": f"gpt-{secret}", "stopReason": "error", "outputObserved": True,
                "durationMs": 123, "requestFingerprint": "a" * 64,
                "assistantItemId": f"{secret}-item", "eventId": f"{secret}-event",
                "errorMessage": long_error,
                "usage": {"input": 12, "output": 3, "cache_read": -1,
                          "cache_write": 2**53, "reasoning": True, "extra": secret},
                "responseBody": f"RAW-BODY-{secret}", "responseHeaders": {"x": secret},
            }))
        store.append(attempt_id, Entry(
            type="model_attempt",
            payload={
                "turnId": "turn-1", "attempt": True, "result": f"raw-{secret}",
                "provider": secret, "model": secret, "stopReason": secret,
                "outputObserved": "yes", "durationMs": -1,
                "requestFingerprint": "A" * 64, "assistantItemId": secret,
                "eventId": secret, "errorMessage": f"raw-{secret}",
                "usage": {"input": True, "output": -1, "cache_read": 2**53,
                          "cache_write": "3", "reasoning": [secret]},
            }))
        store.append(attempt_id, Entry(
            type="model_attempt",
            payload={
                "turnId": "turn-1", "attempt": 3, "result": "incomplete", "provider": "openai",
                "model": "probe", "outputObserved": False,
                "errorMessage": f"失败 {secret} 13800138000 " + "错" * 400,
            }))
        exports = {
            fmt: export_thread(
                store, attempt_id, branch=False, fmt=fmt, include_tool_results=False,
                max_bytes=DEFAULT_EXPORT_BYTES, server_version=version, secrets=(secret,))
            for fmt in ("json", "markdown", "html")
        }
        for fmt, exported in exports.items():
            checked += _expect_value(
                (secret in exported["content"], "13800138000" in exported["content"],
                 "RAW-BODY" in exported["content"], "responseHeaders" in exported["content"],
                 "gpt-" in exported["content"], "错" * 400 in exported["content"],
                 '"kind": "modelAttempt"' in exported["content"] if fmt == "json"
                 else "模型尝试 2 · 错误" in exported["content"]),
                (False, False, False, False, True, False, True),
                f"模型尝试默认脱敏（{fmt}）")
        document = json.loads(exports["json"]["content"])
        attempts = [entry for entry in document["turns"][0]["entries"]
                    if entry.get("kind") == "modelAttempt"]
        checked += _expect_value(
            [(entry["attempt"], entry["result"], entry["stopReason"], entry["outputObserved"],
              entry["durationMs"], entry["requestFingerprint"], entry["usage"])
             for entry in attempts],
            [(2, "error", "error", True, 123, "a" * 64, {"input": 12, "output": 3}),
             (None, "unknown", None, False, None, None, None),
             (3, "incomplete", None, False, None, None, None)],
            "模型尝试字段白名单与数值边界")
        first_attempt = attempts[0]
        long_attempt = attempts[2]
        checked += _expect_value(
            (first_attempt["provider"], first_attempt["model"],
             first_attempt["assistantItemId"], first_attempt["eventId"],
             first_attempt["errorMessage"],
             long_attempt["errorMessage"].startswith(
                 f"失败 {SECRET_MARK} {PII_MARK}"),
             "错" * 400 not in long_attempt["errorMessage"],
             "本段已截断" in long_attempt["errorMessage"],
             first_attempt["origin"], first_attempt["entryId"] is not None),
            (SECRET_MARK, f"gpt-{SECRET_MARK}", f"{SECRET_MARK}-item",
             f"{SECRET_MARK}-event", "Authorization: [已脱敏:凭据]",
             True, True, True, "harness", True),
            "模型尝试字段脱敏与截断")
        checked += _expect_value(
            (exports["markdown"]["content"].count(
                "### 模型尝试 2 · 错误（Harness 审计投影，非模型输出）"),
             exports["html"]["content"].count(
                 '<div class="entry harness model-attempt"><h3>模型尝试 2 · 错误'
                 '（Harness 审计投影，非模型输出）</h3>')),
            (1, 1), "模型尝试三种格式保留")
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        nested_id = store.create("嵌套敏感键导出")["id"]
        nested_secrets = {
            "AWS_SECRET_ACCESS_KEY": "aws" + "exportsecret",
            "x-api-key": "xapi" + "exportsecret",
            "OAuth-Token": "oauth" + "exportsecret",
            "Cookie": "sid=" + "cookieexportsecret",
        }
        direct_secret = "direct" + "exportsecret"
        escaped_secret = "escaped" + "exportsecret"
        nested_text = json.dumps({"outer": json.dumps(nested_secrets)})
        mixed_text = (
            f'{{"api_key": "{direct_secret}"}} 与 '
            f'{{\\"token\\": \\"{escaped_secret}\\"}}')
        store.append(nested_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        store.append(nested_id, Entry(
            type="item", id="nested-secrets",
            payload={"kind": "agentMessage", "turnId": "turn-1",
                     "status": "completed", "text": nested_text + "\n" + mixed_text}))
        nested_exports = {
            fmt: export_thread(
                store, nested_id, branch=False, fmt=fmt, include_tool_results=False,
                max_bytes=DEFAULT_EXPORT_BYTES, server_version=version)
            for fmt in ("json", "markdown", "html")
        }
        nested_plaintexts = (
            *nested_secrets.values(), direct_secret, escaped_secret)
        for fmt, exported in nested_exports.items():
            checked += _expect_value(
                (any(plaintext in exported["content"] for plaintext in nested_plaintexts),
                 SECRET_MARK in exported["content"]),
                (False, True), f"嵌套敏感键三格式导出不留明文（{fmt}）")
    # #4775：含空格、中文与花括号切分的整段路径在三种默认导出中完整脱敏。
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        rewound_id = store.create("切分路径导出")["id"]
        rewound_lines = [
            "posix_space: /Users/x/my secret folder/candidates.csv",
            "posix_chinese: /Users/x/我的 私密 文件夹/secret.txt",
            "posix_brace: /Users/x/project{secret}/resume.pdf",
            "win_space: C:\\Users\\x\\my secret folder\\candidates.csv",
            "context_posix: 附件在 /Users/x/my secret folder/candidates.csv 里",
            "context_chinese: /Users/x/我的 私密 文件夹/secret.txt 附件",
            "plain_counter: /Users/unknown/Job search notes",
        ]
        store.append(rewound_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        store.append(rewound_id, Entry(
            type="item", id="item-rewound",
            payload={"kind": "userMessage", "turnId": "turn-1",
                     "text": "\n".join(rewound_lines)}))
        rewound_exports = {
            fmt: export_thread(
                store, rewound_id, branch=False, fmt=fmt, include_tool_results=False,
                max_bytes=DEFAULT_EXPORT_BYTES, server_version=version)
            for fmt in ("markdown", "json", "html")
        }
        rewound_leaks = ("my secret folder", "candidates.csv", "私密 文件夹",
                         "secret.txt", "project{secret}", "resume.pdf",
                         "my secret folder\\candidates.csv")
        for fmt, exported in rewound_exports.items():
            visible = (unescape(exported["content"]) if fmt == "html"
                       else exported["content"])
            if fmt == "json":
                visible = json.loads(exported["content"])["turns"][0]["entries"][0]["text"]
            checked += _expect_value(
                any(leak in visible for leak in rewound_leaks),
                False, f"切分路径三格式不泄漏尾段（{fmt}）")
            checked += _expect_value(
                (f"posix_space: {PATH_MARK}" in visible,
                 f"posix_chinese: {PATH_MARK}" in visible,
                 f"posix_brace: {PATH_MARK}" in visible,
                 f"win_space: {PATH_MARK}" in visible,
                 f"context_posix: 附件在 {PATH_MARK} 里" in visible,
                 f"context_chinese: {PATH_MARK} 附件" in visible,
                 f"plain_counter: {PATH_MARK} search notes" in visible),
                (True,) * 7, f"切分路径三格式完整脱敏（{fmt}）")
    # #4990：目录词总跨度超过旧 128 字符窗口的超长空格路径在三种默认导出中
    # 完整脱敏，文件名与目录词不残留，counts['paths'] 与实际一致。
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        overflow_id = store.create("超长路径导出")["id"]
        overflow_dirs = " ".join(["a"] * 60)
        overflow_path = f"/Users/me/b {overflow_dirs} secretfile.pdf"
        boundary_dirs = " ".join(["folder"] * 17)
        boundary_path = f"/Users/me/b {boundary_dirs} secretfile.pdf"
        overflow_lines = [
            f"overflow_posix: {overflow_path}",
            f"boundary_posix: {boundary_path}",
            f"context_overflow: 附件在 {overflow_path} 里",
        ]
        store.append(overflow_id, Entry(
            type="turn", payload={"turnId": "turn-1", "status": "completed"}))
        store.append(overflow_id, Entry(
            type="item", id="item-overflow",
            payload={"kind": "userMessage", "turnId": "turn-1",
                     "text": "\n".join(overflow_lines)}))
        overflow_exports = {
            fmt: export_thread(
                store, overflow_id, branch=False, fmt=fmt, include_tool_results=False,
                max_bytes=DEFAULT_EXPORT_BYTES, server_version=version)
            for fmt in ("markdown", "json", "html")
        }
        overflow_leaks = ("secretfile.pdf", "folder folder", overflow_dirs)
        for fmt, exported in overflow_exports.items():
            visible = (unescape(exported["content"]) if fmt == "html"
                       else exported["content"])
            if fmt == "json":
                visible = json.loads(exported["content"])["turns"][0]["entries"][0]["text"]
            checked += _expect_value(
                any(leak in visible for leak in overflow_leaks),
                False, f"超长路径三格式不泄漏文件名与目录词（{fmt}）")
            checked += _expect_value(
                (f"overflow_posix: {PATH_MARK}" in visible,
                 f"boundary_posix: {PATH_MARK}" in visible,
                 f"context_overflow: 附件在 {PATH_MARK} 里" in visible),
                (True,) * 3, f"超长路径三格式完整脱敏（{fmt}）")
    return checked


def check_export_privacy() -> int:
    export_text = _read(EXPORT_MODULE)
    application_text = _read(APPLICATION_MODULE)
    security_text = _read(SECURITY_MODULE)
    tree = ast.parse(export_text, filename=EXPORT_MODULE)
    formats = _module_assignment(tree, "EXPORT_FORMATS")
    values = (
        tuple(
            item.value
            for item in formats.elts
            if isinstance(item, ast.Constant) and isinstance(item.value, str)
        )
        if isinstance(formats, ast.Tuple)
        else ()
    )
    if (
        not isinstance(formats, ast.Tuple)
        or len(formats.elts) != len(EXPECTED_FORMATS)
        or values != EXPECTED_FORMATS
    ):
        raise ValueError(
            "session_export.py 的 EXPORT_FORMATS 应恰为 markdown / json / html"
        )
    minimum = _int_constant(
        _module_assignment(tree, "MIN_EXPORT_BYTES"), "MIN_EXPORT_BYTES"
    )
    default = _int_constant(
        _module_assignment(tree, "DEFAULT_EXPORT_BYTES"), "DEFAULT_EXPORT_BYTES"
    )
    maximum = _int_constant(
        _module_assignment(tree, "MAX_EXPORT_BYTES"), "MAX_EXPORT_BYTES"
    )
    if not minimum <= default <= maximum:
        raise ValueError(
            "会话导出字节上限必须满足 MIN_EXPORT_BYTES ≤ DEFAULT_EXPORT_BYTES ≤ MAX_EXPORT_BYTES"
        )
    if maximum >= 1024 * 1024:
        raise ValueError("会话导出 MAX_EXPORT_BYTES 必须低于传输单页上限 1 MiB")
    desktop_cap = DESKTOP_EXPORT.search(security_text)
    if desktop_cap is None:
        raise ValueError("security.ts 缺少 EXPORT_MAX_BYTES")
    desktop_maximum = _ts_product(desktop_cap.group(1))
    if desktop_maximum != maximum:
        raise ValueError(
            f"主进程 EXPORT_MAX_BYTES {desktop_maximum} 与内核 MAX_EXPORT_BYTES {maximum} 不一致"
        )
    if DESKTOP_EXPORT_CHECK not in security_text:
        raise ValueError("security.ts 必须按 UTF-8 字节数核对导出正文上限")
    if REQUEST_BOUNDARY not in application_text:
        raise ValueError("thread/export 的请求字段白名单缺失或被改动")
    if DEFAULT_REDACTION not in application_text:
        raise ValueError("thread/export 的 includeToolResults 必须默认 False")
    missing = [
        fragment for fragment in REDACTION_FRAGMENTS if fragment not in export_text
    ]
    if missing:
        raise ValueError("会话导出缺少脱敏标记或调用：" + "、".join(missing))
    missing = [
        fragment for fragment in PATH_SEGMENT_FRAGMENTS if fragment not in export_text
    ]
    if missing:
        raise ValueError("路径末段提取缺少分隔符处理：" + "、".join(missing))
    missing = [
        fragment for fragment in WIRE_BYTES_FRAGMENTS if fragment not in export_text
    ]
    if missing:
        raise ValueError("导出字节计量缺少传输拼写或代理项降级：" + "、".join(missing))
    missing = [
        fragment for fragment in EXPORT_THREAD_FRAGMENTS if fragment not in export_text
    ]
    if missing:
        raise ValueError("会话导出入口缺少：" + "、".join(missing))
    writes = [token for token in FORBIDDEN_WRITES if token in export_text]
    if writes:
        raise ValueError("session_export.py 不得触碰目标文件：" + "、".join(writes))
    pipeline = _check_sensitive_pipeline(tree, export_text)
    tool = _check_tool_projection(tree, export_text)
    identifiers = _check_identifier_personal(tree, export_text)
    model_attempts = _check_model_attempt_projection(tree, export_text)
    email = _email_linear_checks()
    behavior = _behavior_checks()
    thread = _export_thread_checks()
    total = (
        7 + len(PATH_SEGMENT_FRAGMENTS) + len(WIRE_BYTES_FRAGMENTS)
        + len(EXPORT_THREAD_FRAGMENTS) + pipeline + tool + identifiers + model_attempts
        + email + behavior + thread
    )
    reference = _read(TECHNICAL_REFERENCE)
    if f"总项数 {total}" not in reference:
        raise ValueError(f"{TECHNICAL_REFERENCE} 的导出检查计数应为「总项数 {total}」")
    return total


def main() -> int:
    try:
        guards = check_export_privacy()
    except (OSError, SyntaxError, ValueError) as error:
        print(f"会话导出隐私边界核对失败，{error}", file=sys.stderr)
        return 2
    print(
        "会话导出隐私边界一致：3 种格式、请求字段与默认脱敏、"
        f"4 个脱敏标记、字节上限有序且低于 1 MiB 并与主进程一致、脱敏管线顺序、"
        f"工具数据边界、导出模块不写盘、脱敏行为与导出入口端到端对照（{guards} 项）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
