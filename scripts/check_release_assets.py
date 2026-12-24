#!/usr/bin/env python3
"""核对发布资产清单的静态守卫、工作流接入与归档成员行为。"""

from __future__ import annotations

import ast
import binascii
from contextlib import redirect_stderr
import copy
import importlib.util
import io
from pathlib import Path
import re
import stat
import struct
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "scripts/release_assets.py"
WORKFLOW = ".github/workflows/build.yml"
RELEASE_REQUIREMENTS = "requirements-release.txt"
PROJECT_NAME = "boss-harness"
PROJECT_VERSION = "0.2.0rc1"
WHEEL_NAME = f"boss_harness-{PROJECT_VERSION}-py3-none-any.whl"
SDIST_NAME = f"boss_harness-{PROJECT_VERSION}.tar.gz"
SDIST_ROOT = f"boss_harness-{PROJECT_VERSION}"
DIST_INFO = f"boss_harness-{PROJECT_VERSION}.dist-info"
METADATA_BYTES = (
    b"Metadata-Version: 2.1\n"
    b"Name: boss-harness\n"
    b"Version: 0.2.0rc1\n\n"
)
PYPROJECT_BYTES = (
    b'[project]\nname = "boss-harness"\nversion = "0.2.0rc1"\n'
)
CONSTANTS = {
    "CHUNK_BYTES": 1024 * 1024,
    "MANIFEST_SCHEMA_VERSION": 3,
}
FRAGMENTS = (
    'BUILD_INFO_NAME = "build-info.json"',
    'SUMS_NAME = "SHA256SUMS.txt"',
    'RESERVED_NAMES = {BUILD_INFO_NAME, SUMS_NAME}',
    'RELEASE_REQUIREMENTS = "requirements-release.txt"',
    'COMMIT_PATTERN = re.compile(r"[0-9a-fA-F]{40}\\Z")',
    'BUILT_AT_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\\Z")',
    "from packaging.requirements import InvalidRequirement, Requirement",
    "try:  # tomllib 自 Python 3.11 起进入标准库",
    "import tomllib",
    "except ModuleNotFoundError:",
    "    tomllib = None  # type: ignore[assignment]",
    "def _require_tomllib(",
    '        fail("缺少 tomllib；请改用 Python 3.11 或更高版本运行发布资产工具")',
    "def _load_pyproject(data: bytes, name: str) -> dict[str, object]:",
    "    _require_tomllib()",
    "def _require_packaging(",
    "def _validate_version(",
    "def _parse_requirement(",
    "def _installed_requirements(",
    "def _check_dependency_closure(",
    "def load_release_requirements(",
    "def collect_build_environment(",
    "def detect_runner(",
    "if backend_package not in pins:",
    "if tool not in pins:",
    "if package not in pins:",
    "if dependency not in pins:",
    "satisfies = requirement.specifier.contains(version)",
    "if actual != expected:",
    'fail(f"构建环境包 {package} 固定为 {expected}，实际为 {actual}")',
    'fail(f"构建环境缺少 {RELEASE_REQUIREMENTS} 中锁定的包：{package}")',
    'fail(f"{label} {name}=={version} 不满足约束 {requirement}")',
    'f"{requirements_name} 缺少 {package} 的依赖 "',
    '"buildBackend": {',
    '"buildTools": {tool: resolved[tool] for tool in BUILD_TOOL_NAMES}',
    '"runtimeDependencies": {',
    '"resolvedPackages": resolved',
    "parse_wheel_filename(",
    "parse_sdist_filename(",
    "canonicalize_name(actual_name, validate=True)",
    "if normalized_name != expected_name:",
    "if dist_info.casefold() != expected_dist_info.casefold():",
    "if len(roots) != 1:",
    "if root != name[:-len(\".tar.gz\")]:",
    'm.name == f"{root}/PKG-INFO"',
    'm.name == f"{root}/pyproject.toml"',
    "if Version(actual_version) != expected_version:",
    "if Version(project_version) != expected_version:",
    'if name.casefold() in {reserved.casefold() for reserved in RESERVED_NAMES}:',
    "if CONTROL_PATTERN.search(name):",
    'if "\\\\" in name:',
    "if path.parent.samefile(out_dir) is False:",
    "if stat.S_ISLNK(observed.st_mode) or not stat.S_ISREG(observed.st_mode):",
    'os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))',
    "(opened.st_dev, opened.st_ino) != (",
    "with os.fdopen(descriptor, \"rb\") as handle:",
    "while chunk := handle.read(CHUNK_BYTES):",
    "handle.seek(0)",
    "verify_artifact_identity(handle, name, package_name, version)",
    "names = [str(record[\"name\"]) for record in records]",
    "folded = [name.casefold() for name in names]",
    "if duplicates:",
    "required = {\"schemaVersion\", \"name\", \"version\", \"sourceCommit\", \"builtAt\",",
    "if type(build_info[\"schemaVersion\"]) is not int",
    "if not COMMIT_PATTERN.fullmatch(str(build_info[\"sourceCommit\"])):",
    're.fullmatch(r"[0-9a-f]{64}", record["sha256"])',
    "def _verify_build_environment(",
    "if python_version != top_python_version:",
    '_manifest_version(build_info["version"], "version")',
    "if packages.get(backend_package) != backend_version:",
    "if packages.get(name) != version:",
    "buildBackend.package 与 module 顶层包不一致",
    '"buildEnvironment": build_environment,',
    "BUILD_INFO_NAME: build_info_bytes.decode(\"utf-8\")",
    "hashlib.sha256(build_info_bytes).hexdigest()",
    "stage_outputs(out_dir, contents)",
    "os.chmod(temporary, 0o644)",
    "os.replace(temporary, out_dir / name)",
    'WINDOWS_DRIVE_PATTERN = re.compile(r"[A-Za-z]:")',
    "def _normalize_archive_member_path(",
    "if CONTROL_PATTERN.search(raw_name):",
    'if "\\\\" in raw_name:',
    'if raw_name.startswith("/"):',
    "if WINDOWS_DRIVE_PATTERN.match(raw_name):",
    'if any(part in ("", ".", "..") for part in parts):',
    'return unicodedata.normalize("NFC", normalized)',
    'folded = unicodedata.normalize("NFC", normalized.casefold())',
    "if folded in seen:",
    "UNICODE_PATH_EXTRA = 0x7075",
    "def _zip_unicode_path_names(",
    "if header_id != UNICODE_PATH_EXTRA:",
    "if actual_crc != expected_crc:",
    "def _zip_local_header_fields(",
    "if signature != b\"PK\\x03\\x04\":",
    "if local_name_bytes != central_name_bytes:",
    "local_extra, local_name_bytes, archive_name, \"本地文件头\"",
    "def _validate_wheel_members(",
    "for info in archive.infolist():",
    "if file_type == stat.S_IFLNK:",
    "if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):",
    "alias_names.extend(",
    "if len(normalized_aliases) != 1:",
    "with archive.open(info):",
    "def _validate_sdist_members(",
    "if member.issparse() or any(",
    "if member.isdir():",
    "elif member.type in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.CONTTYPE):",
    'fail(f"{archive_name} 包含非普通文件或目录的成员：{raw_name!r}")',
    'if normalized != expected_root and not normalized.startswith(expected_root + "/"):',
    "if len(dist_info_dirs) != 1:",
    "_validate_wheel_members(archive, name)",
    "members = archive.getmembers()",
    "_validate_sdist_members(members, name, expected_root)",
)
WORKFLOW_FRAGMENTS = (
    "python -m pip install --disable-pip-version-check --no-deps --requirement requirements-release.txt",
    "python -m pip check",
    "python -m build --no-isolation ./harness --outdir dist/python",
    "python scripts/release_assets.py \\",
    '--version "$SOURCE_VERSION" \\',
    '--commit "$GITHUB_SHA" \\',
    '--source-ref "$GITHUB_REF" \\',
    "--out-dir dist/python \\",
    "dist/python/*.whl dist/python/*.tar.gz",
    "sha256sum -c SHA256SUMS.txt",
)


