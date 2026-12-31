#!/usr/bin/env python3
"""核对上游 CLI 子进程边界：取消、超时、输出上限、信封契约与暂停码投影。

`BossCliTool.call` 是领域工具唯一的进程边界：拼接 `--json` / `--data-dir` /
`--browser-source`，启动子进程并并发读取输出、写入 stdin，在取消、超时与
16 MiB 输出上限时终止进程组，然后校验 UTF-8、严格 JSON、七键信封与退出码，
最后把 `hr chat` 的摘要补取暂停码投影成失败。内核收到终止信号时置位的进程级
停止标记与取消事件走同一处判断：不再启动 CLI，在途调用按取消终止进程组。

这里在临时目录写入假 CLI 脚本，驱动真实 `BossCliTool.call`（不联网、不调用
真实 CLI），逐类验证进程生命周期与信封契约；仅在 POSIX 上用
`start_new_session=True` 的逃逸后代持有管道，覆盖取消、超时、溢出与正常退出的
共享截止时间、未确认诊断和无线程泄漏。非 POSIX 回退为直接子进程终止与阻塞 I/O，
不保证打断后代持有的管道或及时退出阻塞线程，不在这些断言范围内。静态部分锁定
参数拼接、启动、监督、收尾、解码、信封与暂停投影的关键分支。
"""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import os
import subprocess
import signal
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE = "harness/src/boss_harness/tools/boss_cli.py"
#: 中途取消线程内部的 `probe.call` 上限是 30 秒；这里留出调度余量，
#: 超时先给出明确失败，不访问尚未写入的结果列表。
CANCEL_JOIN_SECONDS = 35.0
_KILL_SIGNAL = getattr(signal, "SIGKILL", signal.SIGTERM)
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.tools import boss_cli  # noqa: E402
from boss_harness.tools.boss_cli import BossCliTool  # noqa: E402

CLI_SCRIPT = '''#!/usr/bin/env python3
import json
import os
import signal
import subprocess
import sys
import time

mode = os.environ.get("PROBE_MODE", "")
marker = os.environ.get("PROBE_MARKER")
if marker:
    with open(marker, "a", encoding="utf-8") as handle:
        handle.write(" ".join(sys.argv[1:]) + "\\n")
cli_pid = os.environ.get("PROBE_CLI_PID")
if cli_pid:
    with open(cli_pid, "w", encoding="utf-8") as handle:
        handle.write(str(os.getpid()))


def envelope(**overrides):
    value = {"ok": True, "schema_version": "1.0", "command": "status", "data": {},
             "pagination": None, "error": None, "hints": None}
    value.update(overrides)
    return value


def record_descendant(child):
    path = os.environ.get("PROBE_DESCENDANT")
    if path:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(str(child.pid))


def spawn_escaped_holder():
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        start_new_session=True,
    )
    record_descendant(child)
    return child


if mode == "argv":
    stdin_text = ""
    if not sys.stdin.isatty():
        stdin_text = sys.stdin.read()
    print(json.dumps(envelope(data={"argv": sys.argv[1:], "stdin": stdin_text}),
                     ensure_ascii=False))
elif mode == "env":
    print(json.dumps(envelope(data={
        "literal": os.environ.get("BOSS_MCP_LITERAL_ARGV"),
        "pythonioencoding": os.environ.get("PYTHONIOENCODING"),
        "pythonutf8": os.environ.get("PYTHONUTF8"),
        "stdout_encoding": sys.stdout.encoding,
        "probe": os.environ.get("BOSS_HARNESS_PROBE"),
        "note": "中文",
    }), ensure_ascii=False))
elif mode == "sleep":
    time.sleep(30)
elif mode == "overflow":
    sys.stdout.write("x" * (17 * 1024 * 1024))
    sys.stdout.flush()
elif mode == "empty":
    sys.stderr.write(os.environ.get("PROBE_STDERR", ""))
    sys.stderr.flush()
elif mode == "binary":
    sys.stdout.buffer.write(b"\\xff\\xfe")
    sys.stdout.flush()
elif mode == "bad-json":
    print("not json")
elif mode == "strict":
    print('{"a": NaN}')
elif mode == "envelope":
    with open(os.environ["PROBE_ENVELOPE"], encoding="utf-8") as handle:
        sys.stdout.write(handle.read())
    sys.stdout.flush()
    exit_code = os.environ.get("PROBE_EXIT")
    if exit_code is not None:
        sys.exit(int(exit_code))
elif mode == "daemon":
    record_descendant(
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    )
    print(json.dumps(envelope()))
elif mode == "escape":
    spawn_escaped_holder()
    print(json.dumps(envelope()))
    sys.stdout.flush()
elif mode == "escape_hold":
    spawn_escaped_holder()
    time.sleep(30)
elif mode == "escape_overflow":
    spawn_escaped_holder()
    sys.stdout.write("x" * (17 * 1024 * 1024))
    sys.stdout.flush()
elif mode == "escape_overflow_stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    spawn_escaped_holder()
    sys.stdout.write("x" * (17 * 1024 * 1024))
    sys.stdout.flush()
    time.sleep(60)
'''

AUDIT_FRAGMENTS = (
    'hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()[:12]',
    'return f"sha256:{digest}"',
    'if not positional and (arg == "--yes" or re.fullmatch(r"--(?:page|limit)=[0-9]{1,6}", arg)):',
    'elif not positional and arg.partition("=")[0] in _AUDIT_IDENTIFIER_OPTIONS:',
    'audit.append(key + sep + _audit_digest(value))',
    'audit.append(key + "=" + _audit_digest(rest[index]))',
    'elif not positional and arg.partition("=")[0] in _AUDIT_CONTENT_OPTIONS:',
    'audit.append(key + sep + "[REDACTED]")',
    'audit.append(key + "=[REDACTED]")',
    'elif positional and route in _AUDIT_IDENTIFIER_ROUTES:',
    'audit.append(_audit_digest(arg))',
    'audit.append("[REDACTED]")',
)

