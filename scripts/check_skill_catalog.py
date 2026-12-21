#!/usr/bin/env python3
"""核对技能目录枚举、描述符读取、来源合并与符号链接边界。

`SkillCatalog` 从已解析 workspace 根逐级打开 `.boss-harness` / `.boss-cli`、
`skills` 与技能目录，任何一级符号链接都拒绝；`_candidate_ids` 只做有界枚举，
读取经 `workspace_fs` 的 `read_regular_file`，失败按稳定状态归类为
`_problem_reason`。同名技能按工作区 → 用户级 → 内置优先，被覆盖的只读层按
顺序进入 `overrides`，descriptor 明确记录生效来源；有效技能与问题清单各自
封顶，`skillsTruncated` / `problemsTruncated` / `candidatesTruncated` 如实说明
截断，`list()` 只投影扫描结果。脚本同时用临时目录对照祖先链接、技能目录链接、
`SKILL.md` 链接及外部目标字节 / mtime 不变。不启动模型、网络或招聘平台。
"""

from __future__ import annotations

import ast
import os
from pathlib import Path
import shutil
import stat
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = "harness/src/boss_harness/resources.py"
sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness import resources as resources_module  # noqa: E402
from boss_harness.resources import SkillCatalog  # noqa: E402

_REAL_SCANDIR = os.scandir