class _FallbackInvalidVersion(ValueError):
    pass


class _FallbackInvalidRequirement(ValueError):
    pass


class _FallbackVersion:
    def __init__(self, value: str) -> None:
        if not isinstance(value, str) or not re.fullmatch(
            r"[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?", value
        ):
            raise _FallbackInvalidVersion(value)
        self.value = value

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _FallbackVersion) and self.value == other.value

    def __str__(self) -> str:
        return self.value


def _fallback_version_key(value: str) -> tuple[tuple[int, ...], int, int]:
    version = _FallbackVersion(value)
    match = re.fullmatch(
        r"([0-9]+(?:\.[0-9]+)*)(?:(a|b|rc)([0-9]+))?", version.value
    )
    if match is None:
        raise _FallbackInvalidVersion(value)
    release = tuple(int(part) for part in match.group(1).split("."))
    pre_rank = {"a": 0, "b": 1, "rc": 2, None: 3}[match.group(2)]
    return release, pre_rank, int(match.group(3) or 0)


def _compare_fallback_versions(left: str, right: str) -> int:
    left_release, left_rank, left_number = _fallback_version_key(left)
    right_release, right_rank, right_number = _fallback_version_key(right)
    width = max(len(left_release), len(right_release))
    left_key = (
        left_release + (0,) * (width - len(left_release)),
        left_rank,
        left_number,
    )
    right_key = (
        right_release + (0,) * (width - len(right_release)),
        right_rank,
        right_number,
    )
    return (left_key > right_key) - (left_key < right_key)


class _FallbackSpecifier:
    def __init__(self, value: str) -> None:
        self.clauses: list[tuple[str, str]] = []
        for raw in value.split(","):
            part = raw.strip()
            if not part:
                continue
            match = re.fullmatch(
                r"(===|==|!=|~=|<=|>=|<|>)"
                r"\s*([0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?)",
                part,
            )
            if match is None:
                raise _FallbackInvalidRequirement(value)
            self.clauses.append((match.group(1), match.group(2)))

    def contains(self, version: str, prereleases=None) -> bool:
        _FallbackVersion(version)
        for operator, target in self.clauses:
            if operator == "===":
                if version != target:
                    return False
                continue
            comparison = _compare_fallback_versions(version, target)
            if operator == "==" and comparison != 0:
                return False
            if operator == "!=" and comparison == 0:
                return False
            if operator == ">=" and comparison < 0:
                return False
            if operator == "<=" and comparison > 0:
                return False
            if operator == ">" and comparison <= 0:
                return False
            if operator == "<" and comparison >= 0:
                return False
            if operator == "~=":
                if comparison < 0:
                    return False
                prefix = ".".join(target.split(".")[:-1]) + "."
                if not version.startswith(prefix):
                    return False
        return True

    def __str__(self) -> str:
        return ",".join(f"{operator}{version}" for operator, version in self.clauses)


class _FallbackMarker:
    def evaluate(self, environment=None) -> bool:
        return True


class _FallbackRequirement:
    def __init__(self, value: str) -> None:
        if not isinstance(value, str) or not value.strip():
            raise _FallbackInvalidRequirement(value)
        base, separator, marker = value.partition(";")
        match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", base)
        if match is None:
            raise _FallbackInvalidRequirement(value)
        self.name = match.group(1)
        rest = base[match.end():].strip()
        if rest.startswith("["):
            end = rest.find("]")
            if end < 0:
                raise _FallbackInvalidRequirement(value)
            rest = rest[end + 1:].strip()
        self.specifier = _FallbackSpecifier(rest)
        self.marker = _FallbackMarker() if separator and marker.strip() else None
        self.text = value

    def __str__(self) -> str:
        return self.text


def _fallback_canonicalize_name(value: str, validate: bool = False) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(value)
    if validate and not re.fullmatch(
        r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?", value
    ):
        raise ValueError(value)
    return re.sub(r"[-_.]+", "-", value).lower()


def _fallback_parse_wheel_filename(value: str):
    if not value.endswith(".whl"):
        raise ValueError(value)
    parts = value[:-4].split("-")
    if len(parts) not in (5, 6):
        raise ValueError(value)
    return (
        _fallback_canonicalize_name(parts[0]),
        _FallbackVersion(parts[1]),
        (),
        frozenset(),
    )


def _fallback_parse_sdist_filename(value: str):
    suffix = ".tar.gz"
    if not value.endswith(suffix):
        raise ValueError(value)
    name, separator, version = value[:-len(suffix)].rpartition("-")
    if not separator or not name or not version:
        raise ValueError(value)
    return _fallback_canonicalize_name(name), _FallbackVersion(version)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _assigned(tree: ast.Module) -> dict[str, ast.expr]:
    values: dict[str, ast.expr] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                values[target.id] = node.value
    return values


