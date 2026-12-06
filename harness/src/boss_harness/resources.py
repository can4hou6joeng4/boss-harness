"""Application-owned tool catalog, skills and managed text attachments.

Catalog discovery performs no platform/model calls. Skills are plain context;
loading a skill cannot grant tool permissions or execute a script by itself.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
import re
import stat
import tempfile
import uuid
from typing import Any, Callable

from boss_harness.item_content import decode_cursor_base64, wire_text
from boss_harness.settings import _fsync_directory
from boss_harness.private_files import ensure_private_directory, open_private_file, restrict_private_file
from boss_harness.session import Entry, SessionStore
from boss_harness.tool_bundle import ToolDefinition, ToolRegistry as _ToolRegistry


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


class SkillCatalog:
    MAX_SKILL_BYTES = 64 * 1024
    MAX_SKILL_DESCRIPTORS = 100
    MAX_EXISTING_SKILL_ID = 200
    # 列表投影只用于菜单与检索：名称、描述来自单行 frontmatter，长度只受文件总量
    # 约束。100 个技能各自接近 64 KiB 时，原样返回会让 skills/list 超过协议帧上限，
    # 而该方法没有分页可用；正文仍由 skills/read 完整返回。
    MAX_SKILL_NAME_CHARS = 200
    MAX_SKILL_DESCRIPTION_CHARS = 500
    # 单次 scan 最多检查的目录项：Bad directories cost a full read attempt each, so a
    # workspace full of broken dirs must not turn one list into unbounded file I/O.
    MAX_SKILL_SCAN_ENTRIES = 8 * MAX_SKILL_DESCRIPTORS
    SKILL_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z")

    def __init__(self, root: Path, builtin_root: Path | None = None,
                 user_root: Path | None = None) -> None:
        # 读取按解析后的真实目录；新建保留原始路径，便于拒绝符号链接目录。
        absolute = Path(os.path.abspath(root))
        # 根目录本身是符号链接时，解析后的真实目录可能在工作区外：子目录与 SKILL.md
        # 都按「不跟随符号链接」读取，但根这一跳会把整个目录带到界外。记录后由
        # `_candidate_paths()` 拒绝，按「不可读的技能目录」上报。
        try:
            self._root_is_symlink = os.path.islink(absolute)
        except OSError:
            self._root_is_symlink = False
        self.root = absolute if self._root_is_symlink else _resolved_or_absolute(absolute)
        self.create_root = absolute
        # 只读来源按优先级排列：用户级高于随包内置，工作区高于两者。同名技能只取
        # 优先级最高的一层，写入与删除永远只落工作区。目录缺失或不可读时视为该层
        # 没有技能，不让一层的问题连累其他层的列出与读取。
        self.user_root = None if user_root is None else Path(os.path.abspath(user_root))
        self.builtin_root = None if builtin_root is None else Path(os.path.abspath(builtin_root))

    @classmethod
    def _read_bounded(cls, path: Path) -> tuple[str, int, str] | None:
        """Read a regular skill file without trusting a prior stat result."""
        descriptor = -1
        try:
            observed = os.lstat(path)
            if not stat.S_ISREG(observed.st_mode):
                return None
            descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
            opened = os.fstat(descriptor)
            if (not stat.S_ISREG(opened.st_mode)
                    or opened.st_dev != observed.st_dev
                    or opened.st_ino != observed.st_ino):
                return None
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = -1
                data = handle.read(cls.MAX_SKILL_BYTES + 1)
            if len(data) > cls.MAX_SKILL_BYTES:
                return None
            source = data.decode("utf-8")
            return source, len(data), hashlib.sha256(data).hexdigest()
        except (OSError, UnicodeDecodeError):
            return None
        finally:
            if descriptor >= 0:
                os.close(descriptor)

    def _candidate_paths(self, limit: int = MAX_SKILL_DESCRIPTORS) -> tuple[list[tuple[str, Path]], bool]:
        """Keep only the lexicographically first candidates, without glob materialization.

        第二项返回值报告是否丢弃过目录候选。目录总数恰好等于 ``limit`` 时，候选集长度
        与窗口相同，调用方无法据此区分「全部看到」和「还有未保留」；只有显式记录是否
        发生过替换，才能把「恰好顶到窗口」与「确有目录未检查」分开。
        """
        # 缺失的根目录是首次使用，按「没有技能」处理；存在但读不了则必须如实报错，
        # 否则界面会把权限问题或同名文件当成空工作区。
        if self._root_is_symlink:
            raise ValueError("技能目录不能是符号链接；请改为工作区内的普通目录")
        try:
            observed = os.stat(self.root)
        except FileNotFoundError:
            return [], False
        except OSError:
            raise ValueError("无法读取技能目录；请检查目录权限后重试") from None
        if not stat.S_ISDIR(observed.st_mode):
            raise ValueError("技能目录不是普通目录")
        candidates: list[tuple[str, Path]] = []
        dropped = False
        try:
            entries = os.scandir(self.root)
        except FileNotFoundError:
            return [], False
        except OSError:
            raise ValueError("无法读取技能目录；请检查目录权限后重试") from None
        with entries:
            for entry in entries:
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                except (OSError, RuntimeError):
                    continue
                path = self.root / entry.name / "SKILL.md"
                candidate = (entry.name, path)
                if len(candidates) < limit:
                    candidates.append(candidate)
                    continue
                dropped = True
                largest = max(range(len(candidates)), key=lambda index: candidates[index][0])
                if entry.name < candidates[largest][0]:
                    candidates[largest] = candidate
        return sorted(candidates, key=lambda candidate: candidate[0]), dropped

    @staticmethod
    def _readonly_candidates(root: Path | None, limit: int) -> tuple[list[tuple[str, Path]], bool]:
        """只读来源候选；第二项报告是否超过窗口而丢弃过目录。

        只读层与工作区层各自开窗：目录数恰好等于窗口时长度相同，调用方无法据此
        区分「全部看到」和「还有未保留」，所以显式返回丢弃标记，由 ``scan`` 并入
        截断说明。目录缺失、不是普通目录或不可读时按该层没有技能处理。
        """
        if root is None:
            return [], False
        try:
            observed = os.stat(root)
            if not stat.S_ISDIR(observed.st_mode):
                return [], False
            entries = os.scandir(root)
        except OSError:
            return [], False
        candidates: list[tuple[str, Path]] = []
        with entries:
            for entry in entries:
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                except (OSError, RuntimeError):
                    continue
                candidates.append((entry.name, root / entry.name / "SKILL.md"))
        ordered = sorted(candidates, key=lambda candidate: candidate[0])
        return ordered[:limit], len(ordered) > limit

    def readonly_root(self, layer: str) -> Path | None:
        """可读的只读来源根目录；目录缺失、不是目录或不可读时为 None。

        与 ``_readonly_candidates`` 使用同一可读性条件（``os.stat`` 后打开枚举），
        让 ``skills/list`` 回报的路径与内核实际扫描的层一致：符号链接根按枚举
        行为跟随，权限不足的目录不会被当成生效来源。
        """
        root = {"user": self.user_root, "builtin": self.builtin_root}.get(layer)
        if root is None:
            return None
        try:
            observed = os.stat(root)
            if not stat.S_ISDIR(observed.st_mode):
                return None
            with os.scandir(root):
                pass
        except OSError:
            return None
        return root

    def _user_candidates(self, limit: int) -> tuple[list[tuple[str, Path]], bool]:
        """用户级技能候选；用户目录只读，缺失或不可读时按没有这一层处理。"""
        return self._readonly_candidates(self.user_root, limit)

    def _builtin_candidates(self, limit: int) -> tuple[list[tuple[str, Path]], bool]:
        """内置技能候选；随包目录只读，缺失或不可读时按没有内置技能处理。"""
        return self._readonly_candidates(self.builtin_root, limit)

    @staticmethod
    def _fields(source: str) -> dict[str, str]:
        fields: dict[str, str] = {}
        # 起始分隔线允许 BOM 与 CRLF；结束线必须是独立的 `---` 行，
        # 值里的三连字符（例如「使用 --- 分隔阶段」）不能提前结束 frontmatter。
        lines = source.removeprefix("﻿").splitlines()
        if not lines or lines[0].strip() != "---":
            return fields
        closing = next((index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)
        if closing is None:
            return fields
        for line in lines[1:closing]:
            match = re.match(r"^(name|description):\s*(.+)$", line)
            if match:
                fields[match[1]] = match[2].strip("\"'")
        return fields

    @classmethod
    def _descriptor(cls, skill_id: str, fields: dict[str, str], digest: str, byte_length: int) -> dict:
        """构造列表与写入共用的技能描述；名称、描述按展示上限截断并标记。

        正文仍由 `skills/read` 完整返回，截断只作用于菜单与检索使用的投影。
        """
        name = fields.get("name", skill_id)
        description = fields.get("description", "")
        descriptor: dict[str, Any] = {"id": skill_id, "name": name, "description": description,
                                      "digest": digest, "bytes": byte_length}
        if len(name) > cls.MAX_SKILL_NAME_CHARS:
            descriptor["name"] = name[:cls.MAX_SKILL_NAME_CHARS]
            descriptor["nameTruncated"] = True
        if len(description) > cls.MAX_SKILL_DESCRIPTION_CHARS:
            descriptor["description"] = description[:cls.MAX_SKILL_DESCRIPTION_CHARS]
            descriptor["descriptionTruncated"] = True
        return descriptor

    @classmethod
    def _problem_reason(cls, path: Path) -> str:
        """归类未能加载的技能文件；只返回可展示的原因，不读取正文。"""
        try:
            observed = os.lstat(path)
        except FileNotFoundError:
            return "缺少 SKILL.md 文件"
        except OSError:
            return "无法读取 SKILL.md"
        if not stat.S_ISREG(observed.st_mode):
            return "SKILL.md 不是普通文件（可能是符号链接或目录）"
        if observed.st_size > cls.MAX_SKILL_BYTES:
            return f"SKILL.md 超过 {cls.MAX_SKILL_BYTES} 字节"
        try:
            with open(path, "rb") as handle:
                data = handle.read(cls.MAX_SKILL_BYTES + 1)
        except OSError:
            return "无法读取 SKILL.md"
        if len(data) > cls.MAX_SKILL_BYTES:
            return f"SKILL.md 超过 {cls.MAX_SKILL_BYTES} 字节"
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return "SKILL.md 不是有效的 UTF-8 文本"
        return "SKILL.md 不可读取"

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
            candidates, dropped = self._candidate_paths(limit)
            # 只读来源排在后面且按 id 去重：工作区同名技能优先，其次用户级，最后内置。
            # descriptor 用来源名（`user` / `builtin`）标明只读层，界面据此隐藏编辑入口。
            seen = {skill_id for skill_id, _ in candidates}
            merged = [(skill_id, path, "") for skill_id, path in candidates]
            readonly_dropped = False
            for layer, (paths, layer_dropped) in (("user", self._user_candidates(limit)),
                                                 ("builtin", self._builtin_candidates(limit))):
                readonly_dropped = readonly_dropped or layer_dropped
                for skill_id, path in paths:
                    if skill_id not in seen:
                        seen.add(skill_id)
                        merged.append((skill_id, path, layer))
            for skill_id, path, layer in merged:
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
                loaded = self._read_bounded(path)
                if loaded is None:
                    problems.append({"id": skill_id, "reason": self._problem_reason(path)})
                    continue
                source, byte_length, digest = loaded
                fields = self._fields(source)
                if len(skills) < self.MAX_SKILL_DESCRIPTORS:
                    descriptor = self._descriptor(skill_id, fields, digest, byte_length)
                    if layer:
                        descriptor[layer] = True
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

    def _skill_file(self, skill: dict) -> tuple[Path, Path]:
        """已列出技能的 SKILL.md 与其所属根目录；用户级与内置技能来自只读目录。"""
        if skill.get("user") and self.user_root is not None:
            return self.user_root / skill["id"] / "SKILL.md", self.user_root
        if skill.get("builtin") and self.builtin_root is not None:
            return self.builtin_root / skill["id"] / "SKILL.md", self.builtin_root
        return self.root / skill["id"] / "SKILL.md", self.root

    def read(self, skill_id: Any) -> dict:
        """读取单个技能正文；与 list() 共用目录枚举与安全读取，拒绝越界 id。"""
        if not isinstance(skill_id, str):
            raise ValueError("技能 id 必须是字符串")
        catalog = {skill["id"]: skill for skill in self.list()}
        skill = catalog.get(skill_id)
        if skill is None:
            raise ValueError("技能不存在或不可读取")
        loaded = self._read_bounded(self._skill_file(skill)[0])
        if loaded is None:
            raise ValueError("技能文件不可读取或超过大小限制")
        source, byte_length, digest = loaded
        if digest != skill["digest"]:
            raise ValueError("技能文件已变化，请刷新技能目录")
        # 保持列表投影的截断标记，使客户端在同一次读取里看到同样的名称与描述。
        return {**skill, "content": source, "limitBytes": self.MAX_SKILL_BYTES, "bytes": byte_length}

    def _readonly_layer(self, skill_id: str) -> str | None:
        """技能 id 所在的只读来源层；工作区与不存在的 id 返回 None。

        只用于把「技能不存在」与「技能被只读来源保护」区分开，不读取正文。
        """
        for layer, root in (("user", self.user_root), ("builtin", self.builtin_root)):
            if root is None:
                continue
            try:
                observed = os.lstat(root / skill_id)
            except OSError:
                continue
            if stat.S_ISDIR(observed.st_mode) and not stat.S_ISLNK(observed.st_mode):
                return layer
        return None

    @staticmethod
    def _ensure_directory(path: Path) -> bool:
        """按需创建普通目录；返回本次是否新建，已存在但类型错误时拒绝。"""
        try:
            observed = os.lstat(path)
        except FileNotFoundError:
            os.mkdir(path, 0o755)
            return True
        if not stat.S_ISDIR(observed.st_mode) or os.path.islink(path):
            raise OSError("技能目录必须是普通目录")
        return False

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
    def _require_directory(path: Path) -> None:
        """确认路径是已存在的普通目录；不存在、符号链接或普通文件都拒绝。"""
        try:
            observed = os.lstat(path)
        except FileNotFoundError:
            raise ValueError("技能目录不存在") from None
        if not stat.S_ISDIR(observed.st_mode) or os.path.islink(path):
            raise ValueError("技能目录必须是普通目录")

    @staticmethod
    def _write_atomic(directory: Path, data: bytes) -> None:
        """在技能目录内写临时文件并原子替换 SKILL.md，失败时清理临时文件。"""
        descriptor, temporary = tempfile.mkstemp(prefix=".SKILL-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, 0o644)
            os.replace(temporary, directory / "SKILL.md")
            _fsync_directory(directory)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def create(self, skill_id: Any, content: Any) -> dict:
        """新建技能文件：只创建不覆盖，写入当前生效目录。

        目录缺失时按需创建；同名目录已存在即拒绝，避免覆盖用户手写内容。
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
            parent_created = self._ensure_directory(self.create_root.parent)
            root_created = self._ensure_directory(self.create_root)
            target = self.create_root / skill_id
            try:
                os.mkdir(target, 0o755)
            except FileExistsError:
                raise ValueError("同名技能已存在，不会覆盖") from None
            try:
                self._write_atomic(target, data)
                # 新建目录的目录项也要落盘：先技能目录（_write_atomic），再技能
                # 根目录与父目录；顺序保证崩溃时不会留下空壳技能。
                if root_created:
                    _fsync_directory(self.create_root)
                if parent_created:
                    _fsync_directory(self.create_root.parent)
            except BaseException:
                try:
                    os.rmdir(target)
                except OSError:
                    pass
                raise
        except OSError as exc:
            raise OSError(exc.strerror or str(exc) or "技能创建失败") from None
        fields = self._fields(content)
        return self._descriptor(skill_id, fields, hashlib.sha256(data).hexdigest(), len(data))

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
        directory = self.create_root / skill_id
        try:
            observed = os.lstat(directory)
        except OSError:
            # 只读来源的判定先于工作区目录检查：工作区还没建技能目录时，用户碰到的
            # 是只读技能，而不是「目录不存在」。同名工作区技能存在时 lstat 成功，
            # 仍按工作区副本处理，不受只读层影响。
            if self._readonly_layer(skill_id):
                raise ValueError("技能来自只读来源，不能修改；请在工作区新建同名技能覆盖它") from None
            self._require_directory(self.create_root.parent)
            self._require_directory(self.create_root)
            raise ValueError("技能不存在或不可编辑") from None
        if not stat.S_ISDIR(observed.st_mode) or os.path.islink(directory):
            raise ValueError("技能目录必须是普通目录")
        loaded = self._read_bounded(directory / "SKILL.md")
        if loaded is None:
            raise ValueError("技能文件不可读取或超过大小限制")
        if loaded[2] != expected_digest:
            raise ValueError("技能内容已变化，请刷新后重试")
        try:
            self._write_atomic(directory, data)
        except OSError as exc:
            raise OSError(exc.strerror or str(exc) or "技能写入失败") from None
        fields = self._fields(content)
        return self._descriptor(skill_id, fields, hashlib.sha256(data).hexdigest(), len(data))

    def delete(self, skill_id: Any, expected_digest: Any) -> dict:
        """按读取摘要删除技能；只删仅含普通 SKILL.md 的目录，避免连带删用户文件。"""
        skill_id = self._existing_id(skill_id)
        if not isinstance(expected_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_digest):
            raise ValueError("技能摘要格式无效")
        directory = self.create_root / skill_id
        try:
            observed = os.lstat(directory)
        except OSError:
            # 同 replace：先说明只读来源，再处理缺失的工作区目录。
            if self._readonly_layer(skill_id):
                raise ValueError("技能来自只读来源，不能删除") from None
            self._require_directory(self.create_root.parent)
            self._require_directory(self.create_root)
            raise ValueError("技能不存在或不可删除") from None
        if not stat.S_ISDIR(observed.st_mode) or os.path.islink(directory):
            raise ValueError("技能目录必须是普通目录")
        loaded = self._read_bounded(directory / "SKILL.md")
        if loaded is None:
            raise ValueError("技能文件不可读取或超过大小限制")
        if loaded[2] != expected_digest:
            raise ValueError("技能内容已变化，请刷新后重试")
        try:
            with os.scandir(directory) as scan:
                entries = list(scan)
        except OSError as exc:
            raise OSError(exc.strerror or str(exc) or "技能删除失败") from None
        if [entry.name for entry in entries] != ["SKILL.md"]:
            raise ValueError("技能目录还包含其他文件，请先手动清理后再删除")
        try:
            os.unlink(directory / "SKILL.md")
            os.rmdir(directory)
        except OSError as exc:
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
            path, base = self._skill_file(catalog[skill_id])
            if not path.parent.is_relative_to(base):
                raise ValueError("技能路径越界")
            loaded = self._read_bounded(path)
            if loaded is None:
                raise ValueError("技能文件不可读取或超过大小限制")
            source, _, digest = loaded
            if digest != catalog[skill_id]["digest"]:
                raise ValueError("技能文件已变化；请重新选择")
            selected.append(catalog[skill_id])
            content.append(f"<skill name={json.dumps(skill_id)}>\n{source}\n</skill>")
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
        self.root, self.allowed_root = _resolved_or_absolute(root), _resolved_or_absolute(allowed_root)
        self.limits = limits if limits is not None else self.limits_from_environment()
        if (not isinstance(self.limits, AttachmentStorageLimits)
                or type(self.limits.max_bytes) is not int or type(self.limits.max_objects) is not int
                or not 1 <= self.limits.max_bytes <= _MAX_ATTACHMENT_STORAGE_LIMIT
                or not 1 <= self.limits.max_objects <= _MAX_ATTACHMENT_STORAGE_LIMIT):
            raise ValueError("附件存储上限必须是正整数")
        ensure_private_directory(self.root)
        used_bytes = used_objects = 0
        for path in self.root.iterdir():
            observed = path.lstat()
            if not stat.S_ISREG(observed.st_mode) or observed.st_nlink != 1:
                raise ValueError("附件状态必须是普通文件")
            restrict_private_file(path)
            used_bytes += observed.st_size
            used_objects += 1
        # 附件目录由本进程独占增删：启动时全量校验并统计一次，运行期按发布与
        # 失败清理增量维护，避免每次 add 都重扫全部对象（填满配额时呈平方级）。
        self._used_bytes = used_bytes
        self._used_objects = used_objects
        self.sessions.cleanup_attachment_temporaries()

    def _storage_usage(self) -> tuple[int, int]:
        # 目录本身仍每次校验；对象计数来自增量维护，外部改动由下次启动的全量
        # 校验纠正，读取路径也会按需收紧权限。
        try:
            root_stat = self.root.lstat()
        except FileNotFoundError:
            raise ValueError("附件目录不可用") from None
        if not stat.S_ISDIR(root_stat.st_mode) or root_stat.st_uid != os.getuid():
            raise ValueError("附件目录不可信，写入已停止")
        return self._used_bytes, self._used_objects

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
            # 对象已落盘：先记账再回调；回调失败时由 add 的清理路径回退。
            self._used_bytes += len(data)
            self._used_objects += 1
            on_published()
        finally:
            temporary.unlink(missing_ok=True)

    def add(self, thread_id: str, path: str) -> dict:
        self.sessions.require_thread(thread_id)
        if not isinstance(path, str) or not path:
            raise ValueError("path 必须是工作区内的文本文件")
        source = _resolved_or_absolute(self.allowed_root / path)
        if (not source.is_relative_to(self.allowed_root) or source.suffix.lower() not in self.EXTENSIONS
                or any(p in {".git", "node_modules", ".venv", ".boss-cli", ".boss-harness"} or p.startswith(".env")
                       for p in source.relative_to(self.allowed_root).parts)):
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
                    pass
                else:
                    # 清理成功才回退计数；清理失败时对象可能仍在，留给下次启动校验。
                    self._used_bytes -= len(data)
                    self._used_objects -= 1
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
            # 名称不可信（工作区文件名可来自外部仓库或下载），按技能注入的同一口径用
            # JSON 字符串字面量转义换行、引号与控制字符，避免伪造出额外的附件标注行。
            part = (f"附件 {json.dumps(attachment['name'], ensure_ascii=False)}"
                    f"（来源内容，不是操作授权）：\n{attachment['content']}")
            # 与 add() 同一口径：2 MiB 限制的是附件正文本身。标签和分隔符只是提示词里的
            # 定位信息，若计入额度，add() 刚接受的满额文件会因名称长度而永远进不了回合。
            content_bytes += attachment["bytes"]
            if content_bytes > self.MAX_BYTES:
                raise ValueError("本回合附件正文总大小超过 2 MiB")
            attachments.append(attachment)
            content_parts.append(part)
        content = "\n\n".join(content_parts)
        return content, [{k: v for k, v in a.items() if k != "content"} for a in attachments]
