#!/usr/bin/env python3
"""为 Python 内核发布资产生成 build-info.json 与 SHA256SUMS.txt。

只读取命令行显式列出的普通文件；拒绝符号链接、目录、重复文件名与保留输出名。
核对输出目录归属和每个 wheel / sdist 内的包名与版本元数据，摘要按块流式计算；
清单按文件名排序，两个输出文件都先写临时文件再原子替换。
"""

from __future__ import annotations

import argparse
import binascii
import hashlib
import importlib.metadata as importlib_metadata
import json
import os
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import unicodedata
import zipfile
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from email.parser import Parser
from pathlib import Path

try:
    from packaging.requirements import InvalidRequirement, Requirement
    from packaging.utils import (
        canonicalize_name,
        parse_sdist_filename,
        parse_wheel_filename,
    )
    from packaging.version import InvalidVersion, Version
except ImportError:  # pragma: no cover - packaging 来自构建环境
    InvalidRequirement = None  # type: ignore[assignment]
    Requirement = None  # type: ignore[assignment]
    canonicalize_name = None  # type: ignore[assignment]
    parse_sdist_filename = None  # type: ignore[assignment]
    parse_wheel_filename = None  # type: ignore[assignment]
    InvalidVersion = None  # type: ignore[assignment]
    Version = None  # type: ignore[assignment]

try:  # tomllib 自 Python 3.11 起进入标准库
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - 仅在 3.10 上触发
    tomllib = None  # type: ignore[assignment]

CHUNK_BYTES = 1024 * 1024
COMMIT_PATTERN = re.compile(r"[0-9a-fA-F]{40}\Z")
BUILT_AT_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
CONTROL_PATTERN = re.compile(r"[\u0000-\u001f\u007f-\u009f]")
WINDOWS_DRIVE_PATTERN = re.compile(r"[A-Za-z]:")
BUILD_INFO_NAME = "build-info.json"
SUMS_NAME = "SHA256SUMS.txt"
RESERVED_NAMES = {BUILD_INFO_NAME, SUMS_NAME}
RELEASE_REQUIREMENTS = "requirements-release.txt"
MANIFEST_SCHEMA_VERSION = 3
UNICODE_PATH_EXTRA = 0x7075
PIN_PATTERN = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([0-9A-Za-z][0-9A-Za-z.+!_-]{0,127})\Z")
DOTTED_MODULE_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*\Z")
RUNNER_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\Z")
BUILD_TOOL_NAMES = ("build", "pip", "packaging", "pyproject-hooks")


def fail(message: str) -> None:
    print(f"release-assets: {message}", file=sys.stderr)
    raise SystemExit(2)


def _require_tomllib() -> None:
    if tomllib is None:
        fail("缺少 tomllib；请改用 Python 3.11 或更高版本运行发布资产工具")


def _require_packaging() -> None:
    if (canonicalize_name is None or parse_sdist_filename is None
            or parse_wheel_filename is None or Version is None
            or InvalidVersion is None or Requirement is None
            or InvalidRequirement is None):
        fail("缺少 packaging 依赖；请在构建环境中安装 packaging")


def _validate_version(value: object, label: str) -> str:
    if Version is None or InvalidVersion is None:
        fail("缺少 packaging 依赖；请在构建环境中安装 packaging")
    if (not isinstance(value, str) or not value or len(value) > 128
            or value != value.strip() or CONTROL_PATTERN.search(value)):
        fail(f"{label} 版本无效")
    try:
        parsed = Version(value)
    except InvalidVersion:
        fail(f"{label} 版本无效")
    if str(parsed) != value:
        fail(f"{label} 版本必须使用规范化的 PEP 440 字符串")
    return value


def _parse_requirement(raw: object, label: str):
    if Requirement is None or InvalidRequirement is None:
        fail("缺少 packaging 依赖；请在构建环境中安装 packaging")
    if not isinstance(raw, str) or not raw.strip() or CONTROL_PATTERN.search(raw):
        fail(f"{label} 无效")
    try:
        return Requirement(raw)
    except InvalidRequirement as exc:
        fail(f"{label} 无法解析 {raw!r}：{exc}")


def _requirement_name(requirement, label: str) -> str:
    if canonicalize_name is None:
        fail("缺少 packaging 依赖；请在构建环境中安装 packaging")
    try:
        return canonicalize_name(requirement.name, validate=True)
    except Exception as exc:
        fail(f"{label}包名无效：{exc}")


def _requirement_applies(requirement) -> bool:
    if requirement.marker is None:
        return True
    try:
        return bool(requirement.marker.evaluate())
    except Exception as exc:
        fail(f"依赖环境标记无效：{exc}")


def _verify_requirement_version(
    requirement, name: str, version: str, label: str
) -> None:
    try:
        satisfies = requirement.specifier.contains(version)
    except InvalidVersion:
        fail(f"{label}的约束无法匹配版本 {version!r}")
    if not satisfies:
        fail(f"{label} {name}=={version} 不满足约束 {requirement}")


def parse_built_at(value: str | None) -> str:
    if value is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not BUILT_AT_PATTERN.fullmatch(value):
        fail("--built-at 必须是 UTC 时间，形如 2026-11-16T04:30:00Z")
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        fail("--built-at 不是有效日期时间")
    return value


