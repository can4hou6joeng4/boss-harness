#!/usr/bin/env python3
"""核对上下文压缩入口：context/compact、context/compact/plan、context/compact/start、
context/compact/abort、context/compact/read。

同步提交先校验线程存在与空闲状态，成功时返回上下文读取投影并带检查点；重复提交以
「没有新增可压缩内容」拒绝。计划入口返回 18 项投影，拒绝未知回合与越界保留量。后台
摘要入口校验模型格式（`-32602`）与并发上限，任务读取 / 中止对未知标识返回
`COMPACTION_JOB_NOT_FOUND`。这里在临时工作区与状态目录中真实构造 `ApplicationService`
（`provider=none`），验证拒绝分支、同步提交回执及手动压缩预算中的工作区外部上下文；
静态部分锁定五个 handler 与压缩方法的顺序。
后台摘要另用真实 `ApplicationService` 与 `SessionStore` 驱动提交后的目录同步、索引刷新
和提交不确定故障，核对已提交告警、队列与容量等待者不会被误伤。
"""

from __future__ import annotations

import ast
from contextlib import contextmanager, nullcontext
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

import boss_harness.session as session_module  # noqa: E402

from boss_harness.application import (ApplicationService, _CompactionCancelled,
                                      _CompactionFailure)  # noqa: E402
from boss_harness.compaction import (CompactionPolicy, ContextCompactionFailed,
                                     PrecompactionPolicy)  # noqa: E402
from boss_harness.models.capabilities import ModelCapabilities, ModelCatalog  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.models.types import (AssistantMessage, ModelRequest, StreamEvent, TextBlock,
                                      Usage)  # noqa: E402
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
    "                if projection:",
    "                    projection = {**projection,",
    '                                  "summaryProjectionCharactersAfter": len(planner.source)}',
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
    "if isinstance(event.message, AssistantMessage):",
    "assistant = AssistantMessage(",
    'blocks=(), stop_reason="error", usage=event.message.usage)',
    "if summary_is_truncated(assistant.stop_reason):",
    'raise _CompactionFailure("COMPACTION_SUMMARY_TRUNCATED",',
    '        if assistant.stop_reason != "stop":',
    "        if tool_event or assistant.tool_calls():",
    "        summary = assistant.text().strip()",
    "        if not summary:",
    "        if len(summary) > character_limit:",
    "        if summary_is_degenerate(summary):",
    '            raise _CompactionFailure("COMPACTION_SUMMARY_DEGENERATE",',
    '"摘要模型返回了过短或占位内容，未写入检查点；请重试或改用其他摘要模型",',
)
COMPACTION_USAGE = (
    "assistant: AssistantMessage | None, *, failure_code: str | None = None) -> None:",
    '"stopReason": assistant.stop_reason if assistant is not None else None, "eligible": False,',
)
RUN_COMPACTION = (
    "        except CheckpointCommittedError as exc",
    "            self._compaction_committed_warning(job, exc)",
    "        except CheckpointCommitUncertain as exc:",
    "            self._compaction_failed(job, exc.code, exc)",
    "        except Exception as exc:",
    '            self._compaction_failed(job, "COMPACTION_FAILED", exc)',
)
WAIT_COMPACTION = (
    '            workers = [job.get("worker") for job in self._compaction_jobs.values()]',
    '            workers.extend(job.get("worker") for job in self._precompaction_jobs.values()',
    '                           if job.get("worker") is not None)',
    '            workers.extend(job["_shutdown_abort"].worker for job in (*self._compaction_jobs.values(),',
    '                           *self._precompaction_jobs.values()) if "_shutdown_abort" in job)',
    "        join_until(workers, deadline)",
)
PRECOMPACTION_RETIREMENT = (
    '        job_id = self._precompaction_by_thread.pop(thread_id, None)',
    '            cancel = job.get("cancel")',
    '                cancel.set()',
    '            if worker is not None and worker.is_alive():',
    '                job["retired"] = True',
    '                    abort.start()',
)
PRECOMPACTION_FINGERPRINT = (
    '"baseUrlDigest": hashlib.sha256((config.base_url or "").encode("utf-8")).hexdigest()',
    '"sourceDigest": plan["sourceDigest"]',
)
PRECOMPACTION_CONSUME = (
    '        except CheckpointCommittedError as exc:',
    '                job.update(status="consumed", code=exc.code, checkpointId=exc.checkpoint_id)',
    '                return compacted',
    '            except (ValueError, ContextBudgetExceeded):',
)
PRECOMPACTION_PRUNING = (
    '                    if job.get("status") in {"failed", "ready", "stale", "consumed", "cancelled"}',
    '                    and not (job.get("worker") is not None and job["worker"].is_alive())',
    '                    and not (job.get("_shutdown_abort") is not None',
    '                             and not job["_shutdown_abort"].done.is_set())',
    '                    and self._precompaction_by_thread.get(job.get("threadId")) != job_id]',
    '        while len(self._precompaction_jobs) > MAX_RETAINED_PRECOMPACTION_JOBS:',
    '            expired = self._precompaction_jobs.pop(expired_id)',
    '                self._precompaction_by_thread.pop(expired["threadId"], None)',
)
SUMMARY_TEXT = (
    "## Active work\n"
    "用户已确认岗位，等待候选人回复。\n\n"
    "## Constraints\nNone\n\n"
    "## Decisions\nNone\n\n"
    "## Context\nNone"
)
GENERATE_COMPACTION = (
    "for removal_percent in SUMMARY_REMOVAL_PERCENTAGES:",
    "pruned_source = prune_summary_source(source, removal_percent)",
    'job["totalCharacters"] = len(planner.source)',
    'job["processedCharacters"] = 0',
    'job["modelRequestCount"] = request_count',
    '        except _CompactionCancelled:',
    'failure_code="COMPACTION_CANCELLED")',
    'if exc.code == "COMPACTION_SUMMARY_TRUNCATED":',
    '                except Exception:',
    'failure_code="COMPACTION_PROVIDER_ERROR")',
    'raise _CompactionFailure("COMPACTION_SUMMARY_TRUNCATED", message,'
)
PREPARE_TURN = (
    'required=not budget["withinBudget"],',
)
AUTO_COMPACT = (
    "if projection:",
    "projection = {**projection,",
    '"sourceCharacters": len(planner.source),',
    'if (not required and job is not None and job["status"] == "failed"',
    "return None",
)

