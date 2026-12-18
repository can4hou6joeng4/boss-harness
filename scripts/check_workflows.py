#!/usr/bin/env python3
"""核对 GitHub Actions 工作流的静态安全配置。"""

from __future__ import annotations

from dataclasses import dataclass
import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"
CHECKOUT = "actions/checkout@"
STEP = re.compile(r"^ {6}- ")
USES = re.compile(r"(?m)^\s*(?:-\s*)?uses:\s*(\S+)\s*$")
PERMISSIONS = re.compile(r"(?m)^( *)permissions:\s*(.*)$")
CHECK_SCRIPT = re.compile(r"scripts/(check_[A-Za-z0-9_]+\.py)")
ACTION_REF = re.compile(r"^actions/[A-Za-z0-9_-]+@v\d+$")
FORBIDDEN_TRIGGERS = ("pull_request_target", "workflow_run")
JOB = re.compile(r"(?m)^  ([A-Za-z0-9_-]+):\s*$")
TIMEOUT = re.compile(r"(?m)^    timeout-minutes:\s*([1-9]\d*)\s*$")
MATRIX_JOB = "python-matrix"
TOMLIB_IMPORT = re.compile(r"(?m)^(?:from tomllib import|import tomllib)\b")
AUDIT_COMMANDS = (
    "npm audit --audit-level=moderate --omit=dev",
    "npm audit --audit-level=critical",
)
DEPENDENCY_REVIEW_ALLOWED_LICENSES = (
    "0BSD",
    "Apache-2.0",
    "BlueOak-1.0.0",
    "BSD-3-Clause",
    "CC-BY-4.0",
    "ISC",
    "MIT",
    "MPL-2.0",
)
DEPENDENCY_REVIEW_WITH_INPUTS = frozenset({
    "allow-licenses",
    "fail-on-severity",
    "license-check",
    "vulnerability-check",
})
ACTION_REFERENCE_TEXT = "actions/dependency-review-action@"
YAML_HEX_ESCAPE = re.compile(
    r"\\(?:x([0-9A-Fa-f]{2})|u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8}))"
)


@dataclass(frozen=True)
class _YamlEntry:
    indent: int
    key_indent: int
    sequence: bool
    key: str | None
    value: str
    block: str | None


def _steps(text: str) -> list[str]:
    blocks: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        if STEP.match(line):
            if current:
                blocks.append("\n".join(current))
            current = [line]
        elif current:
            current.append(line)
    if current:
        blocks.append("\n".join(current))
    return blocks


def _strip_yaml_comment(line: str) -> str:
    quote: str | None = None
    escaped = False
    index = 0
    while index < len(line):
        char = line[index]
        if quote == '"':
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quote = None
        elif quote == "'":
            if char == "'":
                if index + 1 < len(line) and line[index + 1] == "'":
                    index += 1
                else:
                    quote = None
        elif char in {"'", '"'}:
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
        index += 1
    return line


_YAML_DOUBLE_ESCAPES = {
    "0": "\0",
    "a": "\a",
    "b": "\b",
    "t": "\t",
    "\t": "\t",
    "n": "\n",
    "v": "\v",
    "f": "\f",
    "r": "\r",
    "e": "\x1b",
    " ": " ",
    '"': '"',
    "/": "/",
    "\\": "\\",
    "N": "\x85",
    "_": "\xa0",
    "L": "\u2028",
    "P": "\u2029",
}


def _decode_double_quoted_yaml(value: str) -> str | None:
    chars: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char != "\\":
            chars.append(char)
            index += 1
            continue
        index += 1
        if index >= len(value):
            return None
        escape = value[index]
        if escape in _YAML_DOUBLE_ESCAPES:
            chars.append(_YAML_DOUBLE_ESCAPES[escape])
            index += 1
            continue
        if escape in {"x", "u", "U"}:
            width = {"x": 2, "u": 4, "U": 8}[escape]
            digits = value[index + 1:index + 1 + width]
            if len(digits) != width or any(
                    digit not in "0123456789abcdefABCDEF" for digit in digits):
                return None
            codepoint = int(digits, 16)
            if codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
                return None
            chars.append(chr(codepoint))
            index += 1 + width
            continue
        if escape == "\n":
            index += 1
            while index < len(value) and value[index] in " \t":
                index += 1
            continue
        return None
    return "".join(chars)


def _double_quoted_yaml_end(text: str) -> int | None:
    index = 0
    escaped = False
    opened = False
    while index < len(text):
        char = text[index]
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == '"':
            if not opened:
                opened = True
            else:
                return index + 1
        index += 1
    return None


def _is_double_quoted_yaml(text: str) -> bool:
    return (
        len(text) >= 2
        and text[0] == '"'
        and _double_quoted_yaml_end(text) == len(text)
    )