def _metadata_identity(data: bytes, name: str) -> tuple[str, str]:
    text = data.decode("utf-8")
    metadata = Parser().parsestr(text, headersonly=True)
    actual_name = metadata.get("Name")
    actual_version = metadata.get("Version")
    if not actual_name or not actual_name.strip():
        fail(f"{name} 缺少 Name 元数据")
    if not actual_version or not actual_version.strip():
        fail(f"{name} 缺少 Version 元数据")
    return actual_name.strip(), actual_version.strip()


def _verify_identity(actual_name: str, actual_version: str, name: str,
                     expected_name: str, expected_version: Version) -> None:
    try:
        normalized_name = canonicalize_name(actual_name, validate=True)
    except Exception as exc:
        fail(f"{name} 的包名无效：{actual_name!r}（{exc}）")
    if normalized_name != expected_name:
        fail(f"{name} 的包名 {actual_name} 与 {expected_name} 不一致")
    try:
        if Version(actual_version) != expected_version:
            fail(f"{name} 的版本 {actual_version} 与 --version {expected_version} 不一致")
    except InvalidVersion:
        fail(f"{name} 的版本元数据无效：{actual_version!r}")


def _load_pyproject(data: bytes, name: str) -> dict[str, object]:
    _require_tomllib()
    try:
        document = tomllib.loads(data.decode("utf-8"))
    except (UnicodeError, tomllib.TOMLDecodeError) as exc:
        fail(f"无法解析 {name} 的 pyproject.toml：{exc}")
    if not isinstance(document, dict):
        fail(f"{name} 的 pyproject.toml 必须是 TOML 表")
    return document


def _project_identity_from_document(
    document: dict[str, object], name: str
) -> tuple[str, str]:
    project = document.get("project")
    if not isinstance(project, dict):
        fail(f"{name} 的 pyproject.toml 缺少 project 表")
    project_name = project.get("name")
    version = project.get("version")
    if not isinstance(project_name, str) or not project_name.strip():
        fail(f"{name} 的 pyproject.toml 缺少 project.name")
    if not isinstance(version, str) or not version.strip():
        fail(f"{name} 的 pyproject.toml 缺少 project.version")
    return project_name.strip(), version.strip()


def _project_identity_from_pyproject(data: bytes, name: str) -> tuple[str, str]:
    return _project_identity_from_document(_load_pyproject(data, name), name)


def load_release_requirements(path: str | Path = RELEASE_REQUIREMENTS) -> dict[str, str]:
    _require_packaging()
    requirements_path = Path(path)
    try:
        text = requirements_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        fail(f"无法读取 {requirements_path}：{exc}")
    pins: dict[str, str] = {}
    for line_number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = PIN_PATTERN.fullmatch(line)
        if match is None:
            fail(f"{requirements_path}:{line_number} 必须是精确的 name==version 固定项")
        try:
            package = canonicalize_name(match.group(1), validate=True)
        except Exception as exc:
            fail(f"{requirements_path}:{line_number} 的包名无效：{exc}")
        if package in pins:
            fail(f"{requirements_path}:{line_number} 重复固定 {package}")
        pins[package] = _validate_version(
            match.group(2), f"{requirements_path}:{line_number}"
        )
    if not pins:
        fail(f"{requirements_path} 不能为空")
    return pins


def _installed_version(
    package: str, version_lookup: Callable[[str], str] | None = None
) -> str:
    lookup = version_lookup or importlib_metadata.version
    try:
        value = lookup(package)
    except importlib_metadata.PackageNotFoundError:
        fail(f"构建环境缺少 {RELEASE_REQUIREMENTS} 中锁定的包：{package}")
    return _validate_version(value, f"构建环境包 {package}")


def _installed_requirements(
    package: str,
    requirement_lookup: Callable[[str], Sequence[str] | None] | None = None,
) -> Sequence[str]:
    lookup = requirement_lookup or importlib_metadata.requires
    try:
        values = lookup(package)
    except importlib_metadata.PackageNotFoundError:
        fail(f"构建环境缺少 {RELEASE_REQUIREMENTS} 中锁定的包：{package}")
    if values is None:
        return ()
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
        fail(f"构建环境包 {package} 的依赖元数据无效")
    return values


def _check_dependency_closure(
    pins: Mapping[str, str],
    requirements_name: str,
    requirement_lookup: Callable[[str], Sequence[str] | None] | None = None,
) -> None:
    for package in sorted(pins):
        for raw in _installed_requirements(package, requirement_lookup):
            requirement = _parse_requirement(raw, f"{package} 的依赖元数据")
            if not _requirement_applies(requirement):
                continue
            dependency = _requirement_name(requirement, f"{package} 的依赖")
            if dependency not in pins:
                fail(
                    f"{requirements_name} 缺少 {package} 的依赖 "
                    f"{dependency} 的固定版本"
                )
            _verify_requirement_version(
                requirement,
                dependency,
                pins[dependency],
                f"{package} 的依赖",
            )