WORKER_TIMEOUT_SECONDS = 10.0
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
               ("_run_compaction", COMPACT_RUN + RUN_COMPACTION),
               ("_record_compaction_usage", COMPACTION_USAGE),
               ("_generate_compaction", GENERATE_COMPACTION),
               ("_prepare_turn_request", PREPARE_TURN),
               ("_compact_during_turn", AUTO_COMPACT),
               ("_compaction_material", COMPACTION_MATERIAL), ("_stream_compaction", STREAM),
               ("_wait_compaction_jobs", WAIT_COMPACTION),
               ("_retire_precompaction_locked", PRECOMPACTION_RETIREMENT),
               ("_precompaction_config_fingerprint", PRECOMPACTION_FINGERPRINT),
               ("_prune_precompaction_jobs_locked", PRECOMPACTION_PRUNING),
               ("_consume_precompaction", PRECOMPACTION_CONSUME))
    for name, fragments in methods:
        body = _method(tree, source, name)
        position = -1
        for fragment in fragments:
            found = body.find(fragment, position + 1)
            if found < 0:
                raise ValueError(f"ApplicationService.{name} 的顺序缺少：{fragment}")
            position = found
            checked += 1
    if source.count("self._compaction_material(") != 4:
        raise ValueError("application.py 的手动、后台、预生成与自动摘要必须共用投影材料入口")
    if source.count("**projection}") != 2:
        raise ValueError("application.py 的后台与自动摘要检查点必须写入投影元数据")
    checked += 1
    return checked - 1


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

    def __init__(self, text: str, stop_reason: str = "stop",
                 usage: Usage | None = None) -> None:
        self.message = AssistantMessage(blocks=(TextBlock(text=text),), stop_reason=stop_reason,
                                        usage=usage)

    def stream(self, request):
        return iter((StreamEvent(type="done", message=self.message),))


class _ErrorSummaryProvider:
    """只发布一条 error 事件的最小 provider；终态消息仅用于携带 usage。"""

    def __init__(self, message: AssistantMessage | None) -> None:
        self.message = message

    def stream(self, request):
        return iter((StreamEvent(type="error", reason="error", error="摘要模型失败",
                                 message=self.message),))


class _RecordingSummaryProvider(_SummaryProvider):
    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.requests = []

    def stream(self, request):
        self.requests.append(request)
        return super().stream(request)


class _ScriptedSummaryProvider:
    """按顺序回放摘要响应并记录请求；末条结果会重复用于剩余请求。"""

    def __init__(self, outcomes: list[tuple[str, str, Usage | None]]) -> None:
        self.outcomes = outcomes
        self.requests = []

    def stream(self, request):
        self.requests.append(request)
        text, stop_reason, usage = self.outcomes[min(len(self.requests) - 1, len(self.outcomes) - 1)]
        return iter((StreamEvent(type="done", message=AssistantMessage(
            blocks=(TextBlock(text=text),), stop_reason=stop_reason, usage=usage)),))


def _start_and_wait(service: ApplicationService, thread_id: str, through_turn_id: str = "turn-1"):
    job_id = service.on_context_compact_start(
        {"threadId": thread_id, "throughTurnId": through_turn_id})["jobId"]
    worker = service._compaction_jobs[job_id]["worker"]
    worker.join(10)
    status = service.on_context_compact_read({"jobId": job_id})
    return job_id, worker.is_alive(), status


def _stream_call(text: str, *, limit: int = 32_000, stop_reason: str = "stop",
                 usage: Usage | None = None) -> AssistantMessage:
    # _stream_compaction 不读取实例状态：用占位 self 直接驱动真实校验路径。
    return ApplicationService._stream_compaction(
        object(), _SummaryProvider(text, stop_reason, usage), None, threading.Event(),
        character_limit=limit)