def _unquote_yaml(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    if _is_double_quoted_yaml(text):
        decoded = _decode_double_quoted_yaml(text[1:-1])
        if decoded is not None:
            return decoded
        return text[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return text


def _split_mapping_entry(
        content: str, *, flow: bool = False) -> tuple[str, str] | None:
    quote: str | None = None
    escaped = False
    depth = 0
    for index, char in enumerate(content):
        if quote == '"':
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quote = None
            continue
        if quote == "'":
            if char == "'":
                quote = None
            continue
        if char in {"'", '"'}:
            quote = char
            continue
        if char in "[{":
            depth += 1
            continue
        if char in "]}":
            depth = max(0, depth - 1)
            continue
        if char == ":" and depth == 0:
            after = content[index + 1:index + 2]
            if flow or not after or after.isspace():
                key_text = content[:index].strip()
                if not key_text:
                    return None
                return _unquote_yaml(key_text), content[index + 1:].strip()
    return None


def _is_block_scalar(value: str) -> bool:
    if not value or value[0] not in "|>":
        return False
    indicators = value[1:]
    if len(indicators) > 2:
        return False
    seen_digit = False
    seen_chomp = False
    for char in indicators:
        if char in "+-" and not seen_chomp:
            seen_chomp = True
        elif char in "123456789" and not seen_digit:
            seen_digit = True
        else:
            return False
    return True


def _normalize_block(lines: list[str], *, folded: bool) -> str:
    non_empty = [line for line in lines if line.strip()]
    if not non_empty:
        return ""
    margin = min(len(line) - len(line.lstrip(" ")) for line in non_empty)
    dedented = [line[margin:] if line.strip() else "" for line in lines]
    if folded:
        return " ".join(line.strip() for line in dedented if line.strip())
    return "\n".join(dedented).strip("\n")


def _next_yaml_line(
        lines: list[str], start: int) -> tuple[int, int, str] | None:
    for index in range(start, len(lines)):
        cleaned = _strip_yaml_comment(lines[index]).rstrip()
        if not cleaned:
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        return index, indent, cleaned[indent:]
    return None


def _is_explicit_yaml_indicator(content: str, indicator: str) -> bool:
    return content == indicator or (
        content.startswith(indicator) and content[1:2].isspace()
    )


def _parse_explicit_block_entry(
        lines: list[str],
        line_index: int,
        key_indent: int,
        key_text: str,
) -> tuple[str | None, str, int]:
    next_index = line_index + 1
    if key_text:
        key: str | None = _unquote_yaml(key_text)
    else:
        key_parts: list[str] = []
        while True:
            following = _next_yaml_line(lines, next_index)
            if following is None:
                next_index = len(lines)
                break
            following_index, following_indent, following_content = following
            if following_indent <= key_indent:
                next_index = following_index
                break
            key_parts.append(_unquote_yaml(following_content))
            next_index = following_index + 1
        key = " ".join(key_parts) if key_parts else None
    if key is None:
        return None, "", next_index
    following = _next_yaml_line(lines, next_index)
    if following is None:
        return key, "", len(lines)
    following_index, following_indent, following_content = following
    if (following_indent != key_indent
            or not _is_explicit_yaml_indicator(following_content, ":")):
        return key, "", next_index
    value = following_content[1:].strip()
    next_index = following_index + 1
    if value:
        return key, value, next_index
    value_line = _next_yaml_line(lines, next_index)
    if value_line is None:
        return key, "", len(lines)
    value_index, value_indent, value_content = value_line
    if value_indent <= key_indent:
        return key, "", next_index
    if (_is_explicit_yaml_indicator(value_content, "?")
            or value_content == "-"
            or value_content.startswith("- ")
            or _split_mapping_entry(value_content) is not None):
        return key, "", next_index
    return key, value_content, value_index + 1


def _read_block_scalar(
        lines: list[str], start: int, *, owner_indent: int, folded: bool
) -> tuple[str, int]:
    body: list[str] = []
    index = start
    while index < len(lines):
        raw = lines[index]
        if not raw.strip():
            body.append("")
            index += 1
            continue
        body_indent = len(raw) - len(raw.lstrip(" "))
        if body_indent <= owner_indent:
            break
        body.append(raw)
        index += 1
    return _normalize_block(body, folded=folded), index


def _read_plain_scalar(
        lines: list[str],
        start: int,
        *,
        first_line: str,
        owner_indent: int,
) -> tuple[str, int]:
    parts = [first_line.strip()]
    index = start
    while index < len(lines):
        raw = lines[index]
        cleaned = _strip_yaml_comment(raw).rstrip()
        if not cleaned:
            following = _next_yaml_line(lines, index + 1)
            if following is None:
                break
            following_index, following_indent, following_content = following
            if following_indent <= owner_indent:
                break
            if _split_mapping_entry(following_content) is not None:
                break
            parts.append("")
            index = following_index
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        if indent <= owner_indent:
            break
        content = cleaned[indent:]
        if _split_mapping_entry(content) is not None:
            break
        parts.append(content)
        index += 1
    text = " ".join(part.strip() for part in parts if part.strip())
    return text, index


def _yaml_entries(text: str) -> list[_YamlEntry]:
    lines = text.splitlines()
    entries: list[_YamlEntry] = []
    index = 0
    while index < len(lines):
        line = _next_yaml_line(lines, index)
        if line is None:
            break
        line_index, indent, content = line
        sequence = content == "-" or content.startswith("- ")
        if sequence:
            remainder = content[1:]
            padding = len(remainder) - len(remainder.lstrip(" "))
            key_indent = indent + 1 + padding
            mapping = remainder.strip()
        else:
            key_indent = indent
            mapping = content
        next_index = line_index + 1
        block = None
        if _is_explicit_yaml_indicator(mapping, "?"):
            key, value, next_index = _parse_explicit_block_entry(
                lines, line_index, key_indent, mapping[1:].strip()
            )
            if _is_block_scalar(value):
                block, next_index = _read_block_scalar(
                    lines,
                    next_index,
                    owner_indent=key_indent,
                    folded=value.startswith(">"),
                )
            entries.append(
                _YamlEntry(indent, key_indent, sequence, key, value, block)
            )
            index = next_index
            continue
        if sequence and mapping.startswith("{") and mapping.endswith("}"):
            flow_pairs = _parse_flow_mapping_pairs(mapping)
            if flow_pairs is not None:
                entries.append(
                    _YamlEntry(indent, key_indent, True, None, "", None)
                )
                entries.extend(
                    _YamlEntry(key_indent, key_indent, False, key, value, None)
                    for key, value in flow_pairs
                )
                index = next_index
                continue
        parsed = _split_mapping_entry(mapping) if mapping else None
        if parsed is None:
            key, value = None, mapping
        else:
            key, value = parsed
        if _is_block_scalar(value):
            owner_indent = indent if sequence and parsed is None else key_indent
            block, next_index = _read_block_scalar(
                lines,
                next_index,
                owner_indent=owner_indent,
                folded=value.startswith(">"),
            )
        elif (
                key is not None
                and value
                and value[0] not in "'\"{["
                and not _is_explicit_yaml_indicator(mapping, "?")
        ):
            value, next_index = _read_plain_scalar(
                lines,
                next_index,
                first_line=value,
                owner_indent=key_indent,
            )
        entries.append(_YamlEntry(indent, key_indent, sequence, key, value, block))
        index = next_index
    return entries


def _sequence_items(
        entries: list[_YamlEntry]
        ) -> list[tuple[list[_YamlEntry], tuple[str, ...]]]:
    items: list[tuple[list[_YamlEntry], tuple[str, ...]]] = []
    active: list[tuple[int, list[_YamlEntry]]] = []
    parents: list[tuple[int, str]] = []
    for entry in entries:
        if entry.sequence:
            while parents and parents[-1][0] > entry.indent:
                parents.pop()
            parent_path = tuple(key for _, key in parents)
        else:
            while parents and parents[-1][0] >= entry.indent:
                parents.pop()
            parent_path = ()
        while active and active[-1][0] >= entry.indent:
            active.pop()
        if entry.sequence:
            item = [entry]
            items.append((item, parent_path))
            active.append((entry.indent, item))
        else:
            if active:
                active[-1][1].append(entry)
            if entry.key is not None and entry.value == "" and entry.block is None:
                parents.append((entry.indent, entry.key))
    return items


def _split_flow_items(text: str) -> list[str] | None:
    parts: list[str] = []
    start = 0
    quote: str | None = None
    escaped = False
    stack: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if quote == '"':
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quote = None
        elif quote == "'":
            if char == "'":
                if index + 1 < len(text) and text[index + 1] == "'":
                    index += 1
                else:
                    quote = None
        elif char in {"'", '"'}:
            quote = char
        elif char in "[{":
            stack.append(char)
        elif char in "]}":
            expected = "{" if char == "}" else "["
            if not stack or stack.pop() != expected:
                return None
        elif char == "," and not stack:
            parts.append(text[start:index])
            start = index + 1
        index += 1
    if quote is not None or stack:
        return None
    parts.append(text[start:])
    return [part.strip() for part in parts if part.strip()]


def _parse_flow_mapping_pairs(
        value: str) -> list[tuple[str, str]] | None:
    value = value.strip()
    if not (value.startswith("{") and value.endswith("}")):
        return None
    inner = value[1:-1].strip()
    if not inner:
        return []
    parts = _split_flow_items(inner)
    if parts is None:
        return None
    pairs: list[tuple[str, str]] = []
    for part in parts:
        explicit = _is_explicit_yaml_indicator(part, "?")
        if explicit:
            part = part[1:].strip()
            if not part:
                return None
        parsed = _split_mapping_entry(part, flow=True)
        if parsed is None:
            if explicit:
                pairs.append((_unquote_yaml(part), ""))
                continue
            return None
        key, item_value = parsed
        pairs.append((key, _unquote_yaml(item_value)))
    return pairs


def _parse_flow_mapping(value: str) -> dict[str, list[str]] | None:
    pairs = _parse_flow_mapping_pairs(value)
    if pairs is None:
        return None
    mapping: dict[str, list[str]] = {}
    for key, item_value in pairs:
        mapping.setdefault(key, []).append(item_value)
    return mapping


def _dependency_review_policy_problems(
        mapping: dict[str, list[str]]) -> list[str]:
    problems: list[str] = []
    for key in sorted(mapping):
        if len(mapping[key]) > 1:
            problems.append(f"dependency-review 的 with.{key} 重复")
    unsupported = sorted(set(mapping) - DEPENDENCY_REVIEW_WITH_INPUTS)
    if unsupported:
        problems.append(
            "dependency-review 含未允许的 with 输入：" + "、".join(unsupported)
        )
    allow_values = mapping.get("allow-licenses")
    if not allow_values:
        problems.append("dependency-review 缺少 allow-licenses 许可证策略")
    else:
        tokens = [token.strip() for token in allow_values[0].split(",")]
        if any(not token or "\n" in token for token in tokens):
            problems.append(
                "dependency-review 的 allow-licenses 必须是逗号分隔的许可证标识"
            )
        else:
            allowed = set(tokens)
            expected = set(DEPENDENCY_REVIEW_ALLOWED_LICENSES)
            missing = [
                license_id for license_id in DEPENDENCY_REVIEW_ALLOWED_LICENSES
                if license_id not in allowed
            ]
            extra = sorted(allowed - expected)
            if missing:
                problems.append(
                    "dependency-review 的 allow-licenses 缺少：" + "、".join(missing)
                )
            if extra:
                problems.append(
                    "dependency-review 的 allow-licenses 含未批准许可证："
                    + "、".join(extra)
                )
            if len(tokens) != len(allowed):
                problems.append("dependency-review 的 allow-licenses 含重复许可证")
    severity = mapping.get("fail-on-severity")
    if not severity or _unquote_yaml(severity[0]).strip().lower() != "high":
        problems.append("dependency-review 必须保留 fail-on-severity: high")
    license_check = mapping.get("license-check")
    if license_check and _unquote_yaml(license_check[0]).strip().lower() != "true":
        problems.append("dependency-review 不得关闭 license-check")
    vulnerability_check = mapping.get("vulnerability-check")
    if (vulnerability_check
            and _unquote_yaml(vulnerability_check[0]).strip().lower() != "true"):
        problems.append("dependency-review 不得关闭 vulnerability-check")
    return problems


def _check_dependency_review_item(
        item: list[_YamlEntry], uses: _YamlEntry) -> list[str]:
    step_indent = uses.key_indent
    direct = [
        entry for entry in item
        if entry.key is not None and entry.key_indent == step_indent
    ]
    with_entries = [entry for entry in direct if entry.key == "with"]
    if not with_entries:
        return ["dependency-review 缺少 with 配置"]
    if len(with_entries) > 1:
        return ["dependency-review 的 with 配置重复"]
    with_entry = with_entries[0]
    if with_entry.block is not None:
        return ["dependency-review 的 with 必须是映射"]
    if with_entry.value:
        mapping = _parse_flow_mapping(with_entry.value)
        if mapping is None:
            return ["dependency-review 的 with 必须是映射"]
    else:
        mapping = {}
        children: list[_YamlEntry] = []
        for entry in item[item.index(with_entry) + 1:]:
            if entry.key_indent <= with_entry.key_indent:
                break
            children.append(entry)
        child_indent = min(
            (entry.key_indent for entry in children),
            default=None,
        )
        if child_indent is not None:
            for entry in children:
                if entry.key_indent != child_indent:
                    continue
                if entry.key is None:
                    return ["dependency-review 的 with 含无法解析的映射项"]
                value = (
                    entry.block if entry.block is not None
                    else _unquote_yaml(entry.value)
                )
                mapping.setdefault(entry.key, []).append(value)
    return _dependency_review_policy_problems(mapping)


def _step_direct_fields(item: list[_YamlEntry]) -> list[_YamlEntry]:
    if item[0].key is not None:
        direct_indent = item[0].key_indent
    else:
        direct_indent = next(
            (
                entry.key_indent for entry in item[1:]
                if not entry.sequence
            ),
            item[0].key_indent,
        )
    return [
        entry for entry in item
        if entry.key is not None and entry.key_indent == direct_indent
    ]


def _relaxed_yaml_scan(value: str) -> str:
    def replace(match: re.Match[str]) -> str:
        digits = next(
            group for group in match.groups() if group is not None
        )
        codepoint = int(digits, 16)
        if codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
            return match.group(0)
        return chr(codepoint)

    return YAML_HEX_ESCAPE.sub(replace, value)


def _action_reference_count(value: str) -> int:
    decoded = _unquote_yaml(value)
    candidates = (
        value,
        decoded,
        _relaxed_yaml_scan(value),
        _relaxed_yaml_scan(decoded),
    )
    return max(candidate.count(ACTION_REFERENCE_TEXT) for candidate in candidates)


def _yaml_reference_count(entries: list[_YamlEntry]) -> int:
    count = 0
    for entry in entries:
        if entry.key == "uses":
            count += _action_reference_count(entry.value)
            if entry.block is not None:
                count += _action_reference_count(entry.block)
            continue
        if (
                entry.sequence
                and entry.key is None
                and entry.value.lstrip().startswith(("{", "["))
        ):
            count += _action_reference_count(entry.value)
    return count


def _dependency_review_problems(workflows: list[str]) -> list[str]:
    problems: list[str] = []
    found = 0
    unparsed = 0
    for text in workflows:
        entries = _yaml_entries(text)
        parsed_references = 0
        for item, parent_path in _sequence_items(entries):
            if (len(parent_path) != 3 or parent_path[0] != "jobs"
                    or parent_path[2] != "steps"):
                continue
            direct = _step_direct_fields(item)
            for uses_entry in (entry for entry in direct
                               if entry.key == "uses"):
                action = _unquote_yaml(uses_entry.value)
                if not action.startswith("actions/dependency-review-action@"):
                    continue
                found += 1
                parsed_references += 1
                problems.extend(_check_dependency_review_item(item, uses_entry))
        references = _yaml_reference_count(entries)
        unparsed += max(0, references - parsed_references)
    if found == 0:
        problems.append("工作流缺少 actions/dependency-review-action 步骤")
    elif unparsed:
        problems.append(
            f"dependency-review 存在无法可靠解析的引用：{unparsed} 处"
        )
    return problems


def _dependency_review_self_check() -> int:
    allowed = ", ".join(DEPENDENCY_REVIEW_ALLOWED_LICENSES)
    valid_with = (
        f"          allow-licenses: {allowed}\n"
        "          fail-on-severity: high\n"
    )

    def workflow(with_block: str, *,
                 uses: str = "actions/dependency-review-action@v5") -> str:
        return (
            "jobs:\n"
            "  review:\n"
            "    steps:\n"
            "      - name: Review\n"
            f"        uses: {uses}\n"
            "        with:\n"
            + with_block
        )

    def problems(with_block: str) -> int:
        return len(_dependency_review_problems([workflow(with_block)]))

    checked = 0
    checked += _expect_value(problems(valid_with), 0, "依赖审查合法配置")
    quoted_with = (
        f'          allow-licenses: "{allowed}" # 已审查\n'
        "          fail-on-severity: high # 保留高危阻断\n"
    )
    checked += _expect_value(problems(quoted_with), 0, "依赖审查引号与行内注释")
    first, last = allowed.rsplit(", ", 1)
    folded_with = (
        "          allow-licenses: >-\n"
        f"            {first},\n"
        f"            {last}\n"
        "          fail-on-severity: high\n"
    )
    checked += _expect_value(problems(folded_with), 0, "依赖审查折叠标量")
    flow = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        "      - uses: actions/dependency-review-action@v5\n"
        f'        with: {{allow-licenses: "{allowed}", fail-on-severity: high}}\n'
    )
    checked += _expect_value(
        len(_dependency_review_problems([flow])), 0, "依赖审查 flow 映射"
    )
    flow_step = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        "      - {uses: actions/dependency-review-action@v5, "
        f'with: {{allow-licenses: "{allowed}", '
        "fail-on-severity: high}}\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([flow_step])), 0, "依赖审查 flow 步骤"
    )
    escaped_uses = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        '      - uses: "actions/dependency-review-action\\x40v5"\n'
        "        with:\n"
        + valid_with
    )
    checked += _expect_value(
        len(_dependency_review_problems([escaped_uses])),
        0,
        "依赖审查双引号转义 action 引用",
    )
    explicit_keys = (
        f'          ? allow-licenses\n          : "{allowed}"\n'
        "          ? fail-on-severity\n          : high\n"
        "          ? license-check\n          : true\n"
        "          ? vulnerability-check\n          : true\n"
    )
    explicit_key_step = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        "      - uses: actions/dependency-review-action@v5\n"
        "        with:\n"
        + explicit_keys
    )
    checked += _expect_value(
        len(_dependency_review_problems([explicit_key_step])),
        0,
        "依赖审查显式映射键",
    )
    explicit_checks = (
        f"          allow-licenses: {allowed}\n"
        "          fail-on-severity: high\n"
        "          license-check: true\n"
        "          vulnerability-check: true\n"
    )
    checked += _expect_value(
        problems(explicit_checks), 0, "依赖审查显式启用检查"
    )
    checked += _expect_value(
        problems("          fail-on-severity: high\n"),
        1,
        "依赖审查缺少 allow-licenses",
    )
    checked += _expect_value(
        problems(f"          allow-licenses: {allowed}\n"),
        1,
        "依赖审查缺少 fail-on-severity",
    )
    missing_with = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        "      - name: Review\n"
        "        uses: actions/dependency-review-action@v5\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([missing_with])),
        1,
        "依赖审查缺少 with",
    )
    checked += _expect_value(
        problems(
            f"          # allow-licenses: {allowed}\n"
            "          fail-on-severity: high\n"
        ),
        1,
        "依赖审查注释 allow-licenses",
    )
    checked += _expect_value(
        problems(
            f"          allow_licenses: {allowed}\n"
            "          fail-on-severity: high\n"
        ),
        2,
        "依赖审查下划线重命名",
    )
    checked += _expect_value(
        problems(
            f"          allowed-licenses: {allowed}\n"
            "          fail-on-severity: high\n"
        ),
        2,
        "依赖审查连字符重命名",
    )
    checked += _expect_value(
        problems(
            "          allow-licenses: MIT\n"
            "          fail-on-severity: high\n"
        ),
        1,
        "依赖审查允许集合不全",
    )
    checked += _expect_value(
        problems(
            f"          allow-licenses: {allowed}, GPL-3.0\n"
            "          fail-on-severity: high\n"
        ),
        1,
        "依赖审查未批准许可证",
    )
    checked += _expect_value(
        problems(
            f"          allow-licenses: {allowed}\n"
            "          fail-on-severity: moderate\n"
        ),
        1,
        "依赖审查漏洞阈值",
    )
    checked += _expect_value(
        problems(
            f"          allow-licenses: {allowed}\n"
            "          fail-on-severity: high\n"
            "          license-check: false\n"
        ),
        1,
        "依赖审查关闭许可证检查",
    )
    checked += _expect_value(
        problems(
            f"          allow-licenses: {allowed}\n"
            "          fail-on-severity: high\n"
            "          vulnerability-check: false\n"
        ),
        1,
        "依赖审查关闭漏洞检查",
    )
    checked += _expect_value(
        problems(
            f"          allow-licenses: {allowed}\n"
            "          fail-on-severity: high\n"
            "          ? license-check\n"
            "          : false\n"
        ),
        1,
        "依赖审查显式键关闭许可证检查",
    )
    checked += _expect_value(
        problems(
            f"          allow-licenses: {allowed}\n"
            "          fail-on-severity: high\n"
            "          ? vulnerability-check\n"
            "          : false\n"
        ),
        1,
        "依赖审查显式键关闭漏洞检查",
    )
    checked += _expect_value(
        problems(
            f"          allow-licenses: {allowed}\n"
            "          fail-on-severity: high\n"
            "          ? warn-only\n"
            "          : true\n"
        ),
        1,
        "依赖审查显式键绕过开关",
    )
    checked += _expect_value(
        problems(
            f"          allow-licenses: {allowed}\n"
            "          fail-on-severity: high\n"
            "          deny-licenses: GPL-3.0\n"
        ),
        1,
        "依赖审查互斥策略",
    )
    for label, option in (
        ("warn-only", "warn-only: true"),
        ("allow-dependencies-licenses",
         "allow-dependencies-licenses: pkg:npm/example"),
        ("allow-ghsas", "allow-ghsas: GHSA-0000-0000-0000"),
        ("config-file", "config-file: ./.github/dependency-review.yml"),
        ("fail-on-scopes", "fail-on-scopes: development"),
    ):
        checked += _expect_value(
            problems(
                f"          allow-licenses: {allowed}\n"
                "          fail-on-severity: high\n"
                f"          {option}\n"
            ),
            1,
            f"依赖审查拒绝 {label}",
        )
    flow_warn_only = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        "      - uses: actions/dependency-review-action@v5\n"
        f'        with: {{allow-licenses: "{allowed}", '
        "fail-on-severity: high, warn-only: true}\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([flow_warn_only])),
        1,
        "依赖审查 flow 映射绕过开关",
    )
    flow_step_warn_only = workflow(valid_with) + (
        "      - {uses: actions/dependency-review-action@v5, "
        f'with: {{allow-licenses: "{allowed}", '
        "fail-on-severity: high, warn-only: true}}\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([flow_step_warn_only])),
        1,
        "依赖审查 flow 步骤绕过开关",
    )
    unparsed_flow_reference = workflow(valid_with) + (
        "      - {uses: actions/dependency-review-action@v5, with: {\n"
        f'          allow-licenses: "{allowed}",\n'
        "          fail-on-severity: high,\n"
        "          warn-only: true\n"
        "        }}\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([unparsed_flow_reference])),
        1,
        "依赖审查未解析 flow 引用失败关闭",
    )
    misplaced_env = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        "      - name: Review\n"
        "        uses: actions/dependency-review-action@v5\n"
        "        env:\n"
        f"          allow-licenses: {allowed}\n"
        "        with:\n"
        "          fail-on-severity: high\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([misplaced_env])),
        1,
        "依赖审查 env 中的伪配置",
    )
    misplaced_run = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        "      - name: Review\n"
        "        uses: actions/dependency-review-action@v5\n"
        "        run: |\n"
        f"          allow-licenses: {allowed}\n"
        "        with:\n"
        "          fail-on-severity: high\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([misplaced_run])),
        1,
        "依赖审查块标量中的伪配置",
    )
    missing_step = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        "      - run: echo ok\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([missing_step])),
        1,
        "依赖审查缺少步骤",
    )
    decoy = (
        "jobs:\n"
        "  review:\n"
        "    env:\n"
        "      - uses: actions/dependency-review-action@v5\n"
        "        with:\n"
        f"          allow-licenses: {allowed}\n"
        "          fail-on-severity: high\n"
        "    steps:\n"
        "      - run: echo ok\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([decoy])),
        1,
        "依赖审查非步骤伪配置",
    )
    nested_decoy = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        "      - uses: actions/checkout@v7\n"
        "        with:\n"
        "          uses: actions/dependency-review-action@v5\n"
        "          with:\n"
        f'            allow-licenses: "{allowed}"\n'
        "            fail-on-severity: high\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([nested_decoy])),
        1,
        "依赖审查嵌套 uses 伪步骤",
    )
    second_missing = workflow(valid_with) + (
        "      - name: Second review\n"
        "        uses: actions/dependency-review-action@v5\n"
        "        with:\n"
        "          fail-on-severity: high\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([second_missing])),
        1,
        "依赖审查第二个步骤缺少策略",
    )
    return checked