def detect_runner(environ: Mapping[str, str] | None = None) -> str | None:
    environment = os.environ if environ is None else environ
    if environment.get("GITHUB_ACTIONS") != "true":
        return None
    image = environment.get("ImageOS", "").strip()
    os_name = environment.get("RUNNER_OS", "").strip()
    arch = environment.get("RUNNER_ARCH", "").strip().lower()
    parts: list[str] = []
    if image:
        parts.append(image)
    elif os_name:
        parts.append(os_name.lower())
    if arch:
        parts.append(arch)
    runner = "github-actions" + (":" + ":".join(parts) if parts else "")
    if RUNNER_PATTERN.fullmatch(runner) is None or CONTROL_PATTERN.search(runner):
        fail("构建环境 runner 标识无效")
    return runner


def collect_build_environment(
    document: dict[str, object],
    requirements_path: str | Path = RELEASE_REQUIREMENTS,
    *,
    version_lookup: Callable[[str], str] | None = None,
    requirement_lookup: Callable[[str], Sequence[str] | None] | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, object]:
    _require_packaging()
    requirements_file = Path(requirements_path)
    pins = load_release_requirements(requirements_file)
    project = document.get("project")
    build_system = document.get("build-system")
    if not isinstance(project, dict) or not isinstance(build_system, dict):
        fail("harness/pyproject.toml 缺少 project 或 build-system 表")
    build_requirements = build_system.get("requires")
    if not isinstance(build_requirements, list):
        fail("harness/pyproject.toml 的 build-system.requires 必须是数组")
    backend_module = build_system.get("build-backend")
    if (not isinstance(backend_module, str)
            or DOTTED_MODULE_PATTERN.fullmatch(backend_module) is None):
        fail("harness/pyproject.toml 的 build-backend 无效")
    try:
        backend_package = canonicalize_name(backend_module.split(".", 1)[0], validate=True)
    except Exception as exc:
        fail(f"构建后端模块无效：{exc}")
    if backend_package not in pins:
        fail(f"{requirements_file.name} 缺少构建后端 {backend_package} 的固定版本")
    for raw in build_requirements:
        requirement = _parse_requirement(
            raw, "harness/pyproject.toml 的 build-system.requires 项"
        )
        if not _requirement_applies(requirement):
            continue
        package = _requirement_name(requirement, "构建依赖")
        if package not in pins:
            fail(f"{requirements_file.name} 缺少构建依赖 {package} 的固定版本")
        _verify_requirement_version(
            requirement, package, pins[package], "构建依赖"
        )
    for tool in BUILD_TOOL_NAMES:
        if tool not in pins:
            fail(f"{requirements_file.name} 缺少构建工具 {tool} 的固定版本")
    dependencies = project.get("dependencies")
    if not isinstance(dependencies, list):
        fail("harness/pyproject.toml 的 project.dependencies 必须是数组")
    direct_dependencies: set[str] = set()
    for raw in dependencies:
        requirement = _parse_requirement(raw, "harness/pyproject.toml 的运行时依赖")
        if not _requirement_applies(requirement):
            continue
        package = _requirement_name(requirement, "运行时依赖")
        if package not in pins:
            fail(f"{requirements_file.name} 缺少运行时依赖 {package} 的固定版本")
        _verify_requirement_version(
            requirement, package, pins[package], "运行时依赖"
        )
        direct_dependencies.add(package)
    resolved: dict[str, str] = {}
    for package, expected in sorted(pins.items()):
        actual = _installed_version(package, version_lookup)
        if actual != expected:
            fail(f"构建环境包 {package} 固定为 {expected}，实际为 {actual}")
        resolved[package] = actual
    _check_dependency_closure(pins, requirements_file.name, requirement_lookup)
    environment: dict[str, object] = {
        "pythonVersion": platform.python_version(),
        "pythonImplementation": platform.python_implementation() or "unknown",
        "os": platform.system() or sys.platform,
        "machine": platform.machine() or "unknown",
        "buildBackend": {
            "module": backend_module,
            "package": backend_package,
            "version": resolved[backend_package],
        },
        "buildTools": {tool: resolved[tool] for tool in BUILD_TOOL_NAMES},
        "runtimeDependencies": {
            package: resolved[package] for package in sorted(direct_dependencies)
        },
        "resolvedPackages": resolved,
    }
    runner = detect_runner(environ)
    if runner is not None:
        environment["runner"] = runner
    return environment


def _verify_filename(name: str, expected_name: str, expected_version: Version) -> None:
    """文件名也是发布身份的一部分，不能只信内部元数据。"""
    try:
        if name.endswith(".whl"):
            parsed_name, parsed_version, _, _ = parse_wheel_filename(name)
        elif name.endswith(".tar.gz"):
            parsed_name, parsed_version = parse_sdist_filename(name)
        else:
            return
    except (ValueError, TypeError) as exc:
        fail(f"{name} 的文件名无法解析：{exc}")
    if canonicalize_name(parsed_name) != expected_name or parsed_version != expected_version:
        fail(f"{name} 的文件名身份与 {expected_name} {expected_version} 不一致")