ARGV = (
    '        argv = [self.binary, "--json"]',
    '            argv += ["--data-dir", self.data_dir]',
    '            argv += ["--browser-source", self.browser_source]',
    "        argv += list(args)",
)
CANCEL_START = (
    "        if self._stop_requested():",
    '            return failure("CANCELLED", "操作已停止，未启动 CLI")',
)
SPAWN = (
    "            proc = subprocess.Popen(argv, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,",
    "                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,",
    '                                    start_new_session=os.name == "posix", shell=False,',
    "                                    env=_child_env())",
    "        except OSError:",
    '            return failure("CLI_ERROR", "上游 CLI 不可执行，请检查 BOSS_CLI_BIN")',
    "        except ValueError:",
    '            return failure("CLI_ARGUMENT_ERROR", "工具参数无法作为命令行参数传递，CLI 未启动；本次操作未发出，请修正参数后重新发起新回合。")',
)
SUPERVISE = (
    "output = BoundedProcessOutput(proc, stdin, MAX_CLI_OUTPUT_BYTES)",
    "cancelled = self._stop_requested()",
    "if cancelled:",
    'exit_reason = "CANCELLED"',
    "if output.overflow.is_set():",
    'exit_reason = "CLI_OUTPUT_LIMIT"',
    "if output.failed:",
    'exit_reason = "CLI_ERROR"',
    "if time.monotonic() >= deadline:",
    'exit_reason = "TOOL_TIMEOUT"',
    "if output.done.is_set() and proc.poll() is not None:",
    "elif time.monotonic() - exited_at >= CHILD_EXIT_DRAIN_SECONDS:",
    'exit_reason = "CHILD_EXIT_DRAIN"',
    "output.overflow.wait(min(0.1, max(0.001, deadline - time.monotonic())))",
)
TEARDOWN_CONSTANTS = (
    "CHILD_EXIT_DRAIN_SECONDS = 0.5",
    "TEARDOWN_TIMEOUT_SECONDS = 1.0",
    "ABORT_GRACE_SECONDS = 0.25",
)
TEARDOWN = (
    "teardown_deadline: float | None = None",
    "def begin_teardown() -> float:",
    "nonlocal teardown_deadline",
    "if teardown_deadline is None:",
    "teardown_deadline = time.monotonic() + TEARDOWN_TIMEOUT_SECONDS",
    "return teardown_deadline",
    "process_settled = self._terminate(proc, begin_teardown())",
    "process_settled, io_settled = self._settle(proc, output, begin_teardown())",
    "if output is None:",
    "for pipe in (proc.stdin, proc.stdout, proc.stderr):",
    "if process_settled and io_settled:",
    'return failure("CLI_ERROR", "CLI 输入输出未能启动，进程已停止；请先核对已发出的操作。")',
    'return failure("CLI_ERROR", unconfirmed_message(process_settled, io_settled))',
)
SETTLED_BRANCHES = (
    "terminated = exit_reason is not None",
    "if terminated:",
    "settled = process_settled and io_settled",
    "settled = self._finish_output(output, begin_teardown())",
    "process_settled, io_settled = proc.poll() is not None, settled",
    'if exit_reason == "CANCELLED":',
    'if exit_reason == "TOOL_TIMEOUT":',
    'if exit_reason == "CLI_OUTPUT_LIMIT":',
    'if exit_reason == "CLI_ERROR":',
    'return failure("CANCELLED", stopped_message if settled else unconfirmed_message(process_settled, io_settled))',
    'return failure("TOOL_TIMEOUT", stopped_message if settled else unconfirmed_message(process_settled, io_settled))',
    "return output_limit_failure(settled)",
    "if settled:",
    'return failure("CLI_ERROR", "CLI 输入输出未能完成，进程已停止；请先核对已发出的操作。")',
    "if not settled:",
    'return failure("CLI_ERROR", unconfirmed_message(process_settled, io_settled))',
)
OUTPUT_LIMIT = (
    "def output_limit_failure(settled: bool = True) -> ToolResult:",
    'tail = "结果不完整，已停止；" if settled else "结果不完整且收尾未确认；"',
    'return failure("CLI_OUTPUT_LIMIT", f"CLI 标准输出与错误输出合计超过 {MAX_CLI_OUTPUT_BYTES} 字节，{tail}请先核对已发出的操作，不要自动重试。")',
    "if output.overflow.is_set():",
    "if not terminated:",
    "process_settled = self._terminate(proc, begin_teardown())",
    "return output_limit_failure(process_settled and output.settled())",
)
UNCONFIRMED = (
    "def unconfirmed_message(process_settled: bool, io_settled: bool) -> str:",
    "if not process_settled and not io_settled:",
    '"CLI 进程未在期限内退出，输出管道也仍被后代进程持有"',
    "elif not process_settled:",
    '"CLI 进程未在期限内退出"',
    '"输出管道仍被后代进程持有或 I/O 线程未能在期限内退出"',
    "CLI 收尾未确认：",
    '"已发出的操作可能生效，请先核对平台状态，不要直接重试。"',
)
DECODE = (
    '            stdout = output.stdout.decode("utf-8")',
    "        except UnicodeDecodeError:",
    '            return failure("CLI_ERROR", "CLI 输出不是有效 UTF-8")',
    "        if not stdout:",
    '                error={"code": "CLI_ERROR", "message": redact_secrets(stderr.strip())[:400] or "无输出"},',
)
ENVELOPE = (
    "            envelope = _decode_cli_envelope(stdout)",
    "        except json.JSONDecodeError:",
    '            return failure("CLI_ERROR", "stdout 不是 JSON 信封")',
    "        except (ValueError, RecursionError):",
    '            return failure("CLI_CONTRACT_ERROR", "stdout 不是严格 JSON 信封，请核对上游版本")',
    '        keys = {"ok", "schema_version", "command", "data", "pagination", "error", "hints"}',
    '                or proc.returncode != (0 if envelope["ok"] else 1)',
    '                or (envelope["hints"] is not None and not isinstance(envelope["hints"], dict))',
    '                or (envelope["pagination"] is not None and not isinstance(envelope["pagination"], dict))',
    '                or (envelope["ok"] and envelope["error"] is not None)',
    '            return failure("CLI_CONTRACT_ERROR", "上游输出不符合受支持版本的七键信封或退出码契约，请核对上游版本")',
)
COMMAND_MATCH = (
    "        command_matches = (",
    '            or (version == "2.0" and _v2_failure_command_matches(',
    '                envelope["command"], expected, ok=ok, error=error))',
    '        if not command_matches:',
)
PAUSE = (
    '        if ok and args[:2] == ("hr", "chat"):',
    '            code = summaries.get("last_messages_error_code") if type(summaries) is dict else None',
    "            if type(code) is str and code in PAUSE_CODES:",
    '                "recovery_action": "请先核对已取得结果，处理平台登录、验证或访问限制后，再明确发起后续任务；不要自动重试。",',
)
RESULT = (
    "        def result_value(value: Any) -> Any:",
    "            return value if ok else _redact_envelope_values(value)",
    "        return ToolResult(",
    '            data=result_value(envelope.get("data")),',
    "            error=result_value(error),",
    '            hints=result_value(envelope.get("hints")),',
    "            raw=stdout,",
    '            pagination=result_value(envelope.get("pagination")),',
)
REDACT_ENVELOPE = (
    "def _redact_envelope_values(value: Any) -> Any:",
    "    if isinstance(value, str):",
    "        return redact_secrets(value)",
    "    if isinstance(value, dict):",
    "        return {key: _redact_envelope_values(item) for key, item in value.items()}",
    "    if isinstance(value, list):",
    "        return [_redact_envelope_values(item) for item in value]",
    "    return value",
)
CHILD_ENV = (
    'MCP_LITERAL_ARGV_ENV = "BOSS_MCP_LITERAL_ARGV"',
    "def _child_env(windows: bool | None = None) -> dict[str, str]:",
    "if windows is None:",
    'windows = os.name == "nt"',
    'child_env = {**os.environ, "PYTHONIOENCODING": "utf-8"}',
    "if windows:",
    'child_env[MCP_LITERAL_ARGV_ENV] = "1"',
    "return child_env",
)
TERMINATE = (
    "def _terminate(proc: subprocess.Popen, deadline: float | None = None) -> bool:",
    "if sig == signal.SIGKILL and proc.poll() is not None:",
    "return",
    "os.killpg(proc.pid, sig)",
    "timeout = seconds if deadline is None else min(seconds, max(0.0, deadline - time.monotonic()))",
    "proc.wait(timeout=timeout)",
    "stop(signal.SIGTERM)",
    "wait(0.5)",
    "stop(signal.SIGKILL)",
    "wait(0.5)",
    "return proc.poll() is not None",
)
FINISH_OUTPUT = (
    "def _finish_output(output: BoundedProcessOutput, deadline: float) -> bool:",
    "remaining = max(0.0, deadline - time.monotonic())",
    "grace_budget = min(ABORT_GRACE_SECONDS, remaining)",
    "first_deadline = deadline - grace_budget",
    "output.join(deadline=first_deadline)",
    "settled = output.settled()",
    "if settled:",
    "return True",
    "output.abort()",
    "output.join(deadline=deadline)",
    "return False",
)
SETTLE = (
    "def _settle(cls, proc: subprocess.Popen, output: BoundedProcessOutput | None,",
    "deadline: float) -> tuple[bool, bool]:",
    "process_settled = cls._terminate(proc, deadline)",
    "if output is None:",
    "return process_settled, True",
    "output.close_unstarted()",
    "return process_settled, cls._finish_output(output, deadline)",
)
PROBES = (
    ("argv", ARGV),
    ("cancel_start", CANCEL_START),
    ("spawn", SPAWN),
    ("supervise", SUPERVISE),
    ("teardown", TEARDOWN),
    ("settled_branches", SETTLED_BRANCHES),
    ("output_limit", OUTPUT_LIMIT),
    ("unconfirmed", UNCONFIRMED),
    ("decode", DECODE),
    ("envelope", ENVELOPE),
    ("command_match", COMMAND_MATCH),
    ("pause", PAUSE),
    ("result", RESULT),
)
HELPER_PROBES = (
    ("terminate", "_terminate", TERMINATE),
    ("finish_output", "_finish_output", FINISH_OUTPUT),
    ("settle", "_settle", SETTLE),
)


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
        if isinstance(node, ast.ClassDef) and node.name == "BossCliTool":
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"boss_cli.py 缺少 BossCliTool.{name}")


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"CLI 子进程行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _check_structures() -> int:
    source = _read(MODULE)
    tree = _tree(MODULE)
    body = _method(tree, source, "call")
    checked = 0
    for fragment in TEARDOWN_CONSTANTS:
        if fragment not in source:
            raise ValueError(f"boss_cli.py 缺少收尾常量：{fragment}")
        checked += 1
    for name, fragments in PROBES:
        for fragment in fragments:
            if fragment not in body:
                raise ValueError(f"BossCliTool.call 的 {name} 分支缺少：{fragment}")
            checked += 1
    for name, method_name, fragments in HELPER_PROBES:
        method = _method(tree, source, method_name)
        for fragment in fragments:
            if fragment not in method:
                raise ValueError(f"BossCliTool.{method_name} 的 {name} 分支缺少：{fragment}")
            checked += 1
    if "output.join(" in body:
        raise ValueError("BossCliTool.call 不得直接 join I/O 线程，应收敛到 _finish_output")
    checked += 1
    if body.count("TEARDOWN_TIMEOUT_SECONDS") != 1:
        raise ValueError("BossCliTool.call 必须只设置一条收尾截止时间")
    checked += 1
    if "output.abort(" in body:
        raise ValueError("BossCliTool.call 不得在收尾分支重复 abort I/O 线程")
    checked += 1
    terminate = _method(tree, source, "_terminate")
    if "proc.wait(timeout=0.5)" in terminate or "deadline - time.monotonic()" not in terminate:
        raise ValueError("BossCliTool._terminate 必须使用共享截止时间等待")
    checked += 1
    # SIGKILL 阶段的存活守卫：恰好一处「sig == SIGKILL 且 poll 非 None 即 return」，
    # 防止对已 reap、可能被复用的 PID 再次 killpg（Issue #5009）。
    guards = terminate.count("if sig == signal.SIGKILL and proc.poll() is not None:")
    if guards != 1 or "return\n                    os.killpg(proc.pid, sig)" not in terminate:
        raise ValueError("BossCliTool._terminate 的 SIGKILL 阶段必须有一处 poll() 存活守卫")
    checked += 1
    finish = _method(tree, source, "_finish_output")
    if finish.count("output.abort()") != 1:
        raise ValueError("BossCliTool._finish_output 必须在未 settled 时中止一次")
    checked += 1
    settle = _method(tree, source, "_settle")
    if settle.count("_terminate(") != 1:
        raise ValueError("BossCliTool._settle 不得重复 terminate 进程组")
    checked += 1
    helper = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_redact_envelope_values":
            helper = ast.get_source_segment(source, node)
            break
    if helper is None:
        raise ValueError("boss_cli.py 缺少 _redact_envelope_values")
    for fragment in REDACT_ENVELOPE:
        if fragment not in helper:
            raise ValueError(f"boss_cli.py 的 _redact_envelope_values 缺少：{fragment}")
        checked += 1
    child_env = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_child_env":
            child_env = ast.get_source_segment(source, node)
            break
    if child_env is None:
        raise ValueError("boss_cli.py 缺少 _child_env")
    if CHILD_ENV[0] not in source:
        raise ValueError(f"boss_cli.py 缺少：{CHILD_ENV[0]}")
    checked += 1
    for fragment in CHILD_ENV[1:]:
        if fragment not in child_env:
            raise ValueError(f"boss_cli.py 的 _child_env 缺少：{fragment}")
        checked += 1
    audit = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_audit_argv":
            audit = ast.get_source_segment(source, node)
            break
    if audit is None:
        raise ValueError("boss_cli.py 缺少 _audit_argv")
    checked += 1
    for fragment in AUDIT_FRAGMENTS[:1]:
        # digest helper lines live beside the projection helper.
        if fragment not in source:
            raise ValueError(f"boss_cli.py 缺少审计摘要片段：{fragment}")
        checked += 1
    for fragment in AUDIT_FRAGMENTS[1:]:
        if fragment not in audit and not (
                fragment == 'return f"sha256:{digest}"'
                and fragment in source):
            raise ValueError(f"boss_cli.py 的 _audit_argv 缺少：{fragment}")
        checked += 1
    return checked


