#!/usr/bin/env python3
"""核对技能 frontmatter 解析、来源投影与列表截断口径。

`SkillCatalog._fields` 只解析起始 `---` 与独立结束行之间的允许字段：
`name` / `description` 与 Agent Skills 可移植字段 `license` / `compatibility` /
`metadata` / `allowed-tools`；未知字段忽略。起始行允许 BOM 前缀并按 `strip()`
判定，结束线必须是整行 `---`（值中的三连字符不能提前结束），单行值去除包裹
引号，`description` 支持 `|` / `>` 块标量及 `-` / `+` 尾换行修饰，`metadata`
支持缩进映射与单行映射。`name` 含控制字符或双向文本控制符时回退目录名；
`_descriptor` 以 `fields.get` 提供缺省值（名称回退技能 id、描述为空串），
明确记录 `source`（工作区 / 用户级 / 内置），按用户级、内置顺序记录实际被
覆盖的低层来源，并为旧客户端保留 `user` / `builtin` 标记；可移植字段只作为
数据投影（`license` / `compatibility` / `metadata` / `allowedTools`），其中
`allowedTools` 不改变工具允许清单或逐次审批。名称与描述超过 200 / 500 字符时
截断并分别写 `nameTruncated` / `descriptionTruncated`，未超限不写标记。这里按
源码顺序固定这些边界，并直接调用 `_fields` 与 `_descriptor` 核对解析、可移植
字段往返、未知字段与非法名称行为。
"""

from __future__ import annotations

import ast
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = "harness/src/boss_harness/resources.py"
APPLICATION = "harness/src/boss_harness/application.py"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.resources import SkillCatalog  # noqa: E402