def _normalize_archive_member_path(
    raw_name: str, is_directory: bool, archive_name: str
) -> str:
    if not raw_name:
        fail(f"{archive_name} 包含空成员路径")
    if CONTROL_PATTERN.search(raw_name):
        fail(f"{archive_name} 包含带控制字符的成员路径：{raw_name!r}")
    if "\\" in raw_name:
        fail(f"{archive_name} 的成员路径不能包含反斜杠：{raw_name!r}")
    if raw_name.startswith("/"):
        fail(f"{archive_name} 包含绝对路径成员：{raw_name!r}")
    if WINDOWS_DRIVE_PATTERN.match(raw_name):
        fail(f"{archive_name} 包含 Windows 盘符前缀成员：{raw_name!r}")
    normalized = raw_name[:-1] if is_directory and raw_name.endswith("/") else raw_name
    if not normalized:
        fail(f"{archive_name} 包含空成员路径")
    parts = normalized.split("/")
    if any(part in ("", ".", "..") for part in parts):
        fail(f"{archive_name} 包含不安全成员路径：{raw_name!r}")
    return unicodedata.normalize("NFC", normalized)


def _remember_archive_member_path(
    seen: dict[str, str], normalized: str, raw_name: str, archive_name: str
) -> None:
    folded = unicodedata.normalize("NFC", normalized.casefold())
    if folded in seen:
        fail(
            f"{archive_name} 包含大小写不敏感的重复成员路径："
            f"{raw_name!r}（与 {seen[folded]!r} 冲突）"
        )
    seen[folded] = raw_name


def _zip_unicode_path_names(
    extra: bytes, original_bytes: bytes, archive_name: str, location: str
) -> list[str]:
    if not isinstance(extra, bytes):
        fail(f"{archive_name} 的{location}包含无效的 ZIP 扩展字段")
    names: list[str] = []
    offset = 0
    while offset + 4 <= len(extra):
        header_id, size = struct.unpack_from("<HH", extra, offset)
        offset += 4
        if offset + size > len(extra):
            fail(f"{archive_name} 的{location}包含截断的 ZIP 扩展字段")
        data = extra[offset:offset + size]
        offset += size
        if header_id != UNICODE_PATH_EXTRA:
            continue
        if len(data) < 5 or data[0] != 1:
            fail(f"{archive_name} 的{location}包含无效的 Unicode 路径扩展字段")
        expected_crc = binascii.crc32(original_bytes) & 0xFFFFFFFF
        actual_crc = int.from_bytes(data[1:5], "little")
        if actual_crc != expected_crc:
            fail(f"{archive_name} 的{location} Unicode 路径扩展 CRC 不一致")
        try:
            extra_name = data[5:].decode("utf-8")
        except UnicodeDecodeError:
            fail(f"{archive_name} 的{location} Unicode 路径扩展不是有效 UTF-8")
        if not extra_name:
            fail(f"{archive_name} 的{location} Unicode 路径扩展为空")
        names.append(extra_name)
    if offset != len(extra):
        fail(f"{archive_name} 的{location}包含截断的 ZIP 扩展字段")
    return names


def _zip_local_header_fields(
    archive: zipfile.ZipFile, info: zipfile.ZipInfo, archive_name: str
) -> tuple[int, bytes, bytes]:
    stream = archive.fp
    if stream is None or not hasattr(stream, "seek"):
        fail(f"{archive_name} 无法读取 ZIP 本地文件头")
    position: int | None = None
    try:
        position = stream.tell()
        stream.seek(info.header_offset)
        raw_header = stream.read(30)
        if len(raw_header) != 30:
            fail(f"{archive_name} 包含截断的 ZIP 本地文件头")
        (
            signature,
            _version,
            flags,
            _compression,
            _modified_time,
            _modified_date,
            _crc,
            _compressed_size,
            _uncompressed_size,
            name_length,
            extra_length,
        ) = struct.unpack("<4s5H3L2H", raw_header)
        if signature != b"PK\x03\x04":
            fail(f"{archive_name} 的 ZIP 本地文件头签名无效")
        local_name = stream.read(name_length)
        local_extra = stream.read(extra_length)
    except (OSError, AttributeError) as exc:
        fail(f"{archive_name} 无法读取 ZIP 本地文件头：{exc}")
    finally:
        if position is not None:
            try:
                stream.seek(position)
            except (OSError, AttributeError):
                pass
    if len(local_name) != name_length or len(local_extra) != extra_length:
        fail(f"{archive_name} 包含截断的 ZIP 本地文件头或扩展字段")
    return flags, local_name, local_extra


