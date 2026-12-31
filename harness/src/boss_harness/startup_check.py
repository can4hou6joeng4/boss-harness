"""本地启动配置自检；只输出固定诊断，不运行模型或业务工具。"""
from __future__ import annotations

import errno
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
import importlib.util
import ipaddress
import os
import shutil
import sys
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from boss_harness import __version__
from boss_harness.application import approval_timeout_from_environment, steering_mode_from_environment
from boss_harness.compaction import CompactionPolicy, PrecompactionPolicy
from boss_harness.models import ModelConfig, resolve_config
from boss_harness.models.capabilities import REASONING_EFFORTS, ModelCatalog
from boss_harness.models.config_errors import ModelConfigError
from boss_harness.models.retry import retry_settings_from_environment
from boss_harness.private_files import check_private_directory
from boss_harness.protocol import PROTOCOL_VERSION
from boss_harness.resources import AttachmentStore
from boss_harness.turn_limits import model_request_limit_from_environment
from boss_harness.tools.boss_cli import BINARY_ENV, binary_available, resolve_binary, resolve_browser_source_override


def _check(name: str, status: str, code: str, message: str, hint: str) -> dict[str, str]:
    return {"name": name, "status": status, "code": code, "message": message, "hint": hint}


_UNCONFIGURED_HINT = "配置 provider 及对应凭据；核对桌面默认线路时使用 --check --provider openai。"
# 自动回退 none 时，其他已配置线路仍可显式选用：只在同一套解析（含命令行 --model）能读通
# OpenAI 线路、且 openai 包可发现时点名它；读取失败或配置损坏保持通用提示，缺包时改为
# 安装提示——不把自检自己会判定为不可用的线路写成可用。
_OPENAI_AVAILABLE_HINT = (
    "本机已配置 OpenAI 线路；需要模型时用 --provider openai（桌面用 BOSS_HARNESS_PROVIDER=openai）启动，"
    "核对这条线路使用 --check --provider openai。"
)
_OPENAI_SDK_MISSING_HINT = (
    "本机已配置 OpenAI 线路，但缺少内核运行依赖 openai；按安装步骤安装内核依赖后，"
    "用 --provider openai（桌面用 BOSS_HARNESS_PROVIDER=openai）启动。"
)


def _unconfigured_hint(requested_model: str | None) -> str:
    """解释自动回退：能按正常启动的模型覆盖解析出 OpenAI 线路时，点名该线路与启动方式。"""
    try:
        resolve_config(provider="openai", model_override=requested_model)
    except Exception:
        # 与 `_model_check` 的配置解析一致：tomllib 的 RecursionError 等普通异常同样退回
        # 通用提示，不让自检打印回溯。中断与退出（BaseException）不在此列。
        return _UNCONFIGURED_HINT
    if not _module_available("openai"):
        return _OPENAI_SDK_MISSING_HINT
    return _OPENAI_AVAILABLE_HINT


def _module_available(name: str) -> bool:
    """只发现模块，不导入 SDK；元数据异常同样按不可用处理。"""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


_LOOPBACK_HOSTS = frozenset({"localhost", "::1"})


def _is_loopback_host(host: str) -> bool:
    """按 IP 字面量判断回环；``127.`` 开头的域名并不指向本机。"""
    normalized = host.rstrip(".").lower()
    if normalized in _LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        pass
    # inet_aton 的缩写与前导零形式（``127.1``、``127.000.000.001``）不是合法
    # IP 字面量，但首段固定为 127 时无论按几段解释都落在 127.0.0.0/8。
    # 段长上限避免把超长十进制串交给 int()，其解析上限随 Python 版本变化。
    parts = normalized.split(".")
    if 2 <= len(parts) <= 4 and parts[0] == "127":
        return all(part.isascii() and part.isdigit() and len(part) <= 3 and int(part) <= 255
                   for part in parts[1:])
    return False