class _Probe:
    def __init__(self, directory: str) -> None:
        self.directory = Path(directory)
        self.script = self.directory / "boss"
        self.script.write_text(CLI_SCRIPT, encoding="utf-8")
        self.script.chmod(0o755)
        self.marker = self.directory / "marker"
        self.envelope_path = self.directory / "envelope.json"
        self.descendant_path = self.directory / "descendant.pid"
        self.cli_pid_path = self.directory / "cli.pid"

    def clear_process_files(self) -> None:
        self.descendant_path.unlink(missing_ok=True)
        self.cli_pid_path.unlink(missing_ok=True)

    def tool(self, *, data_dir: str | None = None, browser_source: str | None = None) -> BossCliTool:
        env = {} if browser_source is None else {"BOSS_HARNESS_BROWSER_SOURCE": browser_source}
        with patch.dict(os.environ, env, clear=False):
            for name in ("BOSS_CLI_BIN", "BOSS_CLI_DATA_DIR"):
                os.environ.pop(name, None)
            if browser_source is None:
                os.environ.pop("BOSS_HARNESS_BROWSER_SOURCE", None)
            return BossCliTool(binary=str(self.script), data_dir=data_dir)

    def call(self, tool: BossCliTool, mode: str, *, envelope: dict | None = None,
             exit_code: int | None = None, args: tuple = ("status",),
             timeout: int = 120, stdin: str | None = None, stderr: str | None = None):
        if envelope is not None:
            self.envelope_path.write_text(json.dumps(envelope), encoding="utf-8")
        self.clear_process_files()
        env = {
            "PROBE_MODE": mode,
            "PROBE_MARKER": str(self.marker),
            "PROBE_DESCENDANT": str(self.descendant_path),
            "PROBE_CLI_PID": str(self.cli_pid_path),
        }
        if envelope is not None:
            env["PROBE_ENVELOPE"] = str(self.envelope_path)
        if exit_code is not None:
            env["PROBE_EXIT"] = str(exit_code)
        if stderr is not None:
            env["PROBE_STDERR"] = stderr
        with patch.dict(os.environ, env, clear=False):
            return tool.call(*args, timeout=timeout, stdin=stdin)

    def started(self) -> bool:
        return self.marker.exists()


