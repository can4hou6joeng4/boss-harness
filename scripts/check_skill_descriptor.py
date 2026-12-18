#!/usr/bin/env python3
"""核对技能 frontmatter 解析、来源投影与列表截断口径。

`SkillCatalog._fields` 只解析起始 `---` 与独立结束行之间的 `name` /
`description`：起始行允许 BOM 前缀并按 `strip()` 判定，结束线必须是整行
`---`（值中的三连字符不能提前结束），值去除包裹的引号。`_descriptor` 以
`fields.get` 提供缺省值（名称回退技能 id、描述为空串），明确记录
`source`（工作区 / 用户级 / 内置），按用户级、内置顺序记录实际被覆盖的
低层来源，并为旧客户端保留 `user` / `builtin` 标记；名称与描述超过 200 /
500 字符时截断并分别写 `nameTruncated` / `descriptionTruncated`，未超限不写
标记。这里按源码顺序固定这些边界，并直接调用 `_descriptor` 核对来源与
截断行为。
"""

from __future__ import annotations

import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = "harness/src/boss_harness/resources.py"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.resources import SkillCatalog  # noqa: E402

FIELDS_ORDER = (
    "def _fields(source: str) -> dict[str, str]:",
    "fields: dict[str, str] = {}",
    'lines = source.removeprefix("\ufeff").splitlines()',
    'if not lines or lines[0].strip() != "---":',
    "return fields",
    'closing = next((index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)',
    "if closing is None:",
    "return fields",
    "for line in lines[1:closing]:",
    'match = re.match(r"^(name|description):\\s*(.+)$", line)',
    "if match:",
    'fields[match[1]] = match[2].strip("\\"\'")',
    "return fields",
)
DESCRIPTOR_ORDER = (
    "def _descriptor(cls, skill_id: str, fields: dict[str, str], digest: str, byte_length: int,",
    'source: str = "workspace", overrides: tuple[str, ...] | list[str] = ()) -> dict:',
    'if not isinstance(source, str) or source not in {"workspace", "user", "builtin"}:',
    'raise ValueError("技能来源无效")',
    'ordered_overrides = [layer for layer in ("user", "builtin") if layer in overrides]',
    'if source == "builtin":',
    "ordered_overrides = []",
    'elif source == "user":',
    'ordered_overrides = [layer for layer in ordered_overrides if layer == "builtin"]',
    'name = fields.get("name", skill_id)',
    'description = fields.get("description", "")',
    'descriptor: dict[str, Any] = {"id": skill_id, "name": name, "description": description,',
    '"digest": digest, "bytes": byte_length, "source": source}',
    "if ordered_overrides:",
    'descriptor["overrides"] = ordered_overrides',
    'if source == "user":',
    'descriptor["user"] = True',
    'elif source == "builtin":',
    'descriptor["builtin"] = True',
    "if len(name) > cls.MAX_SKILL_NAME_CHARS:",
    'descriptor["name"] = name[:cls.MAX_SKILL_NAME_CHARS]',
    'descriptor["nameTruncated"] = True',
    "if len(description) > cls.MAX_SKILL_DESCRIPTION_CHARS:",
    'descriptor["description"] = description[:cls.MAX_SKILL_DESCRIPTION_CHARS]',
    'descriptor["descriptionTruncated"] = True',
    "return descriptor",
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


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(
            f"技能投影行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(
                f"技能投影行为变化 {label}：期望 {message!r}，实际 {str(error)!r}"
            ) from None
        return 1
    raise ValueError(f"技能投影行为变化 {label}：期望 ValueError")


def _descriptor_behavior_checks() -> int:
    checked = 0
    fields = {"name": "技能", "description": "说明"}
    digest = "a" * 64
    workspace = SkillCatalog._descriptor(
        "skill-a", fields, digest, 12, overrides=["builtin", "user", "user"])
    checked += _expect_value(
        (workspace["source"], workspace["overrides"], "user" in workspace,
         "builtin" in workspace),
        ("workspace", ["user", "builtin"], False, False), "工作区覆盖顺序")
    default = SkillCatalog._descriptor("skill-a", fields, digest, 12)
    checked += _expect_value(
        (default["source"], "overrides" in default, "user" in default,
         "builtin" in default),
        ("workspace", False, False, False), "缺省工作区来源")
    user = SkillCatalog._descriptor(
        "skill-a", fields, digest, 12, source="user", overrides=["builtin", "user"])
    checked += _expect_value(
        (user["source"], user.get("overrides"), user.get("user"), "builtin" in user),
        ("user", ["builtin"], True, False), "用户级覆盖内置")
    builtin = SkillCatalog._descriptor(
        "skill-a", fields, digest, 12, source="builtin", overrides=["user", "builtin"])
    checked += _expect_value(
        (builtin["source"], "overrides" in builtin, builtin.get("builtin"),
         "user" in builtin),
        ("builtin", False, True, False), "内置技能清空覆盖")
    long_fields = {"name": "n" * 201, "description": "d" * 501}
    truncated = SkillCatalog._descriptor("skill-a", long_fields, digest, 1)
    checked += _expect_value(
        (len(truncated["name"]), truncated["nameTruncated"],
         len(truncated["description"]), truncated["descriptionTruncated"],
         truncated["source"], "overrides" in truncated),
        (200, True, 500, True, "workspace", False), "截断保留来源")
    for label, source in (("未知来源", "system"), ("空来源", ""), ("非字符串来源", None)):
        checked += _expect_error(
            lambda source=source: SkillCatalog._descriptor(
                "skill-a", fields, digest, 12, source=source),
            "技能来源无效", label)
    return checked


def check_skill_descriptor() -> int:
    source = _read(RESOURCES)
    tree = ast.parse(source)
    fields = _method(tree, source, "_fields")
    descriptor = _method(tree, source, "_descriptor")
    checked = _ordered(FIELDS_ORDER, fields, RESOURCES)
    checked += _ordered(DESCRIPTOR_ORDER, descriptor, RESOURCES)
    # frontmatter：BOM、整行起始与结束、字段白名单、引号去除。
    if fields.count('source.removeprefix("﻿").splitlines()') != 1:
        raise ValueError(f"{RESOURCES} 的 frontmatter 必须去除 BOM 后按行解析")
    checked += 1
    if fields.count('lines[0].strip() != "---"') != 1:
        raise ValueError(f"{RESOURCES} 的 frontmatter 起始行必须按整行判定")
    checked += 1
    if fields.count('line.strip() == "---"') != 1:
        raise ValueError(f"{RESOURCES} 的 frontmatter 结束行必须按整行判定")
    checked += 1
    if fields.count("lines[1:]") != 1 or fields.count("lines[1:closing]") != 1:
        raise ValueError(f"{RESOURCES} 的 frontmatter 必须只解析起始与结束之间")
    checked += 1
    if fields.count('re.match(r"^(name|description):\\s*(.+)$", line)') != 1:
        raise ValueError(f"{RESOURCES} 的 frontmatter 必须只提取两个字段")
    checked += 1
    if fields.count('match[2].strip("\\"\'")') != 1:
        raise ValueError(f"{RESOURCES} 的 frontmatter 值必须去除包裹引号")
    checked += 1
    # 投影：缺省值、来源与覆盖关系、基础字段、两处截断与标记。
    if descriptor.count('fields.get("name", skill_id)') != 1:
        raise ValueError(f"{RESOURCES} 的技能名必须回退到 id")
    checked += 1
    if descriptor.count('fields.get("description", "")') != 1:
        raise ValueError(f"{RESOURCES} 的技能描述必须允许缺省")
    checked += 1
    if descriptor.count('{"id": skill_id, "name": name, "description": description,') != 1:
        raise ValueError(f"{RESOURCES} 的技能投影必须包含基础字段")
    checked += 1
    if descriptor.count('"digest": digest, "bytes": byte_length, "source": source}') != 1:
        raise ValueError(f"{RESOURCES} 的技能投影必须包含摘要、字节数与来源")
    checked += 1
    if descriptor.count('if not isinstance(source, str) or source not in {"workspace", "user", "builtin"}:') != 1:
        raise ValueError(f"{RESOURCES} 的技能来源必须限制为三个有效值")
    checked += 1
    if descriptor.count('ordered_overrides = [layer for layer in ("user", "builtin") if layer in overrides]') != 1:
        raise ValueError(f"{RESOURCES} 的覆盖来源必须按用户级、内置排序去重")
    checked += 1
    if (descriptor.count('        if source == "builtin":') != 1
            or descriptor.count('        elif source == "user":') != 1
            or descriptor.count('        if source == "user":') != 1
            or descriptor.count('        elif source == "builtin":') != 1
            or descriptor.count('descriptor["user"] = True') != 1
            or descriptor.count('descriptor["builtin"] = True') != 1):
        raise ValueError(f"{RESOURCES} 的覆盖过滤与兼容标记必须按来源条件写入")
    checked += 1
    if descriptor.count('descriptor["overrides"] = ordered_overrides') != 1:
        raise ValueError(f"{RESOURCES} 的覆盖列表必须在非空时写入投影")
    checked += 1
    if descriptor.count("if len(name) > cls.MAX_SKILL_NAME_CHARS:") != 1:
        raise ValueError(f"{RESOURCES} 的技能名必须按上限截断")
    checked += 1
    if descriptor.count("name[:cls.MAX_SKILL_NAME_CHARS]") != 1:
        raise ValueError(f"{RESOURCES} 的技能名截断长度必须取常量")
    checked += 1
    if descriptor.count('descriptor["nameTruncated"] = True') != 1:
        raise ValueError(f"{RESOURCES} 的技能名截断必须标记")
    checked += 1
    if descriptor.count("if len(description) > cls.MAX_SKILL_DESCRIPTION_CHARS:") != 1:
        raise ValueError(f"{RESOURCES} 的技能描述必须按上限截断")
    checked += 1
    if descriptor.count("description[:cls.MAX_SKILL_DESCRIPTION_CHARS]") != 1:
        raise ValueError(f"{RESOURCES} 的技能描述截断长度必须取常量")
    checked += 1
    if descriptor.count('descriptor["descriptionTruncated"] = True') != 1:
        raise ValueError(f"{RESOURCES} 的技能描述截断必须标记")
    checked += 1
    # 标记只在对应分支出现，且截断写回在标记之前。
    name_end = descriptor.index('descriptor["nameTruncated"] = True')
    if descriptor.index('descriptor["name"] = name[:cls.MAX_SKILL_NAME_CHARS]') > name_end:
        raise ValueError(f"{RESOURCES} 的技能名必须先截断再标记")
    checked += 1
    description_end = descriptor.index('descriptor["descriptionTruncated"] = True')
    if descriptor.index('descriptor["description"] = description[:cls.MAX_SKILL_DESCRIPTION_CHARS]') > description_end:
        raise ValueError(f"{RESOURCES} 的技能描述必须先截断再标记")
    checked += 1
    if descriptor.count("Truncated") != 2:
        raise ValueError(f"{RESOURCES} 的技能投影必须只有两个截断标记")
    checked += 1
    return checked + _descriptor_behavior_checks()


def main() -> int:
    try:
        checked = check_skill_descriptor()
    except (ValueError, SyntaxError) as error:
        print(f"技能投影核对失败，{error}", file=sys.stderr)
        return 2
    print(f"技能投影一致：{checked} 项 frontmatter 与截断校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