def _insecure_base_url(base_url: str | None) -> bool:
    """显式 http 且非本机回环的端点会在明文链路发送凭据；无 scheme 交给 SDK 判断。"""
    if base_url is None:
        return False
    try:
        parsed = urlparse(base_url.strip())
        if parsed.scheme.lower() != "http":
            return False
        host = (parsed.hostname or "").rstrip(".").lower()
    except ValueError:
        # 畸形的 IPv6 字面量等解析失败时不猜测，交给 SDK 在真正建连时报错。
        return False
    return not _is_loopback_host(host)


def _directories_overlap(left: Path, right: Path) -> bool:
    """按解析后的路径判断两目录是否相同或互相包含；只读路径，不访问文件内容。"""
    left = left.resolve()
    right = right.resolve()
    return left == right or left in right.parents or right in left.parents


def _model_check(load_config: Callable[[], ModelConfig], requested_provider: str,
                 requested_model: str | None = None) -> dict[str, str]:
    try:
        config = load_config()
    except ModelConfigError as exc:
        return _check("model", "error", exc.code, exc.message, exc.hint)
    except ImportError:
        # 缺依赖与配置解析失败的处理方式不同；静态文案不回显模块名或异常原文。
        return _check(
            "model", "error", "MODEL_RUNTIME_DEPENDENCY_MISSING", "读取模型配置时缺少内核运行依赖。",
            "按安装步骤安装内核依赖：uv pip install --python .venv/bin/python -e ./harness；安装后重新自检。",
        )
    except Exception:
        # 配置异常可能带有文件名、环境值或原始 TOML，不输出异常文本。
        return _check(
            "model", "error", "MODEL_CONFIG_INVALID", "模型配置无法解析。",
            "核对 provider、显式模型配置及本地 Codex 配置；完整配置方式见使用指南。",
        )
    if config.max_tokens <= 0:
        return _check(
            "model", "error", "MODEL_MAX_TOKENS_INVALID", "模型输出上限必须是正整数。",
            "将 BOSS_HARNESS_MAX_TOKENS 设为正整数，或取消设置以使用默认值。",
        )
    if config.provider == "none":
        if requested_provider.strip().lower() == "none":
            return _check(
                "model", "warning", "MODEL_DISABLED", "已显式禁用模型调用。",
                "本进程不使用任何模型线路，其他已配置线路与摘要线路同样不可用；需要模型回合时改用具体 provider 启动。"
                "none 不会禁止招聘 CLI 或平台网络。",
            )
        return _check(
            "model", "warning", "MODEL_NOT_CONFIGURED", "未配置默认模型线路，自动回退为 none。",
            _unconfigured_hint(requested_model),
        )
    has_credential = bool(config.api_key) if config.provider == "openai" else any(
        (os.environ.get(name) or "").strip() for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
    )
    if not config.model or not has_credential:
        if config.provider == "anthropic":
            return _check(
                "model", "error", "MODEL_CONFIG_INCOMPLETE", "模型配置缺少必需字段。",
                "设置非空模型 id，并配置 ANTHROPIC_API_KEY 或 ANTHROPIC_AUTH_TOKEN。",
            )
        return _check(
            "model", "error", "MODEL_CONFIG_INCOMPLETE", "模型配置缺少必需字段。",
            "配置非空模型与对应 provider 的凭据；OpenAI 线路还需显式端点或有效 Codex profile。",
        )
    # 配置可解析不代表进程能构造 provider：模型 SDK 是内核依赖，缺失时启动会直接失败。
    if not _module_available(config.provider):
        if config.provider == "anthropic":
            return _check(
                "model", "error", "MODEL_SDK_UNAVAILABLE", "缺少内核运行依赖 anthropic。",
                "按安装步骤安装内核依赖：uv pip install --python .venv/bin/python -e ./harness。",
            )
        return _check(
            "model", "error", "MODEL_SDK_UNAVAILABLE", "缺少内核运行依赖 openai。",
            "按安装步骤安装内核依赖：uv pip install --python .venv/bin/python -e ./harness。",
        )
    # SDK 缺失是错误，优先报告；只有其余条件都通过时才提示明文端点风险。
    if _insecure_base_url(config.base_url):
        return _check(
            "model", "warning", "MODEL_ENDPOINT_INSECURE", "模型端点未使用 HTTPS，凭据可能以明文传输。",
            "改用 https 端点；本机回环地址不在警告范围，自检也不会验证网关链路。",
        )
    # 推理强度会在每次模型请求中原样交给 SDK：拼错的值不阻止启动，但首个请求就会失败。
    if config.effort and config.effort not in REASONING_EFFORTS:
        return _check(
            "model", "warning", "MODEL_EFFORT_UNSUPPORTED", "模型推理强度取值不在内核支持范围。",
            "将 BOSS_HARNESS_EFFORT 设为 none、minimal、low、medium、high、xhigh 或 max，"
            "或取消设置；无效值不会阻止启动，但模型请求可能失败。",
        )
    # 容量配置可为模型声明支持档位；配置级强度不经过会话校验，这里按声明再核对一次。
    # 声明无效时由运行参数检查报告，这里不抢先给出另一种结论。
    if config.effort:
        try:
            declared = ModelCatalog.from_environment().resolve(config.provider, config.model)
        except Exception:
            declared = None
        if declared is not None and declared.reasoning_efforts and config.effort not in declared.reasoning_efforts:
            return _check(
                "model", "warning", "MODEL_EFFORT_UNSUPPORTED", "模型推理强度与容量声明不符。",
                "核对 BOSS_HARNESS_MODEL_LIMITS 中该模型的 reasoningEfforts 与 BOSS_HARNESS_EFFORT；"
                "不会阻止启动，但模型请求可能失败。",
            )
    # 思考模式只对 Anthropic 线路生效，其他取值当前被静默忽略；OpenAI 线路与该开关无关。
    if (config.provider == "anthropic"
            and (os.environ.get("BOSS_HARNESS_THINKING") or "").strip() not in ("", "summarized")):
        return _check(
            "model", "warning", "MODEL_THINKING_IGNORED", "模型思考模式取值不会被识别，已按未设置处理。",
            "当前仅支持 BOSS_HARNESS_THINKING=summarized（Anthropic 线路）；其他取值会被忽略，或取消设置。",
        )
    return _check(
        "model", "ok", "MODEL_CONFIG_VALID", "本地模型配置解析通过。",
        "未构造模型客户端或发起请求，仍需另行核对网络与认证。",
    )


