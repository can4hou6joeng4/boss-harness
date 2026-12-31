"""领域工具适配：经进程边界调用 boss-agent-cli。

这是"只经进程边界复用上游"的落点：绝不 import 上游 Python 代码，
只启动子进程、只读它 stdout 上的七键 JSON 信封。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import signal
import stat
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from shutil import which
from typing import Any, Callable

from boss_harness.models.secret import redact_secrets
from boss_harness.process_io import BoundedProcessOutput
from boss_harness.toolkit import ToolResult

DEFAULT_TIMEOUT_SECONDS = 120
# 七键及退出码相同；操作名按版本选择 _CLI_ROUTES 中对应的列。
_COMMAND_INDEX = {"1.0": 0, "2.0": 1}
MAX_CLI_OUTPUT_BYTES = 16 * 1024 * 1024
# 直接子进程退出后留给读取线程排空管道的窗口；超过它仍无 EOF 就视为后代持有管道。
CHILD_EXIT_DRAIN_SECONDS = 0.5
# 收尾阶段（终止进程组、等待 I/O 线程）共享的唯一单调截止时间；避免多个阻塞流、
# abort 后线程退出等待或重复收尾把等待预算线性放大。
TEARDOWN_TIMEOUT_SECONDS = 1.0
# 放弃等待管道 EOF 前预留的子窗口，不超过共享截止时间内的剩余预算；可中断的
# POSIX I/O 线程在这段窗口内退出轮询。
ABORT_GRACE_SECONDS = 0.25
MAX_ENVELOPE_JSON_DEPTH = 64

# 进程级停止标记：入口收到终止信号后置位。此后不再启动上游 CLI，在途调用按取消
# 终止进程组。只做一次布尔赋值——信号处理器运行在主线程任意两条字节码之间，
# 不能取锁，也不能触碰可能正被主线程持有的事件对象。
_process_stop_requested = False


def request_process_stop() -> None:
    global _process_stop_requested
    _process_stop_requested = True


def _reject_json_constant(_: str) -> None:
    raise ValueError("JSON 数值必须有限")


def _finite_json_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("JSON 数值必须有限")
    return parsed


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON 对象包含重复键")
        result[key] = value
    return result


def _validate_json_value(value: Any, *, depth: int = 0) -> None:
    if depth > MAX_ENVELOPE_JSON_DEPTH:
        raise ValueError("JSON 嵌套层级超过限制")
    if isinstance(value, str):
        if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
            raise ValueError("JSON 字符串包含无效 Unicode 代理项")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            _validate_json_value(key, depth=depth + 1)
            _validate_json_value(item, depth=depth + 1)
        return
    if isinstance(value, list):
        for item in value:
            _validate_json_value(item, depth=depth + 1)


def _decode_cli_envelope(raw: str) -> Any:
    value = json.loads(raw, object_pairs_hook=_unique_json_object,
                       parse_constant=_reject_json_constant,
                       parse_float=_finite_json_float)
    _validate_json_value(value)
    return value


def _redact_envelope_values(value: Any) -> Any:
    """递归脱敏失败回执的字符串值，同时保留键名、数值、布尔值与数组顺序。"""
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        return {key: _redact_envelope_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_envelope_values(item) for item in value]
    return value


# Public CLI labels, checked against boss-agent-cli@bdc7034df563f1ea458d3af5bb4b40e8ea4603a8
# src/boss_agent_cli/api/boss.yaml and search_filters.py. This adapter accepts
# enum labels only; experience/education also accept explicit label arrays.
SEARCH_FILTER_VALUES: dict[str, tuple[str, ...]] = {
    "city": (
        "北京", "上海", "广州", "深圳", "杭州", "成都", "南京", "武汉", "西安", "苏州",
        "长沙", "郑州", "重庆", "天津", "合肥", "厦门", "济南", "青岛", "大连", "宁波",
        "福州", "东莞", "珠海", "佛山", "昆明", "贵阳", "太原", "南昌", "南宁", "石家庄",
        "哈尔滨", "长春", "沈阳", "海口", "兰州", "乌鲁木齐", "无锡", "常州", "温州", "惠州",
    ),
    "salary": ("3K以下", "3-5K", "5-10K", "10-15K", "10-20K", "20-50K", "50K以上"),
    "experience": ("应届", "1年以内", "1-3年", "3-5年", "5-10年", "10年以上"),
    "education": ("大专", "本科", "硕士", "博士"),
}


# 只按本地请求识别操作：不从 1.0 的共享旧标识倒推出唯一子命令。
# 此表用于回执关联和审计投影；它不是工具允许清单，不授权执行。
_CLI_ROUTES = {
    ("hr", "jobs", "list"): ("recruiter-jobs-list", "hr.jobs.list"),
    ("hr", "jobs", "detail"): ("recruiter-jobs-detail", "hr.jobs.detail"),
    ("hr", "chat"): ("recruiter-chat", "hr.chat"),
    ("hr", "greet"): ("recruiter-greet", "hr.greet"),
    ("hr", "resume"): ("recruiter-resume", "hr.resume.show"),
    ("hr", "candidates"): ("recruiter-candidates", "hr.candidates"),
    ("hr", "recommendations"): ("recruiter-recommendations", "hr.recommendations"),
    ("config", "list"): ("config", "config.list"),
    ("config", "get"): ("config", "config.get"),
    ("config",): ("config", "config"),
    ("agent", "history"): ("agent.history", "agent.history"),
    **{(name,): (name, name) for name in ("stats", "status", "schema", "chat", "detail", "recommend", "search", "login")},
}


def _v2_failure_command_matches(command: str, expected: str | None, *, ok: bool, error: Any) -> bool:
    """2.0 仅在 INVALID_PARAM 失败时保留祖先命名空间或 boss 入口诊断根。"""
    if ok or expected is None or not isinstance(error, dict) or error.get("code") != "INVALID_PARAM":
        return False
    if command == "boss":
        return True
    parts = expected.split(".")
    return any(command == ".".join(parts[:depth]) for depth in range(1, len(parts)))


_AUDIT_IDENTIFIER_OPTIONS = frozenset({
    "--job-id", "--geek-id", "--expect-id", "--lid", "--security-id",
})
_AUDIT_CONTENT_OPTIONS = frozenset({
    "--message", "--city", "--salary", "--experience", "--education", "--format",
})
# 只有这些路由的位置参数是业务对象标识，不是检索词或消息等纯内容。
_AUDIT_IDENTIFIER_ROUTES = frozenset({
    ("detail",), ("hr", "jobs", "detail"), ("hr", "resume"),
})


def _audit_digest(value: str) -> str:
    """非内容标识的确定性短摘要；不可逆且不携带明文。"""
    digest = hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()[:12]
    return f"sha256:{digest}"


def _audit_argv(args: tuple[str, ...], route: tuple[str, ...]) -> tuple[str, ...]:
    """结果只复制路由与公开选项；标识走确定性摘要，内容和未知参数全脱敏。"""
    audit = list(route)
    positional = False
    rest = args[len(route):]
    index = 0
    while index < len(rest):
        arg = rest[index]
        if not positional and arg == "--":
            positional = True
            audit.append("--")
        elif not positional and (arg == "--yes" or re.fullmatch(r"--(?:page|limit)=[0-9]{1,6}", arg)):
            audit.append(arg)
        elif not positional and arg.partition("=")[0] in _AUDIT_IDENTIFIER_OPTIONS:
            key, sep, value = arg.partition("=")
            if sep:
                audit.append(key + sep + _audit_digest(value))
            elif index + 1 < len(rest):
                index += 1
                audit.append(key + "=" + _audit_digest(rest[index]))
            else:
                audit.append(key)
        elif not positional and arg.partition("=")[0] in _AUDIT_CONTENT_OPTIONS:
            key, sep, _ = arg.partition("=")
            if sep:
                audit.append(key + sep + "[REDACTED]")
            elif index + 1 < len(rest):
                index += 1
                audit.append(key + "=[REDACTED]")
            else:
                audit.append(key)
        elif positional and route in _AUDIT_IDENTIFIER_ROUTES:
            audit.append(_audit_digest(arg))
        else:
            audit.append("[REDACTED]")
        index += 1
    return tuple(audit)


def _non_blank_string(description: str) -> dict[str, Any]:
    """必填字符串的公开契约：空白值在注册表校验阶段即被拒绝。"""
    return {"type": "string", "minLength": 1, "pattern": r"\S", "description": description}


def _search_set_schema(field: str, description: str) -> dict[str, Any]:
    labels = list(SEARCH_FILTER_VALUES[field])
    return {
        "anyOf": [
            {"type": "string", "enum": labels},
            {"type": "array", "items": {"type": "string", "enum": labels},
             "minItems": 1, "maxItems": len(labels), "uniqueItems": True},
        ],
        "description": description,
    }

# 来自上游 schema/error_codes.py；命中后必须交回用户，不能继续自动调用。
PAUSE_CODES = frozenset({
    "AUTH_REQUIRED", "AUTH_EXPIRED", "LOGIN_EXPIRED", "TOKEN_REFRESH_FAILED",
    "ACCOUNT_RISK", "ENVIRONMENT_RISK", "ENVIRONMENT_RISK_LOCKED", "LOGIN_RISK_CONTROL",
    "RATE_LIMITED", "REQUEST_BUDGET_EXHAUSTED", "CAPTCHA_REQUIRED", "CAPTCHA_FAILED",
    "VERIFICATION_REQUIRED", "PLATFORM_VERIFICATION_REQUIRED", "GREET_LIMIT", "GREET_RESULT_UNKNOWN", "ACTION_UNCONFIRMED",
    "CIRCUIT_BREAKER_OPEN", "STOPPED_BY_SAFETY", "RECRUITER_NOT_AUTHORIZED",
})

#: 显式指定上游二进制的环境变量（最高优先级）。
BINARY_ENV = "BOSS_CLI_BIN"
BROWSER_SOURCE_ENV = "BOSS_HARNESS_BROWSER_SOURCE"
#: 仅 Windows 子进程需要的上游字面量参数标记。
MCP_LITERAL_ARGV_ENV = "BOSS_MCP_LITERAL_ARGV"
#: 只传给上游 `--browser-source` 的取值；`inherit` 是本地“不覆盖”别名，不得进入 argv。
BROWSER_SOURCE_VALUES = frozenset({"auto", "existing-browser", "stored-cookie", "httpx-only"})
BROWSER_SOURCE_INHERIT = "inherit"
BROWSER_SOURCE_CHOICES = BROWSER_SOURCE_VALUES | {BROWSER_SOURCE_INHERIT}


def resolve_browser_source_override(value: str | None = None) -> str | None:
    """Read an optional, validated per-process upstream browser policy.

    Unset, empty, whitespace-only, or the explicit `inherit` alias all mean "do
    not override": the upstream CLI keeps its own configuration and no
    `--browser-source` argument is added. Accepting the same word the connection
    report publishes lets operators pin the displayed default explicitly without
    being rejected at startup.
    """
    if value is None:
        value = os.environ.get(BROWSER_SOURCE_ENV)
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized in {"", BROWSER_SOURCE_INHERIT}:
        return None
    if normalized not in BROWSER_SOURCE_VALUES:
        choices = ", ".join(sorted(BROWSER_SOURCE_CHOICES))
        raise ValueError(f"{BROWSER_SOURCE_ENV} 必须是以下值之一：{choices}")
    return normalized


def _child_env(windows: bool | None = None) -> dict[str, str]:
    """复制环境并固定上游输出为 UTF-8；Windows 另保持 Click 参数字面量。"""
    if windows is None:
        windows = os.name == "nt"
    child_env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    if windows:
        child_env[MCP_LITERAL_ARGV_ENV] = "1"
    return child_env


_HERE = Path(__file__).resolve()
#: 仓库根（harness/src/boss_harness/tools/ -> 上溯四级）。
REPO_ROOT = _HERE.parents[4]


@dataclass
class BinaryChoice:
    path: str
    source: str  # env | sibling | path


def _executable_path(candidate: str) -> bool:
    """Check that a configured CLI path can actually be executed.

    `os.access(..., X_OK)` alone accepts directories on some platforms, so use
    lstat to reject directories and broken links. A valid symlink to an
    executable (the normal shape of a Python virtualenv `bin/boss`) is allowed:
    rejecting it would break the documented sibling and explicit-path setups.
    """
    path = Path(candidate)
    try:
        observed = path.lstat()
        if stat.S_ISLNK(observed.st_mode):
            observed = path.stat()
    except OSError:
        return False
    return stat.S_ISREG(observed.st_mode) and os.access(path, os.X_OK)


def resolve_binary(explicit: str | None = None) -> BinaryChoice:
    """按优先级找一个可用的上游二进制，并说明来源。

    顺序：显式参数 -> 环境变量 -> 并排的上游仓库虚拟环境 -> PATH。
    并排候选是为规避 PATH 上可能存在的悬空安装（本项目早期版本留下过）。
    """
    # 取值与数据目录、解释器同一口径：去除首尾空白，空值或仅空白视为未设置，
    # 否则带空白的有效路径会被跳过，自检还会报「显式指定却不可执行」。
    explicit_path = (explicit or "").strip()
    if explicit_path and _executable_path(explicit_path):
        return BinaryChoice(explicit_path, "explicit")
    env = (os.environ.get(BINARY_ENV) or "").strip()
    if env and _executable_path(env):
        return BinaryChoice(env, "env")

    sibling = REPO_ROOT.parent / "boss-agent-cli" / ".venv" / "bin" / "boss"
    if _executable_path(str(sibling)):
        return BinaryChoice(str(sibling), "sibling")

    found = which("boss")
    if found:
        return BinaryChoice(found, "path")
    return BinaryChoice("boss", "path")


def binary_available(binary: str) -> bool:
    """只读核对本地可执行文件，不运行 CLI。"""
    return _executable_path(binary) if "/" in binary else which(binary) is not None


class BossCliTool:
    """一个 boss 命令就是一个工具。始终传 --json 并捕获管道。"""

    def __init__(self, binary: str | None = None, data_dir: str | None = None) -> None:
        choice = resolve_binary(binary)
        self.binary = choice.path
        self.source = choice.source
        # 数据目录与自检共用同一解释：首尾空白不进入上游参数，空值或仅空白视为未设置，
        # 否则实际使用的目录会与 `--check` 核对过的目录不同。
        raw_dir = data_dir if data_dir is not None else os.environ.get("BOSS_CLI_DATA_DIR")
        self.data_dir = (raw_dir or "").strip() or None
        self.browser_source = resolve_browser_source_override()
        self.browser_source_policy = self.browser_source or "inherit"
        self.cancel_event: threading.Event | None = None
        # 逐工具协作期限到时由执行器置位的取消信号；与回合级 cancel_event 并列，
        # 只是多一个停止来源，不改动 #4806 的 I/O join 与收尾逻辑。
        self.cooperation_event: threading.Event | None = None

    def available(self) -> bool:
        return binary_available(self.binary)

    def _stop_requested(self) -> bool:
        # 进程级标记优先：没有绑定取消事件的调用同样要在内核停止时收尾。
        return _process_stop_requested or (self.cancel_event is not None and self.cancel_event.is_set()) or (self.cooperation_event is not None and self.cooperation_event.is_set())

    def call(self, *args: str, timeout: int = DEFAULT_TIMEOUT_SECONDS, stdin: str | None = None) -> ToolResult:
        argv = [self.binary, "--json"]
        if self.data_dir:
            argv += ["--data-dir", self.data_dir]
        if self.browser_source is not None:
            # `inherit` 已在上游参数解析时折叠为 None，不会出现在这里。
            argv += ["--browser-source", self.browser_source]
        argv += list(args)
        # 仅记录业务参数，不保存二进制、全局配置路径或 stdin。
        route = next((args[:n] for n in (3, 2, 1) if args[:n] in _CLI_ROUTES), ())
        business_argv = _audit_argv(args, route)

        def failure(code: str, message: str) -> ToolResult:
            return ToolResult(ok=False, command=" ".join(business_argv), cli_argv=business_argv, error={"code": code, "message": redact_secrets(message)})

        if self._stop_requested():
            return failure("CANCELLED", "操作已停止，未启动 CLI")

        def output_limit_failure(settled: bool = True) -> ToolResult:
            tail = "结果不完整，已停止；" if settled else "结果不完整且收尾未确认；"
            return failure("CLI_OUTPUT_LIMIT", f"CLI 标准输出与错误输出合计超过 {MAX_CLI_OUTPUT_BYTES} 字节，{tail}请先核对已发出的操作，不要自动重试。")

        def unconfirmed_message(process_settled: bool, io_settled: bool) -> str:
            if not process_settled and not io_settled:
                reason = "CLI 进程未在期限内退出，输出管道也仍被后代进程持有"
            elif not process_settled:
                reason = "CLI 进程未在期限内退出"
            else:
                reason = "输出管道仍被后代进程持有或 I/O 线程未能在期限内退出"
            return (f"CLI 收尾未确认：{reason}，结果不可信；"
                    "已发出的操作可能生效，请先核对平台状态，不要直接重试。")

        try:
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    start_new_session=os.name == "posix", shell=False,
                                    env=_child_env())
        except OSError:
            return failure("CLI_ERROR", "上游 CLI 不可执行，请检查 BOSS_CLI_BIN")
        except ValueError:
            # argv 含空字符或无法按文件系统编码转换时 Popen 直接拒绝：进程没有
            # 启动，任何对外操作都未发出，不能按「可能已生效」结算。
            return failure("CLI_ARGUMENT_ERROR", "工具参数无法作为命令行参数传递，CLI 未启动；本次操作未发出，请修正参数后重新发起新回合。")
        deadline = time.monotonic() + timeout
        teardown_deadline: float | None = None

        def begin_teardown() -> float:
            """所有收尾分支共享同一条单调截止时间。"""
            nonlocal teardown_deadline
            if teardown_deadline is None:
                teardown_deadline = time.monotonic() + TEARDOWN_TIMEOUT_SECONDS
            return teardown_deadline

        output = None
        try:
            output = BoundedProcessOutput(proc, stdin, MAX_CLI_OUTPUT_BYTES)
            output.start()
        except Exception:
            # Retire the producer before closing pipes: an active reader may
            # hold a buffered I/O lock until the child stops writing.
            if output is None:
                process_settled = self._terminate(proc, begin_teardown())
                for pipe in (proc.stdin, proc.stdout, proc.stderr):
                    if pipe is not None:
                        pipe.close()
                io_settled = True
            else:
                process_settled, io_settled = self._settle(proc, output, begin_teardown())
            if process_settled and io_settled:
                return failure("CLI_ERROR", "CLI 输入输出未能启动，进程已停止；请先核对已发出的操作。")
            return failure("CLI_ERROR", unconfirmed_message(process_settled, io_settled))
        exited_at: float | None = None
        exit_reason: str | None = None
        stopped_message = "CLI 已停止；已发出的操作可能生效，请先核对平台状态，不要直接重试。"
        while True:
            cancelled = self._stop_requested()
            if cancelled:
                exit_reason = "CANCELLED"
                break
            if output.overflow.is_set():
                exit_reason = "CLI_OUTPUT_LIMIT"
                break
            if output.failed:
                exit_reason = "CLI_ERROR"
                break
            if time.monotonic() >= deadline:
                exit_reason = "TOOL_TIMEOUT"
                break
            # EOF alone is insufficient: a child can close both output pipes
            # while remaining alive, or descendants can keep its pipes open.
            if output.done.is_set() and proc.poll() is not None:
                break
            if proc.poll() is not None:
                # The CLI itself has exited. Descendants may still hold the
                # inherited pipes, so waiting for EOF would report a completed
                # command as a timeout; drain briefly, then retire the group.
                if exited_at is None:
                    exited_at = time.monotonic()
                elif time.monotonic() - exited_at >= CHILD_EXIT_DRAIN_SECONDS:
                    exit_reason = "CHILD_EXIT_DRAIN"
                    break
            else:
                exited_at = None
            output.overflow.wait(min(0.1, max(0.001, deadline - time.monotonic())))
        terminated = exit_reason is not None
        if terminated:
            process_settled, io_settled = self._settle(proc, output, begin_teardown())
            settled = process_settled and io_settled
        else:
            # Normal completion: only confirm I/O threads stopped; do not
            # terminate a process group whose CLI already exited cleanly.
            settled = self._finish_output(output, begin_teardown())
            process_settled, io_settled = proc.poll() is not None, settled
        if exit_reason == "CANCELLED":
            return failure("CANCELLED", stopped_message if settled else unconfirmed_message(process_settled, io_settled))
        if exit_reason == "TOOL_TIMEOUT":
            return failure("TOOL_TIMEOUT", stopped_message if settled else unconfirmed_message(process_settled, io_settled))
        if exit_reason == "CLI_OUTPUT_LIMIT":
            return output_limit_failure(settled)
        if exit_reason == "CLI_ERROR":
            if settled:
                return failure("CLI_ERROR", "CLI 输入输出未能完成，进程已停止；请先核对已发出的操作。")
            return failure("CLI_ERROR", unconfirmed_message(process_settled, io_settled))
        if not settled:
            # A descendant escaped the process group, or it refuses to die.
            # Never parse a buffer that is still being written.
            return failure("CLI_ERROR", unconfirmed_message(process_settled, io_settled))
        # A reader can hit the limit between the supervisor's first check and
        # its completion check. Recheck after joining before parsing any bytes.
        if output.overflow.is_set():
            if not terminated:
                process_settled = self._terminate(proc, begin_teardown())
            return output_limit_failure(process_settled and output.settled())
        if output.failed:
            return failure("CLI_ERROR", "CLI 输入输出未能完成")
        try:
            stdout = output.stdout.decode("utf-8")
            stderr = output.stderr.decode("utf-8")
        except UnicodeDecodeError:
            return failure("CLI_ERROR", "CLI 输出不是有效 UTF-8")

        stdout = stdout.strip()
        if not stdout:
            return ToolResult(
                ok=False,
                command=" ".join(business_argv), cli_argv=business_argv,
                error={"code": "CLI_ERROR", "message": redact_secrets(stderr.strip())[:400] or "无输出"},
            )
        try:
            envelope = _decode_cli_envelope(stdout)
        except json.JSONDecodeError:
            return failure("CLI_ERROR", "stdout 不是 JSON 信封")
        except (ValueError, RecursionError):
            return failure("CLI_CONTRACT_ERROR", "stdout 不是严格 JSON 信封，请核对上游版本")

        keys = {"ok", "schema_version", "command", "data", "pagination", "error", "hints"}
        if (not isinstance(envelope, dict) or set(envelope) != keys
                or type(envelope["ok"]) is not bool
                or not isinstance(envelope["schema_version"], str)
                or envelope["schema_version"] not in _COMMAND_INDEX
                or not isinstance(envelope["command"], str)
                or proc.returncode != (0 if envelope["ok"] else 1)
                or (envelope["hints"] is not None and not isinstance(envelope["hints"], dict))
                or (envelope["pagination"] is not None and not isinstance(envelope["pagination"], dict))
                or (envelope["ok"] and envelope["error"] is not None)
                or (not envelope["ok"] and (not isinstance(envelope["error"], dict)
                    or not isinstance(envelope["error"].get("code"), str)
                    or not isinstance(envelope["error"].get("message"), str)))):
            return failure("CLI_CONTRACT_ERROR", "上游输出不符合受支持版本的七键信封或退出码契约，请核对上游版本")

        ok = envelope["ok"]
        error = envelope["error"]
        version = envelope["schema_version"]
        expected = _CLI_ROUTES[route][_COMMAND_INDEX[version]] if route else None
        if version == "2.0":
            if route == ("config",) and args != route:
                expected = None  # 未识别的子操作不能退回命名空间。
            elif route == ("hr", "resume"):
                options = args[:args.index("--")] if "--" in args else args
                if "--exchange" in options:
                    expected = None  # 宿主只接入查看简历。
        command_matches = (
            envelope["command"] == expected
            or (version == "2.0" and _v2_failure_command_matches(
                envelope["command"], expected, ok=ok, error=error))
        )
        if not command_matches:
            # 所有版本错配均拒绝；错配信封中的其余字段不属于本次调用。
            return ToolResult(ok=False, command=expected or "boss", cli_argv=business_argv,
                              cli_schema_version=version, error={
                                  "code": "CLI_CONTRACT_ERROR",
                                  "message": "回执操作无法与本次请求关联，已暂停。",
                                  "recovery_action": "请手动核对平台状态，不要按该回执继续或重试。",
                                  # 本机无法关联回执；仅将已派发写结算为未知，不声称请求已送达。
                                  "details": {"outcome_unknown": True},
                              })
        # This business command reports list success even if summary enrichment
        # hits a platform stop. Project only its explicit metadata; candidate
        # content, free-form errors and other commands cannot trigger this rule.
        if ok and args[:2] == ("hr", "chat"):
            if envelope["command"] != expected:
                return failure("CLI_CONTRACT_ERROR", "沟通列表响应的操作标识与本次调用不符，已暂停")
            hints = envelope["hints"]
            summaries = hints.get("summary_sources") if type(hints) is dict else None
            code = summaries.get("last_messages_error_code") if type(summaries) is dict else None
            if type(code) is str and code in PAUSE_CODES:
                ok = False
                error = {
                    "code": code,
                    "message": "已保留本页沟通列表的部分结果；最近消息补取未完成，平台要求暂停。",
                    "recovery_action": "请先核对已取得结果，处理平台登录、验证或访问限制后，再明确发起后续任务；不要自动重试。",
                }

        def result_value(value: Any) -> Any:
            return value if ok else _redact_envelope_values(value)

        return ToolResult(
            ok=ok,
            command=str(envelope.get("command", " ".join(args))),
            data=result_value(envelope.get("data")),
            error=result_value(error),
            hints=result_value(envelope.get("hints")),
            raw=stdout,
            cli_argv=business_argv,
            cli_schema_version=envelope["schema_version"],
            pagination=result_value(envelope.get("pagination")),
        )

    @staticmethod
    def _terminate(proc: subprocess.Popen, deadline: float | None = None) -> bool:
        def stop(sig: int) -> None:
            try:
                if os.name == "posix":
                    # SIGKILL 阶段先做存活守卫（Issue #5009）：两阶段终止把 PID
                    # 复用竞态窗口放大到 0.5s+，直接子进程若已在 SIGTERM 阶段
                    # 退出并被 reap，该 PID 可能已复用给无关进程组，再 killpg
                    # 会误杀。SIGTERM 阶段不加守卫：子进程已退出时 killpg 最坏
                    # 抛 ProcessLookupError（下方 OSError 兜住），不存在误杀新
                    # 进程组的现实路径，且必须保留清理同组残留后代的语义。
                    # 残余 TOCTOU：poll() 与 killpg 之间的微秒级窗口依旧存在，
                    # 但 PID 在被 reap 前不会被系统回收复用，属 OS 层面无解的
                    # 残余风险。
                    if sig == signal.SIGKILL and proc.poll() is not None:
                        return
                    os.killpg(proc.pid, sig)
                elif proc.poll() is None:
                    proc.kill()
            except OSError:
                # The group is already gone, or contains a descendant this
                # process may not signal. Settlement continues either way.
                pass

        def wait(seconds: float) -> None:
            timeout = seconds if deadline is None else min(seconds, max(0.0, deadline - time.monotonic()))
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                pass

        stop(signal.SIGTERM)
        wait(0.5)
        # A child can exit before descendants close inherited pipes. The I/O
        # workers finish after the process group has been retired.
        stop(signal.SIGKILL)
        # SIGKILL can stay pending during an uninterruptible kernel wait;
        # the tool call must not block on it forever.
        wait(0.5)
        return proc.poll() is not None

    @staticmethod
    def _finish_output(output: BoundedProcessOutput, deadline: float) -> bool:
        """在共享截止时间前确认 I/O 线程收尾；仅 POSIX 管道能由 abort() 打断。"""
        # 管道可能永远等不到 EOF（例如逃逸后代仍持有它）；abort() 只能让可中断
        # 的 POSIX I/O 线程停止。宽限窗口必须从共享截止时间的剩余预算中预留，
        # 不能在共享时间耗尽后再另起一段等待。
        remaining = max(0.0, deadline - time.monotonic())
        grace_budget = min(ABORT_GRACE_SECONDS, remaining)
        first_deadline = deadline - grace_budget
        output.join(deadline=first_deadline)
        settled = output.settled()
        if settled:
            return True
        # Escaped descendants can keep inherited pipes open forever. Ask
        # interruptible POSIX workers to exit; blocking fallbacks may remain
        # alive, and abandoning a pipe is never a confirmed complete capture.
        output.abort()
        output.join(deadline=deadline)
        return False

    @classmethod
    def _settle(cls, proc: subprocess.Popen, output: BoundedProcessOutput | None,
                deadline: float) -> tuple[bool, bool]:
        """在单一截止时间前终止 POSIX 进程组或直接子进程并收尾 I/O，返回 (进程, I/O) 是否确认。"""
        process_settled = cls._terminate(proc, deadline)
        if output is None:
            return process_settled, True
        output.close_unstarted()
        return process_settled, cls._finish_output(output, deadline)

    # ---------- 能力发现 ----------

    def discover_tools(self) -> ToolResult:
        """向 boss schema 读取能力目录；可执行工具仍受本地允许清单约束。"""
        return self.call("schema", "--format", "mcp-tools")

    # ---------- 首版用到的只读工具 ----------

    def search(
        self, keyword: str, *, page: int | None = None, city: str | None = None,
        salary: str | None = None, experience: str | list[str] | None = None,
        education: str | list[str] | None = None,
    ) -> ToolResult:
        """读取指定条件的一页列表；不翻页、补详情或去掉条件重试。"""
        filters = {"city": city, "salary": salary, "experience": experience, "education": education}
        arguments = {"keyword": keyword, **({"page": page} if page is not None else {}),
                     **{key: value for key, value in filters.items() if value is not None}}
        validate_arguments("boss_search", arguments)
        # An omitted page keeps the original keyword-only CLI contract. Upstream
        # search defaults to page 1; an explicit page, including 1, stays explicit.
        options = [] if page is None else [f"--page={page}"]
        for key, value in filters.items():
            if value is not None:
                # Canonicalize only the CLI projection. Original structured
                # arguments remain unchanged in tool events and session history.
                label = ",".join(item for item in SEARCH_FILTER_VALUES[key] if item in value) if isinstance(value, list) else value
                options.append(f"--{key}={label}")
        return self.call("search", *options, "--", keyword)

    def chat(self, *, page: int = 1) -> ToolResult:
        """读取求职者沟通列表的指定逻辑页，不补消息或导出。"""
        validate_arguments("boss_chat", {"page": page})
        return self.call("chat", f"--page={page}")


#: 暴露给模型的工具表：只读工具与需要审批的写操作。
#: `input_schema` 一律 `additionalProperties: false`，必填字段用 `required` 显式声明。
#:
#: `requires_approval` 是给内核的闸门信号：为 True 的工具在执行前必须先拿到用户批准
#: （`approval/requested` -> `approval/respond`），拿不到就 fail closed。它对应 Pi 建议的
#: `destructiveHint` 一类的提示位，属于**提示**而非保证：真正的边界在内核的闸门本身。
TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "boss_search",
        "title": "搜索职位",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True,
        },
        "description": "按关键词和明确条件提交指定逻辑页的职位查询（只读，非总网络次数保证）；筛选是平台标签与上游列表粗筛，不代表个人资格或完整薪资匹配，不自动翻页或补详情",
        "input_schema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "minLength": 1, "pattern": r"\S", "description": "非空搜索关键词，例如岗位名或技能；始终作为单个位置参数"},
                "page": {"type": "integer", "minimum": 1, "default": 1, "description": "只读取此页，从 1 开始；读取下一页时须保留本次全部筛选条件"},
                "city": {"type": "string", "enum": list(SEARCH_FILTER_VALUES["city"]),
                         "description": "单个城市标签；未指定时沿用上游默认范围，不推断为用户所在地"},
                "salary": {"type": "string", "enum": list(SEARCH_FILTER_VALUES["salary"]),
                           "description": "平台薪资标签；上游本地粗筛仅排除返回薪资上限低于请求下限的职位，未知薪资可保留，不保证完整区间匹配"},
                "experience": _search_set_schema("experience", "单个岗位经验标签或非空无重复标签数组；数组表达任一标签，和其他维度同时提交一次指定页查询。多标签依赖平台筛选，不保证严格匹配或个人资格"),
                "education": _search_set_schema("education", "单个岗位学历标签或非空无重复标签数组；数组表达任一标签，和其他维度同时提交一次指定页查询。多标签依赖平台筛选，不保证严格匹配或个人资格"),
            },
            "required": ["keyword"],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, args: tool.search(**args),
    },
    {
        "name": "boss_detail",
        "title": "查看职位详情",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True,
        },
        "description": "查看职位详细信息（含岗位职责、任职要求与公司信息，只读）",
        "input_schema": {
            "type": "object",
            "properties": {
                "security_id": _non_blank_string("职位安全 ID (securityId)"),
                "job_id": _non_blank_string("职位加密 ID (jobId)，可选"),
            },
            "required": ["security_id"],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, args: tool.call("detail", *([f"--job-id={args['job_id']}"] if args.get("job_id") else []), "--", args["security_id"]),
    },
    {
        "name": "boss_recommend",
        "title": "获取职位推荐",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True,
        },
        "description": "基于简历获取个性化匹配职位推荐列表（只读）；网络尝试与认证策略由业务 CLI 控制",
        "input_schema": {
            "type": "object",
            "properties": {
                "page": {"type": "integer", "minimum": 1, "description": "页码，从 1 开始", "default": 1},
            },
            "required": [],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, args: tool.call("recommend", *([f"--page={args['page']}"] if args.get("page") else [])),
    },
    {
        "name": "boss_chat",
        "title": "读取沟通概览",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True,
        },
        "description": "求职者模式：读取当前配置业务上下文的指定页沟通概览（只读），不补消息、回复、导出或自动翻页；分页及阅读状态可能未知，网络尝试与认证维护沿用业务 CLI",
        "input_schema": {
            "type": "object",
            "properties": {
                "page": {"type": "integer", "minimum": 1, "default": 1,
                         "description": "只读取指定逻辑页，从 1 开始；未返回分页信息时后续页仍未知"},
            },
            "required": [],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, args: tool.chat(**args),
    },
    {
        "name": "boss_status",
        "title": "检查登录状态",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False,
        },
        "description": "读取本地登录态与健康检查（只读，不等于在线验证）；业务 CLI 可能初始化本地状态",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, _args: tool.call("status"),
    },
    {
        "name": "boss_stats",
        "title": "查看投递统计",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False,
        },
        "description": "读取本地投递转化漏斗统计与沟通数据看板（只读，不刷新平台数据）",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, _args: tool.call("stats"),
    },
    {
        "name": "boss_hr_jobs",
        "title": "查看已发布职位",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True,
        },
        "description": "招聘者模式：查看已发布的职位列表（只读）；上游可在内部重试或刷新认证，不能按工具次数推算请求量",
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "只允许读取列表", "enum": ["list"], "default": "list"},
            },
            "required": [],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, _args: tool.call("hr", "jobs", "list"),
    },
    {
        "name": "boss_hr_jobs_detail",
        "title": "查看职位完整详情",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True,
        },
        "description": "招聘者模式：查看指定职位的完整详情（含岗位描述，只读）；网络尝试与认证策略由业务 CLI 控制",
        "input_schema": {
            "type": "object",
            "properties": {
                "enc_job_id": _non_blank_string("职位的加密 ID（encryptJobId）"),
            },
            "required": ["enc_job_id"],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, args: tool.call("hr", "jobs", "detail", "--", args["enc_job_id"]),
    },
    {
        "name": "boss_hr_recommendations",
        "title": "查看推荐候选人",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True,
        },
        "description": "招聘者模式：读取指定职位的推荐牛人卡片列表（只读）；逻辑页不等于总网络次数，上游控制重试及认证",
        "input_schema": {
            "type": "object",
            "properties": {
                "job_id": _non_blank_string("招聘职位的加密 ID"),
                "page": {"type": "integer", "minimum": 1, "description": "页码，从 1 开始", "default": 1},
            },
            "required": ["job_id"],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, args: tool.call("hr", "recommendations", f"--job-id={args['job_id']}", *([f"--page={args['page']}"] if args.get("page") else [])),
    },
    {
        "name": "boss_hr_candidates",
        "title": "搜索候选人",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True,
        },
        "description": "招聘者模式：搜索候选人（只读）；上游可在内部重试或刷新认证，不能按工具次数推算请求量",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": _non_blank_string("搜索关键词，例如技术方向或技能"),
            },
            "required": [],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, args: tool.call("hr", "candidates", "--", *([args["query"]] if args.get("query") else [])),
    },
    {
        "name": "boss_hr_chat",
        "title": "查看候选人沟通",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True,
        },
        "description": "招聘者模式：查看候选人沟通列表与未读数（只读）；上游管理消息补取、重试与认证；收到支持的可见停止信号后保留部分列表并暂停，不保证摘要完整或首次限制即停",
        "input_schema": {
            "type": "object",
            "properties": {
                "page": {"type": "integer", "minimum": 1, "description": "页码", "default": 1},
            },
            "required": [],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, args: tool.call("hr", "chat", *([f"--page={args['page']}"] if args.get("page") else [])),
    },
    {
        "name": "boss_hr_resume",
        "title": "查看在线简历",
        "annotations": {
            "readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True,
        },
        "description": "招聘者模式：查看候选人在线简历（effect=unknown 的敏感查看，可能消耗查看额度且结果未知；需逐次审批，不得自动重试）",
        "input_schema": {
            "type": "object",
            "properties": {
                "geek_id": _non_blank_string("候选人 geek_id"),
                "job_id": _non_blank_string("关联职位 ID"),
                "security_id": _non_blank_string("候选人 security_id"),
            },
            "required": ["geek_id", "job_id", "security_id"],
            "additionalProperties": False,
        },
        "requires_approval": True,
        "approval_risk": "sensitive_view",
        "handler": lambda tool, args: tool.call("hr", "resume", f"--job-id={args['job_id']}", f"--security-id={args['security_id']}", "--", args["geek_id"]),
    },
    {
        "name": "boss_hr_greet",
        "title": "发起首次打招呼",
        "annotations": {
            "readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True,
        },
        "description": "招聘者模式：向指定候选人发起首次打招呼（写操作，需操作者明确批准）",
        "input_schema": {
            "type": "object",
            "properties": {
                "geek_id": _non_blank_string("推荐卡片 encryptGeekId"),
                "job_id": _non_blank_string("推荐卡片 encryptJobId"),
                "expect_id": _non_blank_string("推荐卡片 expectId"),
                "lid": {"type": "string", "description": "推荐卡片 lid（平台可能为空串）"},
                "security_id": _non_blank_string("推荐卡片 securityId"),
                "message": _non_blank_string("打招呼内容文本"),
            },
            "required": ["geek_id", "job_id", "expect_id", "lid", "security_id", "message"],
            "additionalProperties": False,
        },
        "requires_approval": True,
        "approval_risk": "write",
        "handler": lambda tool, args: tool.call("hr", "greet", *(f"--{key.replace('_', '-')}={args[key]}" for key in ("geek_id", "job_id", "expect_id", "lid", "security_id", "message")), "--yes"),
    },
    {
        "name": "boss_list_tools",
        "title": "查看工具目录",
        "annotations": {
            "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False,
        },
        "description": "列出上游 boss-agent-cli 当前提供的全部能力目录（只读）",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "requires_approval": False,
        "handler": lambda tool, _args: tool.discover_tools(),
    },
)

READ_ONLY_TOOLS = tuple(tool for tool in TOOLS if not tool.get("requires_approval"))

#: 上游允许为空的必填字段；`lid` 只作访问上下文，平台可能返回空串。
_EMPTY_ALLOWED_REQUIRED = frozenset({("boss_hr_greet", "lid")})


def validate_arguments(name: str, arguments: dict[str, Any]) -> None:
    """校验允许清单声明的 JSON Schema 子集，拒绝隐式类型转换。"""
    spec = next((tool for tool in TOOLS if tool["name"] == name), None)
    if spec is None:
        return  # 未知工具由执行器返回 NOT_SUPPORTED，不能落到任意 CLI 命令。
    schema = spec["input_schema"]
    properties = schema["properties"]
    if not isinstance(arguments, dict) or set(arguments) - set(properties):
        raise ValueError("工具参数包含未知字段或不是对象")
    for key in schema["required"]:
        if key not in arguments or (
            isinstance(arguments[key], str)
            and not arguments[key].strip()
            and (name, key) not in _EMPTY_ALLOWED_REQUIRED
        ):
            raise ValueError(f"缺少有效参数：{key}")
    for key, value in arguments.items():
        _validate_value(key, value, properties[key])


def _validate_value(key: str, value: Any, rule: dict[str, Any]) -> None:
    if "anyOf" in rule:
        for branch in rule["anyOf"]:
            try:
                _validate_value(key, value, branch)
            except ValueError:
                continue
            break
        else:
            raise ValueError(f"参数类型或取值无效：{key}")
    kind = rule.get("type")
    if kind is not None and type(value) is not {"string": str, "integer": int, "array": list}.get(kind):
        raise ValueError(f"参数类型无效：{key}")
    if "enum" in rule and value not in rule["enum"]:
        raise ValueError(f"参数取值无效：{key}")
    if "minimum" in rule and value < rule["minimum"]:
        raise ValueError(f"参数小于最小值：{key}")
    if kind == "string":
        if "minLength" in rule and len(value) < rule["minLength"]:
            raise ValueError(f"参数短于最小长度：{key}")
        if "pattern" in rule and re.search(rule["pattern"], value) is None:
            raise ValueError(f"参数格式无效：{key}")
    if kind == "array":
        if len(value) < rule.get("minItems", 0) or len(value) > rule.get("maxItems", len(value)):
            raise ValueError(f"参数数组长度无效：{key}")
        for index, item in enumerate(value):
            _validate_value(f"{key}[{index}]", item, rule["items"])
        if rule.get("uniqueItems") and any(item in value[:index] for index, item in enumerate(value)):
            raise ValueError(f"参数数组包含重复值：{key}")


def tool_handlers() -> dict[str, Callable[[BossCliTool, dict[str, Any]], ToolResult]]:
    return {item["name"]: item["handler"] for item in TOOLS}


def approval_required_tools() -> frozenset[str]:
    """需要用户批准才能执行的工具名。"""
    return frozenset(str(item["name"]) for item in TOOLS if item.get("requires_approval"))


def should_pause(result: ToolResult) -> bool:
    terminal_codes = PAUSE_CODES | {"CLI_OUTPUT_LIMIT", "CLI_CONTRACT_ERROR"}
    return not result.ok and (result.error or {}).get("code") in terminal_codes