def _check_workflow(path: Path) -> tuple[int, int]:
    name = path.relative_to(ROOT).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {name}") from None
    for trigger in FORBIDDEN_TRIGGERS:
        if trigger in text:
            raise ValueError(f"{name} 不得使用 {trigger} 触发器")
    jobs_heading = re.search(r"(?m)^jobs:\s*$", text)
    if jobs_heading is None:
        raise ValueError(f"{name} 缺少 jobs")
    jobs_text = text[jobs_heading.end():]
    jobs = list(JOB.finditer(jobs_text))
    if not jobs:
        raise ValueError(f"{name} 的 jobs 下没有作业")
    for index, job in enumerate(jobs):
        end = jobs[index + 1].start() if index + 1 < len(jobs) else len(jobs_text)
        if TIMEOUT.search(jobs_text[job.end():end]) is None:
            raise ValueError(f"{name} 的作业 {job.group(1)} 缺少正整数 timeout-minutes")
    permissions = re.search(r"(?m)^permissions:\s*\n((?: {2}\S.*(?:\n|$))+)", text)
    if permissions is None:
        raise ValueError(f"{name} 缺少顶层 permissions")
    block = permissions.group(1)
    if re.search(r"(?m)^ {2}contents:\s*read\s*$", block) is None:
        raise ValueError(f"{name} 的 permissions 缺少 contents: read")
    if re.search(r"(?m)^ {2}\S.*:\s*write\s*$", block):
        raise ValueError(f"{name} 的 permissions 含 write 权限")
    if any(match.group(1) for match in PERMISSIONS.finditer(text)):
        raise ValueError(f"{name} 只允许顶层 permissions，不得在 job 或 step 中声明")
    if (re.search(r"(?m)^concurrency:\s*$", text) is None
            or "cancel-in-progress: true" not in text):
        raise ValueError(f"{name} 的 concurrency 应启用 cancel-in-progress: true")
    checkouts = 0
    for step in _steps(text):
        if CHECKOUT not in step:
            continue
        checkouts += 1
        if "persist-credentials: false" not in step:
            raise ValueError(f"{name} 的 actions/checkout 缺少 persist-credentials: false")
    if checkouts == 0:
        raise ValueError(f"{name} 缺少 actions/checkout 步骤")
    actions = USES.findall(text)
    outside = sorted(action for action in actions if not action.startswith("actions/"))
    if outside:
        raise ValueError(f"{name} 使用了未登记的 action：" + "、".join(outside))
    mutable = sorted(action for action in actions if not ACTION_REF.match(action))
    if mutable:
        raise ValueError(f"{name} 的 action 必须固定到 v<主版本>：" + "、".join(mutable))
    return checkouts, len(actions)