def _int_value(node: ast.expr, values: dict[str, ast.expr]) -> int:
    if isinstance(node, ast.Constant) and type(node.value) is int and node.value > 0:
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return _int_value(node.left, values) * _int_value(node.right, values)
    if isinstance(node, ast.Name) and node.id in values:
        return _int_value(values[node.id], values)
    raise ValueError("发布资产常量必须是正整数表达式")


def _load_release_assets():
    path = ROOT / SCRIPT
    spec = importlib.util.spec_from_file_location("release_assets_checked", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"无法加载 {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if module.Version is None:
        module.InvalidVersion = _FallbackInvalidVersion
        module.Version = _FallbackVersion
    if module.Requirement is None:
        module.InvalidRequirement = _FallbackInvalidRequirement
        module.Requirement = _FallbackRequirement
    if module.canonicalize_name is None:
        module.canonicalize_name = _fallback_canonicalize_name
    if module.parse_wheel_filename is None:
        module.parse_wheel_filename = _fallback_parse_wheel_filename
    if module.parse_sdist_filename is None:
        module.parse_sdist_filename = _fallback_parse_sdist_filename
    return module


def _zip_info(
    name: str, file_type: int | None = stat.S_IFREG
) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name)
    if file_type is not None:
        permissions = 0o755 if file_type == stat.S_IFDIR else 0o644
        info.external_attr = (file_type | permissions) << 16
    return info


def _zip_info_with_unicode_path(
    name: str, unicode_name: str, file_type: int = stat.S_IFREG
) -> zipfile.ZipInfo:
    info = _zip_info(name, file_type)
    payload = (
        b"\x01"
        + struct.pack("<I", binascii.crc32(name.encode("cp437")) & 0xFFFFFFFF)
        + unicode_name.encode("utf-8")
    )
    info.extra = struct.pack("<HH", 0x7075, len(payload)) + payload
    return info


def _write_wheel(
    path: Path,
    extras: tuple[tuple[zipfile.ZipInfo, bytes], ...] = (),
    *,
    include_metadata: bool = True,
    patch_name: tuple[str, str] | None = None,
    patch_first_name: tuple[str, str] | None = None,
) -> None:
    entries: list[tuple[zipfile.ZipInfo, bytes]] = [
        (_zip_info("boss_harness/", stat.S_IFDIR), b""),
        (_zip_info("boss_harness/nested/", None), b""),
        (_zip_info("boss_harness/__init__.py"), b""),
        (_zip_info("boss_harness/nested/compat.txt", None), b""),
    ]
    if include_metadata:
        entries.append(
            (_zip_info(f"{DIST_INFO}/METADATA"), METADATA_BYTES)
        )
    entries.extend(extras)
    with zipfile.ZipFile(path, "w") as archive:
        for info, data in entries:
            archive.writestr(info, data)
    if patch_name is not None:
        placeholder, replacement = patch_name
        old = placeholder.encode("utf-8")
        new = replacement.encode("utf-8")
        raw = path.read_bytes()
        if len(old) != len(new) or raw.count(old) < 2:
            raise ValueError("临时 wheel 的成员名补丁位置不足")
        path.write_bytes(raw.replace(old, new))
    if patch_first_name is not None:
        placeholder, replacement = patch_first_name
        old = placeholder.encode("utf-8")
        new = replacement.encode("utf-8")
        raw = path.read_bytes()
        if len(old) != len(new) or raw.count(old) < 1:
            raise ValueError("临时 wheel 的本地头成员名补丁位置不足")
        path.write_bytes(raw.replace(old, new, 1))


def _replace_central_extra_header_id(path: Path, old_id: int, new_id: int) -> None:
    with zipfile.ZipFile(path) as archive:
        offset = archive.start_dir
    raw = bytearray(path.read_bytes())
    while offset + 46 <= len(raw) and raw[offset:offset + 4] == b"PK\x01\x02":
        name_length, extra_length, comment_length = struct.unpack_from(
            "<HHH", raw, offset + 28
        )
        cursor = offset + 46 + name_length
        end = cursor + extra_length
        if end > len(raw):
            raise ValueError("临时 wheel 的中央目录扩展字段截断")
        while cursor + 4 <= end:
            header_id, size = struct.unpack_from("<HH", raw, cursor)
            if cursor + 4 + size > end:
                raise ValueError("临时 wheel 的中央目录扩展字段截断")
            if header_id == old_id:
                struct.pack_into("<H", raw, cursor, new_id)
            cursor += 4 + size
        offset = end + comment_length
    path.write_bytes(raw)


def _corrupt_local_unicode_crc(path: Path) -> None:
    with zipfile.ZipFile(path) as archive:
        info = archive.infolist()[-1]
    raw = bytearray(path.read_bytes())
    name_length, extra_length = struct.unpack_from("<HH", raw, info.header_offset + 26)
    cursor = info.header_offset + 30 + name_length
    end = cursor + extra_length
    while cursor + 4 <= end:
        header_id, size = struct.unpack_from("<HH", raw, cursor)
        if header_id == 0x7075:
            raw[cursor + 5:cursor + 9] = b"\x00\x00\x00\x00"
            path.write_bytes(raw)
            return
        cursor += 4 + size
    raise ValueError("临时 wheel 的本地文件头缺少 Unicode 路径扩展")


def _tar_info(
    name: str,
    file_type: bytes = tarfile.REGTYPE,
    data: bytes = b"",
    linkname: str = "",
) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = file_type
    info.mode = 0o755 if file_type == tarfile.DIRTYPE else 0o644
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    if file_type in tarfile.REGULAR_TYPES:
        info.size = len(data)
    else:
        info.size = 0
    if linkname:
        info.linkname = linkname
    if file_type in (tarfile.CHRTYPE, tarfile.BLKTYPE):
        info.devmajor = 1
        info.devminor = 3
    return info