def _git_root(start: Path) -> Path | None:
    """向上查找 git 工作区根；`.git` 可能是目录（普通仓库）或文件（worktree）。"""
    current = start
    while True:
        try:
            if (current / ".git").exists():
                return current
        except OSError:
            return None
        parent = current.parent
        if parent == current:
            return None
        current = parent


def _cli_check(state_dir: Path) -> dict[str, str]:
    choice = resolve_binary()
    try:
        available = binary_available(choice.path)
    except (OSError, ValueError):
        available = False
    if not available:
        return _check(
            "bossCli", "warning", "BOSS_CLI_UNAVAILABLE", "未发现可用的业务 CLI 可执行文件。",
            "安装 boss-agent-cli，核对 BOSS_CLI_BIN、并排虚拟环境或 PATH；同时检查文件执行权限。",
        )
    # 显式配置未被采用时启动仍会回退其他来源；只说明事实，不输出实际路径。
    if (os.environ.get(BINARY_ENV) or "").strip() and choice.source != "env":
        return _check(
            "bossCli", "warning", "BOSS_CLI_BIN_IGNORED", "显式指定的业务 CLI 不可执行，已改用其他来源。",
            "核对 BOSS_CLI_BIN 的路径与执行权限，或取消设置；自检不输出实际路径。",
        )
    # 上游登录状态与本项目会话分开配置；重叠时只警告，启动与工具调用本身不受影响。
    data_dir = (os.environ.get("BOSS_CLI_DATA_DIR") or "").strip()
    if data_dir:
        try:
            overlap = _directories_overlap(Path(data_dir), state_dir)
        except (OSError, RuntimeError):
            overlap = False
        if overlap:
            return _check(
                "bossCli", "warning", "BOSS_CLI_DATA_DIR_OVERLAP", "业务 CLI 数据目录与内核状态目录重叠。",
                "将 BOSS_CLI_DATA_DIR 与 --state-dir / BOSS_HARNESS_DIR 分开配置；"
                "上游登录与平台状态不要与内核会话共用目录。",
            )
        # 上游登录态与平台缓存不应位于可被提交的仓库；~ 交由上游解释，内核不猜测其展开结果。
        # 与状态目录一致：从目标目录自身向上查找，工作目录位置不改变结论。
        if not data_dir.startswith("~"):
            try:
                inside = _git_root(Path(data_dir).resolve()) is not None
            except (OSError, RuntimeError):
                inside = False
            if inside:
                return _check(
                    "bossCli", "warning", "BOSS_CLI_DATA_DIR_IN_REPO", "业务 CLI 数据目录位于 Git 仓库内。",
                    "将 BOSS_CLI_DATA_DIR 移到仓库外；登录态、Cookie 与平台缓存不应进入可能被提交的目录。",
                )
    return _check(
        "bossCli", "ok", "BOSS_CLI_FOUND", "已发现业务 CLI 可执行文件。",
        "只检查文件与执行权限，未运行 CLI、查询版本或核对平台登录。",
    )