def _stream_error_call(message: AssistantMessage | None) -> _CompactionFailure:
    try:
        ApplicationService._stream_compaction(
            object(), _ErrorSummaryProvider(message), None, threading.Event(), character_limit=32_000)
    except _CompactionFailure as error:
        return error
    raise ValueError("压缩摘要流行为变化 错误终态：期望 COMPACTION_PROVIDER_ERROR，实际未抛出")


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
    truncated_usage = Usage(input=120, output=64, cache_read=7)
    try:
        _stream_call("用户已确认岗位。", stop_reason="length", usage=truncated_usage)
    except _CompactionFailure as error:
        checked += _expect_value(
            (error.code, error.assistant.stop_reason, error.assistant.text(),
             error.assistant.usage),
            ("COMPACTION_SUMMARY_TRUNCATED", "length", "用户已确认岗位。", truncated_usage),
            "输出上限截断判失败并保留内容与用量")
    else:
        raise ValueError("压缩摘要流行为变化 截断判失败：期望 COMPACTION_SUMMARY_TRUNCATED，实际未抛出")
    checked += _expect_stream_failure(lambda: _stream_call("用户已确认岗位。", stop_reason="tool_use"),
                                      "COMPACTION_INVALID_STOP_REASON", "其他非正常停止拒绝")
    usage_error = _stream_error_call(AssistantMessage(
        blocks=(TextBlock(text="不应提交"),), stop_reason="error",
        usage=Usage(input=100, output=20, cache_read=3, cache_write=4)))
    checked += _expect_value(
        (usage_error.code, usage_error.assistant.stop_reason, usage_error.assistant.blocks,
         usage_error.assistant.usage),
        ("COMPACTION_PROVIDER_ERROR", "error", (),
         Usage(input=100, output=20, cache_read=3, cache_write=4)),
        "摘要错误终态保留用量并清空内容",
    )
    zero_error = _stream_error_call(AssistantMessage(
        blocks=(TextBlock(text="不应提交"),), stop_reason="error", usage=Usage()))
    checked += _expect_value(
        (zero_error.code, zero_error.assistant.blocks, zero_error.assistant.usage),
        ("COMPACTION_PROVIDER_ERROR", (), Usage()),
        "摘要错误终态显式零用量不当作缺失",
    )
    no_usage_error = _stream_error_call(AssistantMessage(stop_reason="error"))
    checked += _expect_value(
        (no_usage_error.code, no_usage_error.assistant.stop_reason,
         no_usage_error.assistant.blocks, no_usage_error.assistant.usage),
        ("COMPACTION_PROVIDER_ERROR", "error", (), None), "摘要错误终态缺用量时不伪造",
    )
    bare_error = _stream_error_call(None)
    checked += _expect_value((bare_error.code, bare_error.assistant),
                             ("COMPACTION_PROVIDER_ERROR", None), "摘要错误无终态消息不写用量")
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
                SimpleNamespace(source="材料", source_digest=plan["sourceDigest"], character_limit=32_000))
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


class _BlockingTurnProvider:
    """占住非交互会话槽位的真实回合线路替身，不访问网络。"""

    id = "probe-turn"

    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()

    def stream(self, request):
        self.started.set()
        if not self.release.wait(WORKER_TIMEOUT_SECONDS):
            raise RuntimeError("阻塞回合门控超时")
        yield StreamEvent(type="done", message=AssistantMessage(
            blocks=(TextBlock(text="已处理"),)))


class _PrecompactionProvider:
    """Deterministic summary provider for ready-consumption checks."""

    id = "probe-precompaction"

    def __init__(self, summary: str) -> None:
        self.summary = summary
        self.started = threading.Event()
        self.release = threading.Event()
        self.requests: list[ModelRequest] = []

    def stream(self, request):
        self.started.set()
        self.requests.append(request)
        if not self.release.wait(WORKER_TIMEOUT_SECONDS):
            raise RuntimeError("预压缩门控超时")
        yield StreamEvent(type="done", message=AssistantMessage(blocks=(TextBlock(text=self.summary),)))

    def request_abort(self) -> None:
        self.release.set()


class _GatedSummaryProvider:
    """可停在响应前的摘要线路替身，用于在提交前布置故障与队列。"""

    id = "probe-summary"

    def __init__(self, gate: threading.Event) -> None:
        self.gate = gate
        self.started = threading.Event()

    def stream(self, request):
        self.started.set()
        if not self.gate.wait(WORKER_TIMEOUT_SECONDS):
            raise RuntimeError("摘要门控超时")
        yield StreamEvent(type="done", message=AssistantMessage(
            blocks=(TextBlock(text=SUMMARY_TEXT),)))


def _wait_event(event: threading.Event, label: str) -> int:
    if not event.wait(WORKER_TIMEOUT_SECONDS):
        raise ValueError(f"压缩后台行为变化 {label}：{WORKER_TIMEOUT_SECONDS} 秒内没有到达")
    return 1