FIELDS_ORDER = (
    "def _fields(source: str) -> dict[str, Any]:",
    "fields: dict[str, Any] = {}",
    'lines = source.removeprefix("\ufeff").splitlines()',
    'if not lines or lines[0].strip() != "---":',
    "return fields",
    'closing = next((index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)',
    "if closing is None:",
    "return fields",
    "body = lines[1:closing]",
    "index = 0",
    "while index < len(body):",
    "match = _SKILL_FIELD_LINE.match(body[index])",
    "index += 1",
    "if match is None or match[1] not in _SKILL_FRONTMATTER_FIELDS:",
    "continue",
    "key, raw = match[1], match[2].strip()",
    'if key == "metadata":',
    "value, index = _skill_metadata_fields(body, index, raw)",
    "if value:",
    "fields[key] = value",
    "continue",
    "header = _SKILL_BLOCK_HEADER.match(raw)",
    "if header:",
    "raw, index = _skill_block_value(body, index, header)",
    "else:",
    "raw = _skill_strip_quotes(raw)",
    "if not raw:",
    "continue",
    'if key == "name" and _SKILL_NAME_FORBIDDEN.search(raw):',
    "continue",
    "fields[key] = raw",
    "return fields",
)
FIELDS_HELPER_ORDER = (
    "_SKILL_FRONTMATTER_FIELDS = frozenset({",
    '"name", "description", "license", "compatibility", "metadata", "allowed-tools",',
    "_SKILL_NAME_FORBIDDEN = re.compile(",
    r'r"[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")',
    r'_SKILL_FIELD_LINE = re.compile(r"^([a-z][a-z0-9-]*):[ \t]*(.*)$")',
    r'_SKILL_BLOCK_HEADER = re.compile(r"([|>])(?:([+-])([1-9])?|([1-9])([+-])?)?\Z")',
    "def _skill_strip_quotes(value: str) -> str:",
    'return value.strip().strip("\\"\'")',
)
BLOCK_ORDER = (
    "def _skill_block_value(lines: list[str], start: int,",
    "header: re.Match[str]) -> tuple[str, int]:",
    "style = header[1]",
    'chomp = header[2] or header[5] or ""',
    "explicit = header[3] or header[4]",
    "if not line[0].isspace():",
    "base = min(len(line) - len(line.lstrip(\" \\t\")) for line in content)",
    'core = "\\n".join(core_lines) if style == "|" else _skill_fold_lines(core_lines)',
    'if chomp == "-":',
    'if chomp == "+":',
    'return core + ("\\n" if core else ""), index',
)
METADATA_ORDER = (
    "def _skill_metadata_fields(lines: list[str], start: int,",
    "if raw.strip():",
    "return _skill_flow_mapping(raw.strip()), start",
    r'match = re.match(r"^[ \t]+([A-Za-z0-9_.-]+):[ \t]*(.*)$", line)',
    "value = _skill_strip_quotes(match[2])",
    "mapping[match[1]] = value",
)
DESCRIPTOR_ORDER = (
    "def _descriptor(cls, skill_id: str, fields: dict[str, Any], digest: str, byte_length: int,",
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
    "if not isinstance(name, str) or not name or _SKILL_NAME_FORBIDDEN.search(name):",
    "name = skill_id",
    "if not isinstance(description, str):",
    'description = ""',
    'descriptor: dict[str, Any] = {"id": skill_id, "name": name, "description": description,',
    '"digest": digest, "bytes": byte_length, "source": source}',
    "if ordered_overrides:",
    'descriptor["overrides"] = ordered_overrides',
    'if source == "user":',
    'descriptor["user"] = True',
    'elif source == "builtin":',
    'descriptor["builtin"] = True',
    'license_value = fields.get("license")',
    'descriptor["license"] = license_value',
    'compatibility_value = fields.get("compatibility")',
    'descriptor["compatibility"] = compatibility_value',
    'metadata = fields.get("metadata")',
    'descriptor["metadata"] = projected_metadata',
    'allowed_tools = fields.get("allowed-tools")',
    'descriptor["allowedTools"] = allowed_tools',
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


def _function(tree: ast.Module, source: str, name: str) -> str:
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            segment = ast.get_source_segment(source, node)
            if segment is not None:
                return segment
    raise ValueError(f"缺少函数 {name}")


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
         "builtin" in default, "license" in default, "compatibility" in default,
         "metadata" in default, "allowedTools" in default),
        ("workspace", False, False, False, False, False, False, False), "缺省工作区来源")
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
    portable = {
        "name": "可移植", "description": "多行\n说明\n", "license": "MIT",
        "compatibility": "boss-harness", "metadata": {"author": "示例", "version": "1"},
        "allowed-tools": "Read Grep",
    }
    projected = SkillCatalog._descriptor("skill-a", portable, digest, 12)
    checked += _expect_value(
        (projected.get("description"), projected.get("license"),
         projected.get("compatibility"), projected.get("metadata"),
         projected.get("allowedTools")),
        ("多行\n说明\n", "MIT", "boss-harness",
         {"author": "示例", "version": "1"}, "Read Grep"), "可移植字段投影")
    empty_portable = SkillCatalog._descriptor(
        "skill-a", {**fields, "license": "", "metadata": {"bad": ""},
                    "allowed-tools": 42}, digest, 12)
    checked += _expect_value(
        ("license" in empty_portable, "compatibility" in empty_portable,
         "metadata" in empty_portable, "allowedTools" in empty_portable),
        (False, False, False, False), "空或非字符串可移植字段不投影")
    bad_name = SkillCatalog._descriptor(
        "skill-a", {"name": "坏\u202e名", "description": "说明"}, digest, 12)
    checked += _expect_value(bad_name["name"], "skill-a", "非法名称回退 id")
    longest = SkillCatalog._descriptor("skill-a", {**fields, "description": "行\n" * 300}, digest, 1)
    checked += _expect_value(len(longest["description"]), 500, "多行描述截断到 500 字符")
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