def _browser_check() -> dict[str, str]:
    try:
        resolve_browser_source_override()
    except ValueError:
        return _check(
            "browserSource", "error", "BROWSER_SOURCE_INVALID", "浏览器来源配置无效。",
            "将 BOSS_HARNESS_BROWSER_SOURCE 设为 inherit、auto、existing-browser、stored-cookie、httpx-only，或取消设置；"
            "inherit 表示不覆盖上游配置。",
        )
    return _check(
        "browserSource", "ok", "BROWSER_SOURCE_VALID", "本地浏览器来源选项校验通过。",
        "未读取浏览器或 Cookie，也未核对上游 CLI 对该选项的支持。",
    )


# 低于此值只在自检里告警：会话日志、索引与附件写入可能在中途失败，但不阻止启动。
STATE_FREE_SPACE_WARN_BYTES = 512 * 1024 * 1024


def _free_space(path: Path) -> int | None:
    """状态目录可能尚未创建；读取最近存在祖先所在文件系统的剩余空间。"""
    current = path
    while True:
        try:
            if current.exists():
                return shutil.disk_usage(current).free
        except OSError:
            return None
        parent = current.parent
        if parent == current:
            return None
        current = parent


def _state_directory_owned(state_dir: Path) -> bool:
    """只读探测已有占用锁是否被另一进程持有；不创建或修改锁文件。"""
    if fcntl is None:
        return False
    lock = state_dir / ".owner.lock"
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(lock, flags)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        except OSError as exc:
            return exc.errno in (errno.EWOULDBLOCK, errno.EAGAIN)
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        return False
    finally:
        os.close(descriptor)


def _repair_interrupted(state_dir: Path) -> bool:
    """扫描 repairs/*：只有 intent 而缺 manifest 表示上次索引修复在移动途中中断。"""
    repairs = state_dir / "repairs"
    try:
        with os.scandir(repairs) as entries:
            for entry in entries:
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                    directory = Path(entry.path)
                    if ((directory / "intent.json").exists()
                            and not (directory / "manifest.json").exists()):
                        return True
                except OSError:
                    continue
    except OSError:
        return False
    return False