def _worker_case(fault: str) -> int:
    checked = 0
    summary_gate = threading.Event()
    blocker = _BlockingTurnProvider()
    summary = _GatedSummaryProvider(summary_gate)
    factory_calls: list[str] = []

    def provider_factory(config):
        role = "summary" if factory_calls else "turn"
        factory_calls.append(role)
        return summary if role == "summary" else blocker

    with TemporaryDirectory() as directory, _clean_environment():
        root = Path(directory)
        (root / "workspace").mkdir()
        server = JsonRpcServer()
        server._out = io.StringIO()
        service = ApplicationService(
            server, root / "state", ModelConfig(provider="openai", model="m1"),
            None, provider_factory=provider_factory, workspace=root / "workspace")
        service.on_initialize({"clientInfo": {"name": "probe", "version": "1.0"},
                               "protocolVersion": "0.2.0"})
        service.on_initialized(None)
        service.runtimes.capacity = 2
        blocker_worker = None
        worker = None
        target_id = ""
        queue_id = ""
        try:
            blocker_id = service.on_thread_start({})["thread"]["id"]
            target_id = service.on_thread_start({})["thread"]["id"]
            _seed(service, target_id)
            service.on_turn_start({"threadId": blocker_id, "input": "阻塞"})
            checked += _wait_event(blocker.started, f"{fault} 阻塞回合")
            blocker_worker = service.runtimes.active[blocker_id]["worker"]
            job_id = service.on_context_compact_start(
                {"threadId": target_id, "throughTurnId": "turn-1"})["jobId"]
            checked += _wait_event(summary.started, f"{fault} 摘要请求")
            job = service._compaction_jobs[job_id]
            worker = job.get("worker")
            if worker is None:
                raise ValueError(f"压缩后台行为变化 {fault}：缺少后台摘要线程")
            queued = service.on_queue_add({"threadId": target_id, "input": "后续"})
            queue_id = queued["queueItem"]["id"]
            checked += _expect_value(service.queue.get(target_id, queue_id)["status"],
                                     "queued", f"{fault} 初始队列")
            checked += _expect_value(list(service._capacity_waiters), [target_id],
                                     f"{fault} 初始等待者")
            server._out = io.StringIO()
            guard = nullcontext()
            failed_index = [False]
            if fault == "fsync":
                guard = patch.object(session_module, "_fsync_directory",
                                     side_effect=OSError("目录同步失败"))
            elif fault == "index":
                original_index = service.sessions._index_thread

                def failing_index(thread_id, connection):
                    if job.get("status") == "completed" and not failed_index[0]:
                        failed_index[0] = True
                        raise OSError("索引刷新失败")
                    return original_index(thread_id, connection)

                guard = patch.object(service.sessions, "_index_thread", new=failing_index)
            elif fault == "uncertain":
                def vanishing_replace(source, target):
                    Path(target).unlink()
                    raise OSError("替换后消失")

                guard = patch.object(session_module.os, "replace", new=vanishing_replace)
            with guard as patched:
                summary_gate.set()
                worker.join(WORKER_TIMEOUT_SECONDS)
            if fault == "fsync":
                checked += _expect_value(patched.call_count, 1, "目录同步故障触发")
            elif fault == "index":
                checked += _expect_value(failed_index[0], True, "索引刷新故障触发")
            elif fault == "uncertain":
                checked += _expect_value(service.sessions.path_for(target_id).exists(), False,
                                         "发布故障触发")
            checked += _expect_value(worker.is_alive(), False, f"{fault} 工作线程退出")
            terminal = service.on_context_compact_read({"jobId": job_id})
            expected_terminal = {
                "normal": ("completed", None),
                "fsync": ("completed", "COMPACTION_COMMITTED_REFRESH_FAILED"),
                "index": ("completed", "COMPACTION_COMMITTED_REFRESH_FAILED"),
                "uncertain": ("failed", "COMPACTION_COMMIT_UNCERTAIN"),
            }[fault]
            checked += _expect_value((terminal.get("status"), terminal.get("code")),
                                     expected_terminal, f"{fault} 任务终态")
            if fault in {"fsync", "index"}:
                checked += _expect_value(
                    str(terminal.get("message", "")).startswith("摘要已提交并生效"),
                    True, f"{fault} 已提交告警")
            elif fault == "normal":
                checked += _expect_value(
                    terminal.get("message") is None
                    and isinstance(terminal.get("result"), dict)
                    and terminal["result"].get("checkpoint", {}).get("summary") == SUMMARY_TEXT,
                    True, "正常完成结果")
            elif fault == "uncertain":
                checked += _expect_value("提交结果无法确认" in str(terminal.get("message", "")),
                                         True, "提交不确定告警")
            if fault != "uncertain":
                checkpoint = service.on_context_read({"threadId": target_id})["checkpoint"]
                checked += _expect_value(
                    isinstance(checkpoint, dict) and checkpoint.get("summary") == SUMMARY_TEXT,
                    True, f"{fault} 检查点落盘")
                item = service.queue.get(target_id, queue_id)
                checked += _expect_value((item["status"], item.get("pausedReason")),
                                         ("queued", None), f"{fault} 队列保持")
            else:
                checked += _expect_value(
                    service.queue._pending_pauses.get(target_id),
                    {"followUp": "COMPACTION_FAILED"}, "提交不确定仍请求暂停队列")
            waiters = [entry["threadId"] for entry in
                       service.on_runtime_resources_read({})["waiters"]]
            checked += _expect_value(waiters, [] if fault == "uncertain" else [target_id],
                                     f"{fault} 容量等待者")
            if fault != "uncertain":
                events = [json.loads(line) for line in server._out.getvalue().splitlines()
                          if line.strip()]
                terminal_events = [event.get("method") for event in events
                                   if (event.get("params") or {}).get("jobId") == job_id
                                   and event.get("method") in {"context/compactionCompleted",
                                                               "context/compacted",
                                                               "context/compactionFailed"}]
                checked += _expect_value(terminal_events,
                                         ["context/compactionCompleted", "context/compacted"],
                                         f"{fault} 终态通知")
        finally:
            if queue_id and target_id:
                try:
                    service.on_queue_remove({"threadId": target_id, "queueId": queue_id})
                except Exception:
                    pass
            summary_gate.set()
            blocker.release.set()
            for thread in (worker, blocker_worker):
                if thread is not None:
                    thread.join(WORKER_TIMEOUT_SECONDS)
            service.close()
    return checked