def _write_sdist(
    path: Path,
    extras: tuple[tuple[tarfile.TarInfo, bytes | None], ...] = (),
    *,
    include_metadata: bool = True,
) -> None:
    entries: list[tuple[tarfile.TarInfo, bytes | None]] = [
        (_tar_info(f"{SDIST_ROOT}/", tarfile.DIRTYPE), None),
        (_tar_info(f"{SDIST_ROOT}/src/", tarfile.DIRTYPE), None),
        (_tar_info(f"{SDIST_ROOT}/src/boss_harness/", tarfile.DIRTYPE), None),
    ]
    if include_metadata:
        entries.append(
            (_tar_info(f"{SDIST_ROOT}/PKG-INFO", data=METADATA_BYTES), METADATA_BYTES)
        )
        entries.append(
            (
                _tar_info(f"{SDIST_ROOT}/pyproject.toml", data=PYPROJECT_BYTES),
                PYPROJECT_BYTES,
            )
        )
    entries.append(
        (_tar_info(f"{SDIST_ROOT}/src/boss_harness/__init__.py"), b"")
    )
    entries.extend(extras)
    with tarfile.open(path, "w:gz", format=tarfile.PAX_FORMAT) as archive:
        for info, data in entries:
            archive.addfile(info, io.BytesIO(data) if info.isfile() else None)


def _verify_archive(module, path: Path, name: str) -> tuple[bool, str]:
    error = io.StringIO()
    try:
        with path.open("rb") as handle, redirect_stderr(error):
            module.verify_artifact_identity(
                handle, name, PROJECT_NAME, module.Version(PROJECT_VERSION)
            )
    except SystemExit as exc:
        if exc.code != 2:
            raise ValueError(
                f"{name} 被拒绝时退出码必须为 2，实际为 {exc.code!r}："
                f"{error.getvalue().strip()}"
            )
        return False, f"exit={exc.code}: {error.getvalue().strip()}"
    return True, error.getvalue().strip()


def _expect_archive(
    module,
    path: Path,
    name: str,
    *,
    accepted: bool,
    contains: str = "",
    forbidden: str = "",
) -> int:
    success, detail = _verify_archive(module, path, name)
    if accepted:
        if not success:
            raise ValueError(f"{name} 应通过归档校验，实际失败：{detail}")
        return 1
    if success:
        raise ValueError(f"{name} 应拒绝不安全归档成员，实际通过")
    if contains and contains not in detail:
        raise ValueError(f"{name} 的拒绝原因未包含 {contains!r}：{detail}")
    if forbidden and forbidden in detail:
        raise ValueError(f"{name} 未在读取元数据前拒绝成员：{detail}")
    return 1


def _manifest_fixture() -> tuple[dict[str, object], list[dict[str, object]]]:
    records: list[dict[str, object]] = [
        {"name": WHEEL_NAME, "bytes": 1, "sha256": "a" * 64},
    ]
    packages = {
        "anthropic": "1.15.0",
        "build": "1.6.1",
        "hatchling": "1.33.0",
        "openai": "3.35.1",
        "packaging": "26.3",
        "pip": "26.3.1",
        "pyproject-hooks": "1.3.3",
    }
    manifest: dict[str, object] = {
        "schemaVersion": 3,
        "name": PROJECT_NAME,
        "version": PROJECT_VERSION,
        "sourceCommit": "a" * 40,
        "builtAt": "2026-12-18T00:00:00Z",
        "pythonVersion": "3.12.13",
        "buildEnvironment": {
            "pythonVersion": "3.12.13",
            "pythonImplementation": "CPython",
            "os": "Linux",
            "machine": "x86_64",
            "runner": "github-actions:ubuntu24:x64",
            "buildBackend": {
                "module": "hatchling.build",
                "package": "hatchling",
                "version": "1.33.0",
            },
            "buildTools": {
                "build": "1.6.1",
                "pip": "26.3.1",
                "packaging": "26.3",
                "pyproject-hooks": "1.3.3",
            },
            "runtimeDependencies": {
                "anthropic": "1.15.0",
                "openai": "3.35.1",
            },
            "resolvedPackages": packages,
        },
        "artifacts": records,
    }
    return manifest, records


def _expect_manifest(
    module,
    manifest: dict[str, object],
    records: list[dict[str, object]],
    *,
    accepted: bool,
    contains: str = "",
) -> int:
    error = io.StringIO()
    try:
        with redirect_stderr(error):
            module.verify_manifest(manifest, records)
    except SystemExit as exc:
        if accepted:
            raise ValueError(
                f"构建清单应通过校验，实际失败：exit={exc.code}: "
                f"{error.getvalue().strip()}"
            )
        if exc.code != 2:
            raise ValueError(f"构建清单被拒绝时退出码必须为 2，实际为 {exc.code!r}")
        if contains and contains not in error.getvalue():
            raise ValueError(
                f"构建清单拒绝原因未包含 {contains!r}：{error.getvalue().strip()}"
            )
        return 1
    if not accepted:
        raise ValueError("构建清单应拒绝，实际通过")
    return 1


def _check_manifest_behaviors(module) -> int:
    manifest, records = _manifest_fixture()
    checked = _expect_manifest(module, manifest, records, accepted=True)

    bad = copy.deepcopy(manifest)
    bad["schemaVersion"] = 2
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="schemaVersion"
    )

    bad = copy.deepcopy(manifest)
    bad["version"] = "not-a-version"
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="版本无效"
    )

    bad = copy.deepcopy(manifest)
    del bad["buildEnvironment"]
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="顶层字段不完整"
    )

    bad = copy.deepcopy(manifest)
    del bad["buildEnvironment"]["pythonVersion"]
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="buildEnvironment 字段不完整"
    )

    bad = copy.deepcopy(manifest)
    del bad["buildEnvironment"]["buildBackend"]["version"]
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="buildBackend 字段不完整"
    )

    bad = copy.deepcopy(manifest)
    del bad["buildEnvironment"]["buildTools"]["pip"]
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="buildTools 字段不完整"
    )

    bad = copy.deepcopy(manifest)
    del bad["buildEnvironment"]["runtimeDependencies"]
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="buildEnvironment 字段不完整"
    )

    bad = copy.deepcopy(manifest)
    bad["buildEnvironment"]["runtimeDependencies"] = {}
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="runtimeDependencies"
    )

    bad = copy.deepcopy(manifest)
    del bad["buildEnvironment"]["resolvedPackages"]["hatchling"]
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="resolvedPackages"
    )

    bad = copy.deepcopy(manifest)
    bad["buildEnvironment"]["buildTools"]["build"] = ""
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="buildTools.build"
    )

    bad = copy.deepcopy(manifest)
    bad["buildEnvironment"]["buildTools"]["build"] = "not-a-version"
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="版本无效"
    )

    bad = copy.deepcopy(manifest)
    bad["buildEnvironment"]["resolvedPackages"]["hatchling"] = "1.32.0"
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="buildBackend 与 resolvedPackages"
    )

    bad = copy.deepcopy(manifest)
    bad["buildEnvironment"]["resolvedPackages"]["openai"] = "3.34.0"
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="运行时依赖 openai"
    )

    bad = copy.deepcopy(manifest)
    bad["pythonVersion"] = "3.12.14"
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="pythonVersion 与 pythonVersion"
    )

    bad = copy.deepcopy(manifest)
    bad["pythonVersion"] = "not-a-version"
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="版本无效"
    )

    bad = copy.deepcopy(manifest)
    bad["buildEnvironment"]["buildBackend"]["package"] = "openai"
    checked += _expect_manifest(
        module, bad, records, accepted=False,
        contains="buildBackend.package 与 module 顶层包不一致",
    )

    bad = copy.deepcopy(manifest)
    bad["buildEnvironment"]["runner"] = "bad runner!"
    checked += _expect_manifest(
        module, bad, records, accepted=False, contains="runner"
    )
    return checked


