"""Bidirectional JSON-RPC transport; services own authorization and state.

Only LF terminates a frame. stdout carries protocol frames, never target content
or diagnostics. Server requests are correlated independently of client requests.
"""
from __future__ import annotations

from concurrent.futures import Future
from dataclasses import dataclass
import errno
import json
import math
import sys
import threading
import time
import uuid
from typing import Any, Callable

from boss_harness.models.secret import redact_secrets

Handler = Callable[[dict[str, Any] | None], Any]
MAX_FRAME_BYTES = 8 * 1024 * 1024
MAX_JSON_DEPTH = 64
_MAX_TIMER_DELAY_SECONDS = threading.TIMEOUT_MAX

# OSError 的 str() 在带文件名时会拼出本机绝对路径；错误响应只保留可行动原因。
_OS_ERROR_REASONS = {
    code: reason for code, reason in (
        (getattr(errno, "ENOSPC", None), "磁盘空间不足"),
        (getattr(errno, "EDQUOT", None), "磁盘配额不足"),
        (getattr(errno, "EACCES", None), "本地文件权限不足"),
        (getattr(errno, "EPERM", None), "本地文件操作被系统拒绝"),
        (getattr(errno, "EROFS", None), "文件系统为只读"),
        (getattr(errno, "EMFILE", None), "进程打开的文件过多"),
        (getattr(errno, "ENFILE", None), "系统打开的文件过多"),
        (getattr(errno, "ENOTDIR", None), "路径中有一级不是目录"),
        (getattr(errno, "ENOENT", None), "本地文件或目录不存在"),
    ) if code is not None
}


def describe_failure(exc: Exception) -> str:
    """错误响应与 stderr 诊断共用的文本：带文件名的 OSError 不回显本机路径。"""
    if isinstance(exc, OSError) and exc.filename is not None:
        name = errno.errorcode.get(exc.errno) if exc.errno is not None else None
        reason = _OS_ERROR_REASONS.get(exc.errno, "本地文件操作失败")
        suffix = f"（{name}）" if name else ""
        return f"{reason}{suffix}，操作未完成。"
    return str(exc)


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
    if depth > MAX_JSON_DEPTH:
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


def _enable_surrogateescape_stdin() -> None:
    """让 stdin 固定按 UTF-8 + surrogateescape 解码，坏字节只影响单帧。

    协议帧按 UTF-8 编码；若 stdin 跟随 locale，多字节字符会被错误解码。
    默认文本流又使用 strict 错误策略，帧内非法 UTF-8 字节会让 ``readline`` 抛
    ``UnicodeDecodeError`` 并终止读取循环。surrogateescape 保留原始字节，
    随后逐帧用 ``encode("utf-8", "surrogateescape")`` 还原、再严格解码，
    非法 UTF-8 帧便降级为 ``-32700``；LF 是 ASCII，分帧不受影响。
    """
    reconfigure = getattr(sys.stdin, "reconfigure", None)
    if reconfigure is None:
        return
    try:
        reconfigure(encoding="utf-8", errors="surrogateescape")
    except (AttributeError, OSError, ValueError):
        # 被替换或已关闭的流可能不支持重配置；读取处仍会兜住解码失败。
        pass


def _decode_json_frame(raw: str) -> Any:
    try:
        value = json.loads(raw, object_pairs_hook=_unique_json_object,
                           parse_constant=_reject_json_constant,
                           parse_float=_finite_json_float)
        _validate_json_value(value)
        return value
    except (json.JSONDecodeError, ValueError, RecursionError):
        raise ValueError("无效的 JSON 帧") from None


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code, self.data = code, data


class FrameTooLargeError(ValueError):
    """Raised before writing any bytes; callers may send a bounded error once."""


class _ReadInterrupted(BaseException):
    """只用于让阻塞中的读取返回；继承 BaseException，途中的 `except Exception` 不会吞掉它。"""