def _fields_behavior_checks() -> int:
    checked = 0
    legacy = SkillCatalog._fields(
        '\ufeff---\r\nname: "引号名称"\r\ndescription: \'说明 --- 分隔\'\r\n---\r\n正文')
    checked += _expect_value(
        legacy, {"name": "引号名称", "description": "说明 --- 分隔"}, "旧单行 frontmatter")
    literal = SkillCatalog._fields(
        "---\nname: demo\ndescription: |\n  第一行\n  第二行\n\n  第四行\n"
        "license: MIT\ncompatibility: claude-code\nmetadata:\n  author: example\n"
        "  version: \"1.0\"\nallowed-tools: Read Grep\n---")
    checked += _expect_value(
        (literal["description"], literal["license"], literal["compatibility"],
         literal["metadata"], literal["allowed-tools"]),
        ("第一行\n第二行\n\n第四行\n", "MIT", "claude-code",
         {"author": "example", "version": "1.0"}, "Read Grep"), "多行描述与可移植字段")
    stripped = SkillCatalog._fields("---\ndescription: |-\n  a\n  b\n---")
    checked += _expect_value(stripped["description"], "a\nb", "块标量 strip 修饰")
    kept = SkillCatalog._fields("---\ndescription: |+\n  a\n\n---")
    checked += _expect_value(kept["description"], "a\n\n", "块标量 keep 修饰")
    folded = SkillCatalog._fields("---\ndescription: >-\n  first\n  second\n\n  third\n---")
    checked += _expect_value(folded["description"], "first second\nthird", "折叠块标量")
    folded_clip = SkillCatalog._fields("---\ndescription: >\n  a\n  b\n---")
    checked += _expect_value(folded_clip["description"], "a b\n", "折叠块标量 clip")
    explicit = SkillCatalog._fields("---\ndescription: |2\n    indented\n---")
    checked += _expect_value(explicit["description"], "  indented\n", "块标量显式缩进")
    flow = SkillCatalog._fields(
        "---\nmetadata: {author: alice, version: 2}\ndescription: >\n  a\n  b\n---")
    checked += _expect_value(
        (flow["metadata"], flow["description"]),
        ({"author": "alice", "version": "2"}, "a b\n"), "行内 metadata 与折叠描述")
    unknown = SkillCatalog._fields(
        "---\nname: ok\nunknown: |\n  name: 不应覆盖\ndescription: 说明\n"
        "extra:\n  description: 不应覆盖\n---")
    checked += _expect_value(
        unknown, {"name": "ok", "description": "说明"}, "未知字段忽略")
    for label, bad in (("C0 控制字符", "bad\x01name"), ("DEL 控制字符", "bad\x7fname"),
                       ("C1 控制字符", "bad\x9fname"), ("双向嵌入", "bad\u202ename"),
                       ("双向隔离", "bad\u2066name"), ("阿拉伯字母标记", "bad\u061cname")):
        invalid = SkillCatalog._fields(f"---\nname: {bad}\ndescription: 说明\n---")
        checked += _expect_value(
            ("name" in invalid, invalid.get("description")),
            (False, "说明"), f"非法名称被忽略（{label}）")
    valid_names = ("合法名称", "skill-name_1", "名称 with space")
    for name in valid_names:
        parsed = SkillCatalog._fields(f"---\nname: {name}\ndescription: 说明\n---")
        checked += _expect_value(parsed.get("name"), name, f"合法名称保留（{name}）")
    no_frontmatter = SkillCatalog._fields("name: x\ndescription: y\n---")
    checked += _expect_value(no_frontmatter, {}, "缺少分隔线不解析")
    missing_end = SkillCatalog._fields("---\nname: x\ndescription: y\n")
    checked += _expect_value(missing_end, {}, "缺少结束线不解析")
    return checked


def _catalog_roundtrip_checks() -> int:
    """在临时工作区核对含多行描述与可移植字段的技能往返一致。"""
    checked = 0
    content = (
        "---\nname: 往返技能\ndescription: >-\n  第一段\n  第二段\n"
        "license: MIT\ncompatibility: boss-harness\nmetadata:\n  author: 示例\n"
        "allowed-tools: Read Grep\n---\n\n正文保留原样。\n")
    with tempfile.TemporaryDirectory() as temporary:
        workspace = Path(temporary) / "workspace"
        workspace.mkdir()
        catalog = SkillCatalog(workspace)
        created = catalog.create("roundtrip", content)
        scanned = {item["id"]: item for item in catalog.list()}["roundtrip"]
        read = catalog.read("roundtrip")
        checked += _expect_value(created, scanned, "create 与扫描投影一致")
        checked += _expect_value(
            (scanned.get("name"), scanned.get("description"), scanned.get("license"),
             scanned.get("compatibility"), scanned.get("metadata"),
             scanned.get("allowedTools")),
            ("往返技能", "第一段 第二段", "MIT", "boss-harness",
             {"author": "示例"}, "Read Grep"), "扫描保留可移植字段与多行描述")
        checked += _expect_value(read.get("content"), content, "读取保留完整正文")
        checked += _expect_value(
            (read.get("description"), read.get("license"), read.get("metadata"),
             read.get("allowedTools")),
            ("第一段 第二段", "MIT", {"author": "示例"}, "Read Grep"),
            "读取往返一致")
        replaced_content = content.replace("第一段", "替换段").replace("MIT", "Apache-2.0")
        replaced = catalog.replace("roundtrip", replaced_content, created["digest"])
        checked += _expect_value(
            (replaced.get("description"), replaced.get("license"), replaced.get("metadata"),
             replaced.get("allowedTools")),
            ("替换段 第二段", "Apache-2.0", {"author": "示例"}, "Read Grep"),
            "替换保留多行描述与可移植字段")
    return checked