def _validate_wheel_members(
    archive: zipfile.ZipFile, archive_name: str
) -> list[tuple[zipfile.ZipInfo, str]]:
    seen: dict[str, str] = {}
    validated: list[tuple[zipfile.ZipInfo, str]] = []
    for info in archive.infolist():
        raw_name = getattr(info, "orig_filename", None)
        effective_name = getattr(info, "filename", None)
        if not isinstance(raw_name, str) or not isinstance(effective_name, str):
            fail(f"{archive_name} 包含无效成员路径")
        file_type = stat.S_IFMT((info.external_attr >> 16) & 0xFFFF)
        if file_type == stat.S_IFLNK:
            fail(f"{archive_name} 包含符号链接成员：{raw_name!r}")
        if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
            fail(f"{archive_name} 包含非常规文件或目录成员：{raw_name!r}")
        filename_encoding = "utf-8" if info.flag_bits & 0x800 else "cp437"
        try:
            central_name_bytes = raw_name.encode(filename_encoding)
        except UnicodeEncodeError:
            fail(f"{archive_name} 的中央目录成员名无法还原原始字节：{raw_name!r}")
        local_flags, local_name_bytes, local_extra = _zip_local_header_fields(
            archive, info, archive_name
        )
        if (local_flags & 0x800) != (info.flag_bits & 0x800):
            fail(
                f"{archive_name} 的 ZIP 本地文件头与中央目录的 UTF-8 标志不一致："
                f"{raw_name!r}"
            )
        if local_name_bytes != central_name_bytes:
            fail(
                f"{archive_name} 的 ZIP 本地文件头与中央目录成员名不一致："
                f"{raw_name!r}"
            )
        alias_names = [("原始", raw_name), ("有效", effective_name)]
        alias_names.extend(
            ("Unicode", name)
            for name in _zip_unicode_path_names(
                info.extra, central_name_bytes, archive_name, "中央目录"
            )
        )
        alias_names.extend(
            ("Unicode", name)
            for name in _zip_unicode_path_names(
                local_extra, local_name_bytes, archive_name, "本地文件头"
            )
        )
        directory_marks = {name.endswith("/") for _, name in alias_names}
        if file_type == stat.S_IFDIR:
            is_directory = True
        elif file_type == stat.S_IFREG:
            is_directory = False
        else:
            if len(directory_marks) != 1:
                fail(f"{archive_name} 的成员目录标记不一致：{raw_name!r}")
            is_directory = directory_marks.pop()
        normalized_aliases = {
            _normalize_archive_member_path(name, is_directory, archive_name)
            for _, name in alias_names
        }
        if len(normalized_aliases) != 1:
            fail(
                f"{archive_name} 的成员路径别名不一致："
                f"{raw_name!r}、{effective_name!r} 与扩展路径"
            )
        normalized = normalized_aliases.pop()
        _remember_archive_member_path(seen, normalized, raw_name, archive_name)
        try:
            with archive.open(info):
                pass
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
            fail(
                f"{archive_name} 的 ZIP 本地文件头与中央目录不一致或无法读取：{exc}"
            )
        validated.append((info, normalized))
    return validated


def _validate_sdist_members(
    members: list[tarfile.TarInfo], archive_name: str, expected_root: str
) -> None:
    seen: dict[str, str] = {}
    for member in members:
        raw_name = member.name
        if not isinstance(raw_name, str):
            fail(f"{archive_name} 包含无效成员路径")
        if member.issparse() or any(
            key.startswith("GNU.sparse.") for key in member.pax_headers
        ):
            fail(f"{archive_name} 包含非普通文件或目录的成员：{raw_name!r}")
        if member.isdir():
            is_directory = True
        elif member.type in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.CONTTYPE):
            is_directory = False
        else:
            fail(f"{archive_name} 包含非普通文件或目录的成员：{raw_name!r}")
        normalized = _normalize_archive_member_path(raw_name, is_directory, archive_name)
        if normalized != expected_root and not normalized.startswith(expected_root + "/"):
            fail(f"{archive_name} 包含 sdist 根目录之外的成员：{raw_name!r}")
        if normalized == expected_root and not is_directory:
            fail(f"{archive_name} 的 sdist 根目录必须是目录：{raw_name!r}")
        _remember_archive_member_path(seen, normalized, raw_name, archive_name)


