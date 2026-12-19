#!/usr/bin/env python3
"""核对技能的只读来源层、覆盖关系、安全读取与随内核分发的内置技能。

只读来源有两层：用户级技能放在状态目录的上级 `skills`（默认
`~/.boss-harness/skills`），内置技能放在
`harness/src/boss_harness/builtin_skills/<id>/SKILL.md` 并随 `src/boss_harness`
进入 wheel。`SkillCatalog` 接受可选的 `user_root` 与 `builtin_root`：扫描时按
工作区 → 用户级 → 内置的顺序合并并按 id 去重，descriptor 用 `source` 标记
生效来源、用 `overrides` 按用户级 → 内置记录被覆盖的低层，并保留 `user` /
`builtin` 兼容标记；读取与上下文加载按 descriptor 回到对应目录，创建 / 替换 /
删除仍只落工作区。只读目录缺失或不可读时按该层没有技能处理，不连累其他层；
工作区路径固定为 workspace 根后的字面相对组件，只读来源根允许显式符号链接但
子目录仍逐级无跟随。这里固定接线、只读边界与每个内置技能文件的基本约束，并用
临时目录实际核对覆盖、删除回退、只读保护以及 create / replace 返回的来源投影。
"""

from __future__ import annotations

import ast
from pathlib import Path
import re
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = "harness/src/boss_harness/resources.py"
APPLICATION = "harness/src/boss_harness/application.py"
PYPROJECT = "harness/pyproject.toml"
BUILTIN = "harness/src/boss_harness/builtin_skills"

LOCATION_FRAGMENTS = (
    "def _skill_catalog_location(root: Path, workspace: Path | None) -> tuple[Path, tuple[str, ...]]:",
    "workspace_abs = Path(os.path.abspath(workspace))",
    "workspace_root = _resolved_or_absolute(workspace_abs)",
    "for base in (workspace_abs, workspace_root):",
    "parts = relative.parts",
    "if any(not is_safe_component(part) for part in parts):",
    "return workspace_root, parts",
)

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.resources import SkillCatalog  # noqa: E402