def _expect_environment_failure(
    module,
    document: dict[str, object],
    requirements_path: Path,
    lookup,
    *,
    requirement_lookup,
    contains: str,
) -> int:
    error = io.StringIO()
    try:
        with redirect_stderr(error):
            module.collect_build_environment(
                document,
                requirements_path,
                version_lookup=lookup,
                requirement_lookup=requirement_lookup,
                environ={},
            )
    except SystemExit as exc:
        if exc.code != 2:
            raise ValueError(f"构建环境拒绝时退出码必须为 2，实际为 {exc.code!r}")
        if contains not in error.getvalue():
            raise ValueError(
                f"构建环境拒绝原因未包含 {contains!r}：{error.getvalue().strip()}"
            )
        return 1
    raise ValueError(f"构建环境应拒绝，实际通过：{contains}")


def _check_environment_behaviors(module, folder: Path) -> int:
    pins = {
        "anthropic": "1.15.0",
        "build": "1.6.1",
        "hatchling": "1.33.0",
        "openai": "3.35.1",
        "packaging": "26.3",
        "pip": "26.3.1",
        "pyproject-hooks": "1.3.3",
        "sniffio": "1.3.1",
    }
    document: dict[str, object] = {
        "project": {
            "name": PROJECT_NAME,
            "version": PROJECT_VERSION,
            "dependencies": ["anthropic>=1.15", "openai>=3.35"],
        },
        "build-system": {
            "requires": ["hatchling>=1.27"],
            "build-backend": "hatchling.build",
        },
    }
    requirements_text = (
        "# synthetic release environment\n"
        + "".join(f"{name}=={version}\n" for name, version in sorted(pins.items()))
    )
    requirements_path = folder / "requirements-release.txt"
    requirements_path.write_text(requirements_text, encoding="utf-8")

    def lookup(name: str) -> str:
        if name not in pins:
            raise module.importlib_metadata.PackageNotFoundError(name)
        return pins[name]

    metadata_requires = {
        "anthropic": ["sniffio>=1.3"],
        "build": ["packaging>=24.0", "pyproject-hooks"],
        "hatchling": ["packaging>=24.2"],
    }

    def requires_lookup(name: str) -> list[str]:
        return metadata_requires.get(name, [])

    environment = module.collect_build_environment(
        document,
        requirements_path,
        version_lookup=lookup,
        requirement_lookup=requires_lookup,
        environ={},
    )
    if environment["buildBackend"] != {
        "module": "hatchling.build",
        "package": "hatchling",
        "version": "1.33.0",
    }:
        raise ValueError("构建环境未记录实际解析的构建后端")
    if environment["buildTools"] != {
        "build": "1.6.1",
        "pip": "26.3.1",
        "packaging": "26.3",
        "pyproject-hooks": "1.3.3",
    }:
        raise ValueError("构建环境未记录锁定的构建工具版本")
    if environment["runtimeDependencies"] != {
        "anthropic": "1.15.0",
        "openai": "3.35.1",
    }:
        raise ValueError("构建环境未记录直接运行时依赖版本")
    if environment["resolvedPackages"] != pins:
        raise ValueError("构建环境未记录完整解析包版本")
    if "runner" in environment:
        raise ValueError("非 GitHub Actions 环境不应记录 runner")
    checked = 1

    ci_environment = module.collect_build_environment(
        document,
        requirements_path,
        version_lookup=lookup,
        requirement_lookup=requires_lookup,
        environ={
            "GITHUB_ACTIONS": "true",
            "ImageOS": "ubuntu24",
            "RUNNER_ARCH": "X64",
        },
    )
    if ci_environment.get("runner") != "github-actions:ubuntu24:x64":
        raise ValueError("GitHub Actions runner 未被规范记录")
    checked += 1

    actual_pins = module.load_release_requirements(ROOT / RELEASE_REQUIREMENTS)
    required_packages = {
        "build", "pip", "packaging", "pyproject-hooks",
        "hatchling", "anthropic", "openai",
    }
    missing = sorted(required_packages - set(actual_pins))
    if missing:
        raise ValueError(f"{RELEASE_REQUIREMENTS} 缺少固定版本：{'、'.join(missing)}")
    checked += 1

    unpinned = folder / "unpinned.txt"
    unpinned.write_text("build>=1.6.1\n", encoding="utf-8")
    checked += _expect_environment_failure(
        module, document, unpinned, lookup,
        requirement_lookup=requires_lookup, contains="精确",
    )

    duplicate = folder / "duplicate.txt"
    duplicate.write_text(requirements_text + "build==1.6.1\n", encoding="utf-8")
    checked += _expect_environment_failure(
        module, document, duplicate, lookup,
        requirement_lookup=requires_lookup, contains="重复",
    )

    invalid_version = folder / "invalid-version.txt"
    invalid_version.write_text(
        requirements_text.replace("build==1.6.1\n", "build==not-a-version\n"),
        encoding="utf-8",
    )
    checked += _expect_environment_failure(
        module, document, invalid_version, lookup,
        requirement_lookup=requires_lookup, contains="版本无效",
    )

    missing_backend = folder / "missing-backend.txt"
    missing_backend.write_text(
        requirements_text.replace("hatchling==1.33.0\n", ""), encoding="utf-8"
    )
    checked += _expect_environment_failure(
        module, document, missing_backend, lookup,
        requirement_lookup=requires_lookup, contains="缺少构建后端 hatchling",
    )

    missing_tool = folder / "missing-tool.txt"
    missing_tool.write_text(
        requirements_text.replace("pip==26.3.1\n", ""), encoding="utf-8"
    )
    checked += _expect_environment_failure(
        module, document, missing_tool, lookup,
        requirement_lookup=requires_lookup, contains="缺少构建工具 pip",
    )

    missing_dependency = folder / "missing-dependency.txt"
    missing_dependency.write_text(
        requirements_text.replace("anthropic==1.15.0\n", ""), encoding="utf-8"
    )
    checked += _expect_environment_failure(
        module, document, missing_dependency, lookup,
        requirement_lookup=requires_lookup, contains="缺少运行时依赖 anthropic",
    )

    invalid_requirement = copy.deepcopy(document)
    invalid_requirement["project"]["dependencies"] = ["anthropic=>=1.15"]
    checked += _expect_environment_failure(
        module, invalid_requirement, requirements_path, lookup,
        requirement_lookup=requires_lookup, contains="无法解析",
    )

    build_constraint = copy.deepcopy(document)
    build_constraint["build-system"]["requires"] = ["hatchling>=999"]
    checked += _expect_environment_failure(
        module, build_constraint, requirements_path, lookup,
        requirement_lookup=requires_lookup, contains="构建依赖 hatchling==1.33.0 不满足约束",
    )

    runtime_constraint = copy.deepcopy(document)
    runtime_constraint["project"]["dependencies"] = [
        "anthropic>=999", "openai>=3.35",
    ]
    checked += _expect_environment_failure(
        module, runtime_constraint, requirements_path, lookup,
        requirement_lookup=requires_lookup, contains="运行时依赖 anthropic==1.15.0 不满足约束",
    )

    missing_build_dependency = copy.deepcopy(document)
    missing_build_dependency["build-system"]["requires"] = [
        "hatchling>=1.27", "wheel>=0.45",
    ]
    checked += _expect_environment_failure(
        module, missing_build_dependency, requirements_path, lookup,
        requirement_lookup=requires_lookup, contains="缺少构建依赖 wheel",
    )

    missing_transitive = folder / "missing-transitive.txt"
    missing_transitive.write_text(
        requirements_text.replace("sniffio==1.3.1\n", ""), encoding="utf-8"
    )
    checked += _expect_environment_failure(
        module, document, missing_transitive, lookup,
        requirement_lookup=requires_lookup,
        contains="缺少 anthropic 的依赖 sniffio 的固定版本",
    )

    def drifted_requires_lookup(name: str) -> list[str]:
        if name == "anthropic":
            return ["sniffio>=999"]
        return requires_lookup(name)

    checked += _expect_environment_failure(
        module, document, requirements_path, lookup,
        requirement_lookup=drifted_requires_lookup,
        contains="anthropic 的依赖 sniffio==1.3.1 不满足约束",
    )

    def missing_lookup(name: str) -> str:
        if name == "pip":
            raise module.importlib_metadata.PackageNotFoundError(name)
        return pins[name]

    checked += _expect_environment_failure(
        module, document, requirements_path, missing_lookup,
        requirement_lookup=requires_lookup, contains="缺少",
    )

    def drifted_lookup(name: str) -> str:
        if name == "build":
            return "1.6.0"
        return pins[name]

    checked += _expect_environment_failure(
        module, document, requirements_path, drifted_lookup,
        requirement_lookup=requires_lookup,
        contains="固定为 1.6.1",
    )
    return checked