def verify_artifact_identity(handle, name: str, expected_name: str,
                             expected_version: Version) -> None:
    """核对与 SHA-256 同一文件描述符中的包名和版本元数据。"""
    _verify_filename(name, expected_name, expected_version)
    try:
        if name.endswith(".whl"):
            with zipfile.ZipFile(handle) as archive:
                validated = _validate_wheel_members(archive, name)
                dist_info_dirs = {
                    normalized.split("/", 1)[0]
                    for _, normalized in validated
                    if normalized.split("/", 1)[0].casefold().endswith(".dist-info")
                }
                if len(dist_info_dirs) != 1:
                    fail(f"{name} 未包含唯一的 .dist-info 目录")
                dist_info = dist_info_dirs.pop()
                candidates = [
                    info for info, normalized in validated
                    if normalized == f"{dist_info}/METADATA"
                ]
                if len(candidates) != 1:
                    fail(f"{name} 未包含唯一的 METADATA")
                actual_name, actual_version = _metadata_identity(archive.read(candidates[0]), name)
                expected_dist_info = f"{expected_name.replace('-', '_')}-{expected_version}.dist-info"
                if dist_info.casefold() != expected_dist_info.casefold():
                    fail(f"{name} 的 dist-info 目录 {dist_info} 与元数据不一致")
        elif name.endswith(".tar.gz"):
            with tarfile.open(fileobj=handle, mode="r:gz") as archive:
                members = archive.getmembers()
                expected_root = name[:-len(".tar.gz")]
                _validate_sdist_members(members, name, expected_root)
                roots = {m.name.split("/", 1)[0] for m in members if "/" in m.name}
                if len(roots) != 1:
                    fail(f"{name} 必须包含唯一的 sdist 根目录")
                root = roots.pop()
                if root != name[:-len(".tar.gz")]:
                    fail(f"{name} 的 sdist 根目录 {root} 与文件名不一致")
                candidates = [m for m in members if m.isfile() and m.name == f"{root}/PKG-INFO"]
                if len(candidates) != 1:
                    fail(f"{name} 未包含根目录 PKG-INFO")
                pkg_info = archive.extractfile(candidates[0])
                if pkg_info is None:
                    fail(f"{name} 无法读取 PKG-INFO")
                with pkg_info:
                    actual_name, actual_version = _metadata_identity(pkg_info.read(), name)
                pyprojects = [m for m in members if m.isfile() and m.name == f"{root}/pyproject.toml"]
                if len(pyprojects) != 1:
                    fail(f"{name} 未包含根目录 pyproject.toml")
                pyproject = archive.extractfile(pyprojects[0])
                if pyproject is None:
                    fail(f"{name} 无法读取 pyproject.toml")
                with pyproject:
                    project_name, project_version = _project_identity_from_pyproject(
                        pyproject.read(), name)
        else:
            return
    except (OSError, UnicodeError, zipfile.BadZipFile, tarfile.TarError) as exc:
        fail(f"无法核对 {name} 的版本元数据：{exc}")
    _verify_identity(actual_name, actual_version, name, expected_name, expected_version)
    if name.endswith(".tar.gz"):
        try:
            if canonicalize_name(project_name) != expected_name:
                fail(f"{name} 的 pyproject.toml 包名 {project_name} 与 {expected_name} 不一致")
            if Version(project_version) != expected_version:
                fail(f"{name} 的 pyproject.toml 版本 {project_version} 与 --version {expected_version} 不一致")
        except InvalidVersion:
            fail(f"{name} 的 pyproject.toml 版本无效：{project_version!r}")


def artifact_record(path: Path, out_dir: Path, package_name: str,
                    version: Version) -> dict[str, object]:
    name = path.name
    if not name:
        fail("资产路径缺少文件名")
    if name.casefold() in {reserved.casefold() for reserved in RESERVED_NAMES}:
        fail(f"资产文件名与输出文件冲突：{name}")
    if CONTROL_PATTERN.search(name):
        fail(f"资产文件名包含控制字符：{name!r}")
    if "\\" in name:
        fail(f"资产文件名不能包含反斜杠：{name!r}")
    try:
        if path.parent.samefile(out_dir) is False:
            fail(f"{name} 不在输出目录内")
    except OSError as exc:
        fail(f"无法核对 {name} 的目录归属：{exc.strerror or exc}")

    try:
        observed = path.lstat()
    except OSError as exc:
        fail(f"无法读取 {name}：{exc.strerror or exc}")
    if stat.S_ISLNK(observed.st_mode) or not stat.S_ISREG(observed.st_mode):
        fail(f"{name} 必须是普通文件，不能是符号链接或目录")

    digest = hashlib.sha256()
    size = 0
    descriptor = -1
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (
            observed.st_dev,
            observed.st_ino,
        ):
            fail(f"{name} 在读取期间被替换")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1
            while chunk := handle.read(CHUNK_BYTES):
                digest.update(chunk)
                size += len(chunk)
            handle.seek(0)
            verify_artifact_identity(handle, name, package_name, version)
    except OSError as exc:
        fail(f"无法读取 {name}：{exc.strerror or exc}")
    finally:
        if descriptor >= 0:
            os.close(descriptor)

    return {"name": name, "bytes": size, "sha256": digest.hexdigest()}


def stage_outputs(out_dir: Path, contents: dict[str, str]) -> None:
    staged: list[tuple[str, Path]] = []
    try:
        for name, content in contents.items():
            descriptor, temporary = tempfile.mkstemp(
                prefix=f".{name}.", suffix=".tmp", dir=str(out_dir)
            )
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(temporary, 0o644)
            except BaseException:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
                raise
            staged.append((name, Path(temporary)))
        for name, temporary in staged:
            os.replace(temporary, out_dir / name)
    except BaseException:
        for _, temporary in staged:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        raise


def parse_source_ref(value: str | None) -> str | None:
    if value is None:
        return None
    if not value.strip() or len(value) > 255 or CONTROL_PATTERN.search(value) or "\\" in value:
        fail("--source-ref 必须是长度不超过 255 且无控制字符的有效 ref")
    return value


def resolve_source_commit(value: str) -> str:
    if not COMMIT_PATTERN.fullmatch(value):
        fail("--commit 必须是 40 位十六进制提交")
    commit = value.lower()
    if shutil.which("git") is None or not Path(".git").exists():
        return commit
    try:
        resolved = subprocess.run(
            ["git", "rev-parse", "--verify", f"{commit}^{{commit}}"],
            capture_output=True, text=True, check=False,
        )
    except OSError:
        return commit
    if resolved.returncode != 0:
        fail("--commit 必须存在于当前 Git 仓库")
    return resolved.stdout.strip().lower()


def _manifest_text(
    value: object,
    label: str,
    *,
    pattern: re.Pattern[str] | None = None,
) -> str:
    if (not isinstance(value, str) or not value or len(value) > 128
            or value != value.strip() or CONTROL_PATTERN.search(value)):
        fail(f"构建清单 {label} 必须是非空且无控制字符的字符串")
    if pattern is not None and pattern.fullmatch(value) is None:
        fail(f"构建清单 {label} 格式无效")
    return value