class _RequestExpiry:
    """按真实期限分段等待的服务端请求计时器。

    threading.TIMEOUT_MAX 是锁与 Event 单次等待的平台上限（64 位约 292 年）。
    直接把它更大的期限交给 threading.Timer，会在计时线程内抛出 OverflowError，
    请求永远不会结算。这里每次只等待不超过上限的一段，触发后重新核对单调时钟
    的剩余时间；提前唤醒或时钟回拨时按剩余时间续排，取消会结束当前计时器并
    阻止后续续排。
    """

    def __init__(
        self,
        timeout: float,
        on_expire: Callable[[], None],
        *,
        clock: Callable[[], float] | None = None,
        timer_factory: Callable[[float, Callable[[], None]], Any] | None = None,
        max_delay: float = _MAX_TIMER_DELAY_SECONDS,
    ) -> None:
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                or not math.isfinite(timeout)):
            raise ValueError("客户端请求期限必须是有限秒数")
        if not math.isfinite(max_delay) or max_delay <= 0:
            raise ValueError("客户端请求计时器单次上限必须是正的有限秒数")
        self._deadline = (clock or time.monotonic)() + float(timeout)
        self._on_expire = on_expire
        self._clock = clock or time.monotonic
        self._timer_factory = timer_factory or threading.Timer
        self._max_delay = max_delay
        self._lock = threading.Lock()
        self._timer: Any = None
        self._started = False
        self._finished = False

    def _arm_locked(self) -> Any:
        remaining = self._deadline - self._clock()
        delay = min(max(0.0, remaining), self._max_delay)
        timer = self._timer_factory(delay, self._wake)
        timer.daemon = True
        self._timer = timer
        return timer

    def start(self) -> None:
        with self._lock:
            if self._started:
                raise RuntimeError("客户端请求计时器不能重复启动")
            self._started = True
            if self._finished:
                return
            timer = self._arm_locked()
        timer.start()

    def _wake(self) -> None:
        timer = None
        try:
            with self._lock:
                if self._finished:
                    return
                self._timer = None
                if self._deadline - self._clock() <= 0:
                    self._finished = True
                    timer = None
                else:
                    timer = self._arm_locked()
            if timer is not None:
                timer.start()
        except Exception:
            with self._lock:
                if self._finished:
                    return
                self._timer = None
                self._finished = True
            self._on_expire()
            return
        if timer is None:
            self._on_expire()

    def cancel(self) -> None:
        with self._lock:
            if self._finished:
                return
            self._finished = True
            timer = self._timer
            self._timer = None
        if timer is not None:
            timer.cancel()


@dataclass(frozen=True)
class ServerRequest:
    id: str
    future: Future