INIT_FRAGMENTS = (
    "def __init__(self, root: Path, builtin_root: Path | None = None,",
    "user_root: Path | None = None, *, workspace: Path | None = None) -> None:",
    "self.workspace, self._root_parts = _skill_catalog_location(root, workspace)",
    "self.root = self.workspace.joinpath(*self._root_parts)",
    "self.user_root = None if user_root is None else resolve_trusted_user_skill_root(user_root)",
    "self.builtin_root = None if builtin_root is None else Path(os.path.abspath(builtin_root))",
)
CANDIDATE_FRAGMENTS = (
    "def _readonly_candidates(root: Path | None, limit: int) -> tuple[list[str], bool]:",
    "if root is None:",
    "return [], False",
    "root_fd = open_source_root(root)",
    "except WorkspacePathError:",
    "with os.scandir(root_fd) as entries:",
    "if not SkillCatalog._entry_is_candidate(entry):",
    "candidates.append(entry.name)",
    "os.close(root_fd)",
    "ordered = sorted(candidates)",
    "return ordered[:limit], len(ordered) > limit",
    "def _user_candidates(self, limit: int) -> tuple[list[str], bool]:",
    "return self._readonly_candidates(self.user_root, limit)",
    "def _builtin_candidates(self, limit: int) -> tuple[list[str], bool]:",
    "return self._readonly_candidates(self.builtin_root, limit)",
)
SCAN_FRAGMENTS = (
    'seen = {skill_id: "workspace" for skill_id in candidates}',
    "overridden: dict[str, list[str]] = {}",
    'merged = [(skill_id, "workspace") for skill_id in candidates]',
    "readonly_dropped = False",
    'for layer, (ids, layer_dropped) in (("user", self._user_candidates(limit)),',
    '("builtin", self._builtin_candidates(limit))):',
    "readonly_dropped = readonly_dropped or layer_dropped",
    "for skill_id in ids:",
    "if skill_id in seen:",
    "if self._load_skill(skill_id, layer) is not None:",
    "overridden.setdefault(skill_id, []).append(layer)",
    "continue",
    "seen[skill_id] = layer",
    "merged.append((skill_id, layer))",
    "for skill_id, layer in merged:",
    "source=layer, overrides=overridden.get(skill_id, ()))",
)
LOAD_FRAGMENTS = (
    "def _load_skill(self, skill_id: str, layer: str) -> tuple[str, int, str] | None:",
    'skill_id.encode("utf-8")',
    "except UnicodeEncodeError:",
    "return None",
    "if len(skill_id) > self.MAX_EXISTING_SKILL_ID:",
    "return None",
    "return self._decode_skill(self._read_skill(skill_id, layer))",
)
OPEN_FRAGMENTS = (
    "def _open_skill_directory(self, skill_id: str, layer: str) -> Iterator[int]:",
    'if layer in {"user", "builtin"}:',
    'root = self.user_root if layer == "user" else self.builtin_root',
    "root_fd = open_source_root(root)",
    "directory, _ = open_child_directory(root_fd, skill_id)",
    "verify_directory_entry(root_fd, skill_id, directory, 1)",
    "yield directory",
    "verify_directory_entry(root_fd, skill_id, directory, 1)",
    "with open_workspace_chain(self.workspace, (*self._root_parts, skill_id)) as chain:",
    "chain.verify()",
    "yield chain.fd",
    "chain.verify()",
)
LAYER_FRAGMENTS = (
    "def _readonly_layers(self, skill_id: str) -> tuple[str, ...]:",
    'for layer, root in (("user", self.user_root), ("builtin", self.builtin_root)):',
    "if root is None:",
    "continue",
    "if self._load_skill(skill_id, layer) is not None:",
    "layers.append(layer)",
    "return tuple(layers)",
    "def _readonly_layer(self, skill_id: str) -> str | None:",
    "layers = self._readonly_layers(skill_id)",
    "return layers[0] if layers else None",
    "def readonly_root(self, layer: str) -> Path | None:",
    'root = {"user": self.user_root, "builtin": self.builtin_root}.get(layer)',
    "if root is None:",
    "root_fd = open_source_root(root)",
    "with os.scandir(root_fd):",
    "return root",
)
SKILL_LAYER_FRAGMENTS = (
    "def _skill_layer(self, skill: dict) -> str | None:",
    'source = skill.get("source")',
    'if source == "user":',
    'return "user" if self.user_root is not None else None',
    'if source == "builtin":',
    'return "builtin" if self.builtin_root is not None else None',
    'if source == "workspace":',
    'return "workspace"',
    'if skill.get("user"):',
    'return "user" if self.user_root is not None else None',
    'if skill.get("builtin"):',
    'return "builtin" if self.builtin_root is not None else None',
    'return "workspace"',
)
READ_FRAGMENTS = (
    "def _read_skill(self, skill_id: str, layer: str) -> FileRead:",
    "with self._open_skill_directory(skill_id, layer) as directory:",
    'read_regular_file(directory, "SKILL.md", self.MAX_SKILL_BYTES)',
    "except WorkspacePathError as error:",
    'return FileRead(f"directory_{error.reason}")',
    'return FileRead("unreadable")',
)
APPLICATION_FRAGMENTS = (
    "skills_root = _skill_catalog_root(self.workspace)",
    'builtin_root=Path(__file__).resolve().parent / "builtin_skills",',
    "self.state_dir = self._owner.root",
    "user_root=_user_skills_root(",
    "self.state_dir, requested_state_dir=state_dir),",
    "workspace=self.workspace)",
    'user_root = self.skills.readonly_root("user")',
)
# 每个只读根只允许出现在对应的只读方法里；工作区写入不得碰只读来源。
READONLY_METHODS = {
    "self.builtin_root": {"__init__", "_builtin_candidates", "_open_skill_directory",
                          "_skill_layer", "_readonly_layers", "readonly_root"},
    "self.user_root": {"__init__", "_user_candidates", "_open_skill_directory",
                       "_skill_layer", "_readonly_layers", "readonly_root"},
}
METHOD = re.compile(r"^    def (\w+)\(", re.MULTILINE)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(
            f"技能来源行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(
                f"技能来源行为变化 {label}：期望 {message!r}，实际 {str(error)!r}"
            ) from None
        return 1
    raise ValueError(f"技能来源行为变化 {label}：期望 ValueError")


def _skill_content(name: str, body: str) -> str:
    return f"---\nname: {name}\ndescription: {name} 的说明\n---\n{body}"


def _write_skill(root: Path, skill_id: str, name: str, body: str) -> str:
    directory = root / skill_id
    directory.mkdir(parents=True, exist_ok=True)
    text = _skill_content(name, body)
    (directory / "SKILL.md").write_bytes(text.encode("utf-8"))
    return text


