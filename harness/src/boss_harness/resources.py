"""Application-owned tool catalog, skills and managed text attachments.

Catalog discovery performs no platform/model calls. Skills are plain context;
loading a skill cannot grant tool permissions or execute a script by itself.
"""
from __future__ import annotations

import base64
import binascii
from contextlib import contextmanager
import errno
try:
    import fcntl
except ImportError:  # pragma: no cover - workspace_fs 在不支持 dir_fd 的平台失败关闭
    fcntl = None
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
import re
import stat
import threading
import uuid
import weakref
from typing import Any, Callable, Iterator

from boss_harness.external_context import external_context_block
from boss_harness.item_content import decode_cursor_base64, wire_text
from boss_harness.private_files import (
    ensure_private_directory,
    open_private_file,
    resolve_trusted_user_skill_root,
    restrict_private_file,
)
from boss_harness.session import Entry, SessionStore, _attachment_storage_key
from boss_harness.tool_bundle import ToolDefinition, ToolRegistry as _ToolRegistry
from boss_harness.workspace_fs import (
    WORKSPACE_FS_UNSUPPORTED,
    FileRead,
    OpenedDirectory,
    WorkspacePathError,
    is_safe_component,
    lstat_entry,
    open_child_directory,
    open_source_root,
    open_workspace_chain,
    read_regular_file,
    rename_noreplace,
    verify_directory_entry,
    write_atomic_file,
)


class ToolRegistry(_ToolRegistry):
    """Compatibility import with a lazily composed recruitment default."""

    def __init__(self, definitions: tuple[ToolDefinition, ...] | None = None) -> None:
        if definitions is None:
            from boss_harness.tools.bundle import create_boss_bundle
            definitions = create_boss_bundle().tools
        super().__init__(definitions)


def _decode_attachment_text(data: bytes) -> str:
    """读取附件对象时要求内容是可解码的 UTF-8 文本。

    `add()` 已拒绝非 UTF-8 文本，但附件对象与持久记录属于可被外部改写的文件：
    记录中的 `digest` 与对象内容同时替换时仍能通过摘要与长度校验。
    `UnicodeDecodeError` 不是 `ValueError`，不转换会逃逸成 `-32603`，且消息含
    随内容变化的字节位置，不适合直接作为产品提示。
    """
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("附件内容不是 UTF-8 文本；请重新添加") from None


def _resolved_or_absolute(path: Path) -> Path:
    """解析符号链接；无法解析（如符号链接环）时退回绝对路径。

    ``Path.resolve()`` 在 Python 3.12 遇到符号链接环会抛 ``RuntimeError``。
    工作区内容由外部仓库或用户目录决定，一个自环既不能让内核启动失败，也不能
    让附件请求变成内部错误。退回未解析的绝对路径后，后续目录枚举与文件打开仍
    走既有 ``OSError`` 处理，给出可读的产品错误。
    """
    try:
        return path.resolve()
    except (OSError, RuntimeError):
        return Path(os.path.abspath(path))


def _skill_catalog_location(root: Path, workspace: Path | None) -> tuple[Path, tuple[str, ...]]:
    """把技能根表示为已解析 workspace 根后的相对组件，避免跟随祖先符号链接。"""
    root_abs = Path(os.path.abspath(root))
    if workspace is None:
        if root_abs.parent.name in {".boss-harness", ".boss-cli"}:
            workspace_abs = root_abs.parent.parent
            parts = (root_abs.parent.name, root_abs.name)
        else:
            workspace_abs = root_abs.parent
            parts = (root_abs.name,)
    else:
        workspace_abs = Path(os.path.abspath(workspace))
        workspace_root = _resolved_or_absolute(workspace_abs)
        parts: tuple[str, ...] = ()
        # 只允许 workspace 根本身是符号链接；root 经 workspace 的路径前缀必须是
        # 纯字面包含关系，不能把 .boss-harness 等受控组件交给 resolve() 展开。
        for base in (workspace_abs, workspace_root):
            try:
                relative = root_abs.relative_to(base)
            except ValueError:
                continue
            parts = relative.parts
            break
        if not parts:
            raise ValueError("技能目录必须位于工作区内")
    if any(not is_safe_component(part) for part in parts):
        raise ValueError("技能目录路径无效")
    workspace_root = _resolved_or_absolute(workspace_abs)
    return workspace_root, parts


_SKILL_FRONTMATTER_FIELDS = frozenset({
    "name", "description", "license", "compatibility", "metadata", "allowed-tools",
})
# 名称不能带控制字符或双向文本控制符，避免列表展示被换行、隐藏字符或视觉重排欺骗。
_SKILL_NAME_FORBIDDEN = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_SKILL_FIELD_LINE = re.compile(r"^([a-z][a-z0-9-]*):[ \t]*(.*)$")
_SKILL_BLOCK_HEADER = re.compile(r"([|>])(?:([+-])([1-9])?|([1-9])([+-])?)?\Z")


def _skill_strip_quotes(value: str) -> str:
    return value.strip().strip("\"'")


def _skill_fold_lines(lines: list[str]) -> str:
    """把 YAML 折叠块（``>``）的普通换行折成空格，空行保留为段落分隔。"""
    parts: list[str] = []
    blanks = 0
    previous = ""
    for line in lines:
        if not line.strip():
            blanks += 1
            continue
        if parts:
            if blanks:
                parts.append("\n" * blanks)
            elif line.startswith((" ", "\t")) or previous.startswith((" ", "\t")):
                parts.append("\n")
            else:
                parts.append(" ")
        parts.append(line)
        previous = line
        blanks = 0
    return "".join(parts)


def _skill_block_value(lines: list[str], start: int,
                       header: re.Match[str]) -> tuple[str, int]:
    """解析 ``|`` / ``>`` 块标量及缩进内容，按 YAML clip/strip/keep 处理尾换行。"""
    style = header[1]
    chomp = header[2] or header[5] or ""
    explicit = header[3] or header[4]
    raw: list[str] = []
    index = start
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            raw.append("")
            index += 1
            continue
        if not line[0].isspace():
            break
        raw.append(line)
        index += 1
    content = [line for line in raw if line.strip()]
    if not content:
        return "", index
    if explicit:
        base = int(explicit)
    else:
        base = min(len(line) - len(line.lstrip(" \t")) for line in content)
    processed = [line[base:] if line.strip() else "" for line in raw]
    trailing = 0
    for line in reversed(processed):
        if line.strip():
            break
        trailing += 1
    core_lines = processed[:len(processed) - trailing] if trailing else processed
    core = "\n".join(core_lines) if style == "|" else _skill_fold_lines(core_lines)
    if chomp == "-":
        return core, index
    if chomp == "+":
        return core + ("\n" if core else "") + "\n" * trailing, index
    return core + ("\n" if core else ""), index


def _skill_flow_mapping(raw: str) -> dict[str, str]:
    """解析 ``metadata: {key: value, ...}`` 的单行映射。"""
    if not (raw.startswith("{") and raw.endswith("}")):
        return {}
    inner = raw[1:-1].strip()
    if not inner:
        return {}
    try:
        decoded = json.loads(raw)
    except ValueError:
        decoded = None
    if isinstance(decoded, dict):
        return {str(key): str(value) for key, value in decoded.items()
                if key is not None and isinstance(value, (str, int, float, bool))}
    mapping: dict[str, str] = {}
    for item in inner.split(","):
        key, separator, value = item.partition(":")
        if separator:
            key, value = _skill_strip_quotes(key), _skill_strip_quotes(value)
            if key and value:
                mapping[key] = value
    return mapping


def _skill_metadata_fields(lines: list[str], start: int,
                           raw: str) -> tuple[dict[str, str], int]:
    """解析 ``metadata`` 的行内映射或缩进 ``key: value`` 映射，只保留字符串值。"""
    if raw.strip():
        return _skill_flow_mapping(raw.strip()), start
    mapping: dict[str, str] = {}
    index = start
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        if not line[0].isspace():
            break
        match = re.match(r"^[ \t]+([A-Za-z0-9_.-]+):[ \t]*(.*)$", line)
        if match:
            value = _skill_strip_quotes(match[2])
            if value:
                mapping[match[1]] = value
        index += 1
    return mapping, index