def _check_behaviors() -> int:
    module = _load_release_assets()
    checked = 0
    with tempfile.TemporaryDirectory() as raw:
        folder = Path(raw)
        wheel = folder / WHEEL_NAME
        sdist = folder / SDIST_NAME

        _write_wheel(wheel)
        checked += _expect_archive(module, wheel, WHEEL_NAME, accepted=True)
        _write_sdist(sdist)
        checked += _expect_archive(module, sdist, SDIST_NAME, accepted=True)
        _write_wheel(
            wheel,
            (
                (
                    _zip_info_with_unicode_path(
                        "boss_harness/label.txt", "boss_harness/label.txt"
                    ),
                    b"label",
                ),
            ),
        )
        checked += _expect_archive(module, wheel, WHEEL_NAME, accepted=True)

        _write_wheel(wheel, ((_zip_info("/escape.py"), b""),))
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="绝对路径成员"
        )
        _write_wheel(wheel, ((_zip_info("C:/escape.py"), b""),))
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="Windows 盘符前缀成员"
        )
        _write_wheel(wheel, ((_zip_info("boss_harness\\escape.py"), b""),))
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="反斜杠"
        )
        _write_wheel(wheel, ((_zip_info("boss_harness/esc\x01ape.py"), b""),))
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="控制字符"
        )
        _write_wheel(
            wheel,
            ((_zip_info("boss_harness/NULX.txt"), b"unsafe"),),
            patch_name=("boss_harness/NULX.txt", "boss_harness/NUL\x00.txt"),
        )
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="控制字符"
        )
        _write_wheel(wheel, ((_zip_info(""), b""),))
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="空成员路径"
        )
        _write_wheel(wheel, ((_zip_info("boss_harness//escape.py"), b""),))
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="不安全成员路径"
        )
        _write_wheel(wheel, ((_zip_info("boss_harness/./escape.py"), b""),))
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="不安全成员路径"
        )
        _write_wheel(wheel, ((_zip_info("boss_harness/../escape.py"), b""),))
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="不安全成员路径"
        )
        _write_wheel(
            wheel,
            (
                (
                    _zip_info_with_unicode_path(
                        "boss_harness/safe.txt", "../escaped.txt"
                    ),
                    b"",
                ),
            ),
        )
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="不安全成员路径"
        )
        _write_wheel(
            wheel,
            (
                (
                    _zip_info_with_unicode_path(
                        "boss_harness/safe.txt", "boss_harness/other.txt"
                    ),
                    b"",
                ),
            ),
        )
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="成员路径别名不一致"
        )
        _write_wheel(
            wheel,
            (
                (
                    _zip_info_with_unicode_path(
                        "boss_harness/safe.txt", "../local-escape.txt"
                    ),
                    b"",
                ),
            ),
        )
        _replace_central_extra_header_id(wheel, 0x7075, 0x7074)
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="不安全成员路径"
        )
        _write_wheel(
            wheel,
            (
                (
                    _zip_info_with_unicode_path(
                        "boss_harness/safe.txt", "boss_harness/local-other.txt"
                    ),
                    b"",
                ),
            ),
        )
        _replace_central_extra_header_id(wheel, 0x7075, 0x7074)
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="成员路径别名不一致"
        )
        _write_wheel(
            wheel,
            (
                (
                    _zip_info_with_unicode_path(
                        "boss_harness/first.txt", "boss_harness/shared.txt"
                    ),
                    b"",
                ),
                (
                    _zip_info_with_unicode_path(
                        "boss_harness/second.txt", "boss_harness/shared.txt"
                    ),
                    b"",
                ),
            ),
        )
        _replace_central_extra_header_id(wheel, 0x7075, 0x7074)
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="成员路径别名不一致"
        )
        _write_wheel(
            wheel,
            (
                (
                    _zip_info_with_unicode_path(
                        "boss_harness/safe.txt", "boss_harness/safe.txt"
                    ),
                    b"",
                ),
            ),
        )
        _corrupt_local_unicode_crc(wheel)
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="本地文件头 Unicode 路径扩展 CRC 不一致"
        )
        _write_wheel(
            wheel,
            ((_zip_info("boss_harness/LOCALX.txt"), b"x"),),
            patch_first_name=("boss_harness/LOCALX.txt", "../escape/xxxxxxxxxxxxx"),
        )
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="本地文件头"
        )
        _write_wheel(
            wheel,
            ((_zip_info("boss_harness/trailing.txt/"), b""),),
        )
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="不安全成员路径"
        )
        _write_wheel(
            wheel,
            ((_zip_info("other-1.0.dist-info/WHEEL"), b"Wheel-Version: 1.0\n"),),
        )
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="唯一的 .dist-info"
        )
        _write_wheel(
            wheel,
            (
                (_zip_info("boss_harness/README.txt"), b""),
                (_zip_info("boss_harness/readme.TXT"), b""),
            ),
        )
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="重复成员路径"
        )
        _write_wheel(
            wheel,
            (
                (_zip_info("boss_harness/Foo/", stat.S_IFDIR), b""),
                (_zip_info("boss_harness/foo"), b""),
            ),
        )
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="重复成员路径"
        )
        _write_wheel(
            wheel,
            (
                (_zip_info("boss_harness/caf\u00e9.txt"), b""),
                (_zip_info("boss_harness/cafe\u0301.txt"), b""),
            ),
        )
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="重复成员路径"
        )
        _write_wheel(
            wheel,
            ((_zip_info("boss_harness/link", stat.S_IFLNK), b"../escape.py"),),
        )
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="符号链接成员"
        )
        _write_wheel(
            wheel,
            ((_zip_info("boss_harness/fifo", stat.S_IFIFO), b""),),
        )
        checked += _expect_archive(
            module, wheel, WHEEL_NAME, accepted=False, contains="非常规文件或目录成员"
        )

        _write_sdist(sdist, ((_tar_info("/escape.py", data=b""), b""),))
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="绝对路径成员"
        )
        _write_sdist(sdist, ((_tar_info("C:escape.py", data=b""), b""),))
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="Windows 盘符前缀成员"
        )
        _write_sdist(
            sdist,
            ((_tar_info(f"{SDIST_ROOT}\\escape.py", data=b""), b""),),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="反斜杠"
        )
        _write_sdist(
            sdist,
            ((_tar_info(f"{SDIST_ROOT}/esc\x85ape.py", data=b""), b""),),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="控制字符"
        )
        nul_info = _tar_info(f"{SDIST_ROOT}/NULX.txt", data=b"unsafe")
        nul_info.pax_headers = {"path": f"{SDIST_ROOT}/NUL\x00.txt"}
        _write_sdist(sdist, ((nul_info, b"unsafe"),))
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="控制字符"
        )
        _write_sdist(sdist, ((_tar_info("", data=b""), b""),))
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="空成员路径"
        )
        _write_sdist(
            sdist,
            ((_tar_info(f"{SDIST_ROOT}//escape.py", data=b""), b""),),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="不安全成员路径"
        )
        _write_sdist(
            sdist,
            ((_tar_info(f"{SDIST_ROOT}/./escape.py", data=b""), b""),),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="不安全成员路径"
        )
        _write_sdist(
            sdist,
            ((_tar_info(f"{SDIST_ROOT}/../escape.py", data=b""), b""),),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="不安全成员路径"
        )
        _write_sdist(
            sdist,
            ((_tar_info("escape.py", data=b""), b""),),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="sdist 根目录之外"
        )
        _write_sdist(
            sdist,
            ((_tar_info("escape/", tarfile.DIRTYPE), None),),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="sdist 根目录之外"
        )
        _write_sdist(
            sdist,
            (
                (
                    _tar_info(f"{SDIST_ROOT}/sparse", tarfile.GNUTYPE_SPARSE),
                    None,
                ),
            ),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="非普通文件或目录"
        )
        pax_sparse = _tar_info(f"{SDIST_ROOT}/pax-sparse", data=b"x")
        pax_sparse.pax_headers = {
            "GNU.sparse.map": "0,1",
            "GNU.sparse.size": "1",
        }
        _write_sdist(sdist, ((pax_sparse, b"x"),))
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="非普通文件或目录"
        )
        _write_sdist(
            sdist,
            (
                (_tar_info(f"{SDIST_ROOT}/README.txt", data=b""), b""),
                (_tar_info(f"{SDIST_ROOT}/readme.TXT", data=b""), b""),
            ),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="重复成员路径"
        )
        _write_sdist(
            sdist,
            (
                (_tar_info(f"{SDIST_ROOT}/Dir/", tarfile.DIRTYPE), None),
                (_tar_info(f"{SDIST_ROOT}/dir/", tarfile.DIRTYPE), None),
            ),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="重复成员路径"
        )
        _write_sdist(
            sdist,
            (
                (
                    _tar_info(
                        f"{SDIST_ROOT}/link",
                        tarfile.SYMTYPE,
                        linkname="../escape.py",
                    ),
                    None,
                ),
            ),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="非普通文件或目录的成员"
        )
        _write_sdist(
            sdist,
            (
                (
                    _tar_info(
                        f"{SDIST_ROOT}/hardlink",
                        tarfile.LNKTYPE,
                        linkname=f"{SDIST_ROOT}/PKG-INFO",
                    ),
                    None,
                ),
            ),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="非普通文件或目录的成员"
        )
        _write_sdist(
            sdist,
            (
                (
                    _tar_info(f"{SDIST_ROOT}/device", tarfile.CHRTYPE),
                    None,
                ),
            ),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="非普通文件或目录的成员"
        )
        _write_sdist(
            sdist,
            (
                (
                    _tar_info(f"{SDIST_ROOT}/fifo", tarfile.FIFOTYPE),
                    None,
                ),
            ),
        )
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="非普通文件或目录的成员"
        )

        _write_wheel(
            wheel,
            ((_zip_info("boss_harness/link", stat.S_IFLNK), b"../escape.py"),),
            include_metadata=False,
        )
        checked += _expect_archive(
            module,
            wheel,
            WHEEL_NAME,
            accepted=False,
            contains="符号链接成员",
            forbidden="METADATA",
        )
        _write_sdist(
            sdist,
            (
                (
                    _tar_info(
                        f"{SDIST_ROOT}/link",
                        tarfile.SYMTYPE,
                        linkname="../escape.py",
                    ),
                    None,
                ),
            ),
            include_metadata=False,
        )
        checked += _expect_archive(
            module,
            sdist,
            SDIST_NAME,
            accepted=False,
            contains="非普通文件或目录的成员",
            forbidden="PKG-INFO",
        )
        _write_wheel(wheel, include_metadata=False)
        checked += _expect_archive(
            module,
            wheel,
            WHEEL_NAME,
            accepted=False,
            contains="未包含唯一的 .dist-info 目录",
        )
        _write_sdist(sdist, include_metadata=False)
        checked += _expect_archive(
            module, sdist, SDIST_NAME, accepted=False, contains="未包含根目录 PKG-INFO"
        )
        checked += _check_manifest_behaviors(module)
        checked += _check_environment_behaviors(module, folder)
        checked += _check_tomllib_fallback(module)
        checked += _check_tomllib_main_failure(module)
    return checked