def check_skill_descriptor() -> int:
    source = _read(RESOURCES)
    tree = ast.parse(source)
    fields = _method(tree, source, "_fields")
    descriptor = _method(tree, source, "_descriptor")
    checked = _ordered(FIELDS_ORDER, fields, RESOURCES)
    checked += _ordered(FIELDS_HELPER_ORDER, source, RESOURCES)
    checked += _ordered(BLOCK_ORDER, _function(tree, source, "_skill_block_value"), RESOURCES)
    checked += _ordered(METADATA_ORDER, _function(tree, source, "_skill_metadata_fields"), RESOURCES)
    checked += _ordered(DESCRIPTOR_ORDER, descriptor, RESOURCES)
    # frontmatter：BOM、整行起始与结束、字段白名单、未知字段忽略、引号去除。
    if fields.count('source.removeprefix("\ufeff").splitlines()') != 1:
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
    if fields.count("match[1] not in _SKILL_FRONTMATTER_FIELDS") != 1:
        raise ValueError(f"{RESOURCES} 的 frontmatter 必须按白名单过滤字段")
    checked += 1
    if fields.count("raw = _skill_strip_quotes(raw)") != 1:
        raise ValueError(f"{RESOURCES} 的单行 frontmatter 值必须去除包裹引号")
    checked += 1
    if fields.count("header = _SKILL_BLOCK_HEADER.match(raw)") != 1:
        raise ValueError(f"{RESOURCES} 的 frontmatter 必须识别块标量头")
    checked += 1
    if fields.count('if key == "name" and _SKILL_NAME_FORBIDDEN.search(raw):') != 1:
        raise ValueError(f"{RESOURCES} 的 frontmatter 必须校验名称非法字符")
    checked += 1
    if fields.count('if key == "metadata":') != 1:
        raise ValueError(f"{RESOURCES} 的 frontmatter 必须解析 metadata 映射")
    checked += 1
    # 投影：缺省值、来源与覆盖关系、基础字段、可移植字段、两处截断与标记。
    if descriptor.count('fields.get("name", skill_id)') != 1:
        raise ValueError(f"{RESOURCES} 的技能名必须回退到 id")
    checked += 1
    if descriptor.count("if not isinstance(name, str) or not name or _SKILL_NAME_FORBIDDEN.search(name):") != 1:
        raise ValueError(f"{RESOURCES} 的投影必须拒绝含控制或双向字符的名称")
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
    portable_fields = {
        'fields.get("license")': 'descriptor["license"] = license_value',
        'fields.get("compatibility")': 'descriptor["compatibility"] = compatibility_value',
        'fields.get("metadata")': 'descriptor["metadata"] = projected_metadata',
        'fields.get("allowed-tools")': 'descriptor["allowedTools"] = allowed_tools',
    }
    for getter, writer in portable_fields.items():
        if descriptor.count(getter) != 1 or descriptor.count(writer) != 1:
            raise ValueError(f"{RESOURCES} 的可移植字段必须按白名单写入投影：{getter}")
        checked += 1
    if source.count('descriptor["allowedTools"] = allowed_tools') != 1:
        raise ValueError(f"{RESOURCES} 的 allowedTools 只能在描述投影中写入")
    checked += 1
    application = _read(APPLICATION)
    if "allowedTools" in application or "allowed-tools" in application:
        raise ValueError(f"{APPLICATION} 不得把 allowed-tools 接入工具允许清单或审批")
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
    return (checked + _descriptor_behavior_checks() + _fields_behavior_checks()
            + _catalog_roundtrip_checks())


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