class SkillCatalog:
    MAX_SKILL_BYTES = 64 * 1024
    MAX_SKILL_DESCRIPTORS = 100
    MAX_EXISTING_SKILL_ID = 200
    # 列表投影只用于菜单与检索：名称、描述来自 frontmatter，长度只受文件总量
    # 约束。100 个技能各自接近 64 KiB 时，原样返回会让 skills/list 超过协议帧上限，
    # 而该方法没有分页可用；正文仍由 skills/read 完整返回。描述上限 500 字符比
    # Agent Skills 规范的 1024 字符更严，保持既有响应预算口径。
    MAX_SKILL_NAME_CHARS = 200
    MAX_SKILL_DESCRIPTION_CHARS = 500
    # 单次 scan 最多检查的目录项：Bad directories cost a full read attempt each, so a
    # workspace full of broken dirs must not turn one list into unbounded file I/O.
    MAX_SKILL_SCAN_ENTRIES = 8 * MAX_SKILL_DESCRIPTORS
    SKILL_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z")
    # 暂存区与技能根同级，避免被技能扫描看到；创建完成后以不覆盖原子重命名
    # 发布。仅回收同时满足属主、权限、名称、文件集合与活跃锁条件的暂存目录。
    STAGING_ROOT_NAME = ".skill-staging"
    STAGING_NAME = re.compile(r"[0-9a-f]{32}\Z")
    SKILL_TEMP = re.compile(r"\.SKILL-[0-9a-f]{32}\.tmp\Z")
    MAX_STAGING_FILES = 4
    MAX_STAGING_CLEANUP_ENTRIES = 64

    def __init__(self, root: Path, builtin_root: Path | None = None,
                 user_root: Path | None = None, *, workspace: Path | None = None) -> None:
        # 所有工作区路径都保存为已解析 workspace 根后的相对组件；读取与写入都
        # 从该根逐级打开，不能把含祖先符号链接的 root 解析成真实路径后直接使用。
        self.workspace, self._root_parts = _skill_catalog_location(root, workspace)
        self.root = self.workspace.joinpath(*self._root_parts)
        # 只读来源按优先级排列：用户级高于随包内置，工作区高于两者。同名技能只取
        # 优先级最高的一层，写入与删除永远只落工作区。目录缺失或不可读时视为该层
        # 没有技能，不让一层的问题连累其他层的列出与读取。
        self.user_root = None if user_root is None else resolve_trusted_user_skill_root(user_root)
        self.builtin_root = None if builtin_root is None else Path(os.path.abspath(builtin_root))

    @staticmethod
    def _entry_is_candidate(entry: os.DirEntry[str]) -> bool:
        """技能目录候选包括普通目录与符号链接，后者留到读取阶段明确拒绝。"""
        try:
            return entry.is_dir(follow_symlinks=False) or entry.is_symlink()
        except (OSError, RuntimeError):
            return False

    def _candidate_ids(self, limit: int = MAX_SKILL_DESCRIPTORS) -> tuple[list[str], bool]:
        """有界枚举工作区技能目录，保留字典序更小的候选，不按路径重新解析。

        第二项返回值报告是否丢弃过目录候选。目录总数恰好等于 ``limit`` 时，候选集长度
        与窗口相同，调用方无法据此区分「全部看到」和「还有未保留」；只有显式记录是否
        发生过替换，才能把「恰好顶到窗口」与「确有目录未检查」分开。
        """
        # 缺失的根目录是首次使用，按「没有技能」处理；存在但读不了则必须如实报错，
        # 否则界面会把权限问题或同名文件当成空工作区。
        try:
            chain = open_workspace_chain(self.workspace, self._root_parts)
        except WorkspacePathError as error:
            if error.reason == "missing":
                return [], False
            if error.reason == "symlink":
                raise ValueError("技能目录不能是符号链接；请改为工作区内的普通目录") from None
            if error.reason == "unsupported":
                raise ValueError(WORKSPACE_FS_UNSUPPORTED) from None
            if error.reason in {"not_directory", "changed"}:
                raise ValueError("技能目录不是普通目录") from None
            raise ValueError("无法读取技能目录；请检查目录权限后重试") from None
        try:
            candidates: list[str] = []
            dropped = False
            try:
                chain.verify()
                with os.scandir(chain.fd) as entries:
                    for entry in entries:
                        if not self._entry_is_candidate(entry):
                            continue
                        if len(candidates) < limit:
                            candidates.append(entry.name)
                            continue
                        dropped = True
                        largest = max(range(len(candidates)),
                                      key=lambda index: candidates[index])
                        if entry.name < candidates[largest]:
                            candidates[largest] = entry.name
                chain.verify()
            except WorkspacePathError as error:
                if error.reason == "symlink":
                    raise ValueError("技能目录不能是符号链接；请改为工作区内的普通目录") from None
                if error.reason == "unsupported":
                    raise ValueError(WORKSPACE_FS_UNSUPPORTED) from None
                if error.reason in {"not_directory", "changed"}:
                    raise ValueError("技能目录不是普通目录") from None
                raise ValueError("无法读取技能目录；请检查目录权限后重试") from None
            except OSError:
                raise ValueError("无法读取技能目录；请检查目录权限后重试") from None
            return sorted(candidates), dropped
        finally:
            chain.close()

    @staticmethod
    def _readonly_candidates(root: Path | None, limit: int) -> tuple[list[str], bool]:
        """只读来源候选；只跟随显式配置的来源根，子目录仍拒绝符号链接。

        第二项报告是否超过窗口而丢弃过目录。只读层与工作区层各自开窗：目录数恰好
        等于窗口时长度相同，调用方无法据此区分「全部看到」和「还有未保留」，所以
        显式返回丢弃标记，由 ``scan`` 并入截断说明。目录缺失、不是普通目录或不可读
        时按该层没有技能处理。
        """
        if root is None:
            return [], False
        try:
            root_fd = open_source_root(root)
        except WorkspacePathError:
            return [], False
        candidates: list[str] = []
        try:
            try:
                with os.scandir(root_fd) as entries:
                    for entry in entries:
                        if not SkillCatalog._entry_is_candidate(entry):
                            continue
                        candidates.append(entry.name)
            except OSError:
                return [], False
        finally:
            os.close(root_fd)
        ordered = sorted(candidates)
        return ordered[:limit], len(ordered) > limit

    def readonly_root(self, layer: str) -> Path | None:
        """可读的只读来源根目录；目录缺失、不是目录或不可读时为 None。

        与 ``_readonly_candidates`` 使用同一可读性条件（打开来源根后枚举子项），
        让 ``skills/list`` 回报的路径与内核实际扫描的层一致：来源根本身允许显式
        配置成符号链接，子技能目录仍按不跟随读取，权限不足的目录不当成生效来源。
        """
        root = {"user": self.user_root, "builtin": self.builtin_root}.get(layer)
        if root is None:
            return None
        try:
            root_fd = open_source_root(root)
        except WorkspacePathError:
            return None
        try:
            try:
                with os.scandir(root_fd):
                    pass
            except OSError:
                return None
        finally:
            os.close(root_fd)
        return root

    def _user_candidates(self, limit: int) -> tuple[list[str], bool]:
        """用户级技能候选；用户目录只读，缺失或不可读时按没有这一层处理。"""
        return self._readonly_candidates(self.user_root, limit)

    def _builtin_candidates(self, limit: int) -> tuple[list[str], bool]:
        """内置技能候选；随包目录只读，缺失或不可读时按没有内置技能处理。"""
        return self._readonly_candidates(self.builtin_root, limit)

    @staticmethod
    def _fields(source: str) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        # 起始分隔线允许 BOM 与 CRLF；结束线必须是独立的 `---` 行，
        # 值里的三连字符（例如「使用 --- 分隔阶段」）不能提前结束 frontmatter。
        lines = source.removeprefix("﻿").splitlines()
        if not lines or lines[0].strip() != "---":
            return fields
        closing = next((index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)
        if closing is None:
            return fields
        body = lines[1:closing]
        index = 0
        while index < len(body):
            match = _SKILL_FIELD_LINE.match(body[index])
            index += 1
            if match is None or match[1] not in _SKILL_FRONTMATTER_FIELDS:
                continue
            key, raw = match[1], match[2].strip()
            if key == "metadata":
                value, index = _skill_metadata_fields(body, index, raw)
                if value:
                    fields[key] = value
                continue
            header = _SKILL_BLOCK_HEADER.match(raw)
            if header:
                raw, index = _skill_block_value(body, index, header)
            else:
                raw = _skill_strip_quotes(raw)
            if not raw:
                continue
            if key == "name" and _SKILL_NAME_FORBIDDEN.search(raw):
                continue
            fields[key] = raw
        return fields

    @classmethod
    def _descriptor(cls, skill_id: str, fields: dict[str, Any], digest: str, byte_length: int,
                    source: str = "workspace", overrides: tuple[str, ...] | list[str] = ()) -> dict:
        """构造列表与写入共用的技能描述；名称、描述按展示上限截断并标记。

        正文仍由 `skills/read` 完整返回，截断只作用于菜单与检索使用的投影。来源
        明确标记工作区、用户级或内置，并以 ``overrides`` 记录已被覆盖的低层来源；
        旧 ``user`` / ``builtin`` 字段保留给旧客户端兼容。Agent Skills 可移植字段
        （``license`` / ``compatibility`` / ``metadata`` / ``allowed-tools``）只作为
        数据投影保留，其中 ``allowedTools`` 不改变工具允许清单或逐次审批。
        """
        if not isinstance(source, str) or source not in {"workspace", "user", "builtin"}:
            raise ValueError("技能来源无效")
        ordered_overrides = [layer for layer in ("user", "builtin") if layer in overrides]
        if source == "builtin":
            ordered_overrides = []
        elif source == "user":
            ordered_overrides = [layer for layer in ordered_overrides if layer == "builtin"]
        name = fields.get("name", skill_id)
        description = fields.get("description", "")
        if not isinstance(name, str) or not name or _SKILL_NAME_FORBIDDEN.search(name):
            name = skill_id
        if not isinstance(description, str):
            description = ""
        descriptor: dict[str, Any] = {"id": skill_id, "name": name, "description": description,
                                      "digest": digest, "bytes": byte_length, "source": source}
        if ordered_overrides:
            descriptor["overrides"] = ordered_overrides
        if source == "user":
            descriptor["user"] = True
        elif source == "builtin":
            descriptor["builtin"] = True
        license_value = fields.get("license")
        if isinstance(license_value, str) and license_value:
            descriptor["license"] = license_value
        compatibility_value = fields.get("compatibility")
        if isinstance(compatibility_value, str) and compatibility_value:
            descriptor["compatibility"] = compatibility_value
        metadata = fields.get("metadata")
        if isinstance(metadata, dict):
            projected_metadata = {key: value for key, value in metadata.items()
                                  if isinstance(key, str) and key
                                  and isinstance(value, str) and value}
            if projected_metadata:
                descriptor["metadata"] = projected_metadata
        allowed_tools = fields.get("allowed-tools")
        if isinstance(allowed_tools, str) and allowed_tools:
            # 仅作为可移植元数据投影，不参与工具允许清单或逐次审批判定。
            descriptor["allowedTools"] = allowed_tools
        if len(name) > cls.MAX_SKILL_NAME_CHARS:
            descriptor["name"] = name[:cls.MAX_SKILL_NAME_CHARS]
            descriptor["nameTruncated"] = True
        if len(description) > cls.MAX_SKILL_DESCRIPTION_CHARS:
            descriptor["description"] = description[:cls.MAX_SKILL_DESCRIPTION_CHARS]
            descriptor["descriptionTruncated"] = True
        return descriptor

    @staticmethod
    def _decode_skill(result: FileRead) -> tuple[str, int, str] | None:
        """把已核验的普通文件字节解码为正文、字节数与摘要。"""
        if result.status != "ok":
            return None
        try:
            source = result.data.decode("utf-8")
        except UnicodeDecodeError:
            return None
        return source, len(result.data), hashlib.sha256(result.data).hexdigest()

    @classmethod
    def _problem_reason(cls, result: FileRead) -> str:
        """归类描述符读取状态；只返回稳定原因，不回显任何路径。"""
        if result.status == "missing":
            return "缺少 SKILL.md 文件"
        if result.status == "not_regular":
            return "SKILL.md 不是普通文件（可能是符号链接或目录）"
        if result.status == "too_large":
            return f"SKILL.md 超过 {cls.MAX_SKILL_BYTES} 字节"
        if result.status == "directory_symlink":
            return "技能目录不能是符号链接"
        if result.status in {"directory_not_directory", "directory_changed"}:
            return "技能目录不是普通目录"
        if result.status == "directory_missing":
            return "技能目录不存在或不可读取"
        if result.status == "directory_unreadable":
            return "无法读取技能目录"
        if result.status == "directory_unsupported":
            return WORKSPACE_FS_UNSUPPORTED
        if result.status == "directory_invalid":
            return "技能路径越界"
        if result.status == "unreadable":
            return "无法读取 SKILL.md"
        return "SKILL.md 不可读取"

    @contextmanager
    def _open_skill_directory(self, skill_id: str, layer: str) -> Iterator[int]:
        """打开单个技能目录；工作区逐级无跟随，只读来源仅根允许符号链接。"""
        if layer in {"user", "builtin"}:
            root = self.user_root if layer == "user" else self.builtin_root
            if root is None:
                raise WorkspacePathError("missing")
            root_fd = open_source_root(root)
            directory = -1
            try:
                directory, _ = open_child_directory(root_fd, skill_id)
                verify_directory_entry(root_fd, skill_id, directory, 1)
            except BaseException:
                if directory >= 0:
                    os.close(directory)
                os.close(root_fd)
                raise
            try:
                yield directory
                verify_directory_entry(root_fd, skill_id, directory, 1)
            finally:
                os.close(directory)
                os.close(root_fd)
            return
        if layer != "workspace":
            raise WorkspacePathError("invalid")
        with open_workspace_chain(self.workspace, (*self._root_parts, skill_id)) as chain:
            chain.verify()
            yield chain.fd
            chain.verify()

    def _read_skill(self, skill_id: str, layer: str) -> FileRead:
        """在已逐级打开的目录描述符上读取 SKILL.md，失败由稳定状态表示。"""
        try:
            with self._open_skill_directory(skill_id, layer) as directory:
                return read_regular_file(directory, "SKILL.md", self.MAX_SKILL_BYTES)
        except WorkspacePathError as error:
            return FileRead(f"directory_{error.reason}")
        except OSError:
            return FileRead("unreadable")

    def _load_skill(self, skill_id: str, layer: str) -> tuple[str, int, str] | None:
        """按扫描同一口径加载技能；id 非法、不可读、超限或非 UTF-8 时返回 None。"""
        try:
            skill_id.encode("utf-8")
        except UnicodeEncodeError:
            return None
        if len(skill_id) > self.MAX_EXISTING_SKILL_ID:
            return None
        return self._decode_skill(self._read_skill(skill_id, layer))

    def _skill_layer(self, skill: dict) -> str | None:
        """由目录投影确定只读来源层；来源缺失时返回 None。"""
        source = skill.get("source")
        if source == "user":
            return "user" if self.user_root is not None else None
        if source == "builtin":
            return "builtin" if self.builtin_root is not None else None
        if source == "workspace":
            return "workspace"
        if skill.get("user"):
            return "user" if self.user_root is not None else None
        if skill.get("builtin"):
            return "builtin" if self.builtin_root is not None else None
        return "workspace"

    def scan(self) -> dict:
        """返回可加载技能与未能加载目录的原因；两者共享同一有界目录枚举。

        两份清单各自独立封顶：有效技能不超过 ``MAX_SKILL_DESCRIPTORS``，未加载项也
        不超过同一上限。这样可以避免「有效技能已凑满上限就停止枚举」把字典序更靠后
        的坏目录静默漏掉——否则同一组坏目录是否出现在清单里，会取决于前面有效技能的
        数量。

        候选窗口按需扩大，但总检查目录数不超过 ``MAX_SKILL_SCAN_ENTRIES``：每次读取
        都是真实文件 I/O，不能让一个塞满坏目录的工作区把读取次数放大到目录总量。
        到达扫描上限时以 ``candidatesTruncated`` 如实说明仍有目录未检查，界面因此
        不会把不完整清单当作总数。

        有效技能超过 ``MAX_SKILL_DESCRIPTORS`` 时以 ``skillsTruncated`` 说明清单只含
        字典序前若干项：截断本身有界，但目录已经全部检查，``candidatesTruncated`` 不会
        置位，缺任何一个标记都会让界面把部分清单说成总数。
        """
        limit = self.MAX_SKILL_DESCRIPTORS
        while True:
            skills: list[dict] = []
            problems: list[dict] = []
            skills_dropped = False
            candidates, dropped = self._candidate_ids(limit)
            # 只读来源排在后面且按 id 去重：工作区同名技能优先，其次用户级，最后内置。
            # descriptor 明确携带来源与覆盖关系；界面据此标出只读层并隐藏编辑入口。
            # 只有实际可加载的低层技能才计入 overrides，避免界面承诺无法回退的版本。
            seen = {skill_id: "workspace" for skill_id in candidates}
            overridden: dict[str, list[str]] = {}
            merged = [(skill_id, "workspace") for skill_id in candidates]
            readonly_dropped = False
            for layer, (ids, layer_dropped) in (("user", self._user_candidates(limit)),
                                                ("builtin", self._builtin_candidates(limit))):
                readonly_dropped = readonly_dropped or layer_dropped
                for skill_id in ids:
                    if skill_id in seen:
                        if self._load_skill(skill_id, layer) is not None:
                            overridden.setdefault(skill_id, []).append(layer)
                        continue
                    seen[skill_id] = layer
                    merged.append((skill_id, layer))
            for skill_id, layer in merged:
                # Linux 上非 UTF-8 文件名经 surrogateescape 解码后带孤立代理项，这种 id
                # 无法写成 JSON 响应帧；若进入 skills/problems，整个 skills/list 会变成
                # RESPONSE_INVALID。与不可加载的技能一样归入问题列表，用 repr 转义展示名。
                try:
                    skill_id.encode("utf-8")
                except UnicodeEncodeError:
                    problems.append({"id": repr(skill_id)[:200],
                                     "reason": "目录名不是有效的 UTF-8，无法通过协议读取"})
                    continue
                # id 会进入 skills 列表并被读取 / 写入 / 删除复用，三处统一限制 200 字符；
                # 超长目录仍须出现在未加载项里，但不能让整份列表被桌面校验拒绝。
                if len(skill_id) > self.MAX_EXISTING_SKILL_ID:
                    problems.append({"id": skill_id[:self.MAX_EXISTING_SKILL_ID],
                                     "reason": f"目录名超过 {self.MAX_EXISTING_SKILL_ID} 个字符，无法按技能读取"})
                    continue
                result = self._read_skill(skill_id, layer)
                loaded = self._decode_skill(result)
                if loaded is None:
                    reason = ("SKILL.md 不是有效的 UTF-8 文本" if result.status == "ok"
                              else self._problem_reason(result))
                    problems.append({"id": skill_id, "reason": reason})
                    continue
                body, byte_length, digest = loaded
                fields = self._fields(body)
                if len(skills) < self.MAX_SKILL_DESCRIPTORS:
                    descriptor = self._descriptor(
                        skill_id, fields, digest, byte_length,
                        source=layer, overrides=overridden.get(skill_id, ()))
                    skills.append(descriptor)
                else:
                    # 目录已全部检查也可能有第 101 个有效技能；必须单独记下，否则
                    # skills/list 的数量会被界面与文档当作总数。
                    skills_dropped = True
            # 没有候选被丢弃才说明目录已全部看到；仅比较长度会把「目录恰好等于窗口」
            # 误判成还有目录未检查，界面随之误报截断。
            exhausted = not dropped and not readonly_dropped
            fulfilled = (len(skills) >= self.MAX_SKILL_DESCRIPTORS
                         and len(problems) >= self.MAX_SKILL_DESCRIPTORS)
            if exhausted or fulfilled or limit >= self.MAX_SKILL_SCAN_ENTRIES:
                return {"skills": skills, "problems": problems[:self.MAX_SKILL_DESCRIPTORS],
                        **({"problemsTruncated": True}
                           if len(problems) > self.MAX_SKILL_DESCRIPTORS else {}),
                        **({"skillsTruncated": True} if skills_dropped else {}),
                        **({} if exhausted else {"candidatesTruncated": True})}
            limit = min(limit * 2, self.MAX_SKILL_SCAN_ENTRIES)

    def list(self) -> list[dict]:
        return self.scan()["skills"]

    def read(self, skill_id: Any) -> dict:
        """读取单个技能正文；与 list() 共用目录枚举与安全读取，拒绝越界 id。"""
        if not isinstance(skill_id, str):
            raise ValueError("技能 id 必须是字符串")
        catalog = {skill["id"]: skill for skill in self.list()}
        skill = catalog.get(skill_id)
        if skill is None:
            raise ValueError("技能不存在或不可读取")
        layer = self._skill_layer(skill)
        if not is_safe_component(skill_id) or layer is None:
            raise ValueError("技能路径越界")
        loaded = self._decode_skill(self._read_skill(skill_id, layer))
        if loaded is None:
            raise ValueError("技能文件不可读取或超过大小限制")
        source, byte_length, digest = loaded
        if digest != skill["digest"]:
            raise ValueError("技能文件已变化，请刷新技能目录")
        # 保持列表投影的截断标记，使客户端在同一次读取里看到同样的名称与描述。
        return {**skill, "content": source, "limitBytes": self.MAX_SKILL_BYTES, "bytes": byte_length}

    def _readonly_layers(self, skill_id: str) -> tuple[str, ...]:
        """技能 id 在哪些只读来源层实际可加载；顺序为用户级、内置。"""
        layers: list[str] = []
        for layer, root in (("user", self.user_root), ("builtin", self.builtin_root)):
            if root is None:
                continue
            if self._load_skill(skill_id, layer) is not None:
                layers.append(layer)
        return tuple(layers)

    def _readonly_layer(self, skill_id: str) -> str | None:
        """技能 id 所在的只读来源层；工作区与不存在或不可加载的 id 返回 None。

        只用于把「技能不存在」与「技能被只读来源保护」区分开，与实际可加载
        技能保持一致。
        """
        layers = self._readonly_layers(skill_id)
        return layers[0] if layers else None

    @classmethod
    def _existing_id(cls, skill_id: Any) -> str:
        """已存在技能的目录名：允许旧名称，但必须是单层安全路径。"""
        if not isinstance(skill_id, str) or not skill_id or len(skill_id) > cls.MAX_EXISTING_SKILL_ID:
            raise ValueError("技能 id 必须是 1–200 字符的目录名")
        if (skill_id in {".", ".."} or "/" in skill_id or "\\" in skill_id
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in skill_id)):
            raise ValueError("技能 id 不能包含路径分隔符或控制字符")
        return skill_id

    @staticmethod
    def _current_uid() -> int:
        getter = getattr(os, "geteuid", getattr(os, "getuid", None))
        return -1 if getter is None else getter()

    @staticmethod
    def _same_inode(left: os.stat_result, right: os.stat_result) -> bool:
        return (left.st_dev, left.st_ino) == (right.st_dev, right.st_ino)

    @classmethod
    def _staging_root_safe(cls, observed: os.stat_result) -> bool:
        uid = cls._current_uid()
        return (stat.S_ISDIR(observed.st_mode)
                and (observed.st_mode & 0o077) == 0
                and (uid == -1 or observed.st_uid == uid))

    @classmethod
    def _staging_directory_safe(cls, observed: os.stat_result) -> bool:
        uid = cls._current_uid()
        return (stat.S_ISDIR(observed.st_mode)
                and (observed.st_mode & 0o022) == 0
                and (uid == -1 or observed.st_uid == uid))

    @classmethod
    def _staging_file_safe(cls, observed: os.stat_result) -> bool:
        uid = cls._current_uid()
        return (stat.S_ISREG(observed.st_mode)
                and observed.st_nlink == 1
                and observed.st_size <= cls.MAX_SKILL_BYTES
                and (observed.st_mode & 0o022) == 0
                and (uid == -1 or observed.st_uid == uid))

    @staticmethod
    def _lock_directory(directory_fd: int, *, blocking: bool = True) -> bool:
        if fcntl is None:
            return False
        operation = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        while True:
            try:
                fcntl.flock(directory_fd, operation)
                return True
            except InterruptedError:
                continue
            except OSError:
                return False

    def _verify_staging_root(self, chain: OpenedDirectory, staging_root_fd: int) -> None:
        if not self._staging_root_safe(os.fstat(staging_root_fd)):
            raise OSError(errno.EPERM, "技能暂存目录不安全")
        verify_directory_entry(
            chain.parent_fd, self.STAGING_ROOT_NAME, staging_root_fd,
            len(self._root_parts))

    def _open_staging_root(self, chain: OpenedDirectory) -> tuple[int, bool]:
        staging_root_fd, created = open_child_directory(
            chain.parent_fd, self.STAGING_ROOT_NAME, create=True, mode=0o700,
            component_index=len(self._root_parts))
        try:
            self._verify_staging_root(chain, staging_root_fd)
            return staging_root_fd, created
        except BaseException:
            os.close(staging_root_fd)
            raise

    def _staging_children(self, directory_fd: int) -> list[str] | None:
        names: list[str] = []
        try:
            with os.scandir(directory_fd) as children:
                for child in children:
                    if len(names) >= self.MAX_STAGING_FILES:
                        return None
                    if (child.name != "SKILL.md"
                            and self.SKILL_TEMP.fullmatch(child.name) is None):
                        return None
                    try:
                        observed = os.stat(
                            child.name, dir_fd=directory_fd, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    except OSError:
                        return None
                    if not self._staging_file_safe(observed):
                        return None
                    names.append(child.name)
        except OSError:
            return None
        return names

    def _new_staging_directory(self, staging_root_fd: int) -> tuple[str, int]:
        locked_root = self._lock_directory(staging_root_fd) if fcntl is not None else False
        if fcntl is not None and not locked_root:
            raise OSError(errno.EPERM, "无法锁定技能暂存目录")
        try:
            for _ in range(8):
                name = uuid.uuid4().hex
                child_fd, created = open_child_directory(
                    staging_root_fd, name, create=True, mode=0o755,
                    component_index=len(self._root_parts) + 1)
                if not created:
                    os.close(child_fd)
                    continue
                try:
                    if not self._staging_directory_safe(os.fstat(child_fd)):
                        raise OSError(errno.EPERM, "技能暂存目录不安全")
                    if fcntl is not None:
                        while True:
                            try:
                                fcntl.flock(child_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                                break
                            except InterruptedError:
                                continue
                    verify_directory_entry(
                        staging_root_fd, name, child_fd,
                        len(self._root_parts) + 1)
                    return name, child_fd
                except BaseException:
                    os.close(child_fd)
                    raise
            raise OSError(errno.EEXIST, "无法创建技能暂存目录")
        finally:
            if locked_root and fcntl is not None:
                try:
                    fcntl.flock(staging_root_fd, fcntl.LOCK_UN)
                except OSError:
                    pass

    def _cleanup_staging_entry(self, staging_root_fd: int, name: str) -> bool:
        if fcntl is None:
            return False
        child_fd = -1
        try:
            entry = os.stat(name, dir_fd=staging_root_fd, follow_symlinks=False)
            if not self._staging_directory_safe(entry):
                return False
            child_fd, _ = open_child_directory(
                staging_root_fd, name, component_index=len(self._root_parts) + 1)
            observed = os.fstat(child_fd)
            current = os.stat(name, dir_fd=staging_root_fd, follow_symlinks=False)
            if (not self._same_inode(observed, current)
                    or not self._same_inode(entry, current)
                    or not self._staging_directory_safe(observed)):
                return False
            if not self._lock_directory(child_fd, blocking=False):
                return False
            names = self._staging_children(child_fd)
            if names is None:
                return False
            for child in names:
                os.unlink(child, dir_fd=child_fd)
            current = os.stat(name, dir_fd=staging_root_fd, follow_symlinks=False)
            if not self._same_inode(observed, current):
                return False
            os.rmdir(name, dir_fd=staging_root_fd)
            return True
        except (OSError, WorkspacePathError):
            return False
        finally:
            if child_fd >= 0:
                os.close(child_fd)

    def _cleanup_staging(self, staging_root_fd: int) -> None:
        if fcntl is None or not self._lock_directory(staging_root_fd, blocking=False):
            return
        changed = False
        try:
            try:
                with os.scandir(staging_root_fd) as entries:
                    seen = 0
                    for entry in entries:
                        seen += 1
                        if seen > self.MAX_STAGING_CLEANUP_ENTRIES:
                            break
                        if self.STAGING_NAME.fullmatch(entry.name) is None:
                            continue
                        if self._cleanup_staging_entry(staging_root_fd, entry.name):
                            changed = True
            except OSError:
                pass
            if changed:
                try:
                    os.fsync(staging_root_fd)
                except OSError:
                    pass
        finally:
            try:
                fcntl.flock(staging_root_fd, fcntl.LOCK_UN)
            except OSError:
                pass

    def _discard_staging(self, chain: OpenedDirectory, staging_root_fd: int,
                         staging_name: str, staging_fd: int) -> None:
        if staging_fd < 0 or staging_root_fd < 0:
            return
        try:
            chain.verify()
            self._verify_staging_root(chain, staging_root_fd)
            verify_directory_entry(
                staging_root_fd, staging_name, staging_fd,
                len(self._root_parts) + 1)
            observed = os.fstat(staging_fd)
            current = os.stat(
                staging_name, dir_fd=staging_root_fd, follow_symlinks=False)
            if not self._same_inode(observed, current):
                return
            names = self._staging_children(staging_fd)
            if names is None:
                return
            for child in names:
                os.unlink(child, dir_fd=staging_fd)
            current = os.stat(
                staging_name, dir_fd=staging_root_fd, follow_symlinks=False)
            if self._same_inode(observed, current):
                os.rmdir(staging_name, dir_fd=staging_root_fd)
        except (OSError, WorkspacePathError):
            pass

    def create(self, skill_id: Any, content: Any) -> dict:
        """新建技能文件：只创建不覆盖，写入当前生效目录。

        目录缺失时按需创建；先在技能根同级的私有暂存区写满并 fsync，再以不覆盖
        的原子重命名发布。已有目标（包括空目录与半成品）始终拒绝覆盖，崩溃或失败
        不会在目标位置留下阻塞同 id 操作的空目录。
        """
        if not isinstance(skill_id, str) or not self.SKILL_ID.match(skill_id):
            raise ValueError("技能 id 只能包含小写字母、数字、下划线与连字符，且不超过 64 字符")
        if not isinstance(content, str):
            raise ValueError("技能正文必须是字符串")
        data = content.encode("utf-8")
        if len(data) > self.MAX_SKILL_BYTES:
            raise ValueError(f"技能正文不得超过 {self.MAX_SKILL_BYTES} 字节")
        if not data.strip():
            raise ValueError("技能正文不能为空")
        try:
            with open_workspace_chain(self.workspace, self._root_parts, create=True) as chain:
                staging_root_fd = -1
                staging_fd = -1
                staging_name: str | None = None
                staging_root_created = False
                published = False
                try:
                    chain.verify()
                    root_fd = chain.fd
                    if lstat_entry(root_fd, skill_id, len(self._root_parts) + 1) is not None:
                        raise ValueError("同名技能已存在，不会覆盖") from None
                    staging_root_fd, staging_root_created = self._open_staging_root(chain)
                    if os.fstat(root_fd).st_dev != os.fstat(staging_root_fd).st_dev:
                        raise OSError(errno.EXDEV, "技能暂存目录必须与技能目录位于同一文件系统")
                    self._cleanup_staging(staging_root_fd)
                    staging_name, staging_fd = self._new_staging_directory(staging_root_fd)

                    def verify_staging() -> None:
                        chain.verify()
                        self._verify_staging_root(chain, staging_root_fd)
                        verify_directory_entry(
                            staging_root_fd, staging_name, staging_fd,
                            len(self._root_parts) + 1)
                        if lstat_entry(
                                root_fd, skill_id, len(self._root_parts) + 1) is not None:
                            raise ValueError("同名技能已存在，不会覆盖")

                    verify_staging()
                    write_atomic_file(
                        staging_fd, "SKILL.md", data, 0o644, ".SKILL-",
                        verify=verify_staging)
                    os.fsync(staging_fd)
                    verify_staging()
                    try:
                        rename_noreplace(
                            staging_root_fd, staging_name, root_fd, skill_id)
                    except OSError as exc:
                        if exc.errno in {errno.EEXIST, errno.ENOTEMPTY}:
                            raise ValueError("同名技能已存在，不会覆盖") from None
                        raise
                    published = True
                    verify_directory_entry(
                        root_fd, skill_id, staging_fd,
                        len(self._root_parts) + 1)
                    # 发布后直接刷新已打开的目录描述符，不经路径重新打开。
                    os.fsync(root_fd)
                    os.fsync(staging_root_fd)
                    chain.verify()
                    for index, created in enumerate(chain.created, start=1):
                        if created:
                            os.fsync(chain.fd_at(index - 1))
                    if staging_root_created:
                        os.fsync(chain.parent_fd)
                finally:
                    if staging_name is not None and not published:
                        self._discard_staging(
                            chain, staging_root_fd, staging_name, staging_fd)
                    if staging_fd >= 0:
                        os.close(staging_fd)
                    if staging_root_fd >= 0:
                        os.close(staging_root_fd)
        except ValueError:
            raise
        except WorkspacePathError as error:
            if error.reason == "unsupported":
                raise OSError(WORKSPACE_FS_UNSUPPORTED) from None
            if error.reason == "symlink":
                raise OSError("技能目录不能是符号链接；请改为工作区内的普通目录") from None
            if error.reason in {"not_directory", "changed"}:
                raise OSError("技能目录必须是普通目录") from None
            if error.reason == "missing" and error.component_index == 0:
                raise OSError("工作区目录不存在") from None
            if error.reason == "not_regular":
                raise OSError("目标不是普通文件（拒绝符号链接）") from None
            raise OSError("无法访问技能目录") from None
        except OSError as exc:
            # 带 filename 的底层 I/O 错误：保留原始异常（含 errno 与 filename），
            # application.py 的 describe_failure 对带 filename 的异常返回固定中文原因，不含路径。
            # 无 filename 的固定文案安全拒绝（如暂存目录不安全）：保持原行为，提取 strerror。
            if exc.filename is not None:
                raise
            raise OSError(exc.strerror or str(exc) or "技能创建失败") from None
        fields = self._fields(content)
        return self._descriptor(
            skill_id, fields, hashlib.sha256(data).hexdigest(), len(data),
            source="workspace", overrides=self._readonly_layers(skill_id))

    def replace(self, skill_id: Any, content: Any, expected_digest: Any) -> dict:
        """按读取时的摘要修改已存在技能；摘要不一致即拒绝，避免覆盖外部修改。"""
        skill_id = self._existing_id(skill_id)
        if not isinstance(content, str):
            raise ValueError("技能正文必须是字符串")
        data = content.encode("utf-8")
        if len(data) > self.MAX_SKILL_BYTES:
            raise ValueError(f"技能正文不得超过 {self.MAX_SKILL_BYTES} 字节")
        if not data.strip():
            raise ValueError("技能正文不能为空")
        if not isinstance(expected_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_digest):
            raise ValueError("技能摘要格式无效")
        try:
            chain = open_workspace_chain(self.workspace, (*self._root_parts, skill_id))
        except WorkspacePathError as error:
            # 只读来源的判定先于工作区目录检查：工作区还没建技能目录时，用户碰到的
            # 是只读技能，而不是「目录不存在」。同名工作区技能存在时 lstat 成功，
            # 仍按工作区副本处理，不受只读层影响。
            if error.reason == "missing":
                if self._readonly_layer(skill_id):
                    raise ValueError("技能来自只读来源，不能修改；请在工作区新建同名技能覆盖它") from None
                raise ValueError("技能不存在或不可编辑") from None
            if error.reason == "unsupported":
                raise OSError(WORKSPACE_FS_UNSUPPORTED) from None
            if error.reason == "unreadable":
                raise OSError("无法访问技能目录") from None
            raise ValueError("技能目录必须是普通目录") from None
        with chain:
            try:
                chain.verify()
            except WorkspacePathError as error:
                if error.reason == "unsupported":
                    raise OSError(WORKSPACE_FS_UNSUPPORTED) from None
                raise ValueError("技能目录必须是普通目录") from None
            loaded = self._decode_skill(
                read_regular_file(chain.fd, "SKILL.md", self.MAX_SKILL_BYTES))
            if loaded is None:
                raise ValueError("技能文件不可读取或超过大小限制")
            if loaded[2] != expected_digest:
                raise ValueError("技能内容已变化，请刷新后重试")
            try:
                chain.verify()
                write_atomic_file(
                    chain.fd, "SKILL.md", data, 0o644, ".SKILL-",
                    verify=chain.verify)
            except WorkspacePathError as error:
                if error.reason == "unsupported":
                    raise OSError(WORKSPACE_FS_UNSUPPORTED) from None
                if error.reason == "not_regular":
                    raise OSError("目标不是普通文件（拒绝符号链接）") from None
                if error.reason == "invalid":
                    raise ValueError("技能路径越界") from None
                raise ValueError("技能目录必须是普通目录") from None
            except OSError as exc:
                if exc.filename is not None:
                    raise
                raise OSError(exc.strerror or str(exc) or "技能写入失败") from None
        fields = self._fields(content)
        return self._descriptor(
            skill_id, fields, hashlib.sha256(data).hexdigest(), len(data),
            source="workspace", overrides=self._readonly_layers(skill_id))

    def delete(self, skill_id: Any, expected_digest: Any) -> dict:
        """按读取摘要删除技能；只删仅含普通 SKILL.md 的目录，避免连带删用户文件。"""
        skill_id = self._existing_id(skill_id)
        if not isinstance(expected_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_digest):
            raise ValueError("技能摘要格式无效")
        try:
            chain = open_workspace_chain(self.workspace, (*self._root_parts, skill_id))
        except WorkspacePathError as error:
            # 同 replace：先说明只读来源，再处理缺失的工作区目录。
            if error.reason == "missing":
                if self._readonly_layer(skill_id):
                    raise ValueError("技能来自只读来源，不能删除") from None
                raise ValueError("技能不存在或不可删除") from None
            if error.reason == "unsupported":
                raise OSError(WORKSPACE_FS_UNSUPPORTED) from None
            if error.reason == "unreadable":
                raise OSError("无法访问技能目录") from None
            raise ValueError("技能目录必须是普通目录") from None
        with chain:
            try:
                chain.verify()
            except WorkspacePathError as error:
                if error.reason == "unsupported":
                    raise OSError(WORKSPACE_FS_UNSUPPORTED) from None
                raise ValueError("技能目录必须是普通目录") from None
            loaded = self._decode_skill(
                read_regular_file(chain.fd, "SKILL.md", self.MAX_SKILL_BYTES))
            if loaded is None:
                raise ValueError("技能文件不可读取或超过大小限制")
            if loaded[2] != expected_digest:
                raise ValueError("技能内容已变化，请刷新后重试")
            try:
                with os.scandir(chain.fd) as scan:
                    entries = [entry.name for entry in scan]
            except OSError as exc:
                if exc.filename is not None:
                    raise
                raise OSError(exc.strerror or str(exc) or "技能删除失败") from None
            if entries != ["SKILL.md"]:
                raise ValueError("技能目录还包含其他文件，请先手动清理后再删除")
            try:
                chain.verify()
                os.unlink("SKILL.md", dir_fd=chain.fd)
                chain.verify()
                os.rmdir(skill_id, dir_fd=chain.parent_fd)
                os.fsync(chain.parent_fd)
            except WorkspacePathError as error:
                if error.reason == "unsupported":
                    raise OSError(WORKSPACE_FS_UNSUPPORTED) from None
                raise ValueError("技能目录必须是普通目录") from None
            except OSError as exc:
                if exc.filename is not None:
                    raise
                raise OSError(exc.strerror or str(exc) or "技能删除失败") from None
        return {"id": skill_id, "digest": expected_digest}

    def load(self, ids: Any) -> tuple[str, list[dict]]:
        if ids is None:
            return "", []
        if not isinstance(ids, list) or len(ids) > 10 or any(not isinstance(i, str) for i in ids):
            raise ValueError("skillIds 必须是最多 10 项的字符串数组")
        if not ids:
            return "", []
        catalog = {skill["id"]: skill for skill in self.list()}
        selected, content = [], []
        for skill_id in dict.fromkeys(ids):
            if skill_id not in catalog:
                raise ValueError("技能不存在或不可读取")
            layer = self._skill_layer(catalog[skill_id])
            if not is_safe_component(skill_id) or layer is None:
                raise ValueError("技能路径越界")
            loaded = self._decode_skill(self._read_skill(skill_id, layer))
            if loaded is None:
                raise ValueError("技能文件不可读取或超过大小限制")
            body, _, digest = loaded
            if digest != catalog[skill_id]["digest"]:
                raise ValueError("技能文件已变化；请重新选择")
            descriptor = catalog[skill_id]
            skill_source = descriptor.get("source")
            if not isinstance(skill_source, str) or skill_source not in {"workspace", "user", "builtin"}:
                skill_source = ("user" if descriptor.get("user") else
                                "builtin" if descriptor.get("builtin") else "workspace")
            selected.append(descriptor)
            content.append(external_context_block(
                kind="skill", source=skill_source, identifier=skill_id, content=body))
        return "\n\n".join(content), selected


DEFAULT_ATTACHMENT_STORAGE_BYTES = 512 * 1024 * 1024
DEFAULT_ATTACHMENT_STORAGE_OBJECTS = 4096
_MAX_ATTACHMENT_STORAGE_LIMIT = 2**63 - 1


@dataclass(frozen=True)
class AttachmentStorageLimits:
    max_bytes: int = DEFAULT_ATTACHMENT_STORAGE_BYTES
    max_objects: int = DEFAULT_ATTACHMENT_STORAGE_OBJECTS


class AttachmentQuotaExceeded(ValueError):
    code = "ATTACHMENT_STORAGE_LIMIT"

    def __init__(self, limits: AttachmentStorageLimits, used_bytes: int, used_objects: int,
                 requested_bytes: int) -> None:
        self.data = {
            "code": self.code,
            "usedBytes": used_bytes,
            "limitBytes": limits.max_bytes,
            "requestedBytes": requested_bytes,
            "usedObjects": used_objects,
            "limitObjects": limits.max_objects,
            "requestedObjects": 1,
        }
        super().__init__("附件存储空间或对象数量已达到上限；请清理状态目录或调整内核配置")


def _stale_attachment(reference: dict) -> Exception:
    from boss_harness.rpc import RpcError

    return RpcError(-32011, "附件内容已变化，请重新读取附件并确认新的内容引用",
                    {"code": "STALE_ATTACHMENT", "currentRef": reference})


def _attachment_cursor_offset(cursor: Any, reference: dict, length: int) -> int:
    """Cursor payload binds thread, attachment and digest; malformed input is a client error."""
    try:
        if not isinstance(cursor, str) or not cursor.startswith("at1_") or len(cursor) > 2048:
            raise ValueError()
        encoded = cursor[4:]
        value = json.loads(decode_cursor_base64(encoded))
        if (not isinstance(value, list) or len(value) != 4
                or value[:3] != [reference["threadId"], reference["attachmentId"], reference["sha256"]]
                or type(value[3]) is not int or not 0 <= value[3] < length):
            raise ValueError()
        return value[3]
    except (ValueError, TypeError, UnicodeDecodeError, binascii.Error, RecursionError):
        raise ValueError("附件分页游标无效、归属不匹配或内容已变化") from None


def _attachment_path(path: Any, label: str) -> Path:
    try:
        raw = os.fspath(path)
    except TypeError:
        raise ValueError(f"{label}必须是有效路径") from None
    if not isinstance(raw, str) or not raw:
        raise ValueError(f"{label}不能为空")
    return _resolved_or_absolute(Path(raw))


def _attachment_roots_match(left: Path, right: Path) -> bool:
    if _attachment_storage_key(left) == _attachment_storage_key(right):
        return True
    try:
        return os.path.samefile(left, right)
    except OSError:
        return False


class _AttachmentRootBinding:
    def __init__(self, sessions_key: tuple[object, ...],
                 attachment_key: tuple[object, ...]) -> None:
        self.sessions_key = sessions_key
        self.attachment_key = attachment_key


_ATTACHMENT_ROOT_BINDINGS: dict[
    tuple[object, ...], _AttachmentRootBinding
] = {}
_ATTACHMENT_ROOT_BINDINGS_LOCK = threading.Lock()


def _bind_attachment_roots(sessions_key: tuple[object, ...],
                           attachment_key: tuple[object, ...]) -> _AttachmentRootBinding:
    """Bind one attachment root to exactly one session root for this process."""
    with _ATTACHMENT_ROOT_BINDINGS_LOCK:
        existing = _ATTACHMENT_ROOT_BINDINGS.get(sessions_key)
        if existing is not None:
            if existing.attachment_key != attachment_key:
                raise ValueError("同一会话根不能使用不同附件根")
            return existing
        for binding in _ATTACHMENT_ROOT_BINDINGS.values():
            if binding.attachment_key == attachment_key:
                raise ValueError("同一附件根不能归属不同会话根")
        binding = _AttachmentRootBinding(sessions_key, attachment_key)
        _ATTACHMENT_ROOT_BINDINGS[sessions_key] = binding
        return binding


class _AttachmentUsage:
    """同一附件目录在本进程内共享的增量配额账本。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._used_bytes = 0
        self._used_objects = 0

    def snapshot(self) -> tuple[int, int]:
        with self._lock:
            return self._used_bytes, self._used_objects

    def reset(self, used_bytes: int, used_objects: int) -> None:
        with self._lock:
            self._used_bytes = used_bytes
            self._used_objects = used_objects

    def retain(self, size: int) -> None:
        with self._lock:
            self._used_bytes += size
            self._used_objects += 1

    def release(self, size: int) -> None:
        with self._lock:
            self._used_bytes = max(0, self._used_bytes - size)
            self._used_objects = max(0, self._used_objects - 1)


_ATTACHMENT_USAGES: weakref.WeakValueDictionary[str, _AttachmentUsage] = (
    weakref.WeakValueDictionary()
)
_ATTACHMENT_USAGES_LOCK = threading.Lock()


def _attachment_usage(root: Path) -> _AttachmentUsage:
    key = _attachment_storage_key(root)
    with _ATTACHMENT_USAGES_LOCK:
        usage = _ATTACHMENT_USAGES.get(key)
        if usage is None:
            usage = _AttachmentUsage()
            _ATTACHMENT_USAGES[key] = usage
        return usage


class AttachmentStore:
    MAX_BYTES = 2 * 1024 * 1024
    EXTENSIONS = frozenset({".txt", ".md", ".json", ".csv", ".tsv", ".log"})
    MAX_STORAGE_BYTES_ENV = "BOSS_HARNESS_MAX_ATTACHMENT_STORAGE_BYTES"
    MAX_STORAGE_OBJECTS_ENV = "BOSS_HARNESS_MAX_ATTACHMENT_STORAGE_OBJECTS"
    # 正文读取单页预算与分块口径与工具结果、条目正文一致：2 MiB 附件经 JSON 转义
    # 后可能超过 8 MiB 帧，整份返回既绕过了单页预算，也没有可行动的恢复路径。
    DEFAULT_READ_CHARS = 16_384
    MAX_READ_CHARS = 32_768

    @staticmethod
    def _read_limit(name: str, default: int) -> int:
        # 空值或只有空白按未设置处理，与其余数值上限一致；首尾空白不影响合法数字的判定。
        value = (os.environ.get(name) or "").strip()
        if not value:
            return default
        if len(value) > 19 or not value.isascii() or not value.isdecimal():
            raise ValueError(f"{name} 必须是 1 至 {_MAX_ATTACHMENT_STORAGE_LIMIT} 的十进制整数")
        limit = int(value)
        if not 1 <= limit <= _MAX_ATTACHMENT_STORAGE_LIMIT:
            raise ValueError(f"{name} 必须是 1 至 {_MAX_ATTACHMENT_STORAGE_LIMIT} 的十进制整数")
        return limit

    @classmethod
    def limits_from_environment(cls) -> AttachmentStorageLimits:
        return AttachmentStorageLimits(
            cls._read_limit(cls.MAX_STORAGE_BYTES_ENV, DEFAULT_ATTACHMENT_STORAGE_BYTES),
            cls._read_limit(cls.MAX_STORAGE_OBJECTS_ENV, DEFAULT_ATTACHMENT_STORAGE_OBJECTS),
        )

    def __init__(self, sessions: SessionStore, root: Path, allowed_root: Path,
                 *, limits: AttachmentStorageLimits | None = None) -> None:
        self.sessions = sessions
        self.root = _attachment_path(root, "附件根路径")
        self.allowed_root = _resolved_or_absolute(allowed_root)
        self.limits = limits if limits is not None else self.limits_from_environment()
        if (not isinstance(self.limits, AttachmentStorageLimits)
                or type(self.limits.max_bytes) is not int or type(self.limits.max_objects) is not int
                or not 1 <= self.limits.max_bytes <= _MAX_ATTACHMENT_STORAGE_LIMIT
                or not 1 <= self.limits.max_objects <= _MAX_ATTACHMENT_STORAGE_LIMIT):
            raise ValueError("附件存储上限必须是正整数")
        sessions_root = getattr(self.sessions, "root", None)
        sessions_attachments_root = getattr(self.sessions, "attachments_root", None)
        if sessions_root is None or sessions_attachments_root is None:
            raise ValueError("会话存储缺少附件根")
        expected_root = _attachment_path(sessions_attachments_root, "会话附件根路径")
        if not _attachment_roots_match(self.root, expected_root):
            raise ValueError("附件根与会话附件根不一致")
        root_existed = os.path.lexists(self.root)
        ensure_private_directory(self.root)
        if not _attachment_roots_match(self.root, expected_root):
            if not root_existed:
                try:
                    self.root.rmdir()
                except OSError:
                    pass
            raise ValueError("附件根与会话附件根不一致")
        try:
            self._root_binding = _bind_attachment_roots(
                _attachment_storage_key(Path(sessions_root)),
                _attachment_storage_key(self.root))
        except ValueError:
            if not root_existed:
                try:
                    self.root.rmdir()
                except OSError:
                    pass
            raise
        self._usage = _attachment_usage(self.root)

        def prepare() -> None:
            used_bytes = used_objects = 0
            for path in self.root.iterdir():
                observed = path.lstat()
                if not stat.S_ISREG(observed.st_mode) or observed.st_nlink != 1:
                    raise ValueError("附件状态必须是普通文件")
                restrict_private_file(path)
                used_bytes += observed.st_size
                used_objects += 1
            self._usage.reset(used_bytes, used_objects)
            self.sessions.observe_attachment_deletions(self._usage.release)

        # 附件目录由本进程独占增删：同一规范化路径的实例共享配额账本与删除观察者。
        # 启动时在共享写事务内清理中断残留的临时对象，再全量校验并统计保留对象；
        # 运行期按实际发布与删除增量维护，避免每次 add 重扫目录。
        self.sessions.initialize_attachment_storage(prepare)

    @property
    def _used_bytes(self) -> int:
        return self._usage.snapshot()[0]

    @property
    def _used_objects(self) -> int:
        return self._usage.snapshot()[1]

    def _storage_usage(self) -> tuple[int, int]:
        # 目录本身仍每次校验；对象计数来自同一附件根共享的增量账本，外部改动由
        # 下次启动的全量校验纠正，读取路径也会按需收紧权限。
        try:
            root_stat = self.root.lstat()
        except FileNotFoundError:
            raise ValueError("附件目录不可用") from None
        if not stat.S_ISDIR(root_stat.st_mode) or root_stat.st_uid != os.getuid():
            raise ValueError("附件目录不可信，写入已停止")
        return self._usage.snapshot()

    def _read_object(self, digest: str, expected_bytes: int) -> bytes | None:
        path = self.root / digest
        try:
            observed = path.lstat()
        except FileNotFoundError:
            return None
        if (not stat.S_ISREG(observed.st_mode) or observed.st_uid != os.getuid()
                or observed.st_nlink != 1 or observed.st_size != expected_bytes):
            raise ValueError("附件内容已损坏；请重新添加")
        restrict_private_file(path)
        descriptor = -1
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
            opened = os.fstat(descriptor)
            if ((opened.st_dev, opened.st_ino) != (observed.st_dev, observed.st_ino)
                    or not stat.S_ISREG(opened.st_mode) or opened.st_uid != os.getuid()
                    or opened.st_nlink != 1 or opened.st_size != expected_bytes):
                raise ValueError("附件内容已损坏；请重新添加")
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = -1
                data = handle.read(self.MAX_BYTES + 1)
        except OSError:
            raise ValueError("附件内容不可读取；请重新添加") from None
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        if (len(data) != expected_bytes or hashlib.sha256(data).hexdigest() != digest):
            raise ValueError("附件内容已损坏；请重新添加")
        return data

    def _publish_object(self, digest: str, data: bytes, on_published: Callable[[], None]) -> None:
        existing = self._read_object(digest, len(data))
        if existing is not None:
            return
        used_bytes, used_objects = self._storage_usage()
        exceeds_bytes = used_bytes + len(data) > self.limits.max_bytes
        exceeds_objects = used_objects + 1 > self.limits.max_objects
        if exceeds_bytes or exceeds_objects:
            raise AttachmentQuotaExceeded(self.limits, used_bytes, used_objects, len(data))

        temporary = self.root / ("tmp-" + uuid.uuid4().hex)
        try:
            descriptor = open_private_file(temporary, os.O_WRONLY | os.O_EXCL)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.root / digest)
            # 对象已落盘：先记账再回调；后续失败由清理路径在实际删除对象时释放配额。
            self._usage.retain(len(data))
            on_published()
        finally:
            temporary.unlink(missing_ok=True)

    def add(self, thread_id: str, path: str) -> dict:
        self.sessions.require_thread(thread_id)
        if not isinstance(path, str) or not path:
            raise ValueError("path 必须是工作区内的文本文件")
        source = _resolved_or_absolute(self.allowed_root / path)
        relative = (source.relative_to(self.allowed_root)
                    if source.is_relative_to(self.allowed_root) else None)
        if (relative is None or source.suffix.casefold() not in self.EXTENSIONS
                or any(p in {".git", "node_modules", ".venv", ".boss-cli", ".boss-harness"}
                       or p.startswith(".env")
                       for p in (part.casefold() for part in relative.parts))):
            raise ValueError("附件必须是工作区内支持的文本文件")
        # 工作区文件可能来自外部仓库：目录、FIFO 与设备文件同样能匹配扩展名。
        # 非阻塞打开避免 FIFO 卡住单线程派发，再按描述符确认是普通文件。
        try:
            descriptor = os.open(source, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
        except OSError:
            raise ValueError("附件必须是工作区内可读取的普通文本文件") from None
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise ValueError("附件必须是工作区内的普通文本文件")
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = -1
                data = handle.read(self.MAX_BYTES + 1)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        if len(data) > self.MAX_BYTES:
            raise ValueError("文本附件不得超过 2 MiB")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            # 编解码器原文带字节位置，随 Python 版本变化；附件要求是稳定的产品条件。
            raise ValueError("文本附件必须是 UTF-8 文本") from None
        digest = hashlib.sha256(data).hexdigest()
        # 文件名来自工作区（可能由外部仓库或下载提供），Linux 上还可能带
        # surrogateescape 产生的孤立代理项；降级后再进入持久记录与协议响应。
        attachment = {"id": uuid.uuid4().hex, "name": wire_text(source.name), "digest": digest,
                      "bytes": len(data), "mediaType": "text/plain; charset=utf-8"}
        published = False

        def mark_published() -> None:
            nonlocal published
            published = True

        try:
            self.sessions.append_attachment(
                thread_id, Entry(type="attachment", payload=attachment),
                lambda: self._publish_object(digest, data, mark_published),
            )
        except BaseException:
            if published:
                try:
                    self.sessions.cleanup_unreferenced_attachments([digest])
                except Exception:
                    # 清理失败时对象可能仍在；配额只按实际删除记账，留待下次启动校正。
                    pass
            raise
        return attachment

    def read(self, thread_id: str, attachment_id: str, *, include_content: bool = True) -> dict:
        return self._read_from_entries(thread_id, attachment_id, self.sessions.read_entries(thread_id),
                                       include_content=include_content)

    def read_chunk(self, thread_id: str, attachment_id: str, *, cursor: str | None = None,
                   limit: int = DEFAULT_READ_CHARS, sha256: str | None = None) -> dict:
        """Bounded body read; cursors bind the attachment digest so versions never mix.

        ``sha256`` is only supplied when continuing from a cursor (the client cannot
        know it before the first read). The returned ``contentRef`` carries the full
        length so clients can page deterministically and detect a replaced attachment.
        """
        if type(limit) is not int or not 1 <= limit <= self.MAX_READ_CHARS:
            raise ValueError(f"limit 必须是 1 到 {self.MAX_READ_CHARS} 的整数")
        item = self._attachment_entry(thread_id, attachment_id)
        data = self._read_object(item["digest"], item["bytes"])
        if data is None:
            raise ValueError("附件内容已损坏；请重新添加")
        text = _decode_attachment_text(data)
        reference = {"threadId": thread_id, "attachmentId": item["id"], "name": item["name"],
                     "sha256": item["digest"], "byteLength": item["bytes"],
                     "characterLength": len(text)}
        offset = 0
        if sha256 is not None:
            if not isinstance(sha256, str) or re.fullmatch(r"[a-f0-9]{64}", sha256) is None:
                raise ValueError("sha256 必须是附件内容引用中的 64 位小写十六进制摘要")
            if sha256 != item["digest"]:
                raise _stale_attachment(reference)
        if cursor is not None:
            offset = _attachment_cursor_offset(cursor, reference, len(text))
        end = min(offset + limit, len(text))
        next_cursor = None
        if end < len(text):
            raw = json.dumps([thread_id, item["id"], item["digest"], end],
                             ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            next_cursor = "at1_" + base64.urlsafe_b64encode(raw).decode().rstrip("=")
        return {"text": wire_text(text[offset:end]), "offset": offset, "nextCursor": next_cursor,
                "contentRef": reference}

    def _attachment_entry(self, thread_id: str, attachment_id: str) -> dict:
        entries = self.sessions.read_entries(thread_id)
        return self._attachment_from_entries(thread_id, attachment_id, entries)

    def _attachment_from_entries(self, thread_id: str, attachment_id: str, entries: list[dict]) -> dict:
        item = next((entry["payload"] for entry in entries
                     if entry["type"] == "attachment" and entry["payload"].get("id") == attachment_id), None)
        if item is None:
            raise ValueError("附件不属于该会话")
        # 摘要会拼进对象路径，必须是字符串：只对 str() 后的副本做正则会放过整数摘要，
        # 随后 Path / int 抛 TypeError，整条读取路径变成内部错误。
        digest = item.get("digest")
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("附件记录已损坏；请重新添加")
        # 持久记录不可信：名称会进入用户消息里的附件标签，字节数决定对象定位。字段缺失
        # 或类型不符时按记录损坏处理，避免 KeyError 变成内部错误，也避免把 repr 写进提示词。
        name, size = item.get("name"), item.get("bytes")
        if (not isinstance(name, str) or not name or len(name) > 1024
                or type(size) is not int or not 0 <= size <= self.MAX_BYTES):
            raise ValueError("附件记录已损坏；请重新添加")
        # 旧记录或跨平台写入的名称可能含孤立代理项；响应帧与提示词都必须可编码。
        return {**item, "name": wire_text(name)}

    def _read_from_entries(self, thread_id: str, attachment_id: str, entries: list[dict], *,
                           include_content: bool = True) -> dict:
        item = self._attachment_from_entries(thread_id, attachment_id, entries)
        result = dict(item)
        if include_content:
            data = self._read_object(item["digest"], item["bytes"])
            if data is None:
                raise ValueError("附件内容已损坏；请重新添加")
            result["content"] = _decode_attachment_text(data)
        return result

    def context(self, thread_id: str, ids: Any, *, entries: list[dict] | None = None) -> tuple[str, list[dict]]:
        if ids is None:
            return "", []
        if not isinstance(ids, list) or len(ids) > 10 or any(not isinstance(i, str) for i in ids):
            raise ValueError("attachmentIds 必须是最多 10 项的字符串数组")
        attachment_ids = list(dict.fromkeys(ids))
        if not attachment_ids:
            return "", []
        if entries is None:
            entries = self.sessions.read_entries(thread_id)
        else:
            self.sessions.require_thread(thread_id)
        attachments = []
        content_parts = []
        content_bytes = 0
        for attachment_id in attachment_ids:
            attachment = self._read_from_entries(thread_id, attachment_id, entries)
            # 名称与正文都来自外部文件：统一封装转义属性并以不可由正文伪造的边界
            # 标明来源，避免名称或正文伪造出额外的提示词块。
            part = external_context_block(
                kind="attachment", source="attachment",
                identifier=attachment["name"], content=attachment["content"])
            # 与 add() 同一口径：2 MiB 限制的是附件正文本身。标签和分隔符只是提示词里的
            # 定位信息，若计入额度，add() 刚接受的满额文件会因名称长度而永远进不了回合。
            content_bytes += attachment["bytes"]
            if content_bytes > self.MAX_BYTES:
                raise ValueError("本回合附件正文总大小超过 2 MiB")
            attachments.append(attachment)
            content_parts.append(part)
        content = "\n\n".join(content_parts)
        return content, [{k: v for k, v in a.items() if k != "content"} for a in attachments]