def _precompaction_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        provider = _PrecompactionProvider(SUMMARY_TEXT)
        workspace = _Workspace(directory)
        with patch.dict(os.environ, {"BOSS_HARNESS_PRECOMPACTION":
                                     '{"enabled":true,"triggerPercent":70,"keepRecentTokens":1}'}):
            service = workspace.service(
                config=ModelConfig(provider="openai", model="summary-demo"),
                provider_factory=lambda config: provider)
        try:
            thread_id = service.on_thread_start({})["thread"]["id"]
            _seed(service, thread_id)
            for index in range(6):
                service.sessions.append(thread_id, Entry(type="item", payload={
                    "kind": "userMessage", "text": f"背景材料 {index} " + "内容" * 120,
                    "turnId": "turn-1"}))
            service.sessions.record_turn(thread_id, "turn-2", "completed")
            service.sessions.append(thread_id, Entry(type="item", payload={
                "kind": "userMessage", "text": "近期保留材料", "turnId": "turn-2"}))
            service.sessions.record_turn(thread_id, "turn-3", "completed")
            service.sessions.append(thread_id, Entry(type="item", payload={
                "kind": "userMessage", "text": "最新材料", "turnId": "turn-3"}))
            turn = {"threadId": thread_id, "turnId": "turn-3", "runner": SimpleNamespace(
                last_preparation=(None, {"withinBudget": True, "estimatedInputTokens": 700,
                                         "inputBudget": 1000}), provider=object()),
                "compactionPolicy": CompactionPolicy(enabled=True, keep_recent_tokens=1)}
            service._maybe_start_precompaction(turn)
            checked += _wait_event(provider.started, "预压缩模型请求启动")
            provider.release.set()
            job_id = next(iter(service._precompaction_jobs))
            worker = service._precompaction_jobs[job_id]["worker"]
            worker.join(WORKER_TIMEOUT_SECONDS)
            checked += _expect_value(service._precompaction_jobs[job_id]["status"],
                                     "ready", "预压缩结果进入 ready")
            active_turn = {"threadId": thread_id, "turnId": "turn-4",
                           "compactionPolicy": CompactionPolicy(enabled=True, keep_recent_tokens=1),
                           "cancel": threading.Event()}
            active_turn["runner"] = SimpleNamespace(
                config=ModelConfig(provider="openai", model="summary-demo"),
                preparing_request_index=0, external_messages=(), safe_error=lambda error: str(error))
            active_turn["worker"] = threading.current_thread()
            service.sessions.record_turn(thread_id, "turn-4", "running")
            with service.runtimes.lock:
                service.runtimes.active[thread_id] = {"turnId": "turn-4"}
            request = ModelRequest(model="summary-demo", system="系统",
                                   messages=service.context.history(thread_id), max_tokens=100)
            plan = service.context.compaction_plan(thread_id, keep_recent_tokens=1,
                                                   _active_turn_id="turn-4")
            try:
                compacted_request = service.context.compacted_request(
                    request, service._precompaction_jobs[job_id]["summary"], plan,
                    _active_turn_id="turn-4")
            except ValueError as error:
                raise ValueError(f"预压缩契约准备失败：{error}") from None
            with patch.object(service.context, "read", side_effect=RuntimeError("刷新读取失败")):
                compacted = service._consume_precompaction(active_turn, request)
            checkpoint = next((entry.get("payload", {}) for entry in service.sessions.read(thread_id)
                               if entry.get("type") == "context_checkpoint"), {})
            checked += _expect_value((compacted is not None, job_id in service._precompaction_jobs,
                                      service._precompaction_by_thread.get(thread_id), checkpoint.get("summary")),
                                     (True, False, None, SUMMARY_TEXT),
                                     "ready 预压缩摘要刷新失败后保留提交结果且不重复压缩")
        finally:
            provider.release.set()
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

    for label, message, raw_usage in (
        ("带用量", AssistantMessage(
            blocks=(TextBlock(text="不应提交"),), stop_reason="error",
            usage=Usage(input=100, output=20, cache_read=3)),
         {"input": 100, "output": 20, "cache_read": 3, "cache_write": 0, "reasoning": None}),
        ("缺用量", AssistantMessage(stop_reason="error"), None),
        ("无终态", None, None),
    ):
        with TemporaryDirectory() as directory, _clean_environment():
            workspace = _Workspace(directory)

            def factory(config, message=message):
                return _ErrorSummaryProvider(message)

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
                    "result": {"ok": True, "data": "待摘要材料"}}))
                job_id, alive, status = _start_and_wait(service, thread_id)
                entries = service.sessions.read_entries(thread_id)
                usage_view = service.on_thread_usage_read({"threadId": thread_id})
            finally:
                service.close()
            summary_usage = [entry["payload"] for entry in entries
                             if entry.get("type") == "context_summary_usage"]
            checkpoints = [entry for entry in entries
                           if entry.get("type") == "context_checkpoint"]
            summary_tasks = usage_view["summaryTasks"]
            if message is None:
                checked += _expect_value(
                    (alive, status.get("status"), status.get("code"), summary_usage,
                     checkpoints, summary_tasks["requests"], usage_view["totals"]["requests"]),
                    (False, "failed", "COMPACTION_PROVIDER_ERROR", [], [], 0, 0),
                    f"摘要错误终态 {label} 不写用量")
                continue
            record = summary_usage[0] if summary_usage else {}
            checked += _expect_value(
                (alive, status.get("status"), status.get("code"), len(summary_usage),
                 len(checkpoints), record.get("jobId") == job_id, record.get("usage"),
                 record.get("stopReason"), record.get("eligible"), record.get("rejectedCode"),
                 isinstance(record.get("requestFingerprint"), str)
                 and len(record["requestFingerprint"]) == 64, record.get("fragmentIndex")),
                (False, "failed", "COMPACTION_PROVIDER_ERROR", 1, 0, True, raw_usage,
                 "error", False, "COMPACTION_PROVIDER_ERROR", True, 1),
                f"摘要错误终态 {label} 持久化")
            if raw_usage is None:
                checked += _expect_value(
                    (summary_tasks["requests"], summary_tasks["verifiedRequests"],
                     summary_tasks["unverifiedRequests"], summary_tasks["unreportedRequests"],
                     summary_tasks["unverifiedReasons"], usage_view["totals"]["requests"],
                     usage_view["totals"]["unreportedRequests"]),
                    (1, 0, 1, 1, {"missing": 1}, 1, 1),
                    f"摘要错误终态 {label} 汇总未上报")
            else:
                checked += _expect_value(
                    (summary_tasks["requests"], summary_tasks["verifiedRequests"],
                     summary_tasks["unverifiedRequests"], summary_tasks["promptTokens"],
                     summary_tasks["outputTokens"], summary_tasks["cacheReadTokens"],
                     summary_tasks["cacheWriteTokens"], usage_view["totals"]["requests"],
                     usage_view["totals"]["promptTokens"], usage_view["totals"]["outputTokens"]),
                    (1, 1, 0, 100, 20, 3, None, 1, 100, 20),
                    f"摘要错误终态 {label} 计入汇总")
    for label, failure, expected_status, expected_code, failure_code in (
        ("取消", _CompactionCancelled, "cancelled", "COMPACTION_CANCELLED", "COMPACTION_CANCELLED"),
        ("流异常", RuntimeError, "failed", "COMPACTION_FAILED", "COMPACTION_PROVIDER_ERROR"),
    ):
        with TemporaryDirectory() as directory, _clean_environment():
            workspace = _Workspace(directory)
            with patch("boss_harness.application.has_anthropic_credential", return_value=False):
                service = workspace.service(
                    config=ModelConfig(provider="openai", model="summary-demo"),
                    provider_factory=lambda config: _SummaryProvider(SUMMARY_TEXT))
            try:
                thread_id = service.on_thread_start({})["thread"]["id"]
                service.sessions.record_turn(thread_id, "turn-1", "completed")
                service.sessions.append(thread_id, Entry(type="item", payload={
                    "kind": "toolCall", "toolName": "boss_job_search", "status": "completed",
                    "executionState": "completed", "turnId": "turn-1",
                    "result": {"ok": True, "data": "待摘要材料"}}))
                def fail_stream(*args, _failure=failure, **kwargs):
                    raise _failure("provider stream failed") if _failure is RuntimeError else _failure
                service._stream_compaction = fail_stream
                job_id, alive, status = _start_and_wait(service, thread_id)
                entries = service.sessions.read_entries(thread_id)
                rows = [entry["payload"] for entry in entries
                        if entry.get("type") == "context_summary_usage"]
                row = rows[0] if rows else {}
                usage_view = service.on_thread_usage_read({"threadId": thread_id})
                checked += _expect_value(
                    (alive, status.get("status"), status.get("code"), len(rows),
                     row.get("jobId") == job_id, row.get("usage"), row.get("stopReason"),
                     row.get("rejectedCode"), usage_view["summaryTasks"]["requests"],
                     usage_view["summaryTasks"]["unreportedRequests"]),
                    (False, expected_status, expected_code, 1, True, None, None,
                     failure_code, 1, 1),
                    f"摘要 attempt {label} 失败用量归属")
            finally:
                service.close()
    return checked