class _LegacyCatalog(SkillCatalog):
    def list(self) -> list[dict]:
        return [
            {key: value for key, value in entry.items()
             if key not in {"source", "overrides"}}
            for entry in super().list()
        ]


def _source_behavior_checks() -> int:
    checked = 0
    with tempfile.TemporaryDirectory() as temporary:
        base = Path(temporary)
        workspace = base / "workspace"
        user = base / "user"
        builtin = base / "builtin"
        shared_workspace = _write_skill(workspace, "shared", "工作区", "工作区正文")
        shared_user = _write_skill(user, "shared", "用户", "用户正文")
        shared_builtin = _write_skill(builtin, "shared", "内置", "内置正文")
        user_wins_user = _write_skill(user, "user-wins", "用户覆盖", "用户正文")
        _write_skill(builtin, "user-wins", "内置被覆盖", "内置正文")
        builtin_only = _write_skill(builtin, "builtin-only", "仅内置", "内置正文")
        workspace_only = _write_skill(workspace, "workspace-only", "仅工作区", "工作区正文")
        _write_skill(user, "created", "用户种子", "用户种子正文")
        _write_skill(builtin, "created", "内置种子", "内置种子正文")

        catalog = SkillCatalog(workspace, builtin_root=builtin, user_root=user)
        entries = {item["id"]: item for item in catalog.list()}
        shared = entries["shared"]
        checked += _expect_value(
            (shared["source"], shared.get("overrides"), "user" in shared,
             "builtin" in shared),
            ("workspace", ["user", "builtin"], False, False),
            "工作区覆盖用户级与内置")
        user_winner = entries["user-wins"]
        checked += _expect_value(
            (user_winner["source"], user_winner.get("overrides"),
             user_winner.get("user"), "builtin" in user_winner),
            ("user", ["builtin"], True, False),
            "用户级覆盖内置")
        builtin_entry = entries["builtin-only"]
        checked += _expect_value(
            (builtin_entry["source"], "overrides" in builtin_entry,
             builtin_entry.get("builtin"), "user" in builtin_entry),
            ("builtin", False, True, False),
            "仅内置来源")
        workspace_entry = entries["workspace-only"]
        checked += _expect_value(
            (workspace_entry["source"], "overrides" in workspace_entry,
             "user" in workspace_entry, "builtin" in workspace_entry),
            ("workspace", False, False, False),
            "仅工作区来源")
        checked += _expect_value(
            (catalog.read("shared")["content"], catalog.read("user-wins")["content"]),
            (shared_workspace, user_wins_user), "读取回到生效来源")
        checked += _expect_value(
            (catalog.read("builtin-only")["content"],
             catalog.read("workspace-only")["content"]),
            (builtin_only, workspace_only), "读取内置与工作区")
        shared_block, shared_selected = catalog.load(["shared"])
        checked += _expect_value(
            (shared_workspace in shared_block, shared_selected[0]["source"],
             shared_selected[0].get("overrides")),
            (True, "workspace", ["user", "builtin"]),
            "上下文加载保留生效来源")
        user_block, user_selected = catalog.load(["user-wins"])
        checked += _expect_value(
            (user_wins_user in user_block, user_selected[0]["source"],
             user_selected[0].get("overrides")),
            (True, "user", ["builtin"]), "上下文加载用户级来源")

        created_text = _skill_content("新建", "新建正文")
        created = catalog.create("created", created_text)
        created_entry = {item["id"]: item for item in catalog.list()}["created"]
        checked += _expect_value(
            (created["source"], created.get("overrides"), created.get("user"),
             created.get("builtin")),
            ("workspace", ["user", "builtin"], None, None),
            "create 返回覆盖关系")
        checked += _expect_value(created, created_entry, "create 返回与扫描一致")
        checked += _expect_value(
            catalog.read("created")["content"], created_text, "create 正文可读")

        replaced_text = _skill_content("替换", "替换正文")
        replaced = catalog.replace("created", replaced_text, created["digest"])
        replaced_entry = {item["id"]: item for item in catalog.list()}["created"]
        checked += _expect_value(
            (replaced["source"], replaced.get("overrides"), replaced["name"],
             replaced["description"], replaced["digest"] != created["digest"]),
            ("workspace", ["user", "builtin"], "替换", "替换 的说明", True),
            "replace 返回覆盖关系")
        checked += _expect_value(replaced, replaced_entry, "replace 返回与扫描一致")
        checked += _expect_value(
            catalog.read("created")["content"], replaced_text, "replace 正文可读")

        deleted = catalog.delete("shared", shared["digest"])
        checked += _expect_value(
            deleted, {"id": "shared", "digest": shared["digest"]}, "delete 回执")
        after_delete = {item["id"]: item for item in catalog.list()}["shared"]
        checked += _expect_value(
            (after_delete["source"], after_delete.get("overrides"),
             after_delete.get("user")),
            ("user", ["builtin"], True), "删除工作区后回退用户级")
        checked += _expect_value(
            catalog.read("shared")["content"], shared_user, "用户级回退正文")
        user_block, user_selected = catalog.load(["shared"])
        checked += _expect_value(
            (shared_user in user_block, user_selected[0]["source"],
             user_selected[0].get("overrides")),
            (True, "user", ["builtin"]), "回退后的上下文来源")

        shutil.rmtree(user / "shared")
        after_user_removed = {item["id"]: item for item in catalog.list()}["shared"]
        checked += _expect_value(
            (after_user_removed["source"], "overrides" in after_user_removed,
             after_user_removed.get("builtin"), "user" in after_user_removed),
            ("builtin", False, True, False), "移除用户级后回退内置")
        checked += _expect_value(
            catalog.read("shared")["content"], shared_builtin, "内置回退正文")
        builtin_block, builtin_selected = catalog.load(["shared"])
        checked += _expect_value(
            (shared_builtin in builtin_block, builtin_selected[0]["source"],
             "overrides" in builtin_selected[0]),
            (True, "builtin", False), "回退后的内置上下文来源")

        legacy = _LegacyCatalog(workspace, builtin_root=builtin, user_root=user)
        checked += _expect_value(
            legacy.read("user-wins")["content"], user_wins_user,
            "旧来源字段兼容回退")
        legacy_block, legacy_selected = legacy.load(["user-wins"])
        checked += _expect_value(
            ('source="user"' in legacy_block, user_wins_user in legacy_block,
             "source" not in legacy_selected[0]),
            (True, True, True), "旧来源字段上下文回退")

        readonly_digest = user_winner["digest"]
        checked += _expect_error(
            lambda: catalog.replace("user-wins", _skill_content("x", "x"), readonly_digest),
            "技能来自只读来源，不能修改；请在工作区新建同名技能覆盖它",
            "只读替换")
        checked += _expect_error(
            lambda: catalog.delete("user-wins", readonly_digest),
            "技能来自只读来源，不能删除", "只读删除")
        checked += _override_loadability_checks(base / "overrides")
    return checked


