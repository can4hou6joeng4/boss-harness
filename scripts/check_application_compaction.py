#!/usr/bin/env python3
"""核对上下文压缩入口：context/compact、context/compact/plan、context/compact/start、
context/compact/abort、context/compact/read。

同步提交先校验线程存在与空闲状态，成功时返回上下文读取投影并带检查点；重复提交以
「没有新增可压缩内容」拒绝。计划入口返回 18 项投影，拒绝未知回合与越界保留量。后台
摘要入口校验模型格式（`-32602`）与并发上限，任务读取 / 中止对未知标识返回
`COMPACTION_JOB_NOT_FOUND`。这里在临时工作区与状态目录中真实构造 `ApplicationService`
（`provider=none`），验证拒绝分支、同步提交回执及手动压缩预算中的工作区外部上下文；
静态部分锁定五个 handler 与压缩方法的顺序。
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.application import ApplicationService, _CompactionFailure  # noqa: E402
from boss_harness.models.capabilities import ModelCapabilities, ModelCatalog  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.types import AssistantMessage, StreamEvent, TextBlock  # noqa: E402
from boss_harness.rpc import JsonRpcServer, RpcError  # noqa: E402
from boss_harness.session import Entry  # noqa: E402

MODULE = "harness/src/boss_harness/application.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
ENVIRONMENT_KEYS = (
    "BOSS_HARNESS_COMPACTION", "BOSS_HARNESS_PROVIDER", "BOSS_HARNESS_MODEL",
    "BOSS_HARNESS_EFFORT", "BOSS_HARNESS_MAX_MODEL_REQUESTS", "BOSS_HARNESS_STEERING",
    "BOSS_HARNESS_APPROVAL_TIMEOUT", "BOSS_HARNESS_ATTACHMENT_MAX_BYTES",
    "BOSS_HARNESS_ATTACHMENT_MAX_OBJECTS", "BOSS_CLI_BIN", "BOSS_CLI_DATA_DIR",
    "BOSS_HARNESS_BROWSER_SOURCE", "BOSS_HARNESS_MODEL_CALLS_DISABLED",
)
COMPACT = (
    '        thread_id = _text(params, "threadId")',
    "        committed = False",
    "            with self.runtimes.lock:",
    "                self.sessions.require_thread(thread_id)",
    "                self._idle(thread_id)",
    "                source_digest = self._source_digest(params or {})",
    '                self.context.compact(thread_id, _text(params, "summary", maximum=32_000),',
    '                                     _text(params, "throughTurnId"), source_digest, _on_committed=published)',
    '                result = self.on_context_read({"threadId": thread_id})',
    '            self.events.emit("context/compacted", {"threadId": thread_id})',
    "            return result",
    "        except (CheckpointCommittedError, CheckpointCommitUncertain) as exc:",
    '            raise RpcError(-32012, str(exc), {"code": exc.code, "threadId": thread_id,',
    '                           "checkpointCommitted": True if isinstance(exc, CheckpointCommittedError) else None}) from None',
    "            if committed:",
    '                raise RpcError(-32012, "摘要已提交并生效，但状态刷新或通知失败；请重新读取上下文，不要重复提交。",',
    '                           {"code": "COMPACTION_COMMITTED_REFRESH_FAILED", "threadId": thread_id,',
)
COMPACT_GUARD = (
    '        if "keepRecentTokens" in params and (type(keep) is not int or not 1 <= keep <= 1_000_000):',
    '            raise ValueError("keepRecentTokens 必须是 1 到 1000000 之间的整数")',
    "        external_messages = self._external_context_messages(",
    "            _retention_request=request, _retention_prefix=external_messages,",
)
COMPACT_RUN = (
    "                external_messages = self._external_context_messages(",
    "                    messages=tuple((*external_messages, *compacted_messages)),",
)
COMPACT_PLAN = (
    "        with self.runtimes.lock:",
    "            return self._compaction_plan(params or {})",
)
COMPACT_START = (
    '        thread_id = _text(params, "threadId")',
    '        model_override = None',
    '        if "model" in params:',
    "                model_override = self._validate_model_id(params[\"model\"])",
    "                raise RpcError(-32602, str(exc)) from None",
    '        source_digest = self._source_digest(params)',
    "        with self.runtimes.lock:",
    "            if self.runtimes.closed:",
    '                raise RpcError(-32003, "内核正在关闭")',
    "            self._idle(thread_id)",
    "            if thread_id in self._compaction_by_thread:",
    '                raise RpcError(-32004, "该会话已经有摘要任务在运行")',
    '            plan = self._compaction_plan(params)',
    '            through_turn_id = plan["throughTurnId"]',
    '            if source_digest is not None and source_digest != plan["sourceDigest"]:',
    '                raise ValueError("压缩来源已变化，请重新读取压缩计划")',
    "            config = self._model_config(self.sessions.get_thread(thread_id), {})",
    "            config = self._compaction_model_config(self.compaction_policy, config,",
    "                                                   model_override=model_override)",
    "            _, source, projection = self._compaction_material(",
    '                thread_id, through_turn_id, source_digest or plan["sourceDigest"], config)',
    "            if active_manual >= self.runtimes.capacity:",
    '                raise RpcError(-32005, "已达到后台摘要并发上限",',
    '                               {"code": "COMPACTION_CONCURRENCY_LIMIT", "limit": self.runtimes.capacity})',
    '                raise RpcError(-32005, "模型供应商实例正在被其他任务使用，无法安全隔离摘要请求")',
    '            self._emit_committed("context/compactionStarted", self._compaction_public(job))',
    "        return self._compaction_public(job)",
)
COMPACT_ABORT = (
    '        job_id = _text(params, "jobId", maximum=128)',
    "        with self.runtimes.lock:",
    "            job = self._compaction_jobs.get(job_id)",
    "            if job is None:",
    "                raise self._missing_compaction_job()",
    '            if job["status"] != "running":',
    '                return {"aborted": False, **self._compaction_public(job)}',
    "            aborts = [self._claim_compaction_abort_locked(job)]",
    '            result = {"aborted": True, **self._compaction_public(job)}',
    "        for abort in aborts:",
    "            abort.start()",
    "        return result",
)
COMPACT_READ = (
    '        job_id = _text(params, "jobId", maximum=128)',
    "        with self.runtimes.lock:",
    "            job = self._compaction_jobs.get(job_id)",
    "            if job is None:",
    "                raise self._missing_compaction_job()",
    "            public = self._compaction_public(job)",
    '            if (public["status"] != "running"',
    '                    and self._compaction_by_thread.get(job["threadId"]) == job["jobId"]):',
    '                public["status"] = "running"',
    "            return public",
)
COMPACTION_MATERIAL = (
    "def _compaction_material(self, thread_id: str, through_turn_id: str,",
    "capabilities = self.model_catalog.resolve(config.provider, config.model)",
    "return self.context.compaction_material_details(",
    "source_fits=lambda text: summary_source_fits_request_limit(text, config, capabilities))",
)
STREAM = (
    '        if assistant.stop_reason != "stop":',
    "        if tool_event or assistant.tool_calls():",
    "        summary = assistant.text().strip()",
    "        if not summary:",
    "        if len(summary) > character_limit:",
    "        if summary_is_degenerate(summary):",
    '            raise _CompactionFailure("COMPACTION_SUMMARY_DEGENERATE",',
    '"摘要模型返回了过短或占位内容，未写入检查点；请重试或改用其他摘要模型",',
)
PLAN_KEYS = {"threadId", "throughTurnId", "sourceItemIds", "digestVersion", "sourceDigest",
             "sourceItemCount", "firstItemId", "lastItemId", "selection", "keepRecentTokens",
             "retainedItemCount", "retainedTurnIds", "firstKeptItemId", "estimatedRetainedTokens",
             "retentionEstimateMethod", "retentionUsageApplied", "retentionUsageAnchorCount",
             "checkpointDigest"}


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _tree(relative: str) -> ast.Module:
    try:
        return ast.parse(_read(relative))
    except SyntaxError:
        raise ValueError(f"无法解析 {relative}") from None


def _method(tree: ast.Module, source: str, name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "ApplicationService":
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"application.py 缺少 ApplicationService.{name}")


def _check_structures() -> int:
    source = _read(MODULE)
    tree = _tree(MODULE)
    checked = 0
    methods = (("on_context_compact", COMPACT), ("on_context_compact_plan", COMPACT_PLAN),
               ("on_context_compact_start", COMPACT_START), ("on_context_compact_abort", COMPACT_ABORT),
               ("on_context_compact_read", COMPACT_READ), ("_compaction_plan", COMPACT_GUARD),
               ("_run_compaction", COMPACT_RUN), ("_compaction_material", COMPACTION_MATERIAL),
               ("_stream_compaction", STREAM))
    for name, fragments in methods:
        body = _method(tree, source, name)
        position = -1
        for fragment in fragments:
            found = body.find(fragment, position + 1)
            if found < 0:
                raise ValueError(f"ApplicationService.{name} 的顺序缺少：{fragment}")
            position = found
            checked += 1
    if source.count("self._compaction_material(") != 3:
        raise ValueError("application.py 的手动、后台与自动摘要必须共用投影材料入口")
    if source.count("**projection}") != 2:
        raise ValueError("application.py 的后台与自动摘要检查点必须写入投影元数据")
    checked += 2
    return checked


@contextmanager
def _clean_environment(overrides: dict[str, str] | None = None):
    with patch.dict(os.environ, {}, clear=False):
        for name in ENVIRONMENT_KEYS:
            os.environ.pop(name, None)
        if overrides:
            os.environ.update(overrides)
        yield


class _Workspace:
    def __init__(self, directory: str) -> None:
        self.root = Path(directory)
        self.state = self.root / "state"
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.server: JsonRpcServer | None = None

    def service(self, *, config: ModelConfig | None = None,
                provider_factory=None, **kwargs) -> ApplicationService:
        server = JsonRpcServer()
        server._out = io.StringIO()
        service = ApplicationService(
            server, self.state, config or ModelConfig(provider="none", model="none"),
            None, provider_factory=provider_factory, workspace=self.workspace, **kwargs)
        service.on_initialize({"clientInfo": {"name": "probe", "version": "1.0"},
                               "protocolVersion": "0.2.0"})
        service.on_initialized(None)
        self.server = server
        return service

    def take(self) -> list[dict]:
        assert self.server is not None
        lines = self.server._out.getvalue().splitlines()
        self.server._out = io.StringIO()
        return [json.loads(line) for line in lines if line.strip()]


def _seed(service: ApplicationService, thread_id: str) -> None:
    service.sessions.record_turn(thread_id, "turn-1", "completed")
    service.sessions.append(thread_id, Entry(type="item", payload={
        "kind": "userMessage", "text": "你好", "turnId": "turn-1"}))


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"压缩入口行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(f"压缩入口行为变化 {label}：期望 {message!r}，实际 {str(error)!r}") from None
        return 1
    raise ValueError(f"压缩入口行为变化 {label}：期望 ValueError，实际未抛出")


def _expect_rpc(call, code: int, message: str, data, label: str) -> int:
    try:
        call()
    except RpcError as error:
        if (error.code, str(error), error.data) != (code, message, data):
            raise ValueError(f"压缩入口行为变化 {label}：期望 ({code}, {message!r}, {data!r})，"
                             f"实际 ({error.code}, {str(error)!r}, {error.data!r})") from None
        return 1
    raise ValueError(f"压缩入口行为变化 {label}：期望 RpcError，实际未抛出")


def _plan_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            _seed(service, thread_id)
            checked += _expect_error(lambda: service.on_context_compact_plan({}),
                                     "threadId 必须是非空字符串（最多 100000 字符）", "计划缺线程")
            checked += _expect_error(lambda: service.on_context_compact_plan(
                {"threadId": "000000000000"}), "会话不存在", "计划未知线程")
            checked += _expect_error(lambda: service.on_context_compact_plan(
                {"threadId": thread_id, "throughTurnId": "nope"}), "回合不存在", "计划未知回合")
            checked += _expect_error(lambda: service.on_context_compact_plan(
                {"threadId": thread_id, "keepRecentTokens": 0}),
                "keepRecentTokens 必须是 1 到 1000000 之间的整数", "计划保留量")
            checked += _expect_error(lambda: service.on_context_compact_plan(
                {"threadId": thread_id}), "保留近期完整回合后，没有更早的可压缩内容", "计划无可压缩")
            plan = service.on_context_compact_plan({"threadId": thread_id, "throughTurnId": "turn-1"})
            checked += _expect_value(set(plan), PLAN_KEYS, "计划投影键")
            checked += _expect_value((plan["threadId"], plan["throughTurnId"], plan["selection"],
                                      plan["sourceItemCount"], plan["retainedItemCount"],
                                      plan["digestVersion"]),
                                     (thread_id, "turn-1", "explicit", 1, 0, 2), "计划投影值")
            checked += _expect_value(isinstance(plan["sourceDigest"], str) and len(plan["sourceDigest"]) == 64,
                                     True, "计划摘要长度")
            checked += _expect_value(plan["sourceItemIds"], [plan["firstItemId"]], "计划来源条目")
            checked += _expect_value(plan["lastItemId"], plan["firstItemId"], "计划末条目")
            checked += _expect_value((plan["checkpointDigest"], plan["retainedTurnIds"], plan["firstKeptItemId"]),
                                     (None, [], None), "计划空检查点")
        finally:
            service.close()
    return checked


def _start_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            _seed(service, thread_id)
            checked += _expect_error(lambda: service.on_context_compact_start({}),
                                     "threadId 必须是非空字符串（最多 100000 字符）", "启动缺线程")
            checked += _expect_rpc(lambda: service.on_context_compact_start(
                {"threadId": thread_id, "model": 5}), -32602, "model 格式无效", None, "启动模型格式")
            checked += _expect_error(lambda: service.on_context_compact_start(
                {"threadId": "000000000000"}), "会话不存在", "启动未知线程")
            checked += _expect_error(lambda: service.on_context_compact_start({"threadId": thread_id}),
                                     "保留近期完整回合后，没有更早的可压缩内容", "启动无可压缩")
            checked += _expect_error(lambda: service.on_context_compact_start(
                {"threadId": thread_id, "throughTurnId": "nope"}), "回合不存在", "启动未知回合")
        finally:
            service.close()
    return checked


def _job_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            checked += _expect_error(lambda: service.on_context_compact_abort({}),
                                     "jobId 必须是非空字符串（最多 128 字符）", "中止缺标识")
            checked += _expect_error(lambda: service.on_context_compact_abort({"jobId": "x" * 129}),
                                     "jobId 必须是非空字符串（最多 128 字符）", "中止标识上限")
            checked += _expect_rpc(lambda: service.on_context_compact_abort({"jobId": "nope"}),
                                   -32011, "摘要任务不存在或已过期",
                                   {"code": "COMPACTION_JOB_NOT_FOUND"}, "中止未知任务")
            checked += _expect_error(lambda: service.on_context_compact_read({}),
                                     "jobId 必须是非空字符串（最多 128 字符）", "读取缺标识")
            checked += _expect_rpc(lambda: service.on_context_compact_read({"jobId": "nope"}),
                                   -32011, "摘要任务不存在或已过期",
                                   {"code": "COMPACTION_JOB_NOT_FOUND"}, "读取未知任务")
        finally:
            service.close()
    return checked


class _SummaryProvider:
    """只发布一条 done 事件的最小 provider；不访问网络。"""

    def __init__(self, text: str, stop_reason: str = "stop") -> None:
        self.message = AssistantMessage(blocks=(TextBlock(text=text),), stop_reason=stop_reason)

    def stream(self, request):
        return iter((StreamEvent(type="done", message=self.message),))


class _RecordingSummaryProvider(_SummaryProvider):
    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.requests = []

    def stream(self, request):
        self.requests.append(request)
        return super().stream(request)


def _start_and_wait(service: ApplicationService, thread_id: str, through_turn_id: str = "turn-1"):
    job_id = service.on_context_compact_start(
        {"threadId": thread_id, "throughTurnId": through_turn_id})["jobId"]
    worker = service._compaction_jobs[job_id]["worker"]
    worker.join(10)
    status = service.on_context_compact_read({"jobId": job_id})
    return job_id, worker.is_alive(), status


def _stream_call(text: str, *, limit: int = 32_000, stop_reason: str = "stop") -> AssistantMessage:
    # _stream_compaction 不读取实例状态：用占位 self 直接驱动真实校验路径。
    return ApplicationService._stream_compaction(
        object(), _SummaryProvider(text, stop_reason), None, threading.Event(), character_limit=limit)


def _expect_stream_failure(call, code: str, label: str) -> int:
    try:
        call()
    except _CompactionFailure as error:
        if error.code != code:
            raise ValueError(f"压缩摘要流行为变化 {label}：期望 {code}，实际 {error.code}") from None
        return 1
    raise ValueError(f"压缩摘要流行为变化 {label}：期望 {code}，实际未抛出")


def _stream_checks() -> int:
    checked = 0
    accepted = "用户已确认岗位，等待候选人回复。"
    checked += _expect_value(_stream_call(accepted).text(), accepted, "正常摘要接受")
    checked += _expect_value(_stream_call("用户问候尚无待办").text(), "用户问候尚无待办", "最小码点边界接受")
    checked += _expect_stream_failure(lambda: _stream_call("   \n\t"), "COMPACTION_EMPTY", "空摘要拒绝")
    checked += _expect_stream_failure(lambda: _stream_call("N/A"),
                                      "COMPACTION_SUMMARY_DEGENERATE", "占位文本拒绝")
    checked += _expect_stream_failure(lambda: _stream_call("## 会话摘要"),
                                      "COMPACTION_SUMMARY_DEGENERATE", "标题占位拒绝")
    checked += _expect_stream_failure(lambda: _stream_call("（无内容）"),
                                      "COMPACTION_SUMMARY_DEGENERATE", "括号占位拒绝")
    checked += _expect_stream_failure(lambda: _stream_call("用户问候尚无待"),
                                      "COMPACTION_SUMMARY_DEGENERATE", "低于下限拒绝")
    checked += _expect_stream_failure(lambda: _stream_call("abcdefghijk", limit=10),
                                      "COMPACTION_TOO_LARGE", "超长拒绝")
    checked += _expect_stream_failure(lambda: _stream_call("用户已确认岗位。", stop_reason="length"),
                                      "COMPACTION_INVALID_STOP_REASON", "非正常停止拒绝")
    return checked


def _compact_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            _seed(service, thread_id)
            checked += _expect_error(lambda: service.on_context_compact(
                {"threadId": thread_id, "summary": "", "throughTurnId": "turn-1"}),
                "summary 必须是非空字符串（最多 32000 字符）", "提交空摘要")
            checked += _expect_error(lambda: service.on_context_compact(
                {"threadId": "000000000000", "summary": "摘要正文", "throughTurnId": "turn-1"}),
                "会话不存在", "提交未知线程")
            checked += _expect_error(lambda: service.on_context_compact(
                {"threadId": thread_id, "summary": "摘要正文", "throughTurnId": "nope"}),
                "回合不存在", "提交未知回合")
            workspace.take()
            result = service.on_context_compact({"threadId": thread_id, "summary": "摘要正文",
                                                 "throughTurnId": "turn-1"})
            checked += _expect_value(len(result), 27, "提交上下文键数")
            checked += _expect_value((result["threadId"], result["checkpoint"]),
                                     (thread_id, {"summary": "摘要正文", "throughTurnId": "turn-1",
                                                  "sourceDigest": result["checkpoint"]["sourceDigest"],
                                                  "origin": "user", "digestVersion": 2,
                                                  "sourceItemIds": result["checkpoint"]["sourceItemIds"]}),
                                     "提交检查点投影")
            checked += _expect_value(result["provider"], "none", "提交线路")
            events = workspace.take()
            checked += _expect_value(any(event.get("method") == "context/compacted"
                                         and event.get("params", {}).get("threadId") == thread_id
                                         for event in events), True, "提交广播")
            checked += _expect_error(lambda: service.on_context_compact(
                {"threadId": thread_id, "summary": "摘要正文", "throughTurnId": "turn-1"}),
                "没有新增可压缩内容", "重复提交")
        finally:
            service.close()
    return checked


def _manual_context_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        context = workspace.workspace / ".boss-harness" / "CONTEXT.md"
        context.parent.mkdir()
        context.write_text("工作区说明：后续回复保持中文。", encoding="utf-8")
        service = workspace.service()
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            _seed(service, thread_id)
            expected = service._external_context_messages(
                "", service.workspace_instructions.load())
            captured_plan: dict = {}
            original_plan = service.context.compaction_plan

            def capture_plan(*args, **kwargs):
                captured_plan.update(kwargs)
                return original_plan(*args, **kwargs)

            service.context.compaction_plan = capture_plan
            plan = service.on_context_compact_plan(
                {"threadId": thread_id, "throughTurnId": "turn-1"})
            retained = captured_plan.get("_retention_request")
            checked += _expect_value(
                (captured_plan.get("_retention_prefix"),
                 retained.messages[:len(expected)] if retained is not None else None,
                 bool(expected) and expected[0].text in (retained.messages[0].text if retained else ""),
                 "后续回复保持中文" in (retained.system if retained is not None else "")),
                (expected, expected, True, False), "手动压缩计划携带工作区外部上下文")

            service.context.compaction_plan = original_plan
            captured_preview: dict = {}
            original_prepare = service.context.prepare

            def capture_prepare(request, *args, **kwargs):
                captured_preview["request"] = request
                return original_prepare(request, *args, **kwargs)

            service.context.prepare = capture_prepare
            service._generate_compaction = lambda job, source: (
                "用户询问并在后续回合继续。",
                SimpleNamespace(source_digest=plan["sourceDigest"], character_limit=32_000))
            service._compaction_failed = lambda job, code, exc: (
                _ for _ in ()).throw(ValueError(f"手动压缩失败 {code}：{exc}"))
            job = {
                "jobId": "job-context", "threadId": thread_id, "throughTurnId": "turn-1",
                "sourceDigest": plan["sourceDigest"],
                "config": ModelConfig(provider="none", model="none"),
                "cancel": threading.Event(), "provider": None,
                "modelRequestCount": 1, "status": "running",
            }
            service._run_compaction(job)
            preview = captured_preview.get("request")
            checked += _expect_value(
                (preview.messages[:len(expected)] if preview is not None else None,
                 "后续回复保持中文" in (preview.system if preview is not None else ""),
                 job.get("status")),
                (expected, False, "completed"), "手动压缩提交预览携带工作区外部上下文")
        finally:
            service.close()
    return checked


def _end_to_end_checks() -> int:
    summary = "用户已确认岗位，等待候选人回复。"
    checked = 0

    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        providers: list[_RecordingSummaryProvider] = []

        def factory(config):
            provider = _RecordingSummaryProvider(summary)
            providers.append(provider)
            return provider

        with patch("boss_harness.application.has_anthropic_credential", return_value=False):
            service = workspace.service(
                config=ModelConfig(provider="openai", model="summary-demo"),
                provider_factory=factory)
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            service.sessions.record_turn(thread_id, "turn-1", "completed")
            service.sessions.append(thread_id, Entry(type="item", payload={
                "kind": "toolCall", "toolName": "boss_job_search",
                "status": "completed", "executionState": "completed", "turnId": "turn-1",
                "result": {"ok": True, "data": "小结果"}}))
            before = json.dumps(service.sessions.read_items(thread_id),
                                ensure_ascii=False, sort_keys=True)
            _, alive, status = _start_and_wait(service, thread_id)
            checkpoint = (status.get("result") or {}).get("checkpoint") or {}
            payload = (json.loads(providers[0].requests[0].messages[0].text)
                       if providers and providers[0].requests else {})
            source_fragment = payload.get("sourceFragment", "")
            checked += _expect_value(
                (alive, status["status"], status.get("code"),
                 any(key.startswith("summaryProjection") for key in checkpoint),
                 "小结果" in source_fragment, '"resultOmitted":true' in source_fragment,
                 checkpoint.get("sourceCharacters"), len(source_fragment)),
                (False, "completed", None, False, True, False,
                 len(source_fragment), len(source_fragment)),
                "小会话端到端保留原文且不写入投影元数据")
            checked += _expect_value(
                json.dumps(service.sessions.read_items(thread_id),
                           ensure_ascii=False, sort_keys=True),
                before, "小会话压缩后原始条目不变")
        finally:
            service.close()

    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        providers: list[_RecordingSummaryProvider] = []

        def factory(config):
            provider = _RecordingSummaryProvider(summary)
            providers.append(provider)
            return provider

        with patch("boss_harness.application.has_anthropic_credential", return_value=False):
            service = workspace.service(
                config=ModelConfig(provider="openai", model="summary-demo"),
                provider_factory=factory)
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            service.sessions.record_turn(thread_id, "turn-1", "completed")
            service.sessions.append(thread_id, Entry(type="item", payload={
                "kind": "toolCall", "toolName": "boss_job_search",
                "status": "completed", "executionState": "completed", "turnId": "turn-1",
                "result": {"ok": True, "items": [{
                    "id": "job-1",
                    "data": "a" * 500_000 + "MIDDLE_FACT" + "a" * 500_000 + "TAIL_FACT"}]},
                "modelResult": "m" * 1_000_000,
                "resultSummary": "结果摘要"}))
            before = json.dumps(service.sessions.read_items(thread_id),
                                ensure_ascii=False, sort_keys=True)
            _, alive, status = _start_and_wait(service, thread_id)
            checkpoint = (status.get("result") or {}).get("checkpoint") or {}
            payload = (json.loads(providers[0].requests[0].messages[0].text)
                       if providers and providers[0].requests else {})
            source_fragment = payload.get("sourceFragment", "")
            checked += _expect_value(
                (alive, status["status"], status.get("code"),
                 len(source_fragment) <= 1_000_000,
                 '"resultOmitted":true' in source_fragment,
                 '"resultRef"' in source_fragment,
                 '"resultPreview"' in source_fragment,
                 "MIDDLE_FACT" not in source_fragment,
                 "TAIL_FACT" in source_fragment,
                 '"modelResult":"' in source_fragment),
                (False, "completed", None, True, True, True, True, True, True, False),
                "超大工具结果端到端只发送确定性投影")
            after = checkpoint.get("summaryProjectionCharactersAfter")
            checked += _expect_value(
                (checkpoint.get("summaryProjectionVersion"),
                 checkpoint.get("summaryProjectionItemCount"),
                 (checkpoint.get("summaryProjectionCharactersBefore") or 0) > 1_000_000,
                 after, checkpoint.get("sourceCharacters"),
                 isinstance(checkpoint.get("sourceTextDigest"), str)
                 and len(checkpoint["sourceTextDigest"]) == 64),
                (1, 1, True, len(source_fragment), len(source_fragment), True),
                "超大工具结果端到端写入投影元数据")
            checked += _expect_value(
                json.dumps(service.sessions.read_items(thread_id),
                           ensure_ascii=False, sort_keys=True),
                before, "超大工具结果压缩后原始条目不变")
        finally:
            service.close()

    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        providers: list[_RecordingSummaryProvider] = []

        def factory(config):
            provider = _RecordingSummaryProvider(summary)
            providers.append(provider)
            return provider

        capabilities = ModelCapabilities(context_window=12_000, max_output_tokens=1_000)
        catalog = ModelCatalog({("openai", "summary-demo"): capabilities})
        with patch("boss_harness.application.has_anthropic_credential", return_value=False):
            service = workspace.service(
                config=ModelConfig(provider="openai", model="summary-demo", max_tokens=8_000),
                provider_factory=factory, model_catalog=catalog)
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            service.sessions.record_turn(thread_id, "turn-1", "completed")
            service.sessions.append(thread_id, Entry(type="item", payload={
                "kind": "toolCall", "toolName": "boss_job_search",
                "status": "completed", "executionState": "completed", "turnId": "turn-1",
                "result": {"ok": True, "data": "b" * 150_000}}))
            _, alive, status = _start_and_wait(service, thread_id)
            checkpoint = (status.get("result") or {}).get("checkpoint") or {}
            payload = (json.loads(providers[0].requests[0].messages[0].text)
                       if providers and providers[0].requests else {})
            source_fragment = payload.get("sourceFragment", "")
            checked += _expect_value(
                (alive, status["status"], status.get("code"),
                 checkpoint.get("summaryProjectionVersion"),
                 (checkpoint.get("summaryProjectionCharactersBefore") or 1_000_000)
                 < 1_000_000,
                 checkpoint.get("summaryProjectionCharactersAfter"),
                 '"resultOmitted":true' in source_fragment),
                (False, "completed", None, 1, True, len(source_fragment), True),
                "请求上限触发端到端确定性投影")
        finally:
            service.close()
    return checked


def _check_documentation(structures: int, behaviors: int) -> None:
    reference = _read(TECHNICAL_REFERENCE)
    if "scripts/check_application_compaction.py" not in reference:
        raise ValueError("TECHNICAL_REFERENCE.md 缺少 check_application_compaction.py 的索引")
    summary = f"{structures} 项结构、{behaviors} 项行为"
    if summary not in reference:
        raise ValueError(f"TECHNICAL_REFERENCE.md 缺少压缩检查的计数：{summary}")


def main() -> int:
    structures = _check_structures()
    behaviors = sum((_plan_checks(), _start_checks(), _job_checks(), _compact_checks(),
                     _stream_checks(), _manual_context_checks(), _end_to_end_checks()))
    _check_documentation(structures, behaviors)
    print(f"上下文压缩入口检查通过：{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as error:
        print(f"检查失败：{error}")
        raise SystemExit(1) from None