def _read_pid(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _pid_alive(pid: int | None) -> bool:
    if pid is None:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _group_alive(pgid: int | None) -> bool:
    if pgid is None or os.name != "posix":
        return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_pid_file(path: Path, timeout: float) -> int | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pid = _read_pid(path)
        if pid is not None:
            return pid
        time.sleep(0.02)
    return _read_pid(path)


def _wait_pid_gone(pid: int | None, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while _pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    return not _pid_alive(pid)


def _wait_group_gone(pgid: int | None, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while _group_alive(pgid) and time.monotonic() < deadline:
        time.sleep(0.02)
    return not _group_alive(pgid)


def _boss_cli_threads() -> list[str]:
    return sorted(
        thread.name
        for thread in threading.enumerate()
        if thread.name.startswith("boss-cli-") and thread.is_alive()
    )


def _cleanup_probe(probe: _Probe) -> bool:
    pids = [
        pid
        for pid in (_read_pid(probe.descendant_path), _read_pid(probe.cli_pid_path))
        if pid is not None
    ]
    for pid in pids:
        try:
            os.kill(pid, _KILL_SIGNAL)
        except ProcessLookupError:
            pass
        except OSError:
            return False
    deadline = time.monotonic() + 3.0
    while pids and any(_pid_alive(pid) for pid in pids) and time.monotonic() < deadline:
        time.sleep(0.02)
    return not any(_pid_alive(pid) for pid in pids)


class _DeadlineOnlyOutput:
    """只按 join 截止时间等待，模拟被逃逸后代永久持有的管道。"""

    def __init__(self) -> None:
        self.deadlines: list[float | None] = []
        self.aborted = 0

    def join(self, timeout: float = 1.0, *, deadline: float | None = None) -> bool:
        self.deadlines.append(deadline)
        if deadline is not None:
            time.sleep(max(0.0, deadline - time.monotonic()))
        return False

    def settled(self) -> bool:
        return False

    def abort(self) -> None:
        self.aborted += 1


def _envelope(**overrides) -> dict:
    value = {"ok": True, "schema_version": "1.0", "command": "status", "data": {},
             "pagination": None, "error": None, "hints": None}
    value.update(overrides)
    return value


def _v2_envelope(*, command: str, ok: bool = False, code: str = "INVALID_PARAM",
                 details: dict | None = None, hints: dict | None = None,
                 data: object = None) -> dict:
    error = None
    if not ok:
        error = {"code": code, "message": "合成业务错误", "recovery_action": "修正参数后重试"}
        if details is not None:
            error["details"] = details
    return _envelope(ok=ok, schema_version="2.0", command=command, data=data,
                     error=error, hints=hints)


def _argv_checks(probe: _Probe) -> int:
    checked = 0
    tool = probe.tool(data_dir="  /tmp/probe-dir  ")
    result = probe.call(tool, "argv")
    checked += _expect_value(result.ok, True, "合法信封成功")
    checked += _expect_value(result.data["argv"], ["--json", "--data-dir", "/tmp/probe-dir", "status"],
                             "数据目录参数拼接")
    tool = probe.tool(data_dir="   ")
    result = probe.call(tool, "argv")
    checked += _expect_value(result.data["argv"], ["--json", "status"], "空白数据目录不传递")
    tool = probe.tool(browser_source="existing-browser")
    result = probe.call(tool, "argv")
    checked += _expect_value(result.data["argv"], ["--json", "--browser-source", "existing-browser",
                                                   "status"], "浏览器来源参数拼接")
    tool = probe.tool(browser_source="httpx-only")
    checked += _expect_value(
        (tool.browser_source, tool.browser_source_policy),
        ("httpx-only", "httpx-only"),
        "httpx-only 浏览器来源策略",
    )
    result = probe.call(tool, "argv")
    checked += _expect_value(
        result.data["argv"],
        ["--json", "--browser-source", "httpx-only", "status"],
        "httpx-only 浏览器来源参数拼接",
    )
    tool = probe.tool()
    result = probe.call(tool, "argv", args=("status", "extra"), stdin="你好")
    checked += _expect_value(result.data["argv"], ["--json", "status", "extra"], "工具参数拼接")
    checked += _expect_value(result.data["stdin"], "你好", "stdin 写入子进程")
    return checked


def _audit_checks(probe: _Probe) -> int:
    checked = 0
    route = ("hr", "resume")
    args = ("hr", "resume", "--job-id=secret-job-123", "--geek-id", "secret-geek-456",
            "--security-id=secret-sec-789", "--", "secret-resume-geek")
    audit = boss_cli._audit_argv(args, route)
    checked += _expect_value(boss_cli._audit_argv(args, route), audit, "审计参数确定性")
    checked += _expect_value(
        (audit[0], audit[1], audit[2].split("=")[0], audit[2].startswith("--job-id=sha256:"),
         len(audit[2].split("=", 1)[1]), audit[3].split("=")[0],
         audit[4].split("=")[0], audit[5]),
        ("hr", "resume", "--job-id", True, 19, "--geek-id", "--security-id", "--"),
        "审计标识摘要格式与路由")
    joined = " ".join(audit)
    checked += _expect_value(
        any(value in joined for value in ("secret-job-123", "secret-geek-456",
                                          "secret-sec-789", "secret-resume-geek")),
        False, "审计不携带标识明文")
    other = boss_cli._audit_argv(
        ("hr", "resume", "--job-id=other-job", "--geek-id", "secret-geek-456",
         "--security-id=secret-sec-789", "--", "secret-resume-geek"), route)
    checked += _expect_value(other[2] != audit[2], True, "不同职位标识摘要不同")
    checked += _expect_value(other[3:], audit[3:], "相同标识摘要稳定")
    changed_geek = boss_cli._audit_argv(
        ("hr", "resume", "--job-id=secret-job-123", "--geek-id", "other-geek",
         "--security-id=secret-sec-789", "--", "secret-resume-geek"), route)
    checked += _expect_value(changed_geek[3] != audit[3], True, "不同候选人标识摘要不同")
    redacted = boss_cli._audit_argv(
        ("hr", "greet", "--message=你好明文", "--city", "北京", "--salary=20-30K",
         "--yes", "--page=2", "--limit=50", "--unknown=secret"), ("hr", "greet"))
    checked += _expect_value(
        redacted,
        ("hr", "greet", "--message=[REDACTED]", "--city=[REDACTED]",
         "--salary=[REDACTED]", "--yes", "--page=2", "--limit=50", "[REDACTED]"),
        "审计内容选项全脱敏并保留公开标志")
    checked += _expect_value(
        any(value in " ".join(redacted) for value in ("你好明文", "北京", "20-30K", "secret")),
        False, "审计不含消息或未知参数明文")
    search_audit = boss_cli._audit_argv(("search", "--page=1", "keyword-plain"), ("search",))
    checked += _expect_value(
        search_audit, ("search", "--page=1", "[REDACTED]"), "审计检索位置内容脱敏")
    detail_audit = boss_cli._audit_argv(("detail", "--", "secret-detail-id"), ("detail",))
    checked += _expect_value(
        (detail_audit[0], detail_audit[1], detail_audit[2].startswith("sha256:"),
         "secret-detail-id" in " ".join(detail_audit)),
        ("detail", "--", True, False), "审计详情位置标识摘要")
    live_args = ("hr", "resume", "--job-id=live-job-plain", "--security-id", "live-sec-plain",
                 "--", "live-geek-plain")
    live = probe.call(probe.tool(), "envelope", envelope=_envelope(command="recruiter-resume"),
                      args=live_args)
    live_audit = ("hr", "resume",
                  "--job-id=sha256:" + hashlib.sha256(b"live-job-plain").hexdigest()[:12],
                  "--security-id=sha256:" + hashlib.sha256(b"live-sec-plain").hexdigest()[:12],
                  "--", "sha256:" + hashlib.sha256(b"live-geek-plain").hexdigest()[:12])
    checked += _expect_value(
        (live.ok, tuple(live.cli_argv or ())),
        (True, live_audit),
        "实际调用结果携带确定性审计投影")
    checked += _expect_value(
        any(value in " ".join(live.cli_argv or ()) for value in
            ("live-job-plain", "live-sec-plain", "live-geek-plain")),
        False, "实际调用审计不泄露标识明文")
    return checked


def _child_env_checks(probe: _Probe) -> int:
    checked = 0
    with patch.dict(os.environ, {
        "PYTHONIOENCODING": "cp936", "PYTHONUTF8": "0",
        "BOSS_HARNESS_PROBE": "keep", boss_cli.MCP_LITERAL_ARGV_ENV: "0",
    }):
        posix_env = boss_cli._child_env(windows=False)
        win_env = boss_cli._child_env(windows=True)
        checked += _expect_value(
            (type(posix_env), posix_env is not os.environ,
             posix_env.get("PYTHONIOENCODING"), posix_env.get("PYTHONUTF8"),
             posix_env.get("BOSS_HARNESS_PROBE"), posix_env.get(boss_cli.MCP_LITERAL_ARGV_ENV)),
            (dict, True, "utf-8", "0", "keep", "0"),
            "非 Windows 复制环境并只覆盖 UTF-8 编码设置",
        )
        checked += _expect_value(
            (type(win_env), win_env is not os.environ,
             win_env.get("PYTHONIOENCODING"), win_env.get("PYTHONUTF8"),
             win_env.get("BOSS_HARNESS_PROBE"), win_env.get(boss_cli.MCP_LITERAL_ARGV_ENV)),
            (dict, True, "utf-8", "0", "keep", "1"),
            "Windows 覆盖 cp936 并保留其他环境与字面量标记",
        )
        posix_env["BOSS_HARNESS_PROBE"] = "changed"
        win_env["BOSS_HARNESS_PROBE"] = "changed"
        checked += _expect_value(
            (os.environ.get("PYTHONIOENCODING"), os.environ.get("PYTHONUTF8"),
             os.environ.get("BOSS_HARNESS_PROBE"), os.environ.get(boss_cli.MCP_LITERAL_ARGV_ENV)),
            ("cp936", "0", "keep", "0"), "子进程环境副本不修改原环境")

        result = probe.call(probe.tool(), "env")
        data = result.data if isinstance(result.data, dict) else {}
        expected_literal = "1" if os.name == "nt" else "0"
        checked += _expect_value(
            (result.ok, data.get("pythonioencoding"), (data.get("stdout_encoding") or "").lower(),
             data.get("pythonutf8"), data.get("probe"), data.get("literal"), data.get("note")),
            (True, "utf-8", "utf-8", "0", "keep", expected_literal, "中文"),
            "cp936 父环境下 Popen 子进程以 UTF-8 输出中文并保留其他环境",
        )
        checked += _expect_value(
            (os.environ.get("PYTHONIOENCODING"), os.environ.get("BOSS_HARNESS_PROBE")),
            ("cp936", "keep"), "Popen 编码覆盖不泄漏到父环境")

    with patch.dict(os.environ, {"BOSS_HARNESS_PROBE": "keep"}):
        for name in ("PYTHONIOENCODING", "PYTHONUTF8", boss_cli.MCP_LITERAL_ARGV_ENV):
            os.environ.pop(name, None)
        unset_posix = boss_cli._child_env(windows=False)
        unset_windows = boss_cli._child_env(windows=True)
        checked += _expect_value(
            (unset_posix.get("PYTHONIOENCODING"), unset_posix.get("PYTHONUTF8"),
             unset_posix.get(boss_cli.MCP_LITERAL_ARGV_ENV),
             unset_windows.get("PYTHONIOENCODING"), unset_windows.get("PYTHONUTF8"),
             unset_windows.get(boss_cli.MCP_LITERAL_ARGV_ENV), "PYTHONIOENCODING" in os.environ),
            ("utf-8", None, None, "utf-8", None, "1", False),
            "未设置编码环境时仍为子进程固定 UTF-8",
        )
        result = probe.call(probe.tool(), "env")
        data = result.data if isinstance(result.data, dict) else {}
        checked += _expect_value(
            (result.ok, data.get("pythonioencoding"), (data.get("stdout_encoding") or "").lower(),
             data.get("probe"), data.get("note"), "PYTHONIOENCODING" in os.environ,
             "PYTHONUTF8" in os.environ),
            (True, "utf-8", "utf-8", "keep", "中文", False, False),
            "未设置编码环境时 Popen 输出 UTF-8 且不写回父环境",
        )

    original_child_env = boss_cli._child_env
    with patch.dict(os.environ, {"PYTHONIOENCODING": "cp936"}):
        with patch.object(boss_cli, "_child_env", side_effect=lambda: original_child_env(windows=True)):
            result = probe.call(probe.tool(), "env")
        data = result.data if isinstance(result.data, dict) else {}
        checked += _expect_value(
            (result.ok, data.get("literal"), data.get("pythonioencoding"),
             (data.get("stdout_encoding") or "").lower()),
            (True, "1", "utf-8", "utf-8"),
            "Popen 向子进程传递 Windows 字面量参数与 UTF-8 环境",
        )
    return checked


def _cancel_checks(probe: _Probe) -> int:
    checked = 0
    tool = probe.tool()
    tool.cancel_event = threading.Event()
    tool.cancel_event.set()
    probe.marker.unlink(missing_ok=True)
    result = probe.call(tool, "argv")
    checked += _expect_value((result.ok, result.error["code"], result.error["message"]),
                             (False, "CANCELLED", "操作已停止，未启动 CLI"), "开始前取消")
    checked += _expect_value(probe.started(), False, "开始前取消未启动 CLI")

    tool = probe.tool()
    tool.cancel_event = threading.Event()
    outcome: list = []

    def run() -> None:
        outcome.append(probe.call(tool, "sleep", timeout=30))

    worker = threading.Thread(target=run)
    worker.start()
    # 事件驱动等待：假 CLI 启动即写 marker，轮询 marker 代替固定 sleep(0.5)，
    # 保证取消发生在子进程已启动之后，又不对调度抖动敏感（Issue #5023）。
    deadline = time.monotonic() + 10.0
    while not probe.started():
        if time.monotonic() >= deadline:
            tool.cancel_event.set()
            worker.join(timeout=CANCEL_JOIN_SECONDS)
            raise ValueError("中途取消的 CLI 调用未在 10 秒内写出启动 marker")
        time.sleep(0.02)
    tool.cancel_event.set()
    worker.join(timeout=CANCEL_JOIN_SECONDS)
    if worker.is_alive():
        raise ValueError(f"中途取消的 CLI 调用在 {CANCEL_JOIN_SECONDS:.0f} 秒内没有返回")
    result = outcome[0]
    checked += _expect_value((result.ok, result.error["code"]),
                             (False, "CANCELLED"), "中途取消")
    checked += _expect_value(result.error["message"],
                             "CLI 已停止；已发出的操作可能生效，请先核对平台状态，不要直接重试。",
                             "中途取消文案")

    started = time.monotonic()
    tool = probe.tool()
    result = probe.call(tool, "sleep", timeout=1)
    checked += _expect_value((result.ok, result.error["code"]), (False, "TOOL_TIMEOUT"),
                             "总时限收敛")
    checked += _expect_value(time.monotonic() - started < 10, True, "总时限及时返回")
    return checked


def _process_stop_checks(probe: _Probe) -> int:
    """内核停止时的进程级标记：不依赖调用方是否绑定了取消事件。"""
    checked = 0
    tool = probe.tool()
    probe.marker.unlink(missing_ok=True)
    with patch.object(boss_cli, "_process_stop_requested", True):
        result = probe.call(tool, "argv")
    error = result.error or {}
    checked += _expect_value((result.ok, error.get("code"), error.get("message"), probe.started()),
                             (False, "CANCELLED", "操作已停止，未启动 CLI", False), "内核停止后不启动 CLI")

    outcome: list = []

    def run() -> None:
        outcome.append(probe.call(tool, "sleep", timeout=8))

    # 标记是进程级的：用补丁保存并恢复，置位走真实入口，不留给后面的检查。
    with patch.object(boss_cli, "_process_stop_requested", False):
        worker = threading.Thread(target=run)
        worker.start()
        deadline = time.monotonic() + 5
        while not probe.started() and time.monotonic() < deadline:
            time.sleep(0.02)
        boss_cli.request_process_stop()
        worker.join(timeout=20)
    if not outcome:
        raise ValueError("CLI 子进程行为变化 内核停止时的在途调用：调用没有返回")
    error = outcome[0].error or {}
    checked += _expect_value((outcome[0].ok, error.get("code")), (False, "CANCELLED"),
                             "内核停止时终止没有取消事件的在途调用")
    return checked


def _output_checks(probe: _Probe) -> int:
    checked = 0
    tool = probe.tool()
    result = probe.call(tool, "overflow", timeout=30)
    checked += _expect_value((result.ok, result.error["code"]), (False, "CLI_OUTPUT_LIMIT"),
                             "输出上限")
    checked += _expect_value(
        result.error["message"],
        f"CLI 标准输出与错误输出合计超过 {boss_cli.MAX_CLI_OUTPUT_BYTES} 字节，"
        "结果不完整，已停止；请先核对已发出的操作，不要自动重试。",
        "输出上限文案",
    )

    result = probe.call(tool, "binary")
    checked += _expect_value((result.error["code"], result.error["message"]),
                             ("CLI_ERROR", "CLI 输出不是有效 UTF-8"), "非 UTF-8 输出")

    result = probe.call(tool, "empty")
    checked += _expect_value((result.error["code"], result.error["message"]),
                             ("CLI_ERROR", "无输出"), "空输出")

    pem = "x" * 340 + "-----BEGIN RSA PRIVATE KEY-----\n" + "M" * 64 + "\n-----END RSA PRIVATE KEY-----"
    result = probe.call(tool, "empty", stderr=pem)
    message = result.error["message"]
    checked += _expect_value((message, "PRIVATE KEY" in message, "<redacted>" in message),
                             ("x" * 340 + "<redacted>", False, True), "stderr 截断前脱敏 PEM 私钥")

    url = "y" * 381 + "https://alice:s3cr3t@example.test/x"
    result = probe.call(tool, "empty", stderr=url)
    message = result.error["message"]
    checked += _expect_value(("alice" in message, "<redacted>" in message),
                             (False, True), "stderr 截断前脱敏 URL userinfo")
    checked += _expect_value((message, len(message)),
                             ("y" * 381 + "https://<redacted>@", 400), "stderr 脱敏后按 400 字符截断")

    truncated_values = (
        "cli" + "bearersecret",
        "cli" + "basicsecret",
        "cli" + "proxysecret",
        "cli" + "authsecret",
    )
    truncated_stderr = "\n".join((
        f'Bearer "{truncated_values[0]}',
        f'Basic "{truncated_values[1]}',
        f'Proxy-Authorization: Basic "{truncated_values[2]}',
        f'"Authorization": "Custom.Scheme {truncated_values[3]}',
    ))
    result = probe.call(tool, "empty", stderr=truncated_stderr)
    message = result.error["message"]
    checked += _expect_value(
        (any(value in message for value in truncated_values), "<redacted>" in message),
        (False, True), "stderr 截断引号认证失败关闭")

    result = probe.call(tool, "bad-json")
    checked += _expect_value((result.error["code"], result.error["message"]),
                             ("CLI_ERROR", "stdout 不是 JSON 信封"), "坏 JSON")

    result = probe.call(tool, "strict")
    checked += _expect_value((result.error["code"], result.error["message"]),
                             ("CLI_CONTRACT_ERROR", "stdout 不是严格 JSON 信封，请核对上游版本"),
                             "严格 JSON 违约")

    tool = probe.tool()
    tool.binary = str(probe.directory / "missing-boss")
    result = probe.call(tool, "argv")
    checked += _expect_value((result.error["code"], result.error["message"]),
                             ("CLI_ERROR", "上游 CLI 不可执行，请检查 BOSS_CLI_BIN"), "不可执行二进制")
    return checked


def _envelope_checks(probe: _Probe) -> int:
    checked = 0
    tool = probe.tool()
    result = probe.call(tool, "envelope", envelope=_envelope(data={"x": 1}))
    checked += _expect_value((result.ok, result.data, result.command), (True, {"x": 1}, "status"),
                             "成功信封")
    checked += _expect_value(result.raw.startswith('{"ok": true'), True, "保留原始输出")

    failure = _envelope(ok=False, error={"code": "TOOL_ERROR", "message": "失败"})
    result = probe.call(tool, "envelope", envelope=failure, exit_code=1)
    checked += _expect_value((result.ok, result.error), (False, failure["error"]), "失败信封")

    contracts = (
        ("缺少信封键", _envelope(), None),
        ("多出信封键", _envelope(extra=True), None),
        ("未知协议版本", _envelope(schema_version="3.0"), None),
        ("成功退出码非零", _envelope(), 1),
        ("失败退出码为零", _envelope(ok=False, error={"code": "TOOL_ERROR", "message": "失败"}), 0),
        ("失败缺错误消息", _envelope(ok=False, error={"code": "TOOL_ERROR"}), 1),
        ("hints 不是对象", _envelope(hints=[]), None),
        ("pagination 不是对象", _envelope(pagination=[]), None),
        ("成功携带错误", _envelope(error={"code": "TOOL_ERROR", "message": "失败"}), None),
    )
    for label, envelope, exit_code in contracts:
        if label == "缺少信封键":
            envelope.pop("hints")
        result = probe.call(tool, "envelope", envelope=envelope, exit_code=exit_code)
        checked += _expect_value((result.error["code"], result.error["message"]),
                                 ("CLI_CONTRACT_ERROR",
                                  "上游输出不符合受支持版本的七键信封或退出码契约，请核对上游版本"), label)
    return checked


def _pause_checks(probe: _Probe) -> int:
    checked = 0
    tool = probe.tool()
    hints = {"summary_sources": {"last_messages_error_code": "RATE_LIMITED"}}
    result = probe.call(tool, "envelope", args=("hr", "chat"),
                        envelope=_envelope(command="recruiter-chat", hints=hints))
    checked += _expect_value(result.ok, False, "暂停码投影为失败")
    checked += _expect_value(result.error["code"], "RATE_LIMITED", "暂停码保留")
    checked += _expect_value(result.error["message"],
                             "已保留本页沟通列表的部分结果；最近消息补取未完成，平台要求暂停。",
                             "暂停文案")
    checked += _expect_value("recovery_action" in result.error, True, "暂停携带恢复建议")

    other = {"summary_sources": {"last_messages_error_code": "OTHER"}}
    result = probe.call(tool, "envelope", args=("hr", "chat"),
                        envelope=_envelope(command="recruiter-chat", hints=other))
    checked += _expect_value(result.ok, True, "非暂停码保持成功")

    result = probe.call(tool, "envelope", args=("hr", "chat"),
                        envelope=_envelope(command="status", hints=hints))
    checked += _expect_value(result.error["code"], "CLI_CONTRACT_ERROR", "操作标识不符时阻断")

    result = probe.call(tool, "envelope", args=("hr", "search"),
                        envelope=_envelope(command="recruiter-chat", hints=hints))
    checked += _expect_value(
        (result.ok, result.error["code"], result.data, result.hints),
        (False, "CLI_CONTRACT_ERROR", None, None), "v1 未识别路由错配拒绝")
    return checked


def _redaction_checks(probe: _Probe) -> int:
    checked = 0
    tool = probe.tool()
    secret = "abcdef1234567890"
    envelope = _envelope(
        ok=False,
        error={
            "code": "AUTH_EXPIRED",
            "message": "proxy failed: Authorization: Bearer abcdef1234567890 and https://alice:s3cr3t@proxy.example/path",
            "recovery_action": "use api_key=abcdef123456 then retry",
            "details": {
                "outcome_unknown": True,
                "replay_safe": False,
                "retries": 2,
                "headers": {"Authorization": "Basic dXNlcjpwYXNz"},
                "notes": ["cookie: sid=abcdef123456", "保留中文"],
                "flag": None,
            },
        },
        data={"items": [{"note": "token=abcdef123456", "n": 1}], "ok": True},
        hints={"next_actions": ["use api_key=abcdef123456"], "operator_actions": ["人工核对"], "count": 2},
        pagination={"page": 1, "has_more": True, "cursor": "Authorization: Bearer abcdef123456"},
    )
    result = probe.call(tool, "envelope", envelope=envelope, exit_code=1)
    checked += _expect_value(
        (result.ok, result.error["code"], result.error["message"], result.error["recovery_action"]),
        (False, "AUTH_EXPIRED",
         "proxy failed: Authorization: Bearer <redacted> and https://<redacted>@proxy.example/path",
         "use api_key=<redacted> then retry"),
        "失败信封错误消息与恢复建议脱敏",
    )
    checked += _expect_value(
        result.error["details"],
        {
            "outcome_unknown": True,
            "replay_safe": False,
            "retries": 2,
            "headers": {"Authorization": "Basic <redacted>"},
            "notes": ["cookie: <redacted>", "保留中文"],
            "flag": None,
        },
        "失败信封嵌套 details 递归脱敏并保留结构",
    )
    checked += _expect_value(
        (result.data, result.hints, result.pagination),
        (
            {"items": [{"note": "token=<redacted>", "n": 1}], "ok": True},
            {"next_actions": ["use api_key=<redacted>"], "operator_actions": ["人工核对"], "count": 2},
            {"page": 1, "has_more": True, "cursor": "Authorization: Bearer <redacted>"},
        ),
        "失败信封 data / hints / pagination 脱敏",
    )
    projected = json.dumps(
        {"data": result.data, "error": result.error, "hints": result.hints, "pagination": result.pagination},
        ensure_ascii=False,
    )
    checked += _expect_value(
        any(fragment in projected for fragment in (secret, "s3cr3t", "dXNlcjpwYXNz", "sid=abcdef123456")),
        False,
        "失败信封各字段不含原始凭据",
    )
    checked += _expect_value(secret in result.raw, True, "失败信封 raw 保留原始输出")

    v2_details = {"outcome_unknown": True, "replay_safe": False, "reason": "token=abcdef123456"}
    v2_hints = {"operator_actions": ["cookie: sid=abcdef123456"], "next_actions": ["boss status"]}
    v2 = _v2_envelope(command="hr.resume.show", code="ACTION_UNCONFIRMED",
                      details=v2_details, hints=v2_hints, data={"note": "Basic dXNlcjpwYXNz"})
    v2["error"] = {
        "code": "ACTION_UNCONFIRMED",
        "message": "upload failed: https://alice:s3cr3t@proxy.example/path",
        "recovery_action": "check Authorization: Bearer abcdef1234567890",
        "details": v2_details,
    }
    v2["pagination"] = {"page": 1, "cursor": "api_key=abcdef123456"}
    result = probe.call(tool, "envelope", args=("hr", "resume", "--job-id", "j", "--security-id", "s"),
                        envelope=v2, exit_code=1)
    checked += _expect_value(
        (result.ok, result.cli_schema_version, result.error["code"], result.error["details"]["outcome_unknown"],
         result.error["details"]["replay_safe"], result.error["details"]["reason"],
         result.error["message"], result.error["recovery_action"], result.hints, result.data,
         result.pagination),
        (False, "2.0", "ACTION_UNCONFIRMED", True, False, "token=<redacted>",
         "upload failed: https://<redacted>@proxy.example/path",
         "check Authorization: Bearer <redacted>",
         {"operator_actions": ["cookie: <redacted>"], "next_actions": ["boss status"]},
         {"note": "Basic <redacted>"},
         {"page": 1, "cursor": "api_key=<redacted>"}),
        "v2 精确失败信封保留诊断语义并脱敏",
    )

    pause_hints = {"summary_sources": {"last_messages_error_code": "RATE_LIMITED"},
                   "diagnostic": "cookie: sid=abcdef123456"}
    envelope = _envelope(command="recruiter-chat",
                         data={"items": [{"note": "token=abcdef123456"}]},
                         hints=pause_hints,
                         pagination={"page": 1, "cursor": "https://alice:s3cr3t@example.test"})
    result = probe.call(tool, "envelope", args=("hr", "chat"), envelope=envelope)
    checked += _expect_value(
        (result.ok, result.error["code"], result.data, result.hints, result.pagination),
        (False, "RATE_LIMITED",
         {"items": [{"note": "token=<redacted>"}]},
         {"summary_sources": {"last_messages_error_code": "RATE_LIMITED"}, "diagnostic": "cookie: <redacted>"},
         {"page": 1, "cursor": "https://<redacted>@example.test"}),
        "部分结果暂停投影保留数据与提示并脱敏",
    )
    return checked


def _v2_checks(probe: _Probe) -> int:
    checked = 0
    tool = probe.tool()

    # 成功回执仍须精确匹配本地叶子，不允许命名空间或入口诊断根冒充成功。
    result = probe.call(tool, "envelope", args=("hr", "jobs", "list"),
                        envelope=_v2_envelope(command="hr.jobs.list", ok=True, data={"items": []}))
    checked += _expect_value((result.ok, result.command, result.data, result.cli_schema_version),
                             (True, "hr.jobs.list", {"items": []}, "2.0"), "v2 成功精确匹配")
    for label, args, command in (
        ("v2 成功祖先命名空间阻断", ("hr", "jobs", "list"), "hr.jobs"),
        ("v2 成功 hr 命名空间阻断", ("hr", "jobs", "list"), "hr"),
        ("v2 成功 boss 诊断根阻断", ("status",), "boss"),
        ("v2 成功 config 命名空间阻断", ("config", "get", "log_level"), "config"),
        ("v2 成功跨叶子阻断", ("hr", "resume"), "hr.resume.exchange"),
    ):
        result = probe.call(tool, "envelope", args=args,
                            envelope=_v2_envelope(command=command, ok=True, data={"stale": True}))
        checked += _expect_value(
            (result.ok, result.error["code"], result.error["details"], result.data,
             result.cli_schema_version),
            (False, "CLI_CONTRACT_ERROR", {"outcome_unknown": True}, None, "2.0"), label)

    # 精确错误回执保留全部诊断字段与未知写结果标记。
    details = {"outcome_unknown": True, "replay_safe": False, "request_sent": True,
               "checkpoint": "synthetic"}
    hints = {"operator_actions": ["人工核对平台状态"]}
    exact = _v2_envelope(command="hr.resume.show", code="ACTION_UNCONFIRMED",
                         details=details, hints=hints)
    result = probe.call(tool, "envelope", args=("hr", "resume", "--job-id", "j", "--security-id", "s"),
                        envelope=exact, exit_code=1)
    checked += _expect_value((result.ok, result.error, result.hints, result.command,
                              result.cli_schema_version, result.data),
                             (False, exact["error"], hints, "hr.resume.show", "2.0", None),
                             "v2 精确错误保留诊断")

    # 仅 INVALID_PARAM 失败允许最深的确定祖先命名空间或 boss 入口诊断根。
    for label, args, command in (
        ("v2 hr.jobs 命名空间参数错误", ("hr", "jobs", "list"), "hr.jobs"),
        ("v2 hr 命名空间参数错误", ("hr", "jobs", "list"), "hr"),
        ("v2 hr.resume 命名空间参数错误", ("hr", "resume", "--job-id"), "hr.resume"),
        ("v2 config 命名空间参数错误", ("config", "get", "log_level"), "config"),
        ("v2 agent 命名空间参数错误", ("agent", "history"), "agent"),
        ("v2 boss 入口参数错误", ("status",), "boss"),
        ("v2 跨路径 boss 入口参数错误", ("hr", "jobs", "list"), "boss"),
    ):
        details = (
            {"outcome_unknown": True, "replay_safe": False, "request_sent": True,
             "reason": f"synthetic-{command}"}
            if command == "hr.resume"
            else {"reason": f"synthetic-{command}", "outcome_unknown": False}
        )
        error_hints = {"next_actions": [f"boss {command} --help"]}
        envelope = _v2_envelope(command=command, details=details, hints=error_hints)
        result = probe.call(tool, "envelope", args=args, envelope=envelope, exit_code=1)
        checked += _expect_value(
            (result.ok, result.error, result.hints, result.data, result.cli_schema_version,
             result.command),
            (False, envelope["error"], error_hints, None, "2.0", command), label)

    # 非参数错误、跨路由、未知命名空间或额外后缀仍不可关联。
    for label, args, command, code in (
        ("v2 认证错误不得使用祖先", ("hr", "jobs", "list"), "hr", "AUTH_REQUIRED"),
        ("v2 工具错误不得使用祖先", ("hr", "jobs", "list"), "hr.jobs", "TOOL_ERROR"),
        ("v2 未知后缀不可关联", ("hr", "jobs", "list"), "hr.jobs.list.extra", "INVALID_PARAM"),
        ("v2 mcp 诊断根不可关联", ("hr", "jobs", "list"), "mcp", "INVALID_PARAM"),
        ("v2 跨路由命名空间不可关联", ("config", "get", "log_level"), "hr.jobs", "INVALID_PARAM"),
        ("v2 无关系叶子不可关联", ("hr", "jobs", "list"), "cities", "INVALID_PARAM"),
    ):
        envelope = _v2_envelope(command=command, code=code, details={"checkpoint": "stale"},
                                hints={"operator_actions": ["stale"]}, data={"stale": True})
        result = probe.call(tool, "envelope", args=args, envelope=envelope, exit_code=1)
        checked += _expect_value(
            (result.ok, result.error["code"], result.error["details"], result.data,
             result.hints, result.cli_schema_version),
            (False, "CLI_CONTRACT_ERROR", {"outcome_unknown": True}, None, None, "2.0"), label)

    # v2 的两个本地特判：未识别的 config 子操作与宿主未接入的 resume exchange 不可回退到命名空间。
    for label, args, command, ok in (
        ("v2 未识别 config 子操作阻断", ("config", "bogus"), "config", False),
        ("v2 config boss 诊断根阻断", ("config", "bogus"), "boss", False),
        ("v2 resume exchange 成功阻断", ("hr", "resume", "--exchange", "--friend-id", "1"),
         "hr.resume.exchange", True),
        ("v2 resume exchange 错误阻断", ("hr", "resume", "--exchange", "--friend-id", "1"),
         "hr.resume", False),
    ):
        envelope = _v2_envelope(command=command, ok=ok, data={"stale": True} if ok else None)
        result = probe.call(tool, "envelope", args=args, envelope=envelope,
                            exit_code=0 if ok else 1)
        checked += _expect_value((result.ok, result.error["code"], result.cli_schema_version),
                                 (False, "CLI_CONTRACT_ERROR", "2.0"), label)

    # 裸 config、config list 与 `--` 之后的普通位置参数仍按各自叶子处理。
    result = probe.call(tool, "envelope", args=("config",),
                        envelope=_v2_envelope(command="config", ok=True, data={"config": {}}))
    checked += _expect_value((result.ok, result.command, result.data),
                             (True, "config", {"config": {}}), "v2 裸 config 成功")
    result = probe.call(tool, "envelope", args=("config", "list"),
                        envelope=_v2_envelope(command="config.list", ok=True, data={"config": {}}))
    checked += _expect_value((result.ok, result.command, result.data),
                             (True, "config.list", {"config": {}}), "v2 config list 成功")
    result = probe.call(tool, "envelope", args=("hr", "resume", "--", "--exchange"),
                        envelope=_v2_envelope(command="hr.resume.show", ok=True, data={"resume": {}}))
    checked += _expect_value((result.ok, result.command, result.data),
                             (True, "hr.resume.show", {"resume": {}}), "v2 resume 位置参数成功")
    result = probe.call(tool, "envelope", args=("hr", "resume", "--exchange=false"),
                        envelope=_v2_envelope(command="hr.resume", code="INVALID_PARAM"),
                        exit_code=1)
    checked += _expect_value((result.ok, result.error["code"], result.command),
                             (False, "INVALID_PARAM", "hr.resume"), "v2 resume 非法 exchange 取值")

    # 风控错配仅保留停止信号；精确风控与 v1 风险错配保持原口径。
    risk_details = {"request_sent": True, "replay_safe": False, "checkpoint": "secret"}
    risk = _v2_envelope(command="cities", code="ACCOUNT_RISK", details=risk_details,
                        hints={"operator_actions": ["stale"]}, data={"stale": True})
    result = probe.call(tool, "envelope", args=("hr", "jobs", "list"), envelope=risk, exit_code=1)
    checked += _expect_value(
        (result.ok, result.command, result.error, result.hints, result.data, result.cli_schema_version),
        (False, "hr.jobs.list",
         {"code": "CLI_CONTRACT_ERROR", "message": "回执操作无法与本次请求关联，已暂停。",
          "recovery_action": "请手动核对平台状态，不要按该回执继续或重试。",
          "details": {"outcome_unknown": True}},
         None, None, "2.0"), "v2 风控码错配统一为 CLI_CONTRACT_ERROR")
    ancestor_risk = _v2_envelope(command="hr", code="ENVIRONMENT_RISK", details=risk_details,
                                 hints={"operator_actions": ["stale"]})
    result = probe.call(tool, "envelope", args=("hr", "jobs", "list"), envelope=ancestor_risk,
                        exit_code=1)
    checked += _expect_value(
        (result.ok, result.command, result.error["code"], result.error["details"], result.hints),
        (False, "hr.jobs.list", "CLI_CONTRACT_ERROR", {"outcome_unknown": True}, None),
        "v2 祖先风控码错配统一为 CLI_CONTRACT_ERROR")
    exact_risk = _v2_envelope(command="hr.jobs.list", code="ACCOUNT_RISK", details=risk_details,
                              hints={"operator_actions": ["按官方页面核对"]})
    result = probe.call(tool, "envelope", args=("hr", "jobs", "list"), envelope=exact_risk,
                        exit_code=1)
    checked += _expect_value((result.ok, result.error, result.hints, result.cli_schema_version),
                             (False, exact_risk["error"], exact_risk["hints"], "2.0"),
                             "v2 精确风控保留诊断")
    legacy_risk = _envelope(ok=False, command="cities",
                            error={"code": "ACCOUNT_RISK", "message": "合成风控",
                                   "details": risk_details})
    result = probe.call(tool, "envelope", args=("status",), envelope=legacy_risk, exit_code=1)
    checked += _expect_value(
        (result.ok, result.command, result.error["code"], result.error["details"],
         result.cli_schema_version),
        (False, "status", "CLI_CONTRACT_ERROR", {"outcome_unknown": True}, "1.0"),
        "v1 风控码错配统一为 CLI_CONTRACT_ERROR")

    # 1.0 非风险码错配同样拒绝，不投影 data/hints/error。（Issue #5008）
    for label, args, command, expected_cmd, code in (
        ("v1 非风险码错配拒绝", ("status",), "detail", "status", "TOOL_ERROR"),
        ("v1 暂停码错配拒绝", ("hr", "jobs", "list"), "recruiter-jobs-detail",
         "recruiter-jobs-list", "RATE_LIMITED"),
        ("v1 AUTH_REQUIRED 错配拒绝", ("hr", "chat"), "status",
         "recruiter-chat", "AUTH_REQUIRED"),
        ("v1 成功错配拒绝", ("status",), "detail", "status", None),
    ):
        ok = (code is None)
        error = None if ok else {"code": code, "message": "合成", "details": {"outcome_unknown": True}}
        env = _envelope(ok=ok, command=command, data={"stale": True},
                        error=error, hints={"next": ["retry"]})
        result = probe.call(tool, "envelope", args=args, envelope=env, exit_code=0 if ok else 1)
        checked += _expect_value(
            (result.ok, result.command, result.error["code"], result.error["details"],
             result.data, result.hints, result.cli_schema_version),
            (False, expected_cmd, "CLI_CONTRACT_ERROR",
             {"outcome_unknown": True}, None, None, "1.0"), label)

    # v2 hr chat 摘要补取的暂停码投影与操作身份校验。
    hints = {"summary_sources": {"last_messages_error_code": "RATE_LIMITED"}}
    result = probe.call(tool, "envelope", args=("hr", "chat", "--page=1"),
                        envelope=_v2_envelope(command="hr.chat", ok=True, hints=hints))
    checked += _expect_value(
        (result.ok, result.error["code"], result.cli_schema_version),
        (False, "RATE_LIMITED", "2.0"), "v2 沟通摘要暂停码投影")
    other = {"summary_sources": {"last_messages_error_code": "OTHER"}}
    result = probe.call(tool, "envelope", args=("hr", "chat", "--page=1"),
                        envelope=_v2_envelope(command="hr.chat", ok=True, hints=other))
    checked += _expect_value((result.ok, result.cli_schema_version), (True, "2.0"),
                             "v2 沟通非暂停码保持成功")
    result = probe.call(tool, "envelope", args=("hr", "chat", "--page=1"),
                        envelope=_v2_envelope(command="hr", ok=True, hints=hints))
    checked += _expect_value((result.ok, result.error["code"]),
                             (False, "CLI_CONTRACT_ERROR"), "v2 沟通过程身份不符阻断")
    return checked


def _escape_normal_checks(probe: _Probe) -> int:
    tool = probe.tool()
    started = time.monotonic()
    try:
        result = probe.call(tool, "escape", timeout=10)
        elapsed = time.monotonic() - started
        cli_pid = _read_pid(probe.cli_pid_path)
        descendant_pid = _read_pid(probe.descendant_path)
        cli_alive = _pid_alive(cli_pid)
        group_alive = _group_alive(cli_pid)
        descendant_alive = _pid_alive(descendant_pid)
        leaked = _boss_cli_threads()
    finally:
        cleaned = _cleanup_probe(probe)
    message = result.error["message"]
    checked = _expect_value(
        (result.ok, result.error["code"]),
        (False, "CLI_ERROR"),
        "正常退出遇逃逸后代不冒充成功",
    )
    checked += _expect_value(
        (message.startswith("CLI 收尾未确认："), "输出管道仍被后代进程持有" in message,
         "结果不可信" in message),
        (True, True, True),
        "正常退出遇逃逸后代诊断文案",
    )
    checked += _expect_value(
        # 逃逸后代四条上界按 Issue #5023 各放宽约 1.5 倍取整，吸收共享 CI 节点
        # 的调度抖动；未收尾 / 泄漏 / 后代未清理仍会被各分量检出。
        (elapsed < 3.5, cli_alive, group_alive, descendant_alive, cleaned, leaked),
        (True, False, False, True, True, []),
        "正常退出遇逃逸后代及时收尾且无线程或进程组泄漏",
    )
    return checked


def _escape_cancel_checks(probe: _Probe) -> int:
    tool = probe.tool()
    tool.cancel_event = threading.Event()
    outcome: list = []
    payload = "x" * (2 * 1024 * 1024)

    def run() -> None:
        outcome.append(probe.call(tool, "escape_hold", timeout=30, stdin=payload))

    worker = threading.Thread(target=run, daemon=True)
    probe.clear_process_files()
    worker.start()
    try:
        descendant_pid = _wait_pid_file(probe.descendant_path, 5.0)
        cli_pid = _wait_pid_file(probe.cli_pid_path, 5.0)
        if descendant_pid is None or cli_pid is None:
            raise ValueError("CLI 子进程行为变化 逃逸后代取消：本次 PID 未写入")
        time.sleep(0.05)
        cancel_started = time.monotonic()
        tool.cancel_event.set()
        worker.join(timeout=5.0)
        if worker.is_alive() or not outcome:
            raise ValueError("CLI 子进程行为变化 逃逸后代取消：调用未在 5 秒内返回")
        elapsed = time.monotonic() - cancel_started
        result = outcome[0]
        cli_alive = _pid_alive(cli_pid)
        group_alive = _group_alive(cli_pid)
        descendant_alive = _pid_alive(descendant_pid)
        leaked = _boss_cli_threads()
    finally:
        if worker.is_alive():
            _cleanup_probe(probe)
            worker.join(timeout=5.0)
        cleaned = _cleanup_probe(probe)
    message = result.error["message"]
    checked = _expect_value(
        (result.ok, result.error["code"]),
        (False, "CANCELLED"),
        "逃逸后代取消返回 CANCELLED",
    )
    checked += _expect_value(
        (message.startswith("CLI 收尾未确认："), "结果不可信" in message,
         "CLI 已停止" not in message),
        (True, True, True),
        "逃逸后代取消不冒充已关闭",
    )
    checked += _expect_value(
        (elapsed < 2.5, cli_alive, group_alive, descendant_alive, cleaned, leaked),
        (True, False, False, True, True, []),
        "逃逸后代取消共享截止且无线程或进程组泄漏",
    )
    return checked


def _escape_timeout_checks(probe: _Probe) -> int:
    tool = probe.tool()
    started = time.monotonic()
    try:
        result = probe.call(
            tool,
            "escape_hold",
            timeout=2,
            stdin="x" * (2 * 1024 * 1024),
        )
        elapsed = time.monotonic() - started
        cli_pid = _read_pid(probe.cli_pid_path)
        descendant_pid = _read_pid(probe.descendant_path)
        cli_alive = _pid_alive(cli_pid)
        group_alive = _group_alive(cli_pid)
        descendant_alive = _pid_alive(descendant_pid)
        leaked = _boss_cli_threads()
    finally:
        cleaned = _cleanup_probe(probe)
    message = result.error["message"]
    checked = _expect_value(
        (result.ok, result.error["code"]),
        (False, "TOOL_TIMEOUT"),
        "逃逸后代超时返回 TOOL_TIMEOUT",
    )
    checked += _expect_value(
        (message.startswith("CLI 收尾未确认："), "结果不可信" in message,
         "CLI 已停止" not in message),
        (True, True, True),
        "逃逸后代超时不冒充已关闭",
    )
    checked += _expect_value(
        (elapsed < 5.0, cli_alive, group_alive, descendant_alive, cleaned, leaked),
        (True, False, False, True, True, []),
        "逃逸后代超时共享截止且无线程或进程组泄漏",
    )
    return checked


def _escape_overflow_checks(probe: _Probe) -> int:
    tool = probe.tool()
    started = time.monotonic()
    try:
        result = probe.call(
            tool,
            "escape_overflow",
            timeout=10,
            stdin="x" * (2 * 1024 * 1024),
        )
        elapsed = time.monotonic() - started
        cli_pid = _read_pid(probe.cli_pid_path)
        descendant_pid = _read_pid(probe.descendant_path)
        cli_alive = _pid_alive(cli_pid)
        group_alive = _group_alive(cli_pid)
        descendant_alive = _pid_alive(descendant_pid)
        leaked = _boss_cli_threads()
    finally:
        cleaned = _cleanup_probe(probe)
    message = result.error["message"]
    checked = _expect_value(
        (result.ok, result.error["code"]),
        (False, "CLI_OUTPUT_LIMIT"),
        "逃逸后代溢出返回 CLI_OUTPUT_LIMIT",
    )
    checked += _expect_value(
        (message.startswith("CLI 标准输出与错误输出合计超过"), "收尾未确认" in message,
         "已停止" not in message),
        (True, True, True),
        "逃逸后代溢出明确收尾未确认",
    )
    checked += _expect_value(
        (elapsed < 2.5, cli_alive, group_alive, descendant_alive, cleaned, leaked),
        (True, False, False, True, True, []),
        "逃逸后代溢出共享截止且无线程或进程组泄漏",
    )
    return checked


def _escape_overflow_stubborn_checks(probe: _Probe) -> int:
    """SIGTERM 无效、输出溢出且三路管道都被逃逸后代持有时的共享预算。"""
    tool = probe.tool()
    records: dict[str, object] = {"started": None, "deadline": None, "joins": []}
    original_terminate = BossCliTool._terminate
    original_join = boss_cli.BoundedProcessOutput.join

    def recording_terminate(proc, deadline=None):
        if records["started"] is None:
            records["started"] = time.monotonic()
            records["deadline"] = deadline
        return original_terminate(proc, deadline)

    def recording_join(self, timeout=1.0, *, deadline=None):
        joins = records["joins"]
        if isinstance(joins, list):
            joins.append(deadline)
        return original_join(self, timeout, deadline=deadline)

    try:
        with patch.object(BossCliTool, "_terminate", staticmethod(recording_terminate)), \
                patch.object(boss_cli.BoundedProcessOutput, "join", recording_join):
            result = probe.call(
                tool,
                "escape_overflow_stubborn",
                timeout=10,
                stdin="x" * (2 * 1024 * 1024),
            )
        finished = time.monotonic()
        cli_pid = _read_pid(probe.cli_pid_path)
        descendant_pid = _read_pid(probe.descendant_path)
        cli_alive = _pid_alive(cli_pid)
        group_alive = _group_alive(cli_pid)
        descendant_alive = _pid_alive(descendant_pid)
        leaked = _boss_cli_threads()
    finally:
        cleaned = _cleanup_probe(probe)
    message = result.error["message"]
    started = records["started"]
    deadline = records["deadline"]
    joins = records["joins"]
    checked = _expect_value(
        (result.ok, result.error["code"]),
        (False, "CLI_OUTPUT_LIMIT"),
        "顽固逃逸后代溢出返回 CLI_OUTPUT_LIMIT",
    )
    checked += _expect_value(
        (message.startswith("CLI 标准输出与错误输出合计超过"), "收尾未确认" in message),
        (True, True),
        "顽固逃逸后代溢出明确收尾未确认",
    )
    checked += _expect_value(
        (isinstance(started, float), isinstance(deadline, float),
         isinstance(joins, list) and len(joins) >= 2),
        (True, True, True),
        "顽固逃逸后代进入共享收尾",
    )
    if isinstance(deadline, float) and isinstance(joins, list):
        checked += _expect_value(
            all(isinstance(value, float) and value <= deadline + 1e-6 for value in joins),
            True,
            "abort 后的等待不得越过共享截止时间",
        )
        elapsed = finished - started if isinstance(started, float) else float("inf")
        checked += _expect_value(
            elapsed <= boss_cli.TEARDOWN_TIMEOUT_SECONDS,
            True,
            "顽固逃逸后代总收尾耗时不得超过共享预算",
        )
    checked += _expect_value(
        (cli_alive, group_alive, descendant_alive, cleaned, leaked),
        (False, False, True, True, []),
        "顽固逃逸后代收尾后无线程或进程组泄漏",
    )
    return checked


def _escape_checks(probe: _Probe) -> int:
    if os.name != "posix":
        return 0
    checked = 0
    checked += _escape_normal_checks(probe)
    checked += _escape_cancel_checks(probe)
    checked += _escape_timeout_checks(probe)
    checked += _escape_overflow_checks(probe)
    checked += _escape_overflow_stubborn_checks(probe)
    return checked


def _terminate_guard_checks() -> int:
    """SIGKILL 阶段存活守卫（Issue #5009）：直接子进程已在 SIGTERM 阶段退出并被
    reap 时，第二阶段不得再对已释放的 PID 调 killpg；子进程仍存活时两阶段照常。"""
    if os.name != "posix":
        return 0
    checked = 0
    killpg_records: list = []
    real_killpg = boss_cli.os.killpg

    class _ReapedProc:
        """pid/poll/wait 与真实 Popen 同形；wait 首次调用即模拟子进程已退出。"""
        pid = 4242

        def __init__(self) -> None:
            self._returncode = None
            self._waits = 0

        def poll(self):
            return self._returncode

        def wait(self, timeout=None):
            self._waits += 1
            if self._waits == 1:
                self._returncode = 0
            return self._returncode

    boss_cli.os.killpg = lambda pgid, sig: killpg_records.append((pgid, sig))
    try:
        reaped = BossCliTool._terminate(_ReapedProc(), deadline=None)
    finally:
        boss_cli.os.killpg = real_killpg
    checked += _expect_value(
        (reaped, killpg_records),
        (True, [(4242, signal.SIGTERM)]),
        "已 reap 的直接子进程不再触发 SIGKILL 阶段的 killpg",
    )
    alive_proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                  start_new_session=True)
    killpg_records.clear()
    boss_cli.os.killpg = lambda pgid, sig: killpg_records.append((pgid, sig))
    try:
        alive_settled = BossCliTool._terminate(alive_proc, deadline=None)
    finally:
        boss_cli.os.killpg = real_killpg
        # killpg 被替身截获，真实进程组要手动收尾，避免残留替身子进程。
        try:
            os.killpg(alive_proc.pid, signal.SIGKILL)
        except OSError:
            pass
        alive_proc.wait(timeout=5)
    checked += _expect_value(
        (alive_settled, [call[1] for call in killpg_records]),
        (False, [signal.SIGTERM, signal.SIGKILL]),
        "存活子进程两阶段终止信号照常发出",
    )
    return checked


def _finish_output_budget_checks() -> int:
    output = _DeadlineOnlyOutput()
    started = time.monotonic()
    shared_deadline = started + boss_cli.TEARDOWN_TIMEOUT_SECONDS
    settled = BossCliTool._finish_output(output, shared_deadline)
    elapsed = time.monotonic() - started
    checked = _expect_value(settled, False, "收尾预算未确认")
    checked += _expect_value(output.aborted, 1, "收尾预算只中止一次")
    checked += _expect_value(len(output.deadlines), 2, "收尾预算包含中止前后两次等待")
    checked += _expect_value(
        all(deadline is not None and deadline <= shared_deadline + 1e-6
            for deadline in output.deadlines),
        True,
        "abort 宽限不得另起截止时间",
    )
    checked += _expect_value(
        elapsed <= boss_cli.TEARDOWN_TIMEOUT_SECONDS + 0.1,
        True,
        "abort 宽限不得突破共享收尾预算",
    )
    return checked


def _daemon_checks(probe: _Probe) -> int:
    tool = probe.tool()
    try:
        result = probe.call(tool, "daemon", timeout=10)
        cli_pid = _read_pid(probe.cli_pid_path)
        descendant_pid = _read_pid(probe.descendant_path)
        cli_alive = not _wait_pid_gone(cli_pid, 1.0)
        group_alive = not _wait_group_gone(cli_pid, 1.0)
        descendant_alive = not _wait_pid_gone(descendant_pid, 1.0)
        leaked = _boss_cli_threads()
    finally:
        cleaned = _cleanup_probe(probe)
    checked = _expect_value(
        (result.ok, result.error),
        (True, None),
        "后代持有管道不误报超时",
    )
    checked += _expect_value(
        (cli_alive, group_alive, descendant_alive, cleaned, leaked),
        (False, False, False, True, []),
        "后代持有管道后进程组与 I/O 线程均已收尾",
    )
    return checked


def _behavior_checks() -> int:
    with tempfile.TemporaryDirectory() as directory:
        probe = _Probe(directory)
        checked = 0
        checked += _argv_checks(probe)
        checked += _audit_checks(probe)
        checked += _child_env_checks(probe)
        checked += _cancel_checks(probe)
        checked += _process_stop_checks(probe)
        checked += _output_checks(probe)
        checked += _envelope_checks(probe)
        checked += _pause_checks(probe)
        checked += _redaction_checks(probe)
        checked += _v2_checks(probe)
        checked += _escape_checks(probe)
        checked += _terminate_guard_checks()
        checked += _finish_output_budget_checks()
        checked += _daemon_checks(probe)
    return checked


def check_boss_cli_call() -> tuple[int, int]:
    return _check_structures(), _behavior_checks()


def main() -> int:
    try:
        structures, behaviors = check_boss_cli_call()
    except ValueError as error:
        print(f"CLI 子进程边界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"CLI 子进程边界一致：{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