def _state_check(state_dir: Path) -> dict[str, str]:
    try:
        # 与 StateDirectoryOwner 一样先按 cwd 解析；环境变量中的 ~ 不由内核展开。
        check_private_directory(state_dir.resolve())
    except NotADirectoryError:
        return _check(
            "stateDirectory", "error", "STATE_DIRECTORY_NOT_DIRECTORY", "状态路径或其父级不是目录。",
            "核对 --state-dir、BOSS_HARNESS_DIR 及旧变量 BOSS_CLI_HARNESS_DIR；保留已有文件，选择独立目录。",
        )
    except PermissionError:
        return _check(
            "stateDirectory", "error", "STATE_DIRECTORY_ACCESS_DENIED", "状态目录或已有父目录的访问权限不足。",
            "已有状态目录需可读、可写、可进入；缺失路径的已有父目录需可写、可进入。核对权限后重新连接。",
        )
    except OSError as exc:
        if exc.errno == errno.ENOTSUP:
            return _check(
                "stateDirectory", "error", "STATE_DIRECTORY_UNSUPPORTED", "当前系统无法执行内核要求的私有状态目录保护。",
                "当前私有状态机制要求受支持的 macOS 或 Linux 及相应文件与 ACL 能力；核对系统和解释器。",
            )
        return _check(
            "stateDirectory", "error", "STATE_DIRECTORY_UNAVAILABLE", "无法核对状态目录的本地条件。",
            "核对状态路径、文件系统与访问权限；自检不会创建目录或修改权限。",
        )
    except (ValueError, RuntimeError):
        return _check(
            "stateDirectory", "error", "STATE_DIRECTORY_INVALID", "状态路径或目录安全条件不符合内核要求。",
            "使用当前用户拥有的独立目录，避免根目录及允许他人修改的父目录或 ACL；不要放宽权限。",
        )
    if _state_directory_owned(state_dir.resolve()):
        return _check(
            "stateDirectory", "error", "STATE_DIRECTORY_OWNED", "状态目录正被另一内核进程占用。",
            "关闭占用该状态目录的其他内核或桌面实例后重新连接；自检未修改锁文件或状态目录。",
        )
    if _repair_interrupted(state_dir.resolve()):
        return _check(
            "stateDirectory", "error", "STATE_REPAIR_INTERRUPTED",
            "检测到中断的索引修复残留，备份目录缺少完成清单。",
            "在状态目录的 repairs 目录中查找 intent.json，按待移动名单从对应备份目录人工恢复数据库文件后重新连接。",
        )
    # 会话、工具结果与附件不应位于可被提交的仓库；先于其他警告报告，路径不输出。
    # 从目标目录自身向上查找仓库：工作目录在哪里不影响结论，指向别的仓库同样能发现。
    try:
        inside = _git_root(state_dir.resolve()) is not None
    except (OSError, RuntimeError):
        inside = False
    if inside:
        return _check(
            "stateDirectory", "warning", "STATE_DIRECTORY_IN_REPO", "状态目录位于 Git 仓库内。",
            "将 --state-dir 或 BOSS_HARNESS_DIR 移到仓库外；会话记录、工具结果与附件不应进入可能被提交的目录。",
        )
    # 内核不展开 ~：只看实际使用的路径，来自 --state-dir 或环境变量都提示；
    # 显式 --state-dir 指向别处时，残留的环境变量不误报。
    if str(state_dir).strip().startswith("~"):
        return _check(
            "stateDirectory", "warning", "STATE_DIRECTORY_TILDE",
            "状态目录路径开头的 ~ 不会展开，已按字面路径解析。",
            "将 --state-dir 或 BOSS_HARNESS_DIR 设为绝对路径；内核按启动工作目录解析相对路径，不展开 ~。",
        )
    # 旧变量仍兼容读取；提示迁移，但路径条件失败时上面的错误码优先。
    if (os.environ.get("BOSS_CLI_HARNESS_DIR") or "").strip():
        return _check(
            "stateDirectory", "warning", "LEGACY_STATE_ENV_PRESENT",
            "检测到已弃用的状态目录变量 BOSS_CLI_HARNESS_DIR。",
            "改用 BOSS_HARNESS_DIR；旧变量仍兼容读取，两者同时设置时以 BOSS_HARNESS_DIR 为准。",
        )
    # 空间不足不阻止启动，但会在写会话、索引或附件时中断；路径与确切字节都不输出。
    free = _free_space(state_dir.resolve())
    if free is not None and free < STATE_FREE_SPACE_WARN_BYTES:
        return _check(
            "stateDirectory", "warning", "STATE_DIRECTORY_LOW_SPACE",
            "状态目录所在文件系统剩余空间不足 512 MiB。",
            "释放磁盘空间后重新连接；空间不足时写入会话、索引与附件可能中断。",
        )
    return _check(
        "stateDirectory", "ok", "STATE_DIRECTORY_VALID", "状态目录路径与基本访问条件检查通过。",
        "未创建目录、修改权限或试写文件；已只读探测占用锁与修复残留，未核对索引与会话完整性。",
    )