def _override_loadability_checks(base: Path) -> int:
    """回归：只有实际可加载的低层技能进入 overrides，create / replace 与 scan 一致。"""
    checked = 0
    workspace = base / "workspace"
    user = base / "user"
    builtin = base / "builtin"
    external = base / "external"
    _write_skill(external, "demo", "外部", "外部正文")
    external_file = external / "demo" / "SKILL.md"
    external_before = (external_file.read_bytes(), external_file.stat().st_mtime_ns)

    _write_skill(workspace, "demo", "工作区", "工作区正文")
    _write_skill(workspace, "valid", "工作区", "工作区正文")
    _write_skill(user, "valid", "用户级", "用户级正文")
    _write_skill(builtin, "valid", "内置", "内置正文")
    (user / "demo").symlink_to(external / "demo", target_is_directory=True)

    for skill_id in ("missing-file", "bad-utf8", "too-large", "linked-file"):
        _write_skill(workspace, skill_id, "工作区", "工作区正文")
        _write_skill(builtin, skill_id, "内置", "内置正文")
    (user / "missing-file").mkdir(parents=True)
    (user / "bad-utf8").mkdir(parents=True)
    (user / "bad-utf8" / "SKILL.md").write_bytes(b"\xff\xfe")
    (user / "too-large").mkdir(parents=True)
    (user / "too-large" / "SKILL.md").write_bytes(
        b"a" * (SkillCatalog.MAX_SKILL_BYTES + 1))
    (user / "linked-file").mkdir(parents=True)
    (user / "linked-file" / "SKILL.md").symlink_to(external_file)

    _write_skill(user, "user-only", "用户级", "用户级正文")
    (builtin / "user-only").symlink_to(external / "demo", target_is_directory=True)

    (user / "created-broken").mkdir(parents=True)
    _write_skill(builtin, "created-broken", "内置", "内置正文")

    catalog = SkillCatalog(workspace, builtin_root=builtin, user_root=user)
    entries = {item["id"]: item for item in catalog.list()}
    checked += _expect_value(
        (entries["valid"]["source"], entries["valid"].get("overrides")),
        ("workspace", ["user", "builtin"]),
        "合法可加载低层进入工作区覆盖")
    checked += _expect_value(
        (entries["demo"]["source"], "overrides" in entries["demo"]),
        ("workspace", False),
        "用户级符号链接不计入工作区覆盖")
    for skill_id in ("missing-file", "bad-utf8", "too-large", "linked-file"):
        checked += _expect_value(
            (entries[skill_id]["source"], entries[skill_id].get("overrides")),
            ("workspace", ["builtin"]),
            f"不可加载用户级候选不进入覆盖（{skill_id}）")
    checked += _expect_value(
        (entries["user-only"]["source"], "overrides" in entries["user-only"]),
        ("user", False),
        "内置符号链接不计入用户级覆盖")

    replacement = _skill_content("更新", "更新正文")
    for skill_id in ("demo", "valid", "missing-file", "bad-utf8", "too-large", "linked-file"):
        replaced = catalog.replace(skill_id, replacement, entries[skill_id]["digest"])
        rescanned = {item["id"]: item for item in catalog.list()}[skill_id]
        checked += _expect_value(replaced, rescanned, f"replace 与扫描覆盖一致（{skill_id}）")

    created = catalog.create("created-broken", _skill_content("新建", "新建正文"))
    created_entry = {item["id"]: item for item in catalog.list()}["created-broken"]
    checked += _expect_value(
        (created["source"], created.get("overrides")),
        ("workspace", ["builtin"]),
        "create 只记录实际可加载的只读覆盖")
    checked += _expect_value(created, created_entry, "create 与扫描覆盖一致")
    checked += _expect_value(
        (external_file.read_bytes(), external_file.stat().st_mtime_ns),
        external_before, "覆盖判定不读取只读符号链接目标")
    return checked