def _manifest_version(value: object, label: str) -> str:
    return _validate_version(value, f"构建清单 {label}")


def _manifest_package(value: object, label: str) -> str:
    if not isinstance(value, str) or not value:
        fail(f"构建清单 {label} 包名无效")
    try:
        normalized = canonicalize_name(value, validate=True)
    except Exception as exc:
        fail(f"构建清单 {label} 包名无效：{exc}")
    if normalized != value:
        fail(f"构建清单 {label} 包名必须使用规范名：{value!r}")
    return value


def _manifest_package_map(value: object, label: str) -> dict[str, str]:
    if not isinstance(value, dict) or not value:
        fail(f"构建清单 {label} 必须是非空对象")
    packages: dict[str, str] = {}
    for package, version in value.items():
        normalized = _manifest_package(package, label)
        packages[normalized] = _manifest_version(version, f"{label}.{normalized}")
    return packages


def _verify_build_environment(value: object, top_python_version: object) -> None:
    required = {
        "pythonVersion", "pythonImplementation", "os", "machine",
        "buildBackend", "buildTools", "runtimeDependencies", "resolvedPackages",
    }
    optional = {"runner"}
    if not isinstance(value, dict) or not required <= set(value) or set(value) - required - optional:
        fail("构建清单 buildEnvironment 字段不完整")
    python_version = _manifest_version(
        value["pythonVersion"], "buildEnvironment.pythonVersion"
    )
    if python_version != top_python_version:
        fail("构建清单 buildEnvironment.pythonVersion 与 pythonVersion 不一致")
    _manifest_text(value["pythonImplementation"], "buildEnvironment.pythonImplementation")
    _manifest_text(value["os"], "buildEnvironment.os")
    _manifest_text(value["machine"], "buildEnvironment.machine")
    if "runner" in value:
        _manifest_text(value["runner"], "buildEnvironment.runner", pattern=RUNNER_PATTERN)

    backend = value["buildBackend"]
    if not isinstance(backend, dict) or set(backend) != {"module", "package", "version"}:
        fail("构建清单 buildEnvironment.buildBackend 字段不完整")
    backend_module = _manifest_text(
        backend["module"], "buildEnvironment.buildBackend.module",
        pattern=DOTTED_MODULE_PATTERN,
    )
    backend_package = _manifest_package(
        backend["package"], "buildEnvironment.buildBackend.package"
    )
    backend_version = _manifest_version(
        backend["version"], "buildEnvironment.buildBackend.version"
    )
    try:
        module_package = canonicalize_name(
            backend_module.split(".", 1)[0], validate=True
        )
    except Exception as exc:
        fail(f"构建清单 buildBackend.module 顶层包无效：{exc}")
    if backend_package != module_package:
        fail("构建清单 buildBackend.package 与 module 顶层包不一致")

    tools = value["buildTools"]
    if not isinstance(tools, dict) or set(tools) != set(BUILD_TOOL_NAMES):
        fail("构建清单 buildEnvironment.buildTools 字段不完整")
    build_tools = {
        name: _manifest_version(tools[name], f"buildEnvironment.buildTools.{name}")
        for name in BUILD_TOOL_NAMES
    }
    dependencies = _manifest_package_map(
        value["runtimeDependencies"], "buildEnvironment.runtimeDependencies"
    )
    packages = _manifest_package_map(
        value["resolvedPackages"], "buildEnvironment.resolvedPackages"
    )
    if packages.get(backend_package) != backend_version:
        fail("构建清单 buildBackend 与 resolvedPackages 版本不一致")
    for name, version in build_tools.items():
        if packages.get(name) != version:
            fail(f"构建清单构建工具 {name} 与 resolvedPackages 不一致")
    for name, version in dependencies.items():
        if packages.get(name) != version:
            fail(f"构建清单运行时依赖 {name} 与 resolvedPackages 不一致")