# 与 ApplicationService 构造时的读取顺序一致；每项复用正常启动的解析函数，只给出静态说明。
_RUNTIME_OPTIONS: tuple[tuple[str, Callable[[], object], str, str], ...] = (
    ("STEERING_MODE_INVALID", steering_mode_from_environment, "转向消息模式配置无效。",
     "将 BOSS_HARNESS_STEERING_MODE 设为 all 或 one-at-a-time，或取消设置。"),
    ("MAX_MODEL_REQUESTS_INVALID", model_request_limit_from_environment, "单回合模型请求上限配置无效。",
     "将 BOSS_HARNESS_MAX_MODEL_REQUESTS 设为 1 到 64 的十进制整数，或取消设置。"),
    ("ATTACHMENT_STORAGE_LIMIT_INVALID", AttachmentStore.limits_from_environment, "附件存储上限配置无效。",
     "将 BOSS_HARNESS_MAX_ATTACHMENT_STORAGE_BYTES 与 BOSS_HARNESS_MAX_ATTACHMENT_STORAGE_OBJECTS 设为正的十进制整数，或取消设置。"),
    ("MODEL_LIMITS_INVALID", ModelCatalog.from_environment, "模型容量配置无效。",
     "核对 BOSS_HARNESS_MODEL_LIMITS 的 JSON 结构、provider/model 键与容量取值，或取消设置；格式见内核与业务契约参考。"),
    ("COMPACTION_CONFIG_INVALID", CompactionPolicy.from_environment, "自动压缩配置无效。",
     "核对 BOSS_HARNESS_COMPACTION 的 JSON 字段、类型与取值范围，或取消设置；格式见内核与业务契约参考。"),
    ("PRECOMPACTION_CONFIG_INVALID", PrecompactionPolicy.from_environment, "后台预压缩配置无效。",
     "核对 BOSS_HARNESS_PRECOMPACTION 的 JSON 字段、类型与取值范围，或取消设置；格式见内核与业务契约参考。"),
)


def _runtime_check() -> dict[str, str]:
    for code, load, message, hint in _RUNTIME_OPTIONS:
        try:
            load()
        except Exception:
            # 解析错误可能带有环境值或 JSON 片段，只输出登记的静态说明。
            return _check("runtimeOptions", "error", code, message, hint)
    # 审批期限无效时启动仍会回退默认值，因此只记为警告，不阻止自检通过。
    if not approval_timeout_from_environment()[1]:
        return _check(
            "runtimeOptions", "warning", "APPROVAL_TIMEOUT_DEFAULTED", "审批期限配置无效，已回退默认值。",
            "将 BOSS_HARNESS_APPROVAL_TIMEOUT 设为正的有限秒数，或取消设置；无效值不会阻止启动。",
        )
    # 重试配置同样不阻止启动：非整数回退默认值，越界或负数收敛到边界。
    if retry_settings_from_environment()[2]:
        return _check(
            "runtimeOptions", "warning", "RETRY_CONFIG_DEFAULTED",
            "模型重试配置显式值无效或超出范围，已回退默认值或收敛到边界。",
            "核对 BOSS_HARNESS_RETRY_ATTEMPTS（1–10 的整数）与 BOSS_HARNESS_RETRY_BASE_MS（0–8000 的整数），或取消设置。",
        )
    return _check(
        "runtimeOptions", "ok", "RUNTIME_OPTIONS_VALID", "内核运行参数的本地校验通过。",
        "只校验转向模式、模型请求上限、附件存储上限、模型容量、自动压缩、审批期限与模型重试环境变量的格式和取值；"
        "未读取状态目录中的持久设置。",
    )