def _matrix_problems(workflows: list[str], sources: dict[str, str]) -> list[str]:
    found: list[str] = []
    for text in workflows:
        heading = re.search(r"(?m)^jobs:\s*$", text)
        if heading is None:
            continue
        jobs_text = text[heading.end():]
        jobs = list(JOB.finditer(jobs_text))
        for index, job in enumerate(jobs):
            if job.group(1) != MATRIX_JOB:
                continue
            end = jobs[index + 1].start() if index + 1 < len(jobs) else len(jobs_text)
            for name in sorted(set(CHECK_SCRIPT.findall(jobs_text[job.end():end]))):
                source = sources.get(name)
                if source is None:
                    found.append(f"{MATRIX_JOB} 引用了不存在的检查脚本 {name}")
                elif TOMLIB_IMPORT.search(source):
                    found.append(f"{name} 在 Python 3.10 矩阵中运行但导入了 tomllib")
    return found


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"CI 工作流安全配置变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _matrix_self_check() -> int:
    workflow = (
        "jobs:\n"
        "  build:\n"
        "    steps:\n"
        "      - name: Verify versions\n"
        "        run: python scripts/check_versions.py\n"
        "  python-matrix:\n"
        "    steps:\n"
        "      - name: Verify demo\n"
        "        run: python scripts/check_demo.py\n"
    )
    sources = {"check_versions.py": "import tomllib\n", "check_demo.py": "print('ok')\n"}
    checked = 0
    checked += _expect_value(len(_matrix_problems([workflow], sources)), 0, "矩阵兼容")
    leaked = workflow.replace(
        "run: python scripts/check_demo.py",
        "run: python scripts/check_demo.py\n"
        "      - name: Verify versions\n"
        "        run: python scripts/check_versions.py",
    )
    checked += _expect_value(len(_matrix_problems([leaked], sources)), 1, "矩阵内 tomllib")
    ghost = workflow.replace("scripts/check_demo.py", "scripts/check_ghost.py")
    checked += _expect_value(len(_matrix_problems([ghost], sources)), 1, "矩阵内未知脚本")
    outside = workflow.replace("scripts/check_versions.py", "scripts/check_ghost.py")
    checked += _expect_value(len(_matrix_problems([outside], sources)), 0, "矩阵外未知脚本")
    return checked


