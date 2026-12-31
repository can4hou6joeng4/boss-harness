"""Idempotent cleanup for host-owned tool bridges with bounded deadlines."""
from __future__ import annotations

import logging
import threading
import time
import weakref
from typing import Any


_LOG = logging.getLogger(__name__)
CLOSE_TIMEOUT_SECONDS = 2.0


class _CloseAttempt:
    __slots__ = ("reference", "done", "ok")

    def __init__(self, reference: weakref.ReferenceType | None) -> None:
        self.reference = reference
        self.done = threading.Event()
        self.ok = False


class BridgeLifecycle:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._closed: list[weakref.ReferenceType] = []
        self._active: list[_CloseAttempt] = []

    def close(self, bridge: Any, deadline: float | None = None) -> bool:
        """Run bridge cleanup in a worker thread within the shared deadline.

        A bridge is only recorded as closed after its closer returns normally.
        Concurrent or repeated callers wait on the in-flight completion event
        within their own deadline; a failed closer is not recorded, so a later
        call can make another bounded attempt.
        """
        if bridge is None:
            return True
        if deadline is None:
            deadline = time.monotonic() + CLOSE_TIMEOUT_SECONDS
        while True:
            attempt, owner = self._claim(bridge)
            if attempt is None:
                return True
            if owner and not self._launch(attempt, bridge):
                return False
            if not attempt.done.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not attempt.done.wait(remaining):
                    _LOG.warning("tool bridge cleanup timed out")
                    return False
            if attempt.ok:
                return True
            if owner:
                return False
            # The owner's closer failed; its record was not retained, so retry
            # within the remaining shared budget when invoked concurrently.

    def _claim(self, bridge: Any) -> tuple[_CloseAttempt | None, bool]:
        with self._lock:
            retained = []
            already_closed = False
            for reference in self._closed:
                current = reference()
                if current is None:
                    continue
                retained.append(reference)
                already_closed = already_closed or current is bridge
            self._closed = retained
            if already_closed:
                return None, False
            active_retained = []
            pending = None
            for attempt in self._active:
                current = attempt.reference() if attempt.reference is not None else None
                if current is None:
                    continue
                active_retained.append(attempt)
                if current is bridge and pending is None:
                    pending = attempt
            self._active = active_retained
            if pending is not None:
                return pending, False
            try:
                reference = weakref.ref(bridge)
            except TypeError:
                reference = None
            attempt = _CloseAttempt(reference)
            if reference is not None:
                self._active.append(attempt)
            return attempt, True

    def _launch(self, attempt: _CloseAttempt, bridge: Any) -> bool:
        def cleanup() -> None:
            ok = False
            try:
                closer = getattr(bridge, "close", None)
                if not callable(closer):
                    closer = getattr(bridge, "dispose", None)
                if callable(closer):
                    closer()
                ok = True
            except Exception as exc:
                # 只记录异常类型名：异常消息可能包含路径或凭据。
                _LOG.warning("tool bridge cleanup failed (%s)", type(exc).__name__)
            finally:
                self._finish_attempt(attempt, ok)

        worker = threading.Thread(target=cleanup, daemon=True, name="bridge-cleanup")
        try:
            worker.start()
        except Exception as exc:
            _LOG.warning("tool bridge cleanup failed (%s)", type(exc).__name__)
            self._finish_attempt(attempt, False)
            return False
        return True

    def _finish_attempt(self, attempt: _CloseAttempt, ok: bool) -> None:
        with self._lock:
            self._active = [item for item in self._active if item is not attempt]
            if ok and attempt.reference is not None:
                self._closed.append(attempt.reference)
            attempt.ok = ok
            attempt.done.set()