def _check_tomllib_fallback(module) -> int:
    """tomllib 探测型导入：3.10 上模块仍可加载，用到时报结构化错误而非裸异常。

    矩阵的 3.10 腿经 `check_release_assets.py` 用 importlib 加载本模块；若这里
    裸 `import tomllib` 会在加载时抛 ModuleNotFoundError 逃逸出 main() 的异常
    捕获。因此加载后把 `tomllib` 置 None 模拟 3.10 环境，核对两个消费路径
    （`_load_pyproject` 与 `main`）都先经 `_require_tomllib()` 给出 exit=2 的
    结构化错误，随后恢复原值不影响后续行为。
    """
    checked = 0
    original = module.tomllib
    module.tomllib = None
    try:
        checked += _expect_tomllib_failure(
            module, lambda: module._load_pyproject(PYPROJECT_BYTES, "x/pyproject.toml"),
            "_load_pyproject",
        )
    finally:
        module.tomllib = original
    return checked


def _check_tomllib_main_failure(module) -> int:
    """main() 的 3.10 探针：缺 tomllib 时在 _require_tomllib 即 exit=2。"""
    checked = 0
    original = module.tomllib
    module.tomllib = None
    try:
        argv = sys.argv
        sys.argv = [
            "release_assets.py", "--version", PROJECT_VERSION,
            "--commit", "a" * 40, "--out-dir", str(ROOT / "dist"), WHEEL_NAME,
        ]
        try:
            checked += _expect_tomllib_failure(module, module.main, "main")
        finally:
            sys.argv = argv
    finally:
        module.tomllib = original
    return checked