class JsonRpcServer:
    def __init__(self) -> None:
        self._methods: dict[str, Handler] = {}
        self._out = sys.stdout
        self._write_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: dict[str, tuple[Future, _RequestExpiry]] = {}
        self._closed = False
        self._stop_requested = False
        self._reading = False
        self._reader: int | None = None
        self.opt_out_notifications: frozenset[str] = frozenset()
        self.before_dispatch: Callable[[str], None] | None = None

    def register(self, method: str, handler: Handler) -> None:
        self._methods[method] = handler

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        if method in self.opt_out_notifications:
            return
        frame: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            frame["params"] = params
        self._write(frame)

    def request(self, method: str, params: dict[str, Any], *, timeout: float = 300) -> ServerRequest:
        request_id = "server-" + uuid.uuid4().hex
        future: Future = Future()

        def expire() -> None:
            self.cancel_request(request_id, TimeoutError("客户端请求已过期"))

        timer = _RequestExpiry(timeout, expire)
        with self._pending_lock:
            if self._closed:
                raise ConnectionError("连接已关闭")
            self._pending[request_id] = (future, timer)
        try:
            self._write({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        except Exception as exc:
            self.cancel_request(request_id, exc)
            raise
        try:
            timer.start()
        except Exception:
            # The request is already visible to the client, but an approval
            # without a working deadline must fail closed and leave no waiter.
            self.cancel_request(request_id, TimeoutError("客户端请求计时器未能启动"))
        return ServerRequest(request_id, future)

    def cancel_request(self, request_id: str, error: Exception | None = None) -> bool:
        with self._pending_lock:
            pending = self._pending.pop(request_id, None)
        if pending is None:
            return False
        future, timer = pending
        timer.cancel()
        if not future.done():
            future.set_exception(error or ConnectionError("请求已取消"))
        return True

    def close(self) -> None:
        with self._pending_lock:
            self._closed = True
            ids = tuple(self._pending)
        for request_id in ids:
            self.cancel_request(request_id, ConnectionError("客户端连接已断开"))

    def respond(self, request_id: Any, result: Any) -> None:
        self._write({"jsonrpc": "2.0", "id": request_id, "result": result})

    def respond_error(self, request_id: Any, code: int, message: str, data: Any = None) -> None:
        error: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        self._write({"jsonrpc": "2.0", "id": request_id, "error": error})

    def _respond_too_large(self, request_id: Any) -> None:
        message = "响应超过协议帧限制，请使用分页或结果分块读取"
        data = {"code": "RESPONSE_TOO_LARGE"}
        try:
            self.respond_error(request_id, -32010, message, data)
        except (FrameTooLargeError, UnicodeEncodeError):
            # An unusually long client ID can itself fill a frame; a string ID may
            # also carry a lone surrogate. No bytes have been sent, so the bounded
            # protocol error must omit that invalid ID.
            self.respond_error(None, -32010, message, data)

    def _respond_invalid(self, request_id: Any) -> None:
        message = "处理结果无法编码为有效的 JSON-RPC 响应"
        data = {"code": "RESPONSE_INVALID"}
        try:
            self.respond_error(request_id, -32603, message, data)
        except (FrameTooLargeError, UnicodeEncodeError):
            try:
                self.respond_error(None, -32603, message, data)
            except (FrameTooLargeError, UnicodeEncodeError):
                pass

    def _write(self, frame: dict[str, Any]) -> None:
        encoded = json.dumps(frame, ensure_ascii=False, allow_nan=False) + "\n"
        raw = encoded.encode("utf-8")
        if len(raw) > MAX_FRAME_BYTES:
            raise FrameTooLargeError("协议帧超过大小限制")
        with self._write_lock:
            if self._closed:
                raise ConnectionError("连接已关闭")
            # 协议帧固定按 UTF-8 写出：stdout 的文本编码跟随 locale /
            # PYTHONIOENCODING，非 UTF-8 时中文成功帧编码失败会零字节回包，
            # 协议错误帧更会让内核退出。字节流可用时绕过文本层，同时避免
            # 平台换行转换；注入的纯文本流（测试）仍走原路径。
            buffer = getattr(self._out, "buffer", None)
            if buffer is not None:
                buffer.write(raw)
                buffer.flush()
            else:
                self._out.write(encoded)
                self._out.flush()

    def _protocol_error(self, code: int, message: str) -> None:
        """固定中文协议错误帧：输出流无法编码时也不让异常终止读取循环。"""
        try:
            self.respond_error(None, code, message)
        except UnicodeEncodeError:
            pass

    def request_stop(self) -> None:
        """让读取循环像输入结束一样退出；可以在信号处理器里调用。

        不取锁。只打断阻塞中的读取，不打断正在执行的请求处理：处理中的请求照常
        完成并回包，循环在读取下一帧之前结束。异常只在读取线程自己调用时抛出，
        且最多一次——重复调用不会打断随后的关闭流程。其他线程调用只置位标记，
        循环在当前读取返回后结束。
        """
        first = not self._stop_requested
        self._stop_requested = True
        if first and self._reading and threading.get_ident() == self._reader:
            raise _ReadInterrupted()

    def serve_forever(self) -> None:
        _enable_surrogateescape_stdin()
        self._reader = threading.get_ident()
        try:
            while True:
                try:
                    try:
                        # 先标记再核对：停止请求要么在核对时已经可见，要么落在读取期间由异常带出。
                        self._reading = True
                        if self._stop_requested:
                            break
                        raw = sys.stdin.readline(MAX_FRAME_BYTES + 1)
                    finally:
                        # 可打断的范围只有读取本身：下面的错误回包与派发都不在其中。
                        self._reading = False
                except UnicodeDecodeError:
                    # 无法重配置的流仍可能在分帧前解码失败；此时缓冲状态不可信，
                    # 回一帧错误后有序停止，避免未捕获异常让进程整体崩溃。
                    self._protocol_error(-32700, "无效的 JSON 帧")
                    break
                if not raw:
                    break
                try:
                    encoded = raw.encode("utf-8", errors="surrogateescape")
                except UnicodeEncodeError:
                    self._protocol_error(-32700, "无效的 JSON 帧")
                    break
                if len(encoded) > MAX_FRAME_BYTES or not raw.endswith("\n"):
                    self._protocol_error(-32600, "协议帧过大或缺少 LF 终止符")
                    break
                try:
                    raw = encoded.decode("utf-8")
                except UnicodeDecodeError:
                    self._protocol_error(-32700, "无效的 JSON 帧")
                    continue
                if not raw.strip():
                    continue
                try:
                    message = _decode_json_frame(raw)
                except ValueError:
                    self._protocol_error(-32700, "无效的 JSON 帧")
                    continue
                self._dispatch(message)
        except _ReadInterrupted:
            # 只可能来自 request_stop：与输入结束同样处理。
            pass
        finally:
            self.close()

    def _receive_response(self, message: dict[str, Any]) -> None:
        request_id = message.get("id")
        if not isinstance(request_id, str) or ("result" in message) == ("error" in message):
            return
        with self._pending_lock:
            pending = self._pending.pop(request_id, None)
        if pending is None:
            return
        future, timer = pending
        timer.cancel()
        if future.done():
            return
        if "error" in message:
            future.set_exception(RpcError(-32001, "客户端未完成请求", message["error"]))
        else:
            future.set_result(message["result"])

    def _dispatch(self, message: Any) -> None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            self.respond_error(None, -32600, "无效的 JSON-RPC 请求")
            return
        if "method" not in message and "id" in message:
            self._receive_response(message)
            return
        method = message.get("method")
        has_id = "id" in message
        request_id = message.get("id")
        if not isinstance(method, str) or (has_id and type(request_id) not in (str, int)):
            self.respond_error(None, -32600, "请求 method 或 id 无效")
            return
        if message.get("params") is not None and not isinstance(message["params"], dict):
            if has_id:
                try:
                    self.respond_error(request_id, -32602, "params 必须是对象")
                except (FrameTooLargeError, UnicodeEncodeError):
                    # 请求 id 本身接近帧上限、或文本 id 带孤立代理项时，错误帧不能再带它；
                    # 回退无 id 的协议错误。_dispatch 位于 serve_forever 的捕获范围之外，
                    # 异常逃逸会让内核因一帧坏请求直接退出。
                    self.respond_error(None, -32602, "params 必须是对象")
            return
        handler = self._methods.get(method)
        try:
            if self.before_dispatch is not None:
                self.before_dispatch(method)
            if handler is None:
                raise RpcError(-32601, "未知方法")
            result = handler(message.get("params"))
        except Exception as exc:
            safe_message = redact_secrets(describe_failure(exc))
            try:
                # 诊断行与响应帧共用同一文本：异常消息可能带孤立代理项，终端编码
                # 失败也只能丢掉这一行诊断，不能让异常从 _dispatch 逃逸退出内核。
                print(f"[harness] {method}: {safe_message}", file=sys.stderr)
            except (UnicodeEncodeError, OSError, ValueError):
                pass
            if has_id:
                code = exc.code if isinstance(exc, RpcError) else (-32602 if isinstance(exc, ValueError) else -32603)
                try:
                    self.respond_error(request_id, code, safe_message, exc.data if isinstance(exc, RpcError) else None)
                except FrameTooLargeError:
                    self._respond_too_large(request_id)
                except (RecursionError, TypeError, UnicodeEncodeError, ValueError):
                    # 错误帧与其 data 同样来自处理函数：NaN/Infinity、不可序列化对象
                    # 或孤立代理项会让编码失败。与成功分支一致，降级为有界的
                    # RESPONSE_INVALID，绝不让内核因构造错误帧而退出。
                    self._respond_invalid(request_id)
            return
        if has_id:
            try:
                self.respond(request_id, result)
            except FrameTooLargeError:
                # Encoding failed before stdout was touched. Never rerun the
                # handler: it may already have performed a consequential action.
                self._respond_too_large(request_id)
            except (RecursionError, TypeError, UnicodeEncodeError, ValueError):
                # The handler has already run; return a bounded error without
                # retrying it when its result cannot be encoded as JSON.
                self._respond_invalid(request_id)