def _literal_int(node: ast.AST) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        left, right = _literal_int(node.left), _literal_int(node.right)
        if left is not None and right is not None:
            return left * right
    return None


def _skill_constants(source: str) -> dict[str, int]:
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "SkillCatalog":
            constants: dict[str, int] = {}
            for statement in node.body:
                if (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                        and isinstance(statement.targets[0], ast.Name)):
                    value = _literal_int(statement.value)
                    if value is not None:
                        constants[statement.targets[0].id] = value
            return constants
    raise ValueError(f"{RESOURCES} 缺少 SkillCatalog 类")


def _readonly_boundary(source: str) -> int:
    tree = ast.parse(source)
    segment = ""
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "SkillCatalog":
            lines = source.splitlines()
            segment = "\n".join(lines[node.lineno - 1:node.end_lineno])
            break
    if not segment:
        raise ValueError(f"{RESOURCES} 缺少 SkillCatalog 类")
    sections: dict[str, str] = {}
    matches = list(METHOD.finditer(segment))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(segment)
        sections[match[1]] = segment[match.start():end]
    checked = 0
    for attribute, allowed in READONLY_METHODS.items():
        users = sorted(name for name, body in sections.items() if attribute in body)
        unexpected = [name for name in users if name not in allowed]
        if unexpected:
            raise ValueError(f"{RESOURCES} 的 {attribute} 只能在只读方法中使用：{'、'.join(unexpected)}")
        missing = sorted(allowed - set(users))
        if missing:
            raise ValueError(f"{RESOURCES} 的只读方法没有使用 {attribute}：{'、'.join(missing)}")
        checked += len(users)
    return checked