def _expect_tomllib_failure(module, call, label: str) -> int:
    error = io.StringIO()
    try:
        with redirect_stderr(error):
            call()
    except SystemExit as exc:
        if exc.code != 2:
            raise ValueError(
                f"{label} 在缺少 tomllib 时退出码必须为 2，实际为 {exc.code!r}："
                f"{error.getvalue().strip()}"
            ) from None
    else:
        raise ValueError(f"{label} 在缺少 tomllib 时应以退出码 2 失败")
    detail = error.getvalue()
    if "缺少 tomllib" not in detail or "Python 3.11" not in detail:
        raise ValueError(f"{label} 的缺少 tomllib 错误未给出结构化说明：{detail.strip()}")
    return 1


def check_release_assets() -> tuple[int, int, int]:
    try:
        tree = ast.parse(_read(SCRIPT))
    except SyntaxError:
        raise ValueError(f"无法解析 {SCRIPT}") from None
    values = _assigned(tree)
    for name, expected in CONSTANTS.items():
        if name not in values:
            raise ValueError(f"{SCRIPT} 缺少 {name}")
        if _int_value(values[name], values) != expected:
            raise ValueError(f"{SCRIPT} 的 {name} 必须是 {expected}")
    source = _read(SCRIPT)
    missing = [fragment for fragment in FRAGMENTS if fragment not in source]
    if missing:
        raise ValueError("发布资产守卫缺少：" + "、".join(missing))
    workflow = _read(WORKFLOW)
    missing = [fragment for fragment in WORKFLOW_FRAGMENTS if fragment not in workflow]
    if missing:
        raise ValueError("CI 发布资产校验步骤缺少：" + "、".join(missing))
    behaviors = _check_behaviors()
    return len(CONSTANTS), len(FRAGMENTS) + len(WORKFLOW_FRAGMENTS), behaviors


def main() -> int:
    try:
        constants, guards, behaviors = check_release_assets()
    except (OSError, ValueError) as error:
        print(f"发布资产边界核对失败，{error}", file=sys.stderr)
        return 2
    print(
        f"发布资产边界一致：{constants} 个常量、{guards} 项清单与工作流防护、"
        f"{behaviors} 项归档、清单与环境行为"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
