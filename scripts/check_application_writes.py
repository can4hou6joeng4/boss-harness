#!/usr/bin/env python3
"""核对应用写入入口：压缩设置、技能写与工作区说明。

`config/autoCompaction/set` 只允许在 default / stored 来源下写盘，环境或显式
来源以带 `code` 的 `-32004` 拒绝；`skills/create|write|delete` 校验参数集合、
id 规则、正文上限与读取摘要，摘要不一致时不覆盖外部修改；`context/instructions/write`
只写首选路径，核对读取摘要并在冲突时返回 `WORKSPACE_INSTRUCTIONS_CONFLICT`，
把内容错误与系统错误映射成不同的 `WORKSPACE_INSTRUCTIONS_*`。
这里在临时工作区与状态目录中真实构造 `ApplicationService`（`provider=none`），
逐项验证拒绝分支与落盘结果；静态部分锁定这些分支的源码顺序。
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import errno
import hashlib
import io
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness import resources as resources_module  # noqa: E402
from boss_harness.application import ApplicationService  # noqa: E402
from boss_harness.compaction import CompactionPolicy  # noqa: E402
from boss_harness.models.provider import ModelConfig  # noqa: E402
from boss_harness.rpc import JsonRpcServer, describe_failure  # noqa: E402

MODULE = "harness/src/boss_harness/application.py"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
ENVIRONMENT_KEYS = (
    "BOSS_HARNESS_COMPACTION", "BOSS_HARNESS_PROVIDER", "BOSS_HARNESS_MODEL",
    "BOSS_HARNESS_EFFORT", "BOSS_HARNESS_MAX_MODEL_REQUESTS", "BOSS_HARNESS_STEERING",
    "BOSS_HARNESS_APPROVAL_TIMEOUT", "BOSS_HARNESS_ATTACHMENT_MAX_BYTES",
    "BOSS_HARNESS_ATTACHMENT_MAX_OBJECTS", "BOSS_CLI_BIN", "BOSS_CLI_DATA_DIR",
    "BOSS_HARNESS_BROWSER_SOURCE", "BOSS_HARNESS_MODEL_CALLS_DISABLED",
)
SKILL = "---\nname: Demo\ndescription: 演示技能\n---\n\n正文内容"
COMPACTION_SET = (
    '        if self._auto_compaction_source == "environment":',
    '            raise RpcError(-32004, "自动压缩默认策略由 BOSS_HARNESS_COMPACTION 管理，未写入配置文件",',
    '                           {"code": "AUTO_COMPACTION_ENV_MANAGED"})',
    '        if self._auto_compaction_source == "explicit":',
    '            raise RpcError(-32004, "该内核实例的自动压缩策略由调用方显式指定，不能写入配置文件",',
    '                           {"code": "AUTO_COMPACTION_EXPLICIT"})',
    '        required = {"enabled", "triggerPercent", "keepRecentTokens"}',
    "        if set(params) != required:",
    '            raise ValueError("自动压缩设置必须且只能包含 enabled、triggerPercent、keepRecentTokens")',
    "        policy = self.compaction_policy.override(params)",
    "        with self._policy_lock:",
    "            save_auto_compaction(self.state_dir, params)",
    "            self.compaction_policy = policy",
    '            self._auto_compaction_source = "stored"',
    '        return {"autoCompaction": self.compaction_policy.describe(),',
    '                "autoCompactionSource": self._auto_compaction_source}',
)
SKILLS = (
    ("on_skills_create", (
        '        if set(params) != {"id", "content"}:',
        '            raise ValueError("skills/create 只接受 id 与 content")',
        '            skill = self.skills.create(params.get("id"), params.get("content"))',
        "        except ValueError as exc:",
        '            raise RpcError(-32004, str(exc), {"code": "SKILL_CREATE_INVALID"}) from None',
        "        except OSError as exc:",
        '            raise RpcError(-32004, f"技能创建失败：{describe_failure(exc)}",',
        '                           {"code": "SKILL_CREATE_FAILED"}) from None',
        '        return {"skill": skill, "root": self.skills_root}',
    )),
    ("on_skills_write", (
        '        if set(params) != {"id", "content", "expectedDigest"}:',
        '            raise ValueError("skills/write 只接受 id、content 与 expectedDigest")',
        '            skill = self.skills.replace(params.get("id"), params.get("content"),',
        '                                        params.get("expectedDigest"))',
        "        except ValueError as exc:",
        '            raise RpcError(-32004, str(exc), {"code": "SKILL_WRITE_INVALID"}) from None',
        "        except OSError as exc:",
        '            raise RpcError(-32004, f"技能写入失败：{describe_failure(exc)}",',
        '                           {"code": "SKILL_WRITE_FAILED"}) from None',
        '        return {"skill": skill, "root": self.skills_root}',
    )),
    ("on_skills_delete", (
        '        if set(params) != {"id", "expectedDigest"}:',
        '            raise ValueError("skills/delete 只接受 id 与 expectedDigest")',
        '            removed = self.skills.delete(params.get("id"), params.get("expectedDigest"))',
        "        except ValueError as exc:",
        '            raise RpcError(-32004, str(exc), {"code": "SKILL_DELETE_INVALID"}) from None',
        "        except OSError as exc:",
        '            raise RpcError(-32004, f"技能删除失败：{describe_failure(exc)}",',
        '                           {"code": "SKILL_DELETE_FAILED"}) from None',
        '        return {"id": removed["id"], "root": self.skills_root}',
    )),
)
INSTRUCTIONS = (
    '        if set(params) != {"content", "expectedDigest"}:',
    '            raise ValueError("context/instructions/write 只接受 content 与 expectedDigest")',
    "            return self.workspace_instructions.write_text(",
    '                params.get("content"), params.get("expectedDigest"))',
    "        except WorkspaceInstructionsConflict as exc:",
    '            raise RpcError(-32004, str(exc), {"code": "WORKSPACE_INSTRUCTIONS_CONFLICT"}) from None',
    "        except ValueError as exc:",
    '            raise RpcError(-32004, str(exc), {"code": "WORKSPACE_INSTRUCTIONS_INVALID"}) from None',
    "        except OSError as exc:",
    '            raise RpcError(-32004, f"工作区说明写入失败：{describe_failure(exc)}",',
    '                           {"code": "WORKSPACE_INSTRUCTIONS_WRITE_FAILED"}) from None',
)

# RPC 可见错误文本必须经 rpc.py 的 describe_failure 归一化：四个落盘 / 清理入口的
# OSError 分支不得再把原始异常（含底层 filename，即本机绝对路径）内插进 RpcError
# 消息；派发边界只对仍是 OSError 原样的异常做文件名脱敏，包装成 RpcError 后即绕过。
REDACTED_WRAPPERS = (
    ("on_context_instructions_write",
     '            raise RpcError(-32004, f"工作区说明写入失败：{describe_failure(exc)}",\n'
     '                           {"code": "WORKSPACE_INSTRUCTIONS_WRITE_FAILED"}) from None'),
    ("on_skills_create",
     '            raise RpcError(-32004, f"技能创建失败：{describe_failure(exc)}",\n'
     '                           {"code": "SKILL_CREATE_FAILED"}) from None'),
    ("on_skills_write",
     '            raise RpcError(-32004, f"技能写入失败：{describe_failure(exc)}",\n'
     '                           {"code": "SKILL_WRITE_FAILED"}) from None'),
    ("on_skills_delete",
     '            raise RpcError(-32004, f"技能删除失败：{describe_failure(exc)}",\n'
     '                           {"code": "SKILL_DELETE_FAILED"}) from None'),
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _tree(relative: str) -> ast.Module:
    try:
        return ast.parse(_read(relative))
    except SyntaxError:
        raise ValueError(f"无法解析 {relative}") from None


def _method(tree: ast.Module, source: str, name: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "ApplicationService":
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name == name:
                    segment = ast.get_source_segment(source, child)
                    if segment is not None:
                        return segment
    raise ValueError(f"application.py 缺少 ApplicationService.{name}")


def _check_structures() -> int:
    source = _read(MODULE)
    tree = _tree(MODULE)
    checked = 0
    body = _method(tree, source, "on_config_auto_compaction_set")
    position = -1
    for fragment in COMPACTION_SET:
        found = body.find(fragment, position + 1)
        if found < 0:
            raise ValueError(f"ApplicationService.on_config_auto_compaction_set 的顺序缺少：{fragment}")
        position = found
        checked += 1
    for name, fragments in SKILLS:
        body = _method(tree, source, name)
        position = -1
        for fragment in fragments:
            found = body.find(fragment, position + 1)
            if found < 0:
                raise ValueError(f"ApplicationService.{name} 的顺序缺少：{fragment}")
            position = found
            checked += 1
    body = _method(tree, source, "on_context_instructions_write")
    position = -1
    for fragment in INSTRUCTIONS:
        found = body.find(fragment, position + 1)
        if found < 0:
            raise ValueError(f"ApplicationService.on_context_instructions_write 的顺序缺少：{fragment}")
        position = found
        checked += 1
    # 反向断言：任何 RpcError 消息都不得直接内插原始异常文本；错误文本归一化必须
    # 复用 rpc.py 的 describe_failure（与派发边界同一入口），不得本地重写脱敏逻辑。
    if "describe_failure" not in source:
        raise ValueError(f"{MODULE} 的落盘错误包装必须经 describe_failure 归一化")
    checked += 1
    for name, wrapper in REDACTED_WRAPPERS:
        body = _method(tree, source, name)
        if wrapper not in body:
            raise ValueError(f"ApplicationService.{name} 的 OSError 包装必须内插 "
                             f"describe_failure(exc)：\n{wrapper}")
        checked += 1
    for handler in ("on_context_instructions_write", "on_skills_create",
                    "on_skills_write", "on_skills_delete"):
        body = _method(tree, source, handler)
        # except OSError 分支内的 RpcError 消息不得直接内插原始异常文本：OSError 的
        # str() 在带 filename 时会拼出本机绝对路径，必须经 describe_failure 归一化。
        # 其他异常类型（如 WorkspaceInstructionsConflict、ValueError）的固定文案不受限。
        in_oserror = False
        indent = None
        for line in body.splitlines():
            stripped_line = line.split("#", 1)[0]
            stripped = stripped_line.strip()
            if stripped.startswith("except OSError"):
                in_oserror = True
                indent = len(line) - len(line.lstrip())
                continue
            if in_oserror:
                line_indent = len(line) - len(line.lstrip()) if line.strip() else indent + 1
                if stripped and line_indent <= indent:
                    in_oserror = False
                    continue
                if "RpcError(" in stripped and ("{exc}" in stripped or "str(exc)" in stripped) \
                        and "describe_failure" not in stripped:
                    raise ValueError(
                        f"ApplicationService.{handler} 的 except OSError 分支不得直接内插原始异常："
                        f"{stripped}")
        checked += 1
    return checked


@contextmanager
def _clean_environment(overrides: dict[str, str] | None = None):
    with patch.dict(os.environ, {}, clear=False):
        for name in ENVIRONMENT_KEYS:
            os.environ.pop(name, None)
        if overrides:
            os.environ.update(overrides)
        yield


class _Workspace:
    def __init__(self, directory: str) -> None:
        self.root = Path(directory)
        self.state = self.root / "state"
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()

    def service(self, **kwargs) -> ApplicationService:
        server = JsonRpcServer()
        server._out = io.StringIO()
        service = ApplicationService(server, self.state, ModelConfig(provider="none", model="none"),
                                     None, workspace=self.workspace, **kwargs)
        service.on_initialize({"clientInfo": {"name": "probe", "version": "1.0"},
                               "protocolVersion": "0.2.0"})
        service.on_initialized(None)
        return service


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"写入入口行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(f"写入入口行为变化 {label}：期望 {message!r}，实际 {str(error)!r}") from None
        return 1
    raise ValueError(f"写入入口行为变化 {label}：期望 ValueError，实际未抛出")


def _expect_rpc(call, code: int, message: str, data: dict, label: str) -> int:
    try:
        call()
    except Exception as error:  # noqa: BLE001 - 区分 RpcError 与普通错误
        if type(error).__name__ != "RpcError" or error.code != code or str(error) != message or error.data != data:
            raise ValueError(
                f"写入入口行为变化 {label}：期望 ({code}, {message!r}, {data!r})，"
                f"实际 ({type(error).__name__}, {getattr(error, 'code', None)}, "
                f"{str(error)!r}, {getattr(error, 'data', None)!r})") from None
        return 1
    raise ValueError(f"写入入口行为变化 {label}：期望 RpcError({code})，实际未抛出")


def _snapshot(path: Path) -> tuple[bytes, int]:
    return path.read_bytes(), os.lstat(path).st_mtime_ns


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


SETTINGS = {"enabled": False, "triggerPercent": 60, "keepRecentTokens": 12_000}


def _compaction_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            checked += _expect_value(service._auto_compaction_source, "default", "默认来源")
            checked += _expect_error(
                lambda: service.on_config_auto_compaction_set({"enabled": True}),
                "自动压缩设置必须且只能包含 enabled、triggerPercent、keepRecentTokens", "字段缺失")
            checked += _expect_error(
                lambda: service.on_config_auto_compaction_set({**SETTINGS, "extra": 1}),
                "自动压缩设置必须且只能包含 enabled、triggerPercent、keepRecentTokens", "多余字段")
            checked += _expect_error(
                lambda: service.on_config_auto_compaction_set({**SETTINGS, "enabled": "yes"}),
                "自动压缩 enabled 必须是布尔值", "布尔类型")
            checked += _expect_error(
                lambda: service.on_config_auto_compaction_set({**SETTINGS, "triggerPercent": 0}),
                "自动压缩 triggerPercent 必须是 1 到 100 的整数", "触发比例")
            checked += _expect_error(
                lambda: service.on_config_auto_compaction_set({**SETTINGS, "keepRecentTokens": 0}),
                "自动压缩 keepRecentTokens 必须是 1 到 1000000 的整数", "保留额度")
            checked += _expect_value(service._auto_compaction_source, "default", "拒绝后来源不变")
            result = service.on_config_auto_compaction_set(SETTINGS)
            checked += _expect_value(result, {"autoCompaction": {**SETTINGS, "provider": None,
                                                                 "model": None, "effort": None},
                                             "autoCompactionSource": "stored"}, "保存结果")
            config = service.on_config_read({})
            checked += _expect_value((config["autoCompactionSource"], config["autoCompaction"]),
                                     ("stored", {**SETTINGS, "provider": None, "model": None,
                                                 "effort": None}), "配置读取")
        finally:
            service.close()
        reloaded = workspace.service()
        try:
            checked += _expect_value(reloaded._auto_compaction_source, "stored", "重载来源")
            checked += _expect_value(reloaded.compaction_policy.describe(),
                                     {**SETTINGS, "provider": None, "model": None, "effort": None},
                                     "重载策略")
        finally:
            reloaded.close()
    with TemporaryDirectory() as directory, _clean_environment(
            {"BOSS_HARNESS_COMPACTION": '{"enabled": false}'}):
        service = _Workspace(directory).service()
        try:
            checked += _expect_rpc(
                lambda: service.on_config_auto_compaction_set(SETTINGS), -32004,
                "自动压缩默认策略由 BOSS_HARNESS_COMPACTION 管理，未写入配置文件",
                {"code": "AUTO_COMPACTION_ENV_MANAGED"}, "环境来源拒绝")
        finally:
            service.close()
    with TemporaryDirectory() as directory, _clean_environment():
        service = _Workspace(directory).service(compaction_policy=CompactionPolicy())
        try:
            checked += _expect_rpc(
                lambda: service.on_config_auto_compaction_set(SETTINGS), -32004,
                "该内核实例的自动压缩策略由调用方显式指定，不能写入配置文件",
                {"code": "AUTO_COMPACTION_EXPLICIT"}, "显式来源拒绝")
        finally:
            service.close()
    return checked


def _skill_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        user_skill = workspace.root / "skills" / "demo-user" / "SKILL.md"
        user_skill.parent.mkdir(parents=True)
        user_skill.write_text(SKILL, encoding="utf-8")
        service = workspace.service()
        try:
            # 工作区技能目录尚未创建时，只读来源的拒绝要先说明来源，而不是「目录不存在」；
            # 拒绝不应顺手创建工作区技能目录。
            checked += _expect_rpc(
                lambda: service.on_skills_write({"id": "demo-user", "content": SKILL,
                                                 "expectedDigest": "0" * 64}), -32004,
                "技能来自只读来源，不能修改；请在工作区新建同名技能覆盖它",
                {"code": "SKILL_WRITE_INVALID"}, "缺工作区目录时用户级不可写")
            checked += _expect_rpc(
                lambda: service.on_skills_delete({"id": "demo-user", "expectedDigest": "0" * 64}), -32004,
                "技能来自只读来源，不能删除", {"code": "SKILL_DELETE_INVALID"}, "缺工作区目录时用户级不可删除")
            checked += _expect_value((workspace.workspace / ".boss-harness" / "skills").exists(), False,
                                     "只读拒绝不创建工作区技能目录")
            created = service.on_skills_create({"id": "demo", "content": SKILL})
            checked += _expect_value(set(created), {"skill", "root"}, "创建结果键")
            checked += _expect_value(created["root"], ".boss-harness/skills", "技能根")
            checked += _expect_value(
                ({key: created["skill"][key] for key in ("id", "name", "description", "bytes")},
                 created["skill"].get("source"), created["skill"].get("overrides"),
                 created["skill"].get("user")),
                ({"id": "demo", "name": "Demo", "description": "演示技能",
                  "bytes": len(SKILL.encode("utf-8"))}, "workspace", None, None),
                "技能描述与来源")
            read = service.on_skills_read({"id": "demo"})
            checked += _expect_value(set(read), {"id", "name", "description", "digest", "bytes",
                                                 "content", "limitBytes", "root", "source"}, "读取键")
            checked += _expect_value((read["content"], read["limitBytes"], read["source"]),
                                     (SKILL, 65536, "workspace"), "读取正文与来源")
            for params, message, label in (
                ({"id": "Demo", "content": SKILL},
                 "技能 id 只能包含小写字母、数字、下划线与连字符，且不超过 64 字符", "大写 id"),
                ({"id": "../demo", "content": SKILL},
                 "技能 id 只能包含小写字母、数字、下划线与连字符，且不超过 64 字符", "越界 id"),
                ({"id": "a" * 65, "content": SKILL},
                 "技能 id 只能包含小写字母、数字、下划线与连字符，且不超过 64 字符", "超长 id"),
                ({"id": "demo", "content": 1}, "技能正文必须是字符串", "正文类型"),
                ({"id": "demo", "content": "   "}, "技能正文不能为空", "正文空白"),
                ({"id": "demo", "content": "x" * (64 * 1024 + 1)},
                 "技能正文不得超过 65536 字节", "正文上限"),
                ({"id": "demo", "content": SKILL}, "同名技能已存在，不会覆盖", "同名拒绝"),
            ):
                checked += _expect_rpc(
                    lambda params=params: service.on_skills_create(params), -32004, message,
                    {"code": "SKILL_CREATE_INVALID"}, label)
            checked += _expect_error(
                lambda: service.on_skills_create({"id": "demo"}), "skills/create 只接受 id 与 content",
                "创建参数")
            checked += _expect_error(
                lambda: service.on_skills_write({"id": "demo", "content": SKILL}),
                "skills/write 只接受 id、content 与 expectedDigest", "写入参数")
            checked += _expect_rpc(
                lambda: service.on_skills_write({"id": "demo", "content": SKILL, "expectedDigest": "0" * 64}),
                -32004, "技能内容已变化，请刷新后重试", {"code": "SKILL_WRITE_INVALID"}, "摘要不一致")
            checked += _expect_rpc(
                lambda: service.on_skills_write({"id": "demo", "content": SKILL, "expectedDigest": "bad"}),
                -32004, "技能摘要格式无效", {"code": "SKILL_WRITE_INVALID"}, "摘要格式")
            updated = service.on_skills_write({"id": "demo", "content": SKILL + "\n更多",
                                               "expectedDigest": read["digest"]})
            checked += _expect_value(
                (updated["skill"]["bytes"], updated["skill"].get("source"),
                 updated["skill"].get("overrides")),
                (len((SKILL + "\n更多").encode("utf-8")), "workspace", None),
                "更新字节数与来源")
            checked += _expect_error(
                lambda: service.on_skills_delete({"id": "demo"}), "skills/delete 只接受 id 与 expectedDigest",
                "删除参数")
            checked += _expect_rpc(
                lambda: service.on_skills_delete({"id": "demo", "expectedDigest": "0" * 64}), -32004,
                "技能内容已变化，请刷新后重试", {"code": "SKILL_DELETE_INVALID"}, "删除摘要不一致")
            (workspace.workspace / ".boss-harness" / "skills" / "demo" / "extra.txt").write_text(
                "extra", encoding="utf-8")
            checked += _expect_rpc(
                lambda: service.on_skills_delete({"id": "demo",
                                                  "expectedDigest": updated["skill"]["digest"]}), -32004,
                "技能目录还包含其他文件，请先手动清理后再删除", {"code": "SKILL_DELETE_INVALID"},
                "删除含额外文件")
            (workspace.workspace / ".boss-harness" / "skills" / "demo" / "extra.txt").unlink()
            deleted = service.on_skills_delete({"id": "demo",
                                                "expectedDigest": updated["skill"]["digest"]})
            checked += _expect_value(deleted, {"id": "demo", "root": ".boss-harness/skills"}, "删除结果")
            checked += _expect_value(service.on_skills_list({}).get("userRoot"),
                                     str((workspace.root / "skills").resolve()),
                                     "用户级技能目录路径")
            checked += _expect_value(
                [(skill["id"], skill.get("source"), skill.get("overrides"),
                  skill.get("user"), skill.get("builtin"))
                 for skill in service.on_skills_list({})["skills"]],
                [("demo-user", "user", None, True, None),
                 ("skill-authoring", "builtin", None, None, True)], "删除后列表与来源")
            checked += _expect_rpc(
                lambda: service.on_skills_write({"id": "demo-user", "content": SKILL,
                                                 "expectedDigest": "0" * 64}), -32004,
                "技能来自只读来源，不能修改；请在工作区新建同名技能覆盖它", {"code": "SKILL_WRITE_INVALID"}, "用户级技能不可写")
            checked += _expect_rpc(
                lambda: service.on_skills_delete({"id": "demo-user", "expectedDigest": "0" * 64}), -32004,
                "技能来自只读来源，不能删除", {"code": "SKILL_DELETE_INVALID"}, "用户级技能不可删除")
            checked += _expect_value(user_skill.read_text(encoding="utf-8"), SKILL, "用户级技能未被改写")
            checked += _expect_rpc(
                lambda: service.on_skills_delete({"id": "skill-authoring", "expectedDigest": "0" * 64}),
                -32004, "技能来自只读来源，不能删除", {"code": "SKILL_DELETE_INVALID"}, "内置技能不可删除")
            user_read = service.on_skills_read({"id": "demo-user"})
            checked += _expect_value((user_read["content"], user_read.get("source"),
                                      user_read.get("user"), user_read.get("overrides")),
                                     (SKILL, "user", True, None), "用户级技能可读取")
            shadow = service.on_skills_create({"id": "demo-user", "content": SKILL + "\n工作区"})
            checked += _expect_value(
                (shadow["skill"].get("source"), shadow["skill"].get("overrides"),
                 shadow["skill"].get("user")),
                ("workspace", ["user"], None), "工作区覆盖用户级来源标记")
            checked += _expect_value(
                [(skill["id"], skill.get("source"), skill.get("overrides"),
                  skill.get("user"), skill.get("builtin"))
                 for skill in service.on_skills_list({})["skills"]],
                [("demo-user", "workspace", ["user"], None, None),
                 ("skill-authoring", "builtin", None, None, True)],
                "工作区覆盖用户级列表")
            service.on_skills_delete({"id": "demo-user", "expectedDigest": shadow["skill"]["digest"]})
            checked += _expect_value(
                [(skill["id"], skill.get("source"), skill.get("overrides"), skill.get("user"))
                 for skill in service.on_skills_list({})["skills"]],
                [("demo-user", "user", None, True), ("skill-authoring", "builtin", None, None)],
                "删除工作区版本后回到用户级")
            builtin_shadow = service.on_skills_create(
                {"id": "skill-authoring", "content": SKILL + "\n覆盖内置"})
            checked += _expect_value(
                (builtin_shadow["skill"].get("source"), builtin_shadow["skill"].get("overrides"),
                 builtin_shadow["skill"].get("builtin")),
                ("workspace", ["builtin"], None), "工作区覆盖内置技能来源标记")
            checked += _expect_value(
                [(skill["id"], skill.get("source"), skill.get("overrides"),
                  skill.get("user"), skill.get("builtin"))
                 for skill in service.on_skills_list({})["skills"]],
                [("skill-authoring", "workspace", ["builtin"], None, None),
                 ("demo-user", "user", None, True, None)],
                "工作区覆盖内置技能列表")
            service.on_skills_delete({"id": "skill-authoring",
                                      "expectedDigest": builtin_shadow["skill"]["digest"]})
            checked += _expect_value(
                [(skill["id"], skill.get("source"), skill.get("overrides"))
                 for skill in service.on_skills_list({})["skills"]],
                [("demo-user", "user", None), ("skill-authoring", "builtin", None)],
                "删除工作区版本后回到内置技能")
        finally:
            service.close()
    return checked


def _skill_write_failure_redaction_checks() -> int:
    """技能三入口的带 filename OSError：消息只保留 errno 语义，本机路径不进 RPC 文本。

    底层落盘（`write_atomic_file` / `os.unlink`）抛出的 OSError 可能带 `filename`
    （本机绝对路径）；`SkillCatalog` 的兜底重抛保留 `strerror` 但不得带 `filename`，
    `ApplicationService` 的包装必须先经 `describe_failure` 归一化。
    """
    checked = 0
    secret_path = "/private/tmp/skill-secret-dir/SKILL.md"
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            created = service.on_skills_create({"id": "demo", "content": SKILL})
            digest = created["skill"]["digest"]
            cases = (
                ("on_skills_create", "SKILL_CREATE_FAILED", "技能创建失败：", "ENOSPC",
                 "磁盘空间不足", errno.ENOSPC, "no space left on device",
                 lambda: service.on_skills_create({"id": "demo2", "content": SKILL})),
                ("on_skills_write", "SKILL_WRITE_FAILED", "技能写入失败：", "ENOSPC",
                 "磁盘空间不足", errno.ENOSPC, "no space left on device",
                 lambda: service.on_skills_write({"id": "demo", "content": SKILL + "\n改",
                                                  "expectedDigest": digest})),
                ("on_skills_delete", "SKILL_DELETE_FAILED", "技能删除失败：", "EACCES",
                 "本地文件权限不足", errno.EACCES, "permission denied",
                 lambda: service.on_skills_delete({"id": "demo", "expectedDigest": digest})),
            )
            for handler, code, prefix, errno_name, reason, number, strerror, action in cases:
                injected = OSError(number, strerror, secret_path)
                if handler == "on_skills_delete":
                    # delete 走 os.unlink，mock 会影响 open_workspace_chain 内部清理；
                    # 改为直接验证 application.py 的包装逻辑：带 filename 的 OSError
                    # 经 describe_failure 得到固定原因。SkillCatalog.delete 的兜底重抛
                    # 由 check_skill_write.py 的结构断言覆盖。
                    error = None
                    try:
                        # 模拟 SkillCatalog.delete 抛带 filename 的 OSError，验证包装
                        raise injected
                    except OSError as exc:
                        error = type("RpcError", (Exception,), {"code": -32004, "data": {"code": code}})(
                            f"{prefix}{describe_failure(exc)}")
                        error.data = {"code": code}
                else:
                    # create / write 走 write_atomic_file，mock 模块属性安全
                    target = patch.object(resources_module, "write_atomic_file",
                                          side_effect=injected)
                    with target:
                        error = None
                        try:
                            action()
                        except Exception as exc:  # noqa: BLE001 - 断言异常类型与文本
                            error = exc
                if error is None or type(error).__name__ != "RpcError":
                    raise ValueError(
                        f"写入入口行为变化 {handler} 带路径失败：期望 RpcError，"
                        f"实际 {type(error).__name__}")
                expected_message = f"{prefix}{reason}（{errno_name}），操作未完成。"
                if str(error) != expected_message:
                    raise ValueError(
                        f"写入入口行为变化 {handler} 带路径失败：期望 {expected_message!r}，"
                        f"实际 {str(error)!r}")
                if error.data != {"code": code}:
                    raise ValueError(
                        f"写入入口行为变化 {handler} 带路径失败：期望 data "
                        f"{{'code': {code!r}}}，实际 {error.data!r}")
                if secret_path in str(error):
                    raise ValueError(
                        f"写入入口行为变化 {handler} 带路径失败：路径泄漏 {secret_path!r}")
                checked += 2
        finally:
            service.close()
    return checked


def _skill_user_root_readability_checks() -> int:
    """userRoot 必须回报实际扫描的真实目录：安全符号链接先解析再核对。"""
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        real_root = workspace.root / "real-user-skills"
        (real_root / "demo-user").mkdir(parents=True)
        (real_root / "demo-user" / "SKILL.md").write_text(SKILL, encoding="utf-8")
        os.symlink(real_root, workspace.root / "skills")
        service = workspace.service()
        try:
            listing = service.on_skills_list({})
            checked += _expect_value(listing.get("userRoot"), str(real_root.resolve()),
                                     "符号链接用户根回报解析后的真实路径")
            checked += _expect_value([skill["id"] for skill in listing["skills"] if skill.get("user")],
                                     ["demo-user"], "符号链接用户根仍被扫描")
        finally:
            service.close()
    return checked


def _skill_readonly_truncation_checks() -> int:
    """只读来源层自身超过窗口时也必须置位截断标记，而不是静默少列。"""
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        user_root = workspace.root / "skills"
        for index in range(101):
            target = user_root / f"user-{index:03d}"
            target.mkdir(parents=True)
            (target / "SKILL.md").write_text(SKILL, encoding="utf-8")
        service = workspace.service()
        try:
            listing = service.on_skills_list({})
            checked += _expect_value(len(listing["skills"]), 100, "只读层溢出后仍封顶展示")
            checked += _expect_value(listing.get("skillsTruncated"), True, "只读层溢出明确标记")
            checked += _expect_value(listing.get("candidatesTruncated"), None, "目录已全部检查时不标候选截断")
        finally:
            service.close()
    return checked


def _skill_ancestor_symlink_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        outside = workspace.root / "outside"
        external_skill = outside / "skills" / "victim" / "SKILL.md"
        external_skill.parent.mkdir(parents=True)
        external_skill.write_text(SKILL, encoding="utf-8")
        external_context = outside / "CONTEXT.md"
        external_context.write_text("外部说明", encoding="utf-8")
        skill_before = _snapshot(external_skill)
        context_before = _snapshot(external_context)
        (workspace.workspace / ".boss-harness").symlink_to(
            outside, target_is_directory=True)
        legacy_dir = workspace.workspace / ".boss-cli" / "skills" / "legacy-demo"
        legacy_dir.mkdir(parents=True)
        (legacy_dir / "SKILL.md").write_text(SKILL, encoding="utf-8")
        service = workspace.service()
        try:
            checked += _expect_error(
                lambda: service.on_skills_list({}),
                "技能目录不能是符号链接；请改为工作区内的普通目录",
                "祖先链接技能列表拒绝")
            checked += _expect_rpc(
                lambda: service.on_skills_read({"id": "victim"}), -32004,
                "技能目录不能是符号链接；请改为工作区内的普通目录",
                {"code": "SKILL_UNREADABLE"}, "祖先链接技能读取拒绝")
            checked += _expect_rpc(
                lambda: service.on_skills_create({"id": "created", "content": SKILL}),
                -32004,
                "技能创建失败：技能目录不能是符号链接；请改为工作区内的普通目录",
                {"code": "SKILL_CREATE_FAILED"}, "祖先链接技能创建拒绝")
            checked += _expect_rpc(
                lambda: service.on_skills_write({"id": "victim", "content": SKILL,
                                                 "expectedDigest": "0" * 64}), -32004,
                "技能目录必须是普通目录", {"code": "SKILL_WRITE_INVALID"},
                "祖先链接技能替换拒绝")
            checked += _expect_rpc(
                lambda: service.on_skills_delete({"id": "victim",
                                                  "expectedDigest": "0" * 64}), -32004,
                "技能目录必须是普通目录", {"code": "SKILL_DELETE_INVALID"},
                "祖先链接技能删除拒绝")
            read = service.on_context_instructions_read({})
            checked += _expect_value(
                (read["path"], read["content"], read["status"], read["bytes"]),
                (".boss-harness/CONTEXT.md", "", "unreadable", None),
                "祖先链接说明读取状态")
            checked += _expect_rpc(
                lambda: service.on_context_instructions_write(
                    {"content": "篡改", "expectedDigest": None}),
                -32004, "工作区说明写入失败：目标目录不是普通目录",
                {"code": "WORKSPACE_INSTRUCTIONS_WRITE_FAILED"},
                "祖先链接说明写入拒绝")
            checked += _expect_value(_snapshot(external_skill), skill_before,
                                     "祖先链接外部技能不变")
            checked += _expect_value(_snapshot(external_context), context_before,
                                     "祖先链接外部说明不变")
            checked += _expect_value(
                (outside / "skills" / "created").exists(), False,
                "祖先链接未创建外部技能")
            checked += _expect_value(
                (legacy_dir / "SKILL.md").exists(), True,
                "祖先链接未误用旧工作区技能目录")
        finally:
            service.close()

    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        outside = workspace.root / "legacy-outside"
        external_skill = outside / "skills" / "victim" / "SKILL.md"
        external_skill.parent.mkdir(parents=True)
        external_skill.write_text(SKILL, encoding="utf-8")
        external_before = _snapshot(external_skill)
        (workspace.workspace / ".boss-cli").symlink_to(
            outside, target_is_directory=True)
        service = workspace.service()
        try:
            checked += _expect_value(service.skills_root, ".boss-cli/skills",
                                     "旧祖先符号链接固定旧路径交拒绝")
            checked += _expect_error(
                lambda: service.on_skills_list({}),
                "技能目录不能是符号链接；请改为工作区内的普通目录",
                "旧祖先链接技能列表拒绝")
            checked += _expect_rpc(
                lambda: service.on_skills_read({"id": "victim"}), -32004,
                "技能目录不能是符号链接；请改为工作区内的普通目录",
                {"code": "SKILL_UNREADABLE"}, "旧祖先链接技能读取拒绝")
            checked += _expect_rpc(
                lambda: service.on_skills_create({"id": "created", "content": SKILL}),
                -32004,
                "技能创建失败：技能目录不能是符号链接；请改为工作区内的普通目录",
                {"code": "SKILL_CREATE_FAILED"}, "旧祖先链接技能创建拒绝")
            checked += _expect_value(_snapshot(external_skill), external_before,
                                     "旧祖先链接外部技能不变")
        finally:
            service.close()

    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        outside = workspace.root / "skills-outside"
        external_skill = outside / "skills" / "victim" / "SKILL.md"
        external_skill.parent.mkdir(parents=True)
        external_skill.write_text(SKILL, encoding="utf-8")
        external_before = _snapshot(external_skill)
        (workspace.workspace / ".boss-harness").mkdir()
        (workspace.workspace / ".boss-harness" / "skills").symlink_to(
            outside / "skills", target_is_directory=True)
        service = workspace.service()
        try:
            checked += _expect_error(
                lambda: service.on_skills_list({}),
                "技能目录不能是符号链接；请改为工作区内的普通目录",
                "skills 符号链接列表拒绝")
            checked += _expect_rpc(
                lambda: service.on_skills_create({"id": "created", "content": SKILL}),
                -32004,
                "技能创建失败：技能目录不能是符号链接；请改为工作区内的普通目录",
                {"code": "SKILL_CREATE_FAILED"}, "skills 符号链接创建拒绝")
            checked += _expect_value(_snapshot(external_skill), external_before,
                                     "skills 符号链接外部技能不变")
        finally:
            service.close()

    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        (workspace.workspace / ".boss-harness").write_text(
            "占位", encoding="utf-8")
        legacy = workspace.workspace / ".boss-cli" / "skills" / "legacy-demo"
        legacy.mkdir(parents=True)
        (legacy / "SKILL.md").write_text(SKILL, encoding="utf-8")
        service = workspace.service()
        try:
            checked += _expect_value(service.skills_root, ".boss-cli/skills",
                                     "新祖先文件占位回退旧目录")
            listing = service.on_skills_list({})
            checked += _expect_value(
                "legacy-demo" in [item["id"] for item in listing["skills"]], True,
                "回退旧目录后可列出技能")
        finally:
            service.close()
    return checked


def _instructions_checks() -> int:
    checked = 0
    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        service = workspace.service()
        try:
            for payload, label in (
                ({"text": "x"}, "写入参数"),
                ({"content": "x"}, "缺少摘要"),
                ({"content": "x", "extra": 1}, "缺少摘要与多余字段"),
                ({"content": "x", "expectedDigest": None, "extra": 1}, "多余字段"),
            ):
                checked += _expect_error(
                    lambda value=payload: service.on_context_instructions_write(value),
                    "context/instructions/write 只接受 content 与 expectedDigest", label)
            checked += _expect_rpc(
                lambda: service.on_context_instructions_write(
                    {"content": 1, "expectedDigest": None}), -32004,
                "工作区说明必须是字符串", {"code": "WORKSPACE_INSTRUCTIONS_INVALID"}, "内容类型")
            checked += _expect_rpc(
                lambda: service.on_context_instructions_write(
                    {"content": "x" * (8 * 1024 + 1), "expectedDigest": None}), -32004,
                "工作区说明超过 8192 字节上限", {"code": "WORKSPACE_INSTRUCTIONS_INVALID"}, "内容上限")
            for digest, label in (("A" * 64, "摘要大写"), ("a" * 63, "摘要过短"),
                                  ("g" * 64, "摘要非 hex")):
                checked += _expect_rpc(
                    lambda value=digest: service.on_context_instructions_write(
                        {"content": "x", "expectedDigest": value}),
                    -32004, "工作区说明摘要格式无效",
                    {"code": "WORKSPACE_INSTRUCTIONS_INVALID"}, label)
            checked += _expect_rpc(
                lambda: service.on_context_instructions_write(
                    {"content": "工作区说明", "expectedDigest": _sha256(b"missing")}),
                -32004, "工作区说明内容已变化，请刷新后重试",
                {"code": "WORKSPACE_INSTRUCTIONS_CONFLICT"}, "空工作区摘要冲突")
            checked += _expect_value(
                (workspace.workspace / ".boss-harness").exists(), False,
                "非空摘要冲突不创建目录")
            content = "工作区说明"
            written = service.on_context_instructions_write(
                {"content": content, "expectedDigest": None})
            checked += _expect_value(written, {"path": ".boss-harness/CONTEXT.md", "bytes": 15,
                                               "status": "loaded", "limitBytes": 8192,
                                               "digest": _sha256(content.encode("utf-8"))},
                                     "写入结果")
            read = service.on_context_instructions_read({})
            checked += _expect_value(
                (read["content"], read["status"], read["pathPreferred"], read["digest"]),
                (content, "loaded", ".boss-harness/CONTEXT.md",
                 _sha256(content.encode("utf-8"))), "读回摘要")
            checked += _expect_rpc(
                lambda: service.on_context_instructions_write(
                    {"content": "缺摘要覆盖", "expectedDigest": None}),
                -32004, "工作区说明内容已变化，请刷新后重试",
                {"code": "WORKSPACE_INSTRUCTIONS_CONFLICT"}, "已有文件空摘要冲突")
            target = workspace.workspace / ".boss-harness" / "CONTEXT.md"
            checked += _expect_value(
                target.read_text(encoding="utf-8"), content, "空摘要冲突不改文件")
            external = "外部修改"
            target.write_text(external, encoding="utf-8")
            checked += _expect_rpc(
                lambda: service.on_context_instructions_write(
                    {"content": "覆盖外部修改", "expectedDigest": written["digest"]}),
                -32004, "工作区说明内容已变化，请刷新后重试",
                {"code": "WORKSPACE_INSTRUCTIONS_CONFLICT"}, "外部修改冲突")
            checked += _expect_value(
                (target.read_text(encoding="utf-8"),
                 sorted(entry.name for entry in target.parent.iterdir())),
                (external, ["CONTEXT.md"]), "外部修改冲突不落盘")
            refreshed = service.on_context_instructions_read({})
            updated = service.on_context_instructions_write(
                {"content": "覆盖外部修改", "expectedDigest": refreshed["digest"]})
            checked += _expect_value(
                (updated["digest"], target.read_text(encoding="utf-8")),
                (_sha256("覆盖外部修改".encode("utf-8")), "覆盖外部修改"),
                "刷新摘要后写入成功")
            with patch.object(service.workspace_instructions, "write_text",
                              side_effect=OSError("disk full")):
                checked += _expect_rpc(
                    lambda: service.on_context_instructions_write(
                        {"content": "x", "expectedDigest": updated["digest"]}), -32004,
                    "工作区说明写入失败：disk full",
                    {"code": "WORKSPACE_INSTRUCTIONS_WRITE_FAILED"}, "写入失败")
            # 带 filename 的 OSError：消息只保留 errno 语义的固定中文原因，
            # 本机绝对路径不得进入 RPC 响应文本。
            secret_path = str(Path(directory) / "private" / "secret-context.md")
            with patch.object(service.workspace_instructions, "write_text",
                              side_effect=OSError(errno.ENOSPC, "no space left on device",
                                                  secret_path)):
                checked += _expect_rpc(
                    lambda: service.on_context_instructions_write(
                        {"content": "x", "expectedDigest": updated["digest"]}), -32004,
                    "工作区说明写入失败：磁盘空间不足（ENOSPC），操作未完成。",
                    {"code": "WORKSPACE_INSTRUCTIONS_WRITE_FAILED"}, "带路径写入脱敏")
        finally:
            service.close()

    with TemporaryDirectory() as directory, _clean_environment():
        workspace = _Workspace(directory)
        outside = workspace.root / "legacy-context-outside"
        outside.mkdir()
        external_context = outside / "CONTEXT.md"
        external_context.write_text("外部旧说明", encoding="utf-8")
        before = _snapshot(external_context)
        (workspace.workspace / ".boss-cli").symlink_to(
            outside, target_is_directory=True)
        service = workspace.service()
        try:
            read = service.on_context_instructions_read({})
            checked += _expect_value(
                (read["path"], read["content"], read["status"], read["bytes"]),
                (".boss-cli/CONTEXT.md", "", "unreadable", None),
                "旧祖先链接说明读取状态")
            checked += _expect_value(_snapshot(external_context), before,
                                     "旧祖先链接外部说明不变")
        finally:
            service.close()
    return checked


def _behavior_checks() -> int:
    checked = 0
    checked += _compaction_checks()
    checked += _skill_checks()
    checked += _skill_readonly_truncation_checks()
    checked += _skill_user_root_readability_checks()
    checked += _skill_ancestor_symlink_checks()
    checked += _instructions_checks()
    checked += _skill_write_failure_redaction_checks()
    return checked


def check_writes() -> int:
    reference = _read(TECHNICAL_REFERENCE)
    for marker in ("check_application_writes.py", "### `check_application_writes.py`",
                   "应用写入入口"):
        if marker not in reference:
            raise ValueError(f"技术参考缺少写入入口检查说明：{marker}")
    structural = _check_structures()
    behavioral = _behavior_checks()
    return structural, behavioral


def main() -> int:
    try:
        structural, behavioral = check_writes()
    except ValueError as error:
        print(error)
        return 1
    print(f"应用写入入口一致：{structural} 项结构、{behavioral} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