CANDIDATE_ORDER = (
    "def _candidate_ids(self, limit: int = MAX_SKILL_DESCRIPTORS) -> tuple[list[str], bool]:",
    "chain = open_workspace_chain(self.workspace, self._root_parts)",
    "except WorkspacePathError as error:",
    'if error.reason == "missing":',
    "return [], False",
    'if error.reason == "symlink":',
    'raise ValueError("技能目录不能是符号链接；请改为工作区内的普通目录")',
    'if error.reason == "unsupported":',
    "raise ValueError(WORKSPACE_FS_UNSUPPORTED) from None",
    'if error.reason in {"not_directory", "changed"}:',
    'raise ValueError("技能目录不是普通目录")',
    'raise ValueError("无法读取技能目录；请检查目录权限后重试") from None',
    "candidates: list[str] = []",
    "dropped = False",
    "try:",
    "chain.verify()",
    "with os.scandir(chain.fd) as entries:",
    "if not self._entry_is_candidate(entry):",
    "continue",
    "if len(candidates) < limit:",
    "candidates.append(entry.name)",
    "continue",
    "dropped = True",
    "largest = max(range(len(candidates)),",
    "key=lambda index: candidates[index])",
    "if entry.name < candidates[largest]:",
    "candidates[largest] = entry.name",
    "chain.verify()",
    "except WorkspacePathError as error:",
    'if error.reason == "symlink":',
    'raise ValueError("技能目录不能是符号链接；请改为工作区内的普通目录") from None',
    'if error.reason in {"not_directory", "changed"}:',
    'raise ValueError("技能目录不是普通目录") from None',
    "except OSError:",
    'raise ValueError("无法读取技能目录；请检查目录权限后重试") from None',
    "return sorted(candidates), dropped",
    "finally:",
    "chain.close()",
)
SCAN_ORDER = (
    "def scan(self) -> dict:",
    "limit = self.MAX_SKILL_DESCRIPTORS",
    "while True:",
    "skills: list[dict] = []",
    "problems: list[dict] = []",
    "skills_dropped = False",
    "candidates, dropped = self._candidate_ids(limit)",
    'seen = {skill_id: "workspace" for skill_id in candidates}',
    "overridden: dict[str, list[str]] = {}",
    'merged = [(skill_id, "workspace") for skill_id in candidates]',
    "readonly_dropped = False",
    'for layer, (ids, layer_dropped) in (("user", self._user_candidates(limit)),',
    '("builtin", self._builtin_candidates(limit))):',
    "readonly_dropped = readonly_dropped or layer_dropped",
    "for skill_id in ids:",
    "if skill_id in seen:",
    "overridden.setdefault(skill_id, []).append(layer)",
    "continue",
    "seen[skill_id] = layer",
    "merged.append((skill_id, layer))",
    "for skill_id, layer in merged:",
    'skill_id.encode("utf-8")',
    "except UnicodeEncodeError:",
    '"id": repr(skill_id)[:200],',
    '"reason": "目录名不是有效的 UTF-8，无法通过协议读取"})',
    "if len(skill_id) > self.MAX_EXISTING_SKILL_ID:",
    'problems.append({"id": skill_id[:self.MAX_EXISTING_SKILL_ID],',
    '"reason": f"目录名超过 {self.MAX_EXISTING_SKILL_ID} 个字符，无法按技能读取"})',
    "result = self._read_skill(skill_id, layer)",
    "loaded = self._decode_skill(result)",
    "if loaded is None:",
    '"SKILL.md 不是有效的 UTF-8 文本" if result.status == "ok"',
    "else self._problem_reason(result))",
    'problems.append({"id": skill_id, "reason": reason})',
    "body, byte_length, digest = loaded",
    "fields = self._fields(body)",
    "if len(skills) < self.MAX_SKILL_DESCRIPTORS:",
    "descriptor = self._descriptor(",
    "skill_id, fields, digest, byte_length,",
    "source=layer, overrides=overridden.get(skill_id, ()))",
    "skills.append(descriptor)",
    "else:",
    "skills_dropped = True",
    "exhausted = not dropped and not readonly_dropped",
    "fulfilled = (len(skills) >= self.MAX_SKILL_DESCRIPTORS",
    "and len(problems) >= self.MAX_SKILL_DESCRIPTORS)",
    "if exhausted or fulfilled or limit >= self.MAX_SKILL_SCAN_ENTRIES:",
    'return {"skills": skills, "problems": problems[:self.MAX_SKILL_DESCRIPTORS],',
    '**({"problemsTruncated": True}',
    "if len(problems) > self.MAX_SKILL_DESCRIPTORS else {}),",
    '**({"skillsTruncated": True} if skills_dropped else {}),',
    '**({} if exhausted else {"candidatesTruncated": True})}',
    "limit = min(limit * 2, self.MAX_SKILL_SCAN_ENTRIES)",
)
ENTRY_ORDER = (
    "def _entry_is_candidate(entry: os.DirEntry[str]) -> bool:",
    "return entry.is_dir(follow_symlinks=False) or entry.is_symlink()",
    "except (OSError, RuntimeError):",
    "return False",
)
OPEN_ORDER = (
    "def _open_skill_directory(self, skill_id: str, layer: str) -> Iterator[int]:",
    'if layer in {"user", "builtin"}:',
    "root = self.user_root if layer == \"user\" else self.builtin_root",
    "root_fd = open_source_root(root)",
    "directory = -1",
    "directory, _ = open_child_directory(root_fd, skill_id)",
    "verify_directory_entry(root_fd, skill_id, directory, 1)",
    "yield directory",
    "verify_directory_entry(root_fd, skill_id, directory, 1)",
    'if layer != "workspace":',
    'raise WorkspacePathError("invalid")',
    "with open_workspace_chain(self.workspace, (*self._root_parts, skill_id)) as chain:",
    "chain.verify()",
    "yield chain.fd",
    "chain.verify()",
)
READ_ORDER = (
    "def _read_skill(self, skill_id: str, layer: str) -> FileRead:",
    "with self._open_skill_directory(skill_id, layer) as directory:",
    'read_regular_file(directory, "SKILL.md", self.MAX_SKILL_BYTES)',
    "except WorkspacePathError as error:",
    'return FileRead(f"directory_{error.reason}")',
)
DECODE_ORDER = (
    "def _decode_skill(result: FileRead) -> tuple[str, int, str] | None:",
    'if result.status != "ok":',
    "return None",
    'result.data.decode("utf-8")',
    "hashlib.sha256(result.data).hexdigest()",
)
REASON_ORDER = (
    "def _problem_reason(cls, result: FileRead) -> str:",
    'if result.status == "missing":',
    'return "缺少 SKILL.md 文件"',
    'if result.status == "not_regular":',
    'return "SKILL.md 不是普通文件（可能是符号链接或目录）"',
    'if result.status == "too_large":',
    'return f"SKILL.md 超过 {cls.MAX_SKILL_BYTES} 字节"',
    'if result.status == "directory_symlink":',
    'return "技能目录不能是符号链接"',
    'if result.status in {"directory_not_directory", "directory_changed"}:',
    'return "技能目录不是普通目录"',
    'if result.status == "directory_missing":',
    'return "技能目录不存在或不可读取"',
    'if result.status == "directory_unreadable":',
    'return "无法读取技能目录"',
    'if result.status == "directory_unsupported":',
    "return WORKSPACE_FS_UNSUPPORTED",
    'if result.status == "directory_invalid":',
    'return "技能路径越界"',
    'if result.status == "unreadable":',
    'return "无法读取 SKILL.md"',
    'return "SKILL.md 不可读取"',
)
LIST_ORDER = (
    "def list(self) -> list[dict]:",
    'return self.scan()["skills"]',
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _method(tree: ast.Module, source: str, name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "SkillCatalog":
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"缺少方法 SkillCatalog.{name}")


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


SKILL_SOURCE = "---\nname: Demo\ndescription: 演示技能\n---\n正文"


def _make_skill(root: Path, skill_id: str, source: str = SKILL_SOURCE) -> Path:
    directory = root / skill_id
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "SKILL.md"
    target.write_text(source, encoding="utf-8")
    return target


def _snapshot(path: Path) -> tuple[bytes, int]:
    return path.read_bytes(), os.lstat(path).st_mtime_ns


def _tree_snapshot(root: Path) -> tuple[tuple[object, ...], ...]:
    entries: list[tuple[object, ...]] = []

    def visit(path: Path, relative: str) -> None:
        observed = os.lstat(path)
        kind = stat.S_IFMT(observed.st_mode)
        data = path.read_bytes() if stat.S_ISREG(observed.st_mode) else None
        entries.append(
            (relative, kind, observed.st_dev, observed.st_ino,
             observed.st_mtime_ns, data))
        if stat.S_ISDIR(observed.st_mode):
            with _REAL_SCANDIR(path) as scan:
                for entry in sorted(scan, key=lambda item: item.name):
                    child_relative = entry.name if relative == "." else f"{relative}/{entry.name}"
                    visit(Path(entry.path), child_relative)

    visit(root, ".")
    return tuple(entries)


def _replace_ancestor(original: Path, staged: Path, moved: Path,
                      replacement: str) -> tuple[Path, tuple[tuple[object, ...], ...],
                                                  tuple[tuple[object, ...], ...],
                                                  tuple[int, int, int]]:
    os.rename(original, moved)
    if replacement == "symlink":
        os.symlink(staged, original, target_is_directory=True)
        replacement_root = staged
    elif replacement == "directory":
        os.rename(staged, original)
        replacement_root = original
    else:
        raise ValueError(f"未知替换类型：{replacement}")
    observed = os.lstat(original)
    return (
        replacement_root,
        _tree_snapshot(moved),
        _tree_snapshot(replacement_root),
        (observed.st_mode, observed.st_dev, observed.st_ino),
    )


class _SwappingScan:
    def __init__(self, scan, attack) -> None:
        self._scan = scan
        self._attack = attack

    def __enter__(self):
        return self._scan

    def __exit__(self, *_exc: object) -> None:
        try:
            self._scan.close()
        finally:
            self._attack()


class _OsProxy:
    def __init__(self, *, scandir) -> None:
        self.scandir = scandir

    def __getattr__(self, name: str):
        return getattr(os, name)


def _catalog_workspace(case: Path, ancestor: str):
    workspace = case / "workspace"
    skills = workspace / ".boss-harness" / "skills"
    _make_skill(skills, "demo")
    original = workspace / ".boss-harness" if ancestor == ".boss-harness" else skills
    staged = case / "staged"
    moved = case / "moved"
    shutil.copytree(original, staged)
    return workspace, skills, original, staged, moved


def _toctou_checks(base: Path) -> int:
    checked = 0
    for replacement in ("symlink", "directory"):
        for ancestor in (".boss-harness", "skills"):
            # 枚举：候选目录扫描结束后换名，必须在返回前复核完整链。
            case = base / f"list-{ancestor[1:]}-{replacement}"
            workspace, skills, original, staged, moved = _catalog_workspace(
                case, ancestor)
            catalog = SkillCatalog(skills, workspace=workspace)
            captured_list: list[tuple[Path, tuple[tuple[object, ...], ...],
                                      tuple[tuple[object, ...], ...],
                                      tuple[int, int, int]]] = []

            def attack_list(*args, **kwargs):
                scan = _REAL_SCANDIR(*args, **kwargs)

                def replace_on_exit() -> None:
                    if not captured_list:
                        captured_list.append(
                            _replace_ancestor(original, staged, moved, replacement))

                return _SwappingScan(scan, replace_on_exit)

            with patch.object(
                    resources_module, "os", _OsProxy(scandir=attack_list)):
                expected = (
                    "技能目录不能是符号链接；请改为工作区内的普通目录"
                    if replacement == "symlink" else "技能目录不是普通目录")
                error = _expect_error(catalog.list, f"列表 {ancestor} {replacement}")
                checked += _expect_value(
                    error, expected, f"列表 {ancestor} {replacement} 换名错误")
            replacement_root, moved_before, replacement_before, identity = captured_list[0]
            observed = os.lstat(original)
            checked += _expect_value(
                (_tree_snapshot(moved), _tree_snapshot(replacement_root),
                 (observed.st_mode, observed.st_dev, observed.st_ino)),
                (moved_before, replacement_before, identity),
                f"列表 {ancestor} {replacement} 换名后无改动")

            # 读取：SKILL.md 读取结束后换名，链上最后一刻复核必须拒绝结果。
            case = base / f"scan-{ancestor[1:]}-{replacement}"
            workspace, skills, original, staged, moved = _catalog_workspace(
                case, ancestor)
            catalog = SkillCatalog(skills, workspace=workspace)
            captured_scan: list[tuple[Path, tuple[tuple[object, ...], ...],
                                      tuple[tuple[object, ...], ...],
                                      tuple[int, int, int]]] = []
            real_read = resources_module.read_regular_file

            def attack_scan(parent_fd, name, max_bytes):
                result = real_read(parent_fd, name, max_bytes)
                if not captured_scan:
                    captured_scan.append(
                        _replace_ancestor(original, staged, moved, replacement))
                return result

            with patch.object(
                    resources_module, "read_regular_file", side_effect=attack_scan):
                scanned = catalog.scan()
            expected_problem = (
                "技能目录不能是符号链接" if replacement == "symlink"
                else "技能目录不是普通目录")
            checked += _expect_value(
                (scanned["skills"],
                 {item["id"]: item["reason"] for item in scanned["problems"]}.get("demo")),
                ([], expected_problem), f"扫描 {ancestor} {replacement} 换名拒绝")
            replacement_root, moved_before, replacement_before, identity = captured_scan[0]
            observed = os.lstat(original)
            checked += _expect_value(
                (_tree_snapshot(moved), _tree_snapshot(replacement_root),
                 (observed.st_mode, observed.st_dev, observed.st_ino)),
                (moved_before, replacement_before, identity),
                f"扫描 {ancestor} {replacement} 换名后无改动")
    return checked


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"技能目录行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, label: str) -> str:
    try:
        call()
    except (ValueError, OSError) as error:
        return str(error)
    raise ValueError(f"技能目录行为变化 {label}：未抛出 ValueError / OSError")


def _behavior_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory:
        base = Path(directory)
        workspace = base / "workspace"
        workspace.mkdir()
        root = workspace / ".boss-harness" / "skills"
        catalog = SkillCatalog(root, workspace=workspace)
        checked += _expect_value(catalog.scan(), {"skills": [], "problems": []},
                                 "缺失技能目录")

        _make_skill(root, "demo")
        scanned = catalog.scan()
        checked += _expect_value(([item["id"] for item in scanned["skills"]],
                                  scanned["problems"]), (["demo"], []), "正常扫描")
        checked += _expect_value(catalog.read("demo")["content"], SKILL_SOURCE, "正常读取")

        external_root = base / "external" / "skills"
        external_target = _make_skill(external_root, "demo")
        external_before = _snapshot(external_target)
        (root / "linked-dir").symlink_to(external_root / "demo", target_is_directory=True)
        (root / "linked-file").mkdir()
        (root / "linked-file" / "SKILL.md").symlink_to(external_target)
        (root / "missing-file").mkdir()
        (root / "directory-file" / "SKILL.md").mkdir(parents=True)
        (root / "too-large").mkdir()
        (root / "too-large" / "SKILL.md").write_bytes(
            b"a" * (SkillCatalog.MAX_SKILL_BYTES + 1))
        (root / "bad-utf8").mkdir()
        (root / "bad-utf8" / "SKILL.md").write_bytes(b"\xff\xfe")
        scanned = catalog.scan()
        problems = {item["id"]: item["reason"] for item in scanned["problems"]}
        checked += _expect_value([item["id"] for item in scanned["skills"]], ["demo"],
                                 "混合目录有效清单")
        checked += _expect_value(problems.get("linked-dir"), "技能目录不能是符号链接",
                                 "技能目录符号链接")
        checked += _expect_value(problems.get("linked-file"),
                                 "SKILL.md 不是普通文件（可能是符号链接或目录）",
                                 "技能文件符号链接")
        checked += _expect_value(problems.get("missing-file"), "缺少 SKILL.md 文件",
                                 "缺失技能文件")
        checked += _expect_value(problems.get("directory-file"),
                                 "SKILL.md 不是普通文件（可能是符号链接或目录）",
                                 "技能文件目录")
        checked += _expect_value(problems.get("too-large"),
                                 f"SKILL.md 超过 {SkillCatalog.MAX_SKILL_BYTES} 字节",
                                 "技能文件超限")
        checked += _expect_value(problems.get("bad-utf8"),
                                 "SKILL.md 不是有效的 UTF-8 文本", "技能文件编码")
        checked += _expect_value(_snapshot(external_target), external_before,
                                 "目录与文件链接不读取外部")

        # 祖先 .boss-harness 是符号链接：列、读、建、改、删全部失败，外部目录不变。
        ancestor_target = base / "ancestor-outside"
        ancestor_skill = _make_skill(ancestor_target / "skills", "victim")
        ancestor_before = _snapshot(ancestor_skill)
        linked_workspace = base / "linked-workspace"
        linked_workspace.mkdir()
        (linked_workspace / ".boss-harness").symlink_to(
            ancestor_target, target_is_directory=True)
        linked_catalog = SkillCatalog(
            linked_workspace / ".boss-harness" / "skills", workspace=linked_workspace)
        for label, call in (
            ("祖先链接列出", linked_catalog.list),
            ("祖先链接读取", lambda: linked_catalog.read("victim")),
            ("祖先链接创建", lambda: linked_catalog.create("created", SKILL_SOURCE)),
            ("祖先链接替换", lambda: linked_catalog.replace("victim", SKILL_SOURCE, "0" * 64)),
            ("祖先链接删除", lambda: linked_catalog.delete("victim", "0" * 64)),
        ):
            checked += _expect_value(bool(_expect_error(call, label)), True, label)
        checked += _expect_value(_snapshot(ancestor_skill), ancestor_before,
                                 "祖先链接外部技能不变")
        checked += _expect_value((ancestor_target / "skills" / "created").exists(), False,
                                 "祖先链接未创建外部技能")

        # 旧 .boss-cli 祖先为符号链接：同样拒绝而不是读取外部目录。
        legacy_workspace = base / "legacy-workspace"
        legacy_workspace.mkdir()
        legacy_target = base / "legacy-outside"
        legacy_skill = _make_skill(legacy_target / "skills", "victim")
        legacy_before = _snapshot(legacy_skill)
        (legacy_workspace / ".boss-cli").symlink_to(legacy_target, target_is_directory=True)
        legacy_catalog = SkillCatalog(
            legacy_workspace / ".boss-cli" / "skills", workspace=legacy_workspace)
        legacy_error = _expect_error(legacy_catalog.list, "旧祖先链接列出")
        checked += _expect_value("符号链接" in legacy_error, True, "旧祖先链接错误")
        checked += _expect_value(_snapshot(legacy_skill), legacy_before,
                                 "旧祖先链接外部技能不变")

        # skills 目录自身是符号链接：固定拒绝，不枚举外部内容。
        skills_link_workspace = base / "skills-link-workspace"
        (skills_link_workspace / ".boss-harness").mkdir(parents=True)
        (skills_link_workspace / ".boss-harness" / "skills").symlink_to(
            ancestor_target / "skills", target_is_directory=True)
        skills_link_catalog = SkillCatalog(
            skills_link_workspace / ".boss-harness" / "skills",
            workspace=skills_link_workspace)
        skills_link_error = _expect_error(skills_link_catalog.list, "skills 链接列出")
        checked += _expect_value("符号链接" in skills_link_error, True, "skills 链接错误")

        # 根目录不是普通目录：如实报错，不当作空目录。
        file_workspace = base / "file-workspace"
        (file_workspace / ".boss-harness").mkdir(parents=True)
        (file_workspace / ".boss-harness" / "skills").write_text("占位", encoding="utf-8")
        file_catalog = SkillCatalog(
            file_workspace / ".boss-harness" / "skills", workspace=file_workspace)
        file_error = _expect_error(file_catalog.scan, "根目录文件占位")
        checked += _expect_value(file_error, "技能目录不是普通目录", "根目录文件错误")

        # 显式配置的只读来源根自身允许符号链接，子目录仍不跟随。
        real_user = base / "real-user"
        _make_skill(real_user, "user-skill")
        user_link = base / "user-skills"
        user_link.symlink_to(real_user, target_is_directory=True)
        user_catalog = SkillCatalog(root, user_root=user_link, workspace=workspace)
        user_ids = [item["id"] for item in user_catalog.list() if item.get("user")]
        checked += _expect_value("user-skill" in user_ids, True, "只读根符号链接可读")
        checked += _expect_value(user_catalog.readonly_root("user"), real_user.resolve(),
                                 "只读根回报解析后的真实目录")

        # 只读来源根允许符号链接，但其技能目录仍拒绝符号链接且不读取外部目标。
        external_user_skill = _make_skill(
            base / "external-user" / "linked-user", "linked-user")
        external_user_before = _snapshot(external_user_skill)
        (real_user / "linked-user").symlink_to(
            base / "external-user" / "linked-user", target_is_directory=True)
        scanned = user_catalog.scan()
        checked += _expect_value(
            [item["id"] for item in scanned["skills"] if item.get("user")],
            ["user-skill"], "只读子目录链接不进入清单")
        checked += _expect_value(
            {item["id"]: item["reason"] for item in scanned["problems"]}.get("linked-user"),
            "技能目录不能是符号链接", "只读子目录链接归类")
        checked += _expect_value(_snapshot(external_user_skill),
                                 external_user_before, "只读子目录链接不读取外部")
        checked += _toctou_checks(base)
    return checked


def check_skill_catalog() -> int:
    source = _read(RESOURCES)
    tree = ast.parse(source)
    candidates = _method(tree, source, "_candidate_ids")
    entry_filter = _method(tree, source, "_entry_is_candidate")
    opener = _method(tree, source, "_open_skill_directory")
    reader = _method(tree, source, "_read_skill")
    decoder = _method(tree, source, "_decode_skill")
    scan = _method(tree, source, "scan")
    reason = _method(tree, source, "_problem_reason")
    listing = _method(tree, source, "list")
    checked = _ordered(CANDIDATE_ORDER, candidates, RESOURCES)
    checked += _ordered(ENTRY_ORDER, entry_filter, RESOURCES)
    checked += _ordered(OPEN_ORDER, opener, RESOURCES)
    checked += _ordered(READ_ORDER, reader, RESOURCES)
    checked += _ordered(DECODE_ORDER, decoder, RESOURCES)
    checked += _ordered(SCAN_ORDER, scan, RESOURCES)
    checked += _ordered(REASON_ORDER, reason, RESOURCES)
    checked += _ordered(LIST_ORDER, listing, RESOURCES)
    # 候选窗口：从 workspace 根逐级打开目录描述符，缺失为空，符号链接与文件占位拒绝。
    if candidates.count("open_workspace_chain(self.workspace, self._root_parts)") != 1:
        raise ValueError(f"{RESOURCES} 的候选枚举必须从 workspace 根打开目录链")
    checked += 1
    if candidates.count("return [], False") != 1:
        raise ValueError(f"{RESOURCES} 的候选枚举必须只在根缺失时返回空")
    checked += 1
    if candidates.count("with os.scandir(chain.fd) as entries:") != 1:
        raise ValueError(f"{RESOURCES} 的候选枚举必须在已打开目录描述符上扫描")
    checked += 1
    if candidates.count("chain.verify()") != 2:
        raise ValueError(f"{RESOURCES} 的候选枚举必须在扫描前后复核完整目录链")
    checked += 1
    if 'if error.reason in {"not_directory", "changed"}:' not in candidates:
        raise ValueError(f"{RESOURCES} 的候选枚举必须把目录变化归为普通目录错误")
    checked += 1
    if candidates.count("if not self._entry_is_candidate(entry):") != 1:
        raise ValueError(f"{RESOURCES} 的候选枚举必须统一过滤目录与符号链接")
    checked += 1
    if candidates.count("chain.close()") != 1:
        raise ValueError(f"{RESOURCES} 的候选枚举必须关闭目录链")
    checked += 1
    if "self.root /" in candidates or "_root_is_symlink" in candidates:
        raise ValueError(f"{RESOURCES} 的候选枚举不得按路径重新解析技能根")
    checked += 1
    if candidates.count("dropped = True") != 1:
        raise ValueError(f"{RESOURCES} 的候选枚举必须记录丢弃")
    checked += 1
    if candidates.count("if entry.name < candidates[largest]:") != 1:
        raise ValueError(f"{RESOURCES} 的候选窗口必须只在更小 id 时替换")
    checked += 1
    if candidates.count("return sorted(candidates), dropped") != 1:
        raise ValueError(f"{RESOURCES} 的候选枚举必须按 id 排序并返回丢弃标记")
    checked += 1
    # 入口过滤、打开、读取与解码必须经过目录描述符原语，不使用跟随式 API。
    if entry_filter.count("entry.is_dir(follow_symlinks=False) or entry.is_symlink()") != 1:
        raise ValueError(f"{RESOURCES} 的技能候选必须识别普通目录与符号链接")
    checked += 1
    if opener.count("open_workspace_chain(self.workspace, (*self._root_parts, skill_id))") != 1:
        raise ValueError(f"{RESOURCES} 的工作区技能目录必须逐级打开完整路径链")
    checked += 1
    if opener.count("open_child_directory(root_fd, skill_id)") != 1:
        raise ValueError(f"{RESOURCES} 的只读技能目录必须拒绝符号链接子目录")
    checked += 1
    if opener.count("verify_directory_entry(") != 2:
        raise ValueError(f"{RESOURCES} 的只读技能目录必须在读取前后复核目录身份")
    checked += 1
    if opener.count("chain.verify()") != 2:
        raise ValueError(f"{RESOURCES} 的工作区技能目录必须在读取前后复核完整目录链")
    checked += 1
    if opener.count("yield directory") != 1 or opener.count("yield chain.fd") != 1:
        raise ValueError(f"{RESOURCES} 的技能目录必须只在核验后产出描述符")
    checked += 1
    if reader.count('read_regular_file(directory, "SKILL.md", self.MAX_SKILL_BYTES)') != 1:
        raise ValueError(f"{RESOURCES} 的技能正文必须从已打开目录描述符读取")
    checked += 1
    if decoder.count('result.data.decode("utf-8")') != 1:
        raise ValueError(f"{RESOURCES} 的技能正文必须按 UTF-8 解码")
    checked += 1
    # 来源合并：工作区是基线，被覆盖的只读层按用户级、内置顺序记录，不事后改标记。
    if scan.count('seen = {skill_id: "workspace" for skill_id in candidates}') != 1:
        raise ValueError(f"{RESOURCES} 的工作区技能必须作为来源合并基线")
    checked += 1
    if scan.count("overridden.setdefault(skill_id, []).append(layer)") != 1:
        raise ValueError(f"{RESOURCES} 的扫描必须按层记录被覆盖的只读来源")
    checked += 1
    if scan.count("seen[skill_id] = layer") != 1 or scan.count("seen.add(skill_id)") != 0:
        raise ValueError(f"{RESOURCES} 的扫描必须按工作区、用户级、内置优先级合并")
    checked += 1
    if scan.count("descriptor[layer] = True") != 0:
        raise ValueError(f"{RESOURCES} 的扫描不得事后改写来源兼容标记")
    checked += 1
    # 扫描：截断标记只在各自条件出现，窗口严格翻倍且不超总上限。
    if scan.count("exhausted = not dropped") != 1:
        raise ValueError(f"{RESOURCES} 的扫描必须以丢弃标记判定是否枚举完毕")
    checked += 1
    if scan.count("len(problems) > self.MAX_SKILL_DESCRIPTORS") != 1:
        raise ValueError(f"{RESOURCES} 的问题截断必须严格大于清单上限")
    checked += 1
    if scan.count('**({"problemsTruncated": True}') != 1:
        raise ValueError(f"{RESOURCES} 的问题截断标记必须唯一")
    checked += 1
    if scan.count('**({"skillsTruncated": True} if skills_dropped else {})') != 1:
        raise ValueError(f"{RESOURCES} 的技能截断标记必须由丢弃状态决定")
    checked += 1
    if scan.count('**({} if exhausted else {"candidatesTruncated": True})') != 1:
        raise ValueError(f"{RESOURCES} 的候选截断标记必须由枚举完毕状态决定")
    checked += 1
    if scan.count("limit = min(limit * 2, self.MAX_SKILL_SCAN_ENTRIES)") != 1:
        raise ValueError(f"{RESOURCES} 的扫描窗口必须翻倍且不超过总上限")
    checked += 1
    if scan.count("if exhausted or fulfilled or limit >= self.MAX_SKILL_SCAN_ENTRIES:") != 1:
        raise ValueError(f"{RESOURCES} 的扫描必须有三种终止条件")
    checked += 1
    # 问题清单：代理项转 repr、超长 id 截断、描述符读取失败归类。
    if scan.count("repr(skill_id)[:200]") != 1:
        raise ValueError(f"{RESOURCES} 的代理项 id 必须以 repr 截断展示")
    checked += 1
    if scan.count("skill_id[:self.MAX_EXISTING_SKILL_ID]") != 1:
        raise ValueError(f"{RESOURCES} 的超长 id 必须截断后进入问题清单")
    checked += 1
    if scan.count("self._read_skill(skill_id, layer)") != 1:
        raise ValueError(f"{RESOURCES} 的技能扫描必须经安全目录读取")
    checked += 1
    if scan.count("self._decode_skill(result)") != 1:
        raise ValueError(f"{RESOURCES} 的技能扫描必须走统一解码")
    checked += 1
    if scan.count("self._problem_reason(result)") != 1:
        raise ValueError(f"{RESOURCES} 的读取失败必须归类稳定原因")
    checked += 1
    if "self._read_bounded" in scan or "_candidate_paths" in scan:
        raise ValueError(f"{RESOURCES} 的扫描不得回到按路径读取")
    checked += 1
    if (scan.count("descriptor = self._descriptor(") != 1
            or scan.count("source=layer, overrides=overridden.get(skill_id, ()))") != 1):
        raise ValueError(f"{RESOURCES} 的有效技能必须按生效来源与覆盖关系投影")
    checked += 1
    if scan.count("problems[:self.MAX_SKILL_DESCRIPTORS]") != 1:
        raise ValueError(f"{RESOURCES} 的问题清单必须截断到上限")
    checked += 1
    # 原因归类：覆盖文件与技能目录分支，不按路径 lstat 或重新打开文件。
    for fragment in (
        'return "缺少 SKILL.md 文件"',
        'return "SKILL.md 不是普通文件（可能是符号链接或目录）"',
        'return f"SKILL.md 超过 {cls.MAX_SKILL_BYTES} 字节"',
        'return "技能目录不能是符号链接"',
        'return "技能目录不是普通目录"',
        'return "技能目录不存在或不可读取"',
        'return "无法读取技能目录"',
        "return WORKSPACE_FS_UNSUPPORTED",
        'return "技能路径越界"',
        'return "无法读取 SKILL.md"',
        'return "SKILL.md 不可读取"',
    ):
        if reason.count(fragment) != 1:
            raise ValueError(f"{RESOURCES} 的原因归类缺少或不唯一：{fragment}")
        checked += 1
    if "os.lstat" in reason or "open(" in reason or "self.root" in reason:
        raise ValueError(f"{RESOURCES} 的原因归类不得回退路径 I/O")
    checked += 1
    if 'SKILL.md 不是有效的 UTF-8 文本' not in scan:
        raise ValueError(f"{RESOURCES} 的扫描必须区分非法 UTF-8")
    checked += 1
    # 列表只投影扫描结果，不重复枚举。
    if listing.count('return self.scan()["skills"]') != 1:
        raise ValueError(f"{RESOURCES} 的技能列表必须只投影扫描结果")
    checked += 1
    return checked + _behavior_checks()


def main() -> int:
    try:
        checked = check_skill_catalog()
    except (ValueError, SyntaxError) as error:
        print(f"技能目录枚举核对失败，{error}", file=sys.stderr)
        return 2
    print(f"技能目录枚举一致：{checked} 项窗口、截断与原因校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