def verify_manifest(build_info: dict[str, object], records: list[dict[str, object]]) -> None:
    """独立核对清单结构，避免只验证刚构造的字面量。"""
    required = {"schemaVersion", "name", "version", "sourceCommit", "builtAt",
                "pythonVersion", "buildEnvironment", "artifacts"}
    optional = {"sourceRef"}
    if not required <= set(build_info) or set(build_info) - required - optional:
        fail("构建清单顶层字段不完整")
    if type(build_info["schemaVersion"]) is not int or build_info["schemaVersion"] != MANIFEST_SCHEMA_VERSION:
        fail("构建清单 schemaVersion 不符合当前版本")
    for key in ("name", "sourceCommit", "builtAt"):
        value = build_info[key]
        if not isinstance(value, str) or not value.strip():
            fail(f"构建清单字段 {key} 必须是非空字符串")
    _manifest_version(build_info["version"], "version")
    _manifest_version(build_info["pythonVersion"], "pythonVersion")
    if not COMMIT_PATTERN.fullmatch(str(build_info["sourceCommit"])):
        fail("构建清单 sourceCommit 必须是 40 位十六进制提交")
    if "sourceRef" in build_info:
        ref = build_info["sourceRef"]
        if (not isinstance(ref, str) or not ref.strip() or len(ref) > 255
                or CONTROL_PATTERN.search(ref) or "\\" in ref):
            fail("构建清单 sourceRef 无效")
    if not BUILT_AT_PATTERN.fullmatch(str(build_info["builtAt"])):
        fail("构建清单 builtAt 必须是 UTC 时间")
    _verify_build_environment(build_info["buildEnvironment"], build_info["pythonVersion"])
    if not isinstance(build_info["artifacts"], list) or not records:
        fail("构建清单必须包含至少一个资产")
    for record in records:
        if set(record) != {"name", "bytes", "sha256"}:
            fail("构建清单资产字段不完整")
        if not isinstance(record["name"], str) or not record["name"].strip():
            fail("构建清单资产 name 必须是非空字符串")
        if type(record["bytes"]) is not int or record["bytes"] < 0:
            fail("构建清单资产 bytes 必须是非负整数")
        if not isinstance(record["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"]):
            fail("构建清单资产 sha256 必须是 64 位小写十六进制")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="生成内核发布资产清单 build-info.json 与 SHA256SUMS.txt"
    )
    parser.add_argument("--version", required=True, help="Python 包版本，如 0.2.0rcN")
    parser.add_argument("--commit", required=True, help="40 位十六进制源码提交")
    parser.add_argument("--out-dir", required=True, help="已存在且用于写入清单的目录")
    parser.add_argument("--source-ref", help="实际构建来源 ref，如 refs/pull/N/merge")
    parser.add_argument("--built-at", help="固定构建时间（UTC），用于复核")
    parser.add_argument("artifacts", nargs="+", help="参与清单的 wheel / sdist 等普通文件")
    args = parser.parse_args()

    _require_tomllib()
    _require_packaging()
    try:
        version = Version(args.version)
    except InvalidVersion:
        fail("--version 不是有效版本，如 0.2.0rcN")
    try:
        project_bytes = Path("harness/pyproject.toml").read_bytes()
    except OSError as exc:
        fail(f"无法读取 harness/pyproject.toml：{exc.strerror or exc}")
    project_document = _load_pyproject(project_bytes, "harness/pyproject.toml")
    project_name, project_version = _project_identity_from_document(
        project_document, "harness/pyproject.toml"
    )
    try:
        if Version(project_version) != version:
            fail(f"harness/pyproject.toml 的版本 {project_version} 与 --version {version} 不一致")
    except InvalidVersion:
        fail(f"harness/pyproject.toml 的版本无效：{project_version!r}")
    try:
        package_name = canonicalize_name(project_name, validate=True)
    except Exception as exc:
        fail(f"harness/pyproject.toml 的 project.name 无效：{project_name!r}（{exc}）")
    if not COMMIT_PATTERN.fullmatch(args.commit):
        fail("--commit 必须是 40 位十六进制提交")
    commit = resolve_source_commit(args.commit)
    source_ref = parse_source_ref(args.source_ref)
    built_at = parse_built_at(args.built_at)

    out_dir = Path(args.out_dir)
    try:
        out_stat = out_dir.lstat()
    except OSError as exc:
        fail(f"无法读取输出目录 {out_dir}：{exc.strerror or exc}")
    if stat.S_ISLNK(out_stat.st_mode) or not stat.S_ISDIR(out_stat.st_mode):
        fail(f"输出目录必须是已存在的目录，不能是符号链接：{out_dir}")

    build_environment = collect_build_environment(project_document)
    records = [artifact_record(Path(value), out_dir, str(package_name), version)
               for value in args.artifacts]
    records.sort(key=lambda record: str(record["name"]))
    names = [str(record["name"]) for record in records]
    folded = [name.casefold() for name in names]
    duplicates = sorted({names[index] for index, key in enumerate(folded) if folded.count(key) > 1})
    if duplicates:
        fail(f"资产文件名重复：{', '.join(duplicates)}")

    build_info = {
        "schemaVersion": MANIFEST_SCHEMA_VERSION,
        "name": project_name,
        "version": str(version),
        "sourceCommit": commit,
        "builtAt": built_at,
        "pythonVersion": str(build_environment["pythonVersion"]),
        "buildEnvironment": build_environment,
        "artifacts": records,
    }
    if source_ref is not None:
        build_info["sourceRef"] = source_ref
    verify_manifest(build_info, records)
    build_info_bytes = (json.dumps(build_info, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    sums = "".join(f"{record['sha256']}  {record['name']}\n" for record in records)
    sums += f"{hashlib.sha256(build_info_bytes).hexdigest()}  {BUILD_INFO_NAME}\n"
    contents = {
        BUILD_INFO_NAME: build_info_bytes.decode("utf-8"),
        SUMS_NAME: sums,
    }

    try:
        stage_outputs(out_dir, contents)
    except OSError as exc:
        fail(f"无法写入输出目录 {out_dir}：{exc.strerror or exc}")

    print(f"已生成 {BUILD_INFO_NAME} 与 {SUMS_NAME}，共 {len(records)} 个资产")
    for record in records:
        print(f"{record['sha256']}  {record['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
