"""跨进程启动恢复的稳定状态与反复崩溃保护。

启动恢复本身（把上次进程退出遗留的运行中回合结算为 `interrupted`）由
`SessionStore.recover()` 负责，本模块不改动那套收尾规则，只补充两件事：

- 有界的稳定标记：进程启动即写入 `dirty`，`close()` 成功收尾后改写为
  `clean`。下次启动读到 `dirty` 且本次启动离上次启动很近时判为「启动后很快
  再次退出」，即不稳定；用于崩溃—续跑循环保护。标记文件覆盖写，天然陈旧，
  会话完成 / 删除 / 归档不依赖它（那些会话由 `recover()` 写死终态，自然不再
  进入候选）。
- 有界的每次启动决策环：记录用户对每个候选做出的确认 / 拒绝结果（只含会话
  标识、固定码与时间），重启后仍可核对；不记录消息正文、工具参数或路径。

本模块只提供纯状态读写与判定，不做任何自动续跑：清单只呈现候选，续接仍由
调用方经既有 `turn/continue` 逐次显式发起。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import tempfile
import time
from typing import Any

from boss_harness.private_files import open_private_file

RECOVERY_STATE_FILE = "recovery-state.json"
DECISIONS_FILE = "recovery-decisions.json"
STATE_VERSION = 1
# 与设置、事件游标同量级的有界读取上限；状态文件只承载少量标量与有界数组。
_MAX_STATE_BYTES = 16 * 1024
# 反复崩溃判定窗口：上次进程退出标记仍为 dirty，且本次启动离上次启动不足该秒数，
# 视为「启动后很快再次退出」。只影响是否给出自动续跑建议，不阻断显式确认。
UNSTABLE_WINDOW_SECONDS = 120.0
# 决策环与候选清单的有界上限，超出按最近保留，避免状态目录无限增长。
MAX_RECOVERY_DECISIONS = 64
MAX_RECOVERY_CANDIDATES = 50
_STATE_KEYS = {"version", "bootId", "lastBootAt", "lastCleanExitAt", "lastExit"}
_DECISION_KEYS = {"bootId", "threadId", "sourceTurnId", "decision", "reasonCode", "decidedAt"}


def _read_object(path: Path) -> dict | None:
    """有界读取一个私有 JSON 对象；缺失、损坏、非对象或超限一律按不可读处理。"""
    try:
        descriptor = open_private_file(path, os.O_RDONLY)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return None
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return None
        chunks: list[bytes] = []
        remaining = _MAX_STATE_BYTES + 1
        with os.fdopen(os.dup(descriptor), "rb") as handle:
            while remaining > 0:
                chunk = handle.read(min(remaining, 8 * 1024))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
        if remaining == 0:
            return None
        value = json.loads(b"".join(chunks).decode("utf-8"))
    except (OSError, UnicodeError, ValueError, RecursionError):
        return None
    finally:
        os.close(descriptor)
    return value if isinstance(value, dict) else None


def _write_atomic(path: Path, payload: dict) -> None:
    """有界地原子覆盖写状态文件；写失败向上抛出，由调用方决定是否容忍。"""
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False,
                         separators=(",", ":")).encode("utf-8")
    if len(encoded) > _MAX_STATE_BYTES:
        raise ValueError("启动恢复状态超过大小上限")
    directory = path.parent
    directory.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def load_recovery_state(state_dir: Path) -> dict[str, Any]:
    """读取稳定标记文件；损坏或字段非法时回退为「无历史」，绝不阻断启动。"""
    stored = _read_object(state_dir / RECOVERY_STATE_FILE)
    if stored is None or set(stored) - _STATE_KEYS or stored.get("version") != STATE_VERSION:
        return {}
    clean: dict[str, Any] = {"version": STATE_VERSION}
    boot_id = stored.get("bootId")
    if isinstance(boot_id, str) and 1 <= len(boot_id) <= 64:
        clean["bootId"] = boot_id
    for key in ("lastBootAt", "lastCleanExitAt"):
        number = _finite_number(stored.get(key))
        if number is not None:
            clean[key] = number
    last_exit = stored.get("lastExit")
    if last_exit in {"dirty", "clean"}:
        clean["lastExit"] = last_exit
    return clean


def begin_boot(state_dir: Path, *, boot_id: str, now: float | None = None) -> dict[str, Any]:
    """启动恢复开始时登记本次启动为 dirty，并返回上次进程的稳定状态。

    返回的 `previousUnstableExit` 表示上一个进程未干净收尾；`unstableRestart`
    在其基础上再要求本次启动离上次启动不足窗口。本次启动自身先记为 dirty，
    使紧接着的再次退出可被下一次启动识别。
    """
    previous = load_recovery_state(state_dir)
    started_at = time.time() if now is None else now
    previous_boot = _finite_number(previous.get("lastBootAt"))
    previous_unstable_exit = previous.get("lastExit") == "dirty"
    quick_restart = (previous_unstable_exit and previous_boot is not None
                     and 0.0 <= started_at - previous_boot < UNSTABLE_WINDOW_SECONDS)
    payload: dict[str, Any] = {"version": STATE_VERSION, "bootId": boot_id,
                               "lastBootAt": started_at, "lastExit": "dirty"}
    last_clean = _finite_number(previous.get("lastCleanExitAt"))
    if last_clean is not None:
        payload["lastCleanExitAt"] = last_clean
    _write_atomic(state_dir / RECOVERY_STATE_FILE, payload)
    return {"previousUnstableExit": previous_unstable_exit,
            "unstableRestart": quick_restart,
            "lastCleanExitAt": last_clean}


def mark_clean_exit(state_dir: Path, *, now: float | None = None) -> None:
    """`close()` 成功收尾后改写为干净退出；失败由调用方吞掉，不影响关闭。"""
    finished_at = time.time() if now is None else now
    previous = load_recovery_state(state_dir)
    payload: dict[str, Any] = {"version": STATE_VERSION, "lastBootAt": finished_at,
                               "lastCleanExitAt": finished_at, "lastExit": "clean"}
    boot_id = previous.get("bootId")
    if isinstance(boot_id, str) and 1 <= len(boot_id) <= 64:
        payload["bootId"] = boot_id
    _write_atomic(state_dir / RECOVERY_STATE_FILE, payload)


def record_decision(state_dir: Path, decision: dict[str, Any], *,
                    boot_id: str, decided_at: float) -> list[dict[str, Any]]:
    """追加一条有界的恢复决策审计；只保留标识、固定码与时间，返回裁剪后的环。"""
    thread_id = decision.get("threadId")
    source_turn_id = decision.get("sourceTurnId")
    outcome = decision.get("decision")
    reason_code = decision.get("reasonCode")
    if (not isinstance(thread_id, str) or not thread_id
            or not isinstance(source_turn_id, str) or not source_turn_id
            or outcome not in {"continued", "rejected"}
            or (reason_code is not None and not isinstance(reason_code, str))):
        raise ValueError("恢复决策记录字段无效")
    stored = _read_object(state_dir / DECISIONS_FILE)
    entries = stored.get("decisions") if isinstance(stored, dict) else None
    ring: list[dict[str, Any]] = [item for item in entries if isinstance(item, dict)] \
        if isinstance(entries, list) else []
    entry: dict[str, Any] = {"bootId": boot_id, "threadId": thread_id,
                             "sourceTurnId": source_turn_id, "decision": outcome,
                             "decidedAt": decided_at}
    if isinstance(reason_code, str) and reason_code:
        entry["reasonCode"] = reason_code
    ring.append(entry)
    ring = ring[-MAX_RECOVERY_DECISIONS:]
    _write_atomic(state_dir / DECISIONS_FILE, {"version": STATE_VERSION, "decisions": ring})
    return ring


def read_decisions(state_dir: Path) -> list[dict[str, Any]]:
    """读取有界的恢复决策环；损坏或字段非法时返回空列表。"""
    stored = _read_object(state_dir / DECISIONS_FILE)
    entries = stored.get("decisions") if isinstance(stored, dict) else None
    if not isinstance(entries, list):
        return []
    clean: list[dict[str, Any]] = []
    for item in entries:
        if (isinstance(item, dict) and set(item) <= _DECISION_KEYS
                and item.get("decision") in {"continued", "rejected"}):
            clean.append(dict(item))
    return clean[-MAX_RECOVERY_DECISIONS:]