def _builtin_skills(constants: dict[str, int]) -> int:
    directory = ROOT / BUILTIN
    if not directory.is_dir():
        raise ValueError(f"{BUILTIN} 缺失：内置技能目录必须随包分发")
    checked = 0
    ids = []
    for path in sorted(directory.iterdir()):
        if not path.is_dir():
            raise ValueError(f"{BUILTIN} 只能包含技能目录：{path.name}")
        skill = path / "SKILL.md"
        if not skill.is_file():
            raise ValueError(f"内置技能 {path.name} 缺少 SKILL.md")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", path.name):
            raise ValueError(f"内置技能 id 不合法：{path.name}")
        data = skill.read_bytes()
        if not data or len(data) > constants["MAX_SKILL_BYTES"]:
            raise ValueError(f"内置技能 {path.name} 必须非空且不超过 {constants['MAX_SKILL_BYTES']} 字节")
        source = data.decode("utf-8")
        lines = source.splitlines()
        if not lines or lines[0].strip() != "---":
            raise ValueError(f"内置技能 {path.name} 缺少 frontmatter")
        closing = next((index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)
        if closing is None:
            raise ValueError(f"内置技能 {path.name} 的 frontmatter 没有结束线")
        fields = {}
        for line in lines[1:closing]:
            match = re.match(r"^(name|description):\s*(.+)$", line)
            if match:
                if match[1] in fields:
                    raise ValueError(f"内置技能 {path.name} 的 {match[1]} 重复")
                fields[match[1]] = match[2].strip("\"'")
        if "name" not in fields or not fields["description"]:
            raise ValueError(f"内置技能 {path.name} 必须同时声明 name 与 description")
        if len(fields["name"]) > constants["MAX_SKILL_NAME_CHARS"]:
            raise ValueError(f"内置技能 {path.name} 的 name 超过展示上限")
        if len(fields["description"]) > constants["MAX_SKILL_DESCRIPTION_CHARS"]:
            raise ValueError(f"内置技能 {path.name} 的 description 超过展示上限")
        ids.append(path.name)
        checked += 1
    if not ids:
        raise ValueError(f"{BUILTIN} 至少需要一个内置技能")
    if len(ids) > constants["MAX_SKILL_DESCRIPTORS"]:
        raise ValueError(f"{BUILTIN} 的技能数超过 MAX_SKILL_DESCRIPTORS")
    if len(set(ids)) != len(ids):
        raise ValueError(f"{BUILTIN} 的技能 id 必须唯一")
    return checked


def check_skill_sources() -> int:
    resources = _read(RESOURCES)
    constants = _skill_constants(resources)
    for name in ("MAX_SKILL_BYTES", "MAX_SKILL_DESCRIPTORS", "MAX_SKILL_NAME_CHARS",
                 "MAX_SKILL_DESCRIPTION_CHARS"):
        if name not in constants:
            raise ValueError(f"{RESOURCES} 缺少常量 {name}")
    checked = _expect(LOCATION_FRAGMENTS, resources, RESOURCES)
    checked += _expect(INIT_FRAGMENTS, resources, RESOURCES)
    checked += _expect(CANDIDATE_FRAGMENTS, resources, RESOURCES)
    checked += _expect(SCAN_FRAGMENTS, resources, RESOURCES)
    checked += _expect(LOAD_FRAGMENTS, resources, RESOURCES)
    checked += _expect(OPEN_FRAGMENTS, resources, RESOURCES)
    checked += _expect(LAYER_FRAGMENTS, resources, RESOURCES)
    checked += _expect(SKILL_LAYER_FRAGMENTS, resources, RESOURCES)
    checked += _expect(READ_FRAGMENTS, resources, RESOURCES)
    checked += _readonly_boundary(resources)
    if (resources.count("descriptor[layer] = True") != 0
            or resources.count("seen.add(skill_id)") != 0):
        raise ValueError(f"{RESOURCES} 不得退回事后改写来源标记的合并方式")
    checked += 1
    if "lstat_entry(root_fd, skill_id)" in resources:
        raise ValueError(f"{RESOURCES} 的只读覆盖判定必须与扫描共用可加载口径")
    checked += 1
    if resources.count('source="workspace", overrides=self._readonly_layers(skill_id))') != 2:
        raise ValueError(f"{RESOURCES} 的 create / replace 必须返回工作区来源与实际覆盖层")
    checked += 1
    application = _read(APPLICATION)
    checked += _expect(APPLICATION_FRAGMENTS, application, APPLICATION)
    # hatchling 默认打包包目录内的全部文件；固定包目标，避免内置技能被换到包外。
    checked += _expect(('packages = ["src/boss_harness"]',), _read(PYPROJECT), PYPROJECT)
    skills = _builtin_skills(constants)
    behavior = _source_behavior_checks()
    print(f"技能来源一致：{checked} 项结构、{behavior} 项行为，{skills} 个内置技能")
    return 0


if __name__ == "__main__":
    sys.exit(check_skill_sources())