def _python_check() -> dict[str, str]:
    if sys.version_info[:2] < (3, 11):
        return _check(
            "python", "warning", "PYTHON_VERSION_LOW",
            "当前 Python 版本低于 3.11，无法解析 Codex TOML 配置。",
            "Codex 配置线路需要 Python 3.11+；改用 3.11+ 或显式配置 OpenAI 端点、模型与凭据后使用该线路。",
        )
    return _check(
        "python", "ok", "PYTHON_VERSION_VALID", "Python 版本满足 Codex 配置解析要求。",
        "未核对虚拟环境或已安装依赖版本；其余模型线路与内核功能仍由各自检查项核对。",
    )


def startup_report(
    load_config: Callable[[], ModelConfig], *, state_dir: Path, requested_provider: str = "",
    requested_model: str | None = None,
) -> dict[str, Any]:
    """汇总静态检查；检查结果与实际模型、CLI 和平台可用性分别核对。"""
    checks = [_model_check(load_config, requested_provider, requested_model), _cli_check(state_dir), _browser_check(),
              _state_check(state_dir), _runtime_check(), _python_check()]
    return {
        "schemaVersion": 1,
        "version": __version__,
        "protocolVersion": PROTOCOL_VERSION,
        "pythonVersion": ".".join(str(part) for part in sys.version_info[:3]),
        "unicodeVersion": unicodedata.unidata_version,
        "ok": all(check["status"] != "error" for check in checks),
        "checks": checks,
    }


_STATUS_TEXT = {"ok": "通过", "warning": "警告", "error": "错误"}
# 与桌面 CHECK_TITLES 和使用指南检查项表保持一致；文本输出只借用这些固定标签。
_CHECK_TITLES = {
    "model": "模型配置",
    "bossCli": "业务 CLI",
    "browserSource": "浏览器来源",
    "stateDirectory": "状态目录",
    "runtimeOptions": "运行参数",
    "python": "Python 版本",
}


def render_text(report: dict[str, Any]) -> str:
    """把自检报告渲染为人类可读文本；只使用报告字段，不新增诊断或读取环境。"""
    checks = report["checks"]
    errors = sum(check["status"] == "error" for check in checks)
    warnings = sum(check["status"] == "warning" for check in checks)
    if errors:
        # 错误优先修正，但警告同样是回退线索；结论行要与逐项状态一致。
        conclusion = f"发现 {errors} 个错误" + (f"、{warnings} 项警告" if warnings else "")
    elif warnings:
        conclusion = f"通过，{warnings} 项警告"
    else:
        conclusion = "通过"
    version_line = (f"内核 {report['version']} · 协议 {report['protocolVersion']}"
                    f" · Python {report['pythonVersion']}")
    # 旧版报告可能没有 Unicode 字段，字段为空时也不展示；与桌面一样不猜测版本。
    if "unicodeVersion" in report and report["unicodeVersion"]:
        version_line += f" · Unicode {report['unicodeVersion']}"
    lines = [
        f"本地配置自检：{conclusion}",
        version_line,
    ]
    for check in checks:
        title = _CHECK_TITLES.get(check["name"], check["name"])
        lines.append(f"[{_STATUS_TEXT.get(check['status'], check['status'])}] "
                     f"{title}（{check['code']}）")
        lines.append(f"  说明：{check['message']}")
        lines.append(f"  建议：{check['hint']}")
    return "\n".join(lines)