def check_workflows() -> tuple[int, int, int, int]:
    paths = sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))
    if not paths:
        raise ValueError(".github/workflows 下没有工作流")
    checkouts = 0
    actions = 0
    for path in paths:
        count, total = _check_workflow(path)
        checkouts += count
        actions += total
    scripts = {path.name for path in (ROOT / "scripts").glob("check_*.py")}
    if not scripts:
        raise ValueError("scripts 下没有 check_*.py")
    referenced: set[str] = set()
    combined: list[str] = []
    for path in paths:
        text = path.read_text(encoding="utf-8")
        combined.append(text)
        referenced.update(CHECK_SCRIPT.findall(text))
    missing = sorted(scripts - referenced)
    unknown = sorted(referenced - scripts)
    if missing or unknown:
        raise ValueError(
            "CI 检查脚本覆盖不一致：未接入 " + ("、".join(missing) or "无")
            + "；引用不存在 " + ("、".join(unknown) or "无")
        )
    absent = [command for command in AUDIT_COMMANDS if command not in "\n".join(combined)]
    if absent:
        raise ValueError("工作流缺少依赖审计命令：" + "、".join(absent))
    licenses = _dependency_review_problems(combined)
    if licenses:
        raise ValueError("依赖审查许可证策略不一致：" + "；".join(licenses))
    sources: dict[str, str] = {}
    for name in sorted(scripts):
        try:
            sources[name] = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        except OSError:
            raise ValueError(f"无法读取 scripts/{name}") from None
    matrix = _matrix_problems(combined, sources)
    if matrix:
        raise ValueError("工作流矩阵兼容不一致：" + "；".join(matrix))
    _matrix_self_check()
    _dependency_review_self_check()
    return len(paths), checkouts, actions, len(scripts)


def main() -> int:
    try:
        workflows, checkouts, actions, scripts = check_workflows()
    except (OSError, ValueError) as error:
        print(f"CI 工作流安全配置核对失败，{error}", file=sys.stderr)
        return 2
    print(
        f"CI 工作流安全配置一致：{workflows} 个工作流、{checkouts} 个 checkout、"
        f"{actions} 个 action、{scripts} 个检查脚本全覆盖"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