def _truncation_checks() -> int:
    summary = SUMMARY_TEXT
    checked = 0
    for label, outcomes, expected in (
        ("截断后删减重试成功",
         [("部分摘要", "length", Usage(input=200, output=64, cache_read=3)),
          (summary, "stop", Usage(input=150, output=20, cache_read=2))],
         ("completed", None)),
        ("五档删减耗尽",
         [("部分摘要", "length", Usage(input=100, output=50))],
         ("failed", "COMPACTION_SUMMARY_TRUNCATED")),
    ):
        with TemporaryDirectory() as directory, _clean_environment():
            workspace = _Workspace(directory)
            providers: list[_ScriptedSummaryProvider] = []

            def factory(config, outcomes=outcomes):
                provider = _ScriptedSummaryProvider(outcomes)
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
                    "status": "failed", "executionState": "failed", "turnId": "turn-1",
                    "errorCode": "UPSTREAM_ERROR",
                    "result": {"ok": False, "error": {"message": "原始错误保留"}}}))
                service.sessions.append(thread_id, Entry(type="item", payload={
                    "kind": "toolCall", "toolName": "boss_job_search",
                    "status": "completed", "executionState": "completed", "turnId": "turn-1",
                    "result": {"ok": True, "data": "旧工具结果" * 500},
                    "modelResult": "旧模型结果" * 100, "resultSummary": "旧摘要"}))
                service.sessions.record_turn(thread_id, "turn-2", "completed")
                service.sessions.append(thread_id, Entry(type="item", payload={
                    "kind": "userMessage", "text": "最近消息保留", "turnId": "turn-2"}))
                before = json.dumps(service.sessions.read_items(thread_id),
                                    ensure_ascii=False, sort_keys=True)
                job_id, alive, status = _start_and_wait(service, thread_id)
                entries = service.sessions.read_entries(thread_id)
                after = json.dumps(service.sessions.read_items(thread_id),
                                   ensure_ascii=False, sort_keys=True)
                checkpoints = [entry for entry in entries
                               if entry.get("type") == "context_checkpoint"]
                usage_rows = [entry["payload"] for entry in entries
                              if entry.get("type") == "context_summary_usage"]
                requests = providers[0].requests if providers else []
                checked += _expect_value(
                    (alive, status.get("status"), status.get("code"),
                     after == before, before.find("最近消息保留") >= 0,
                     len(checkpoints)),
                    (False, expected[0], expected[1], True, True,
                     0 if expected[1] else 1),
                    f"{label} 状态与原历史")
                if expected[1]:
                    checked += _expect_value(
                        (len(requests), status.get("modelRequestCount"), len(usage_rows),
                         all(row.get("rejectedCode") == "COMPACTION_SUMMARY_TRUNCATED"
                             and row.get("stopReason") == "length" for row in usage_rows),
                         "0%、10%、20%、50%、100%" in status.get("message", ""),
                         "未写入检查点" in status.get("message", ""),
                         "新建会话" in status.get("message", "")),
                        (5, 5, 5, True, True, True, True),
                        f"{label} 五档请求与错误提示")
                    continue
                first_payload = json.loads(requests[0].messages[0].text) if requests else {}
                second_payload = json.loads(requests[1].messages[0].text) if len(requests) > 1 else {}
                first_source = first_payload.get("sourceFragment", "")
                second_source = second_payload.get("sourceFragment", "")
                checkpoint = (status.get("result") or {}).get("checkpoint") or {}
                first_row = usage_rows[0] if usage_rows else {}
                second_row = usage_rows[1] if len(usage_rows) > 1 else {}
                checked += _expect_value(
                    (len(requests), len(usage_rows),
                     first_row.get("rejectedCode"), first_row.get("stopReason"),
                     first_row.get("eligible"),
                     (first_row.get("usage") or {}).get("input"),
                     (first_row.get("usage") or {}).get("output"),
                     second_row.get("rejectedCode"), second_row.get("stopReason"),
                     (second_row.get("usage") or {}).get("input"),
                     (second_row.get("usage") or {}).get("output")),
                    (2, 2, "COMPACTION_SUMMARY_TRUNCATED", "length", False,
                     200, 64, None, "stop", 150, 20),
                    f"{label} 请求与用量记录")
                checked += _expect_value(
                    (first_payload.get("sourceCharacters"), second_payload.get("sourceCharacters"),
                     first_payload.get("sourceCharacters", 0) > second_payload.get("sourceCharacters", 0),
                     "旧工具结果" in first_source, "旧工具结果" not in second_source,
                     '"resultPruned":true' in second_source,
                     "原始错误保留" in first_source, "原始错误保留" in second_source,
                     checkpoint.get("sourceCharacters"), checkpoint.get("sourceCharacters")
                     == second_payload.get("sourceCharacters"),
                     isinstance(checkpoint.get("sourceTextDigest"), str)
                     and len(checkpoint.get("sourceTextDigest")) == 64),
                    (len(first_source), len(second_source), True, True, True, True,
                     True, True, len(second_source), True, True),
                    f"{label} 删减来源与原始错误保留")
            finally:
                service.close()
    return checked


