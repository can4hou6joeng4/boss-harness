"""Bounded raw-byte capture while concurrently feeding a subprocess stdin."""
from __future__ import annotations

import errno
import os
import select
import subprocess
import threading
import time
from typing import BinaryIO


class BoundedProcessOutput:
    CHUNK_BYTES = 64 * 1024
    #: 可中断等待管道的轮询间隔：放弃收尾时读取/写入线程可在短窗口内退出。
    POLL_SECONDS = 0.05
    #: 写入与溢出排空的独立放弃期限：调用方不额外 abort 也能让守护线程退出。
    TEARDOWN_TIMEOUT_SECONDS = 1.0

    def __init__(self, process: subprocess.Popen, stdin: str | None, limit: int) -> None:
        self.stdout = bytearray()
        self.stderr = bytearray()
        self.overflow = threading.Event()
        self.done = threading.Event()
        self.failed = False
        self._limit = limit
        self._bytes = 0
        self._lock = threading.Lock()
        self._remaining = 2 + (stdin is not None)
        self._stop = threading.Event()
        self._abandoned = False
        self._threads = [
            threading.Thread(target=self._run, args=(self._read, process.stdout, self.stdout),
                             daemon=True, name="boss-cli-stdout"),
            threading.Thread(target=self._run, args=(self._read, process.stderr, self.stderr),
                             daemon=True, name="boss-cli-stderr"),
        ]
        if stdin is not None:
            self._threads.append(threading.Thread(target=self._run,
                args=(self._write, process.stdin, stdin), daemon=True, name="boss-cli-stdin"))
        self._pipes = [process.stdout, process.stderr] + ([process.stdin] if stdin is not None else [])

    def start(self) -> None:
        for thread in self._threads:
            thread.start()

    def _run(self, operation, *args) -> None:
        try:
            operation(*args)
        except Exception:
            with self._lock:
                self.failed = True
        finally:
            with self._lock:
                self._remaining -= 1
                if self._remaining == 0:
                    self.done.set()

    def _record(self, chunk: bytes, destination: bytearray) -> bool:
        with self._lock:
            if self.overflow.is_set():
                return False
            if self._bytes + len(chunk) > self._limit:
                self.overflow.set()
                return False
            self._bytes += len(chunk)
            destination.extend(chunk)
        return True

    @staticmethod
    def _descriptor(stream: BinaryIO) -> int | None:
        """POSIX 真实管道可切换为非阻塞并按 `select.poll` 轮询；内存流和非 POSIX 回退阻塞访问。"""
        if os.name != "posix":
            return None
        try:
            descriptor = stream.fileno()
        except (AttributeError, OSError, ValueError):
            return None
        return descriptor if isinstance(descriptor, int) else None

    def _read(self, stream: BinaryIO, destination: bytearray) -> None:
        try:
            descriptor = self._descriptor(stream)
            if descriptor is None:
                reader = getattr(stream, "read1", None)
                if not callable(reader):
                    reader = stream.read
                while not self._stop.is_set() and not self.overflow.is_set():
                    chunk = reader(self.CHUNK_BYTES)
                    if not chunk:
                        return
                    if self._stop.is_set():
                        self._abandoned = True
                        return
                    if not self._record(chunk, destination):
                        return
                if self._stop.is_set():
                    self._abandoned = True
                return
            os.set_blocking(descriptor, False)
            poller = select.poll()
            poller.register(descriptor, select.POLLIN)
            drain_deadline: float | None = None
            while not self._stop.is_set():
                if self.overflow.is_set() and drain_deadline is None:
                    # 其他流已触发共享上限：继续排空到 EOF 以确认管道收尾，
                    # 不再保存字节；放弃排空同样有独立期限，到期即退出。
                    drain_deadline = time.monotonic() + self.TEARDOWN_TIMEOUT_SECONDS
                timeout = self.POLL_SECONDS
                if drain_deadline is not None:
                    remaining = drain_deadline - time.monotonic()
                    if remaining <= 0:
                        self._abandoned = True
                        self._stop.set()
                        return
                    timeout = min(timeout, remaining)
                if not poller.poll(max(1, int(timeout * 1000))):
                    continue
                try:
                    chunk = os.read(descriptor, self.CHUNK_BYTES)
                except BlockingIOError:
                    continue
                except OSError as error:
                    if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                        continue
                    raise
                if not chunk:
                    return
                if self.overflow.is_set():
                    continue
                if not self._record(chunk, destination):
                    continue
            self._abandoned = True
        finally:
            stream.close()

    def _write(self, stream: BinaryIO, text: str) -> None:
        try:
            payload = text.encode("utf-8")
            descriptor = self._descriptor(stream)
            try:
                if descriptor is None:
                    try:
                        stream.write(payload)
                        stream.flush()
                    except BrokenPipeError:
                        # communicate() also accepts a child closing stdin early.
                        pass
                    return
                os.set_blocking(descriptor, False)
                poller = select.poll()
                poller.register(descriptor, select.POLLOUT)
                offset = 0
                write_deadline = time.monotonic() + self.TEARDOWN_TIMEOUT_SECONDS
                while offset < len(payload) and not self._stop.is_set():
                    remaining = write_deadline - time.monotonic()
                    if remaining <= 0:
                        self._stop.set()
                        self._abandoned = True
                        break
                    timeout = min(self.POLL_SECONDS, remaining)
                    if not poller.poll(max(1, int(timeout * 1000))):
                        continue
                    try:
                        written = os.write(descriptor, payload[offset:offset + self.CHUNK_BYTES])
                    except BlockingIOError:
                        continue
                    except OSError as error:
                        if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                            continue
                        raise
                    if written <= 0:
                        raise BrokenPipeError(errno.EPIPE, "stdin pipe closed")
                    offset += written
                if offset < len(payload):
                    self._stop.set()
                    self._abandoned = True
                else:
                    stream.flush()
            except BrokenPipeError:
                # communicate() also accepts a child closing stdin early.
                pass
        finally:
            try:
                stream.close()
            except BrokenPipeError:
                pass

    def join(self, timeout: float = 1.0, *, deadline: float | None = None) -> bool:
        """等待 I/O 线程收尾，返回是否全部停止。

        所有线程共享同一条单调截止时间，避免多个阻塞流把等待预算线性放大。
        后代进程可能继承并持有管道，线程会一直等待 EOF；这里只做有界等待，
        若预算耗尽或线程仍存活，同时置 `_stop` 要求可中断线程退出，避免守护
        线程跨关闭流程存活。POSIX 管道可在轮询窗口内响应 `abort()`/`_stop`；
        非 POSIX 阻塞访问的放弃语义仍取决于管道是否关闭。
        """
        if deadline is None:
            deadline = time.monotonic() + max(0.0, timeout)
        for thread in self._threads:
            if thread.ident is not None:
                thread.join(max(0.0, deadline - time.monotonic()))
        stopped = not self.alive()
        if not stopped or not self.settled():
            self._stop.set()
        return stopped

    def settled(self) -> bool:
        """线程已全部停止，且没有因为放弃等待管道 EOF 而中断读取。"""
        return not self.alive() and not self._abandoned

    def abort(self) -> None:
        """要求可中断的 POSIX 管道线程停止等待，不再把结果当作完整输出。"""
        self._abandoned = True
        self._stop.set()

    def alive(self) -> bool:
        """是否仍有已启动且未退出的 I/O 线程。"""
        return any(thread.ident is not None and thread.is_alive() for thread in self._threads)

    def close_unstarted(self) -> None:
        for thread, stream in zip(self._threads, self._pipes):
            if thread.ident is None:
                stream.close()