def _auto_compaction_checks() -> int:
    checked = 0
    for required, reason, expected_error in ((False, "threshold", None),
                                             (True, "overflow", "COMPACTION_SUMMARY_TRUNCATED")):
        with TemporaryDirectory() as directory, _clean_environment():
            workspace = _Workspace(directory)
            with patch("boss_harness.application.has_anthropic_credential", return_value=False):
                service = workspace.service(
                    config=ModelConfig(provider="openai", model="summary-demo"),
                    provider_factory=lambda config: SimpleNamespace())
            try:
                thread_id = service.on_thread_start({})["thread"]["id"]
                service.sessions.record_turn(thread_id, "turn-1", "completed")
                service.sessions.append(thread_id, Entry(type="item", payload={
                    "kind": "userMessage", "text": "历史消息保留", "turnId": "turn-1"}))
                before = json.dumps(service.sessions.read_items(thread_id),
                                    ensure_ascii=False, sort_keys=True)
                plan = {"throughTurnId": "turn-1", "sourceDigest": "a" * 64,
                        "retainedItemCount": 0, "firstKeptItemId": None,
                        "estimatedRetainedTokens": 0}
                service.context.compaction_plan = lambda *args, **kwargs: dict(plan)
                service._compaction_material = lambda *args, **kwargs: (dict(plan), "材料", {})
                compacted: list = []
                service.context.compact = lambda *args, **kwargs: compacted.append((args, kwargs))

                def fail_generate(job, source, **kwargs):
                    raise _CompactionFailure(
                        "COMPACTION_SUMMARY_TRUNCATED", "摘要截断测试",
                        assistant=AssistantMessage(blocks=(TextBlock(text="部分摘要"),),
                                                   stop_reason="length", usage=Usage(input=11, output=7)))

                service._generate_compaction = fail_generate
                config = ModelConfig(provider="openai", model="summary-demo")
                runner = SimpleNamespace(
                    config=config, provider=object(), external_messages=(),
                    preparing_request_index=0, context_abort=None,
                    safe_error=lambda error: str(error))
                turn = {"threadId": thread_id, "turnId": "turn-2", "runner": runner,
                        "compactionPolicy": CompactionPolicy(
                            enabled=True, trigger_percent=80, keep_recent_tokens=1),
                        "cancel": threading.Event(), "worker": threading.current_thread()}
                service.runtimes.active[thread_id] = turn
                workspace.take()
                request = ModelRequest(model="summary-demo", system="系统", messages=(),
                                       max_tokens=100)
                if required:
                    try:
                        service._compact_during_turn(turn, request, reason, required=True)
                    except ContextCompactionFailed as error:
                        checked += _expect_value((error.code, str(error)),
                                                 (expected_error, "摘要截断测试"),
                                                 "必须压缩失败返回可操作错误码")
                    else:
                        raise ValueError("自动压缩行为变化 必须压缩失败：期望 ContextCompactionFailed，实际未抛出")
                else:
                    result = service._compact_during_turn(turn, request, reason, required=False)
                    checked += _expect_value(result, None, "非必须压缩失败可跳过")
                events = workspace.take()
                failed = [event.get("params", {}) for event in events
                          if event.get("method") == "context/compactionFailed"]
                checked += _expect_value(
                    (len(failed), (failed[0].get("status"), failed[0].get("code"))
                     if failed else None,
                     failed[0].get("message") if failed else None, compacted,
                     json.dumps(service.sessions.read_items(thread_id),
                                ensure_ascii=False, sort_keys=True) == before,
                     service.runtimes.active.get(thread_id) is turn),
                    (1, ("failed", "COMPACTION_SUMMARY_TRUNCATED"), "摘要截断测试", [], True, True),
                    f"自动压缩 {reason} 失败可见且不写检查点")
            finally:
                service.runtimes.active.pop(thread_id, None)
                service.close()
    return checked


def _worker_checks() -> int:
    return sum(_worker_case(fault) for fault in ("normal", "fsync", "index", "uncertain"))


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
                     _stream_checks(), _truncation_checks(), _auto_compaction_checks(),
                     _manual_context_checks(), _precompaction_checks(), _end_to_end_checks(),
                     _worker_checks()))
    _check_documentation(structures, behaviors)
    print(f"上下文压缩入口检查通过：{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as error:
        print(f"检查失败：{error}")
        raise SystemExit(1) from None
