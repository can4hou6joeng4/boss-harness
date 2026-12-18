#!/usr/bin/env python3
"""核对 GitHub Actions 工作流的静态安全配置。"""

from __future__ import annotations

from dataclasses import dataclass
import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"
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
RELEASE_TOOLCHAIN_COMMANDS = (
    "python -m pip install --disable-pip-version-check --no-deps --requirement requirements-release.txt",
    "python -m pip check",
    "python -m build --no-isolation ./harness --outdir dist/python",
)
LEGACY_RELEASE_COMMANDS = (
    "python -m pip install build packaging",
    "python -m build ./harness --outdir dist/python",
)
ARTIFACT_VERIFY_STEP = "Verify distributions install and start"
ARTIFACT_VERIFY_COMMAND = (
    '"$venv/bin/pip" install --quiet --disable-pip-version-check "$artifact"'
)
BLOCK_HEADER = re.compile(
    r"^(?P<style>[|>])(?P<mods>(?:[1-9][+-]?|[+-][1-9]?)?)"
    r"(?:\s*#.*)?\s*$"
)
YAML_KEY = r"""(?:"[^"]+"|'[^']+'|[A-Za-z0-9_-]+)"""
JOB_HEADER = re.compile(rf"^  (?P<key>{YAML_KEY})\s*:\s*(?:#.*)?$")
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
REDIRECTION = re.compile(r"^\d*(?:&>>|&>|<<<|<<-|<<|>>|<>|>\||>&|<&|<|>)")
PYTHON_EXECUTABLE = re.compile(r"^python(?:\d+(?:\.\d+)*)?$")
PIP_EXECUTABLE = re.compile(r"^pip(?:\d+(?:\.\d+)*)?$")
SHELL_EXECUTABLES = frozenset({"sh", "bash", "dash", "zsh", "ksh"})
WRAPPER_EXECUTABLES = frozenset({
    "env", "command", "exec", "sudo", "nohup", "time", "timeout", "xargs",
    "nice", "setsid",
})
CONTROL_PREFIXES = frozenset({"if", "then", "elif", "else", "do", "while", "until", "!", "{"})
FORBIDDEN_EXECUTABLES = frozenset({
    "pipx", "uv", "uvx", "hatch", "hatchling", "pyproject-hooks",
    "pyproject_hooks", "pyproject-build", "build",
})
FORBIDDEN_PYTHON_MODULES = frozenset({
    "pip", "build", "hatch", "hatchling", "pyproject_hooks",
    "pyproject-hooks", "ensurepip",
})
MAX_NESTED_DEPTH = 8
ANSI_C_ESCAPES = {
    "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b",
    "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
    "\\": "\\", "'": "'", '"': '"', "?": "?",
}
ENV_S_ESCAPES = {
    "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
}


@dataclass(frozen=True)
class _WorkflowStep:
    job: str
    job_has_if: bool
    index: int
    name: str
    has_if: bool
    continue_on_error: str | None
    working_directory: str | None
    scripts: tuple[str, ...]
    commands: tuple[tuple[str, ...], ...]
    nested: tuple[str, ...]


@dataclass(frozen=True)
class _WorkflowJob:
    name: str
    has_if: bool
    defaults_working_directories: tuple[str, ...]
    steps: tuple[_WorkflowStep, ...]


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


def _strip_yaml_plain_comment(value: str) -> str:
    for index, character in enumerate(value):
        if character == "#" and (index == 0 or value[index - 1].isspace()):
            return value[:index].rstrip()
    return value.rstrip()


def _unquote_double(value: str) -> str:
    output: list[str] = []
    escapes = {
        "n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\",
        "/": "/", "0": "\0", " ": " ",
    }
    index = 1
    while index < len(value):
        character = value[index]
        if character == "\\" and index + 1 < len(value):
            following = value[index + 1]
            if following in escapes:
                output.append(escapes[following])
                index += 2
                continue
            if following in ("x", "u", "U"):
                width = {"x": 2, "u": 4, "U": 8}[following]
                digits = value[index + 2:index + 2 + width]
                if len(digits) == width and all(
                    digit in "0123456789abcdefABCDEF" for digit in digits
                ):
                    try:
                        output.append(chr(int(digits, 16)))
                    except ValueError:
                        output.append(digits)
                    index += 2 + width
                    continue
            output.append(following)
            index += 2
            continue
        if character == '"':
            return "".join(output)
        output.append(character)
        index += 1
    return "".join(output)


def _unquote_single(value: str) -> str:
    output: list[str] = []
    index = 1
    while index < len(value):
        character = value[index]
        if character == "'":
            if index + 1 < len(value) and value[index + 1] == "'":
                output.append("'")
                index += 2
                continue
            return "".join(output)
        output.append(character)
        index += 1
    return "".join(output)


def _unquote_key(value: str) -> str:
    if value.startswith('"'):
        return _unquote_double(value)
    if value.startswith("'"):
        return _unquote_single(value)
    return value


def _yaml_field(line: str, indent: int) -> tuple[str, str] | None:
    prefix = " " * indent
    match = re.match(
        rf"^{prefix}(?P<key>{YAML_KEY})\s*:(?:[ \t]+(?P<value>.*)|[ \t]*)$",
        line,
    )
    if match is None:
        return None
    return _unquote_key(match.group("key")), match.group("value") or ""


def _flow_working_directory(text: str) -> str | None:
    match = re.search(
        r"""(?<![A-Za-z0-9_-])"""
        r"""(?:"working-directory"|'working-directory'|working-directory)"""
        r"""\s*:\s*""",
        text,
    )
    if match is None:
        return None
    rest = text[match.end():]
    if rest.startswith("'"):
        end = 1
        while end < len(rest):
            if rest[end] == "'":
                if end + 1 < len(rest) and rest[end + 1] == "'":
                    end += 2
                    continue
                return _unquote_single(rest[:end + 1])
            end += 1
        return _unquote_single(rest)
    if rest.startswith('"'):
        end = 1
        while end < len(rest):
            if rest[end] == "\\":
                end += 2
                continue
            if rest[end] == '"':
                return _unquote_double(rest[:end + 1])
            end += 1
        return _unquote_double(rest)
    end = len(rest)
    for index, character in enumerate(rest):
        if character in ",}":
            end = index
            break
    return _strip_yaml_plain_comment(rest[:end]).strip()


def _defaults_working_directories(lines: list[str], base_indent: int) -> list[str]:
    found: list[str] = []
    index = 0
    while index < len(lines):
        field = _yaml_field(lines[index], base_indent)
        if field is None or field[0] != "defaults":
            index += 1
            continue
        raw = field[1].strip()
        index += 1
        if raw and not raw.startswith("#"):
            value = _flow_working_directory(raw)
            if value is not None and value not in ("", ".", "./"):
                found.append(value)
            continue
        while index < len(lines):
            line = lines[index]
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                indent = len(line) - len(line.lstrip(" "))
                if indent <= base_indent:
                    break
                nested = _yaml_field(line, indent)
                if nested is not None and nested[0] == "run":
                    value = _flow_working_directory(nested[1])
                    if value is not None and value not in ("", ".", "./"):
                        found.append(value)
                elif nested is not None and nested[0] == "working-directory":
                    value = _resolve_inline_scalar(nested[1], [])
                    if value not in ("", ".", "./"):
                        found.append(value)
            index += 1
    return found


def _resolve_inline_scalar(raw: str, continuation: list[str]) -> str:
    text = raw.strip()
    if text.startswith("'"):
        if continuation:
            text = text + " " + " ".join(item.strip() for item in continuation)
        return _unquote_single(text)
    if text.startswith('"'):
        joined = text
        for item in continuation:
            backslashes = len(joined) - len(joined.rstrip("\\"))
            if backslashes % 2 == 1:
                joined = joined[:-1] + item.strip()
            else:
                joined = joined + " " + item.strip()
        return _unquote_double(joined)
    parts = [_strip_yaml_plain_comment(text)]
    parts.extend(_strip_yaml_plain_comment(item.strip()) for item in continuation)
    return " ".join(part for part in parts if part)


def _block_header(raw: str) -> tuple[str, str, int | None] | None:
    match = BLOCK_HEADER.match(raw.strip())
    if match is None:
        return None
    style = match.group("style")
    modifiers = match.group("mods") or ""
    chomp = ""
    explicit: int | None = None
    for character in modifiers:
        if character in "+-":
            chomp = character
        elif character.isdigit():
            explicit = int(character)
    return style, chomp, explicit


def _resolve_block_scalar(
    style: str,
    chomp: str,
    explicit: int | None,
    content_lines: list[str],
    parent_indent: int = 8,
) -> str:
    non_blank = [line for line in content_lines if line.strip()]
    if not non_blank:
        return ""
    if explicit is not None:
        content_indent = parent_indent + explicit
    else:
        first = non_blank[0]
        content_indent = len(first) - len(first.lstrip(" "))
    stripped: list[str] = []
    for line in content_lines:
        if not line.strip():
            stripped.append("")
            continue
        leading = len(line) - len(line.lstrip(" "))
        if leading >= content_indent:
            stripped.append(line[content_indent:])
        else:
            stripped.append(line.lstrip(" "))
    if style == "|":
        text = "\n".join(stripped)
    else:
        pieces: list[str] = []
        pending_blank = 0
        previous_more_indented = False
        seen_content = False
        for line in stripped:
            if line == "":
                pending_blank += 1
                continue
            more_indented = line[0] in (" ", "\t")
            if seen_content:
                if pending_blank:
                    newlines = pending_blank + (
                        1 if previous_more_indented or more_indented else 0
                    )
                    pieces.append("\n" * newlines)
                elif previous_more_indented or more_indented:
                    pieces.append("\n")
                else:
                    pieces.append(" ")
            elif pending_blank:
                pieces.append("\n" * pending_blank)
            pieces.append(line)
            pending_blank = 0
            previous_more_indented = more_indented
            seen_content = True
        if pending_blank:
            pieces.append("\n" * pending_blank)
        text = "".join(pieces)
    if chomp == "-":
        return text.rstrip("\n")
    if chomp == "+":
        return text + "\n" if text else ""
    trimmed = text.rstrip("\n")
    return trimmed + "\n" if trimmed else ""


def _read_dollar_paren(script: str, paren_index: int) -> tuple[str, int]:
    depth = 1
    index = paren_index + 1
    quote: str | None = None
    while index < len(script):
        character = script[index]
        if quote == "'":
            if character == "'":
                quote = None
        elif quote == '"':
            if character == "\\" and index + 1 < len(script):
                index += 2
                continue
            if character == '"':
                quote = None
        else:
            if (character == "$" and index + 1 < len(script)
                    and script[index + 1] == "'"):
                _, index = _read_ansi_c_quote(script, index + 2)
                continue
            if character == "\\" and index + 1 < len(script):
                index += 2
                continue
            if character in ("'", '"'):
                quote = character
            elif character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
                if depth == 0:
                    return script[paren_index + 1:index], index + 1
        index += 1
    return script[paren_index + 1:], len(script)


def _read_backtick(script: str, index: int) -> tuple[str, int]:
    collected: list[str] = []
    while index < len(script):
        character = script[index]
        if character == "\\" and index + 1 < len(script):
            collected.append(script[index + 1])
            index += 2
            continue
        if character == "`":
            return "".join(collected), index + 1
        collected.append(character)
        index += 1
    return "".join(collected), len(script)


def _read_ansi_c_quote(script: str, index: int) -> tuple[str, int]:
    output: list[str] = []

    def finish_truncated(start: int) -> tuple[str, int]:
        cursor = start
        while cursor < len(script):
            if script[cursor] == "'":
                return "".join(output), cursor + 1
            if script[cursor] == "\\" and cursor + 1 < len(script):
                cursor += 2
                continue
            cursor += 1
        return "".join(output), len(script)

    while index < len(script):
        character = script[index]
        if character == "'":
            return "".join(output), index + 1
        if character != "\\" or index + 1 >= len(script):
            output.append(character)
            index += 1
            continue
        following = script[index + 1]
        if following in ANSI_C_ESCAPES:
            output.append(ANSI_C_ESCAPES[following])
            index += 2
            continue
        if following in "01234567":
            end = index + 2
            while (end < len(script) and end < index + 4
                    and script[end] in "01234567"):
                end += 1
            value = int(script[index + 1:end], 8) & 0xFF
            if value == 0:
                return finish_truncated(end)
            output.append(chr(value))
            index = end
            continue
        if following in ("x", "u", "U"):
            width = {"x": 2, "u": 4, "U": 8}[following]
            end = index + 2
            while (end < len(script) and end < index + 2 + width
                    and script[end] in "0123456789abcdefABCDEF"):
                end += 1
            if end > index + 2:
                value = int(script[index + 2:end], 16)
                if value == 0:
                    return finish_truncated(end)
                if (0 <= value <= 0x10FFFF
                        and not 0xD800 <= value <= 0xDFFF):
                    output.append(chr(value))
                else:
                    output.append(script[index:end])
                index = end
                continue
            output.append(following)
            index += 2
            continue
        if following == "c":
            if index + 2 < len(script):
                control = script[index + 2]
                if control == "?":
                    value = 0x7F
                else:
                    value = ord(control) & 0x1F
                if value == 0:
                    return finish_truncated(index + 3)
                output.append(chr(value))
                index += 3
                continue
            output.append("c")
            index += 2
            continue
        output.append(following)
        index += 2
    return "".join(output), len(script)


def _shell_parse(script: str) -> tuple[list[list[str]], list[str]]:
    """合并 shell 续行后拆分简单命令，并收集命令替换中的嵌套脚本。"""
    commands: list[list[str]] = []
    nested: list[str] = []
    tokens: list[str] = []
    word: list[str] = []
    has_word = False
    quote: str | None = None
    index = 0
    length = len(script)

    def flush_word() -> None:
        nonlocal word, has_word
        if has_word:
            tokens.append("".join(word))
            word = []
            has_word = False

    def flush_command() -> None:
        nonlocal tokens
        flush_word()
        if tokens:
            commands.append(tokens)
            tokens = []

    while index < length:
        character = script[index]
        if quote == "'":
            if character == "'":
                quote = None
            else:
                word.append(character)
            index += 1
            continue
        if quote == '"':
            if character == '"':
                quote = None
                index += 1
                continue
            if character == "\\" and index + 1 < length:
                following = script[index + 1]
                if following == "\n":
                    index += 2
                    continue
                if (following == "\r" and index + 2 < length
                        and script[index + 2] == "\n"):
                    index += 3
                    continue
                if following in ('"', "\\", "$", "`"):
                    word.append(following)
                    index += 2
                    continue
                word.append(character)
                index += 1
                continue
            if (character == "$" and index + 1 < length
                    and script[index + 1] == "("):
                content, index = _read_dollar_paren(script, index + 1)
                nested.append(content)
                continue
            if character == "`":
                content, index = _read_backtick(script, index + 1)
                nested.append(content)
                continue
            word.append(character)
            index += 1
            continue
        if character == "\\":
            if index + 1 < length:
                following = script[index + 1]
                if following == "\n":
                    index += 2
                    continue
                if (following == "\r" and index + 2 < length
                        and script[index + 2] == "\n"):
                    index += 3
                    continue
                word.append(following)
                has_word = True
                index += 2
                continue
            word.append(character)
            has_word = True
            index += 1
            continue
        if (character == "$" and index + 1 < length
                and script[index + 1] == "'"):
            value, index = _read_ansi_c_quote(script, index + 2)
            word.append(value)
            has_word = True
            continue
        if (character == "$" and index + 1 < length
                and script[index + 1] == '"'):
            quote = '"'
            has_word = True
            index += 2
            continue
        if character in ("'", '"'):
            quote = character
            has_word = True
            index += 1
            continue
        if character == "#" and not has_word:
            while index < length and script[index] not in "\r\n":
                index += 1
            continue
        if character in (" ", "\t", "\r"):
            flush_word()
            index += 1
            continue
        if character == "\n":
            flush_command()
            index += 1
            continue
        if character in (";", "|", "&"):
            previous = script[index - 1] if index > 0 else ""
            following = script[index + 1] if index + 1 < length else ""
            if character == "|" and previous == ">":
                word.append(character)
                has_word = True
                index += 1
                continue
            if character == "&" and (previous in "<>" or following in "<>"):
                word.append(character)
                has_word = True
                index += 1
                continue
            flush_command()
            if character in ("&", "|") and following == character:
                index += 2
            elif character == "|" and following == "&":
                index += 2
            else:
                index += 1
            continue
        if character == "(":
            if index > 0 and script[index - 1] == "$":
                content, index = _read_dollar_paren(script, index)
                nested.append(content)
                continue
            flush_command()
            index += 1
            continue
        if character == ")":
            flush_command()
            index += 1
            continue
        if character == "`":
            content, index = _read_backtick(script, index + 1)
            nested.append(content)
            has_word = True
            continue
        word.append(character)
        has_word = True
        index += 1
    flush_command()
    return commands, nested


def _has_shell_chaining(script: str) -> bool:
    quote: str | None = None
    has_word = False
    index = 0
    length = len(script)
    while index < length:
        character = script[index]
        if quote == "'":
            if character == "'":
                quote = None
            index += 1
            continue
        if quote == '"':
            if character == "\\" and index + 1 < length:
                index += 2
                continue
            if character == '"':
                quote = None
            elif character == "`":
                return True
            elif (character == "$" and index + 1 < length
                    and script[index + 1] == "("):
                return True
            index += 1
            continue
        if (character == "$" and index + 1 < length
                and script[index + 1] == "'"):
            _, index = _read_ansi_c_quote(script, index + 2)
            has_word = True
            continue
        if character == "\\" and index + 1 < length:
            has_word = True
            index += 2
            continue
        if character in ("'", '"'):
            quote = character
            has_word = True
            index += 1
            continue
        if character == "#" and not has_word:
            while index < length and script[index] not in "\r\n":
                index += 1
            continue
        if character in (" ", "\t", "\r", "\n"):
            has_word = False
            index += 1
            continue
        if character in ";&|()`":
            return True
        has_word = True
        index += 1
    return False


def _workflow_jobs(workflow: str) -> list[_WorkflowJob]:
    lines = workflow.splitlines()
    heading_index: int | None = None
    for index, line in enumerate(lines):
        field = _yaml_field(line, 0)
        if field is not None and field[0] == "jobs":
            heading_index = index
            break
    if heading_index is None:
        return []
    raw_jobs: list[tuple[str, list[str]]] = []
    current_name: str | None = None
    current_lines: list[str] = []
    for line in lines[heading_index + 1:]:
        if line and not line.startswith((" ", "#")):
            break
        match = JOB_HEADER.match(line)
        if match is not None:
            if current_name is not None:
                raw_jobs.append((current_name, current_lines))
            current_name = _unquote_key(match.group("key"))
            current_lines = []
            continue
        if current_name is not None:
            current_lines.append(line)
    if current_name is not None:
        raw_jobs.append((current_name, current_lines))
    jobs: list[_WorkflowJob] = []
    for name, job_lines in raw_jobs:
        has_if = any(
            (field := _yaml_field(line, 4)) is not None and field[0] == "if"
            for line in job_lines
        )
        defaults = tuple(_defaults_working_directories(job_lines, 4))
        jobs.append(
            _WorkflowJob(
                name,
                has_if,
                defaults,
                _parse_job_steps(name, has_if, job_lines),
            )
        )
    return jobs


def _parse_job_steps(
    job_name: str, job_has_if: bool, job_lines: list[str]
) -> tuple[_WorkflowStep, ...]:
    steps_start: int | None = None
    for index, line in enumerate(job_lines):
        field = _yaml_field(line, 4)
        if field is not None and field[0] == "steps":
            steps_start = index + 1
            break
    if steps_start is None:
        return ()
    item_indent: int | None = None
    region: list[str] = []
    for line in job_lines[steps_start:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            region.append(line)
            continue
        indent = len(line) - len(line.lstrip(" "))
        is_item = (
            indent >= 4
            and re.match(rf"^ {{{indent}}}-(?:\s|$)", line) is not None
        )
        if item_indent is None:
            if not is_item:
                return ()
            item_indent = indent
        if indent < item_indent or (indent == 4 and not is_item):
            break
        region.append(line)
    if item_indent is None:
        return ()
    item_pattern = re.compile(rf"^ {{{item_indent}}}-(?:\s(.*))?$")
    field_indent = item_indent + 2
    items: list[list[str]] = []
    current: list[str] | None = None
    for line in region:
        match = item_pattern.match(line)
        if match is not None:
            if current is not None:
                items.append(current)
            rest = (match.group(1) or "").lstrip()
            current = [(" " * field_indent + rest) if rest else ""]
        elif current is not None:
            current.append(line)
    if current is not None:
        items.append(current)
    return tuple(
        _parse_step(job_name, job_has_if, index, item_lines, field_indent)
        for index, item_lines in enumerate(items)
    )


def _parse_step(
    job_name: str,
    job_has_if: bool,
    index: int,
    lines: list[str],
    field_indent: int,
) -> _WorkflowStep:
    for candidate in lines:
        if candidate.strip() and not candidate.lstrip().startswith("#"):
            indent = len(candidate) - len(candidate.lstrip(" "))
            if indent > field_indent - 2:
                field_indent = indent
            break
    name = ""
    has_if = False
    continue_on_error: str | None = None
    working_directory: str | None = None
    scripts: list[str] = []
    commands: list[tuple[str, ...]] = []
    nested: list[str] = []
    line_index = 0
    while line_index < len(lines):
        field = _yaml_field(lines[line_index], field_indent)
        if field is None:
            line_index += 1
            continue
        key, raw = field
        if key == "run":
            header = _block_header(raw)
            if header is not None:
                style, chomp, explicit = header
                content_lines: list[str] = []
                line_index += 1
                while line_index < len(lines):
                    candidate = lines[line_index]
                    if candidate.strip():
                        indent = len(candidate) - len(candidate.lstrip(" "))
                        if indent <= field_indent:
                            break
                    content_lines.append(candidate)
                    line_index += 1
                script = _resolve_block_scalar(
                    style, chomp, explicit, content_lines,
                    parent_indent=field_indent,
                )
            else:
                continuation: list[str] = []
                line_index += 1
                while line_index < len(lines):
                    candidate = lines[line_index]
                    if not candidate.strip():
                        break
                    indent = len(candidate) - len(candidate.lstrip(" "))
                    if indent <= field_indent:
                        break
                    continuation.append(candidate)
                    line_index += 1
                script = _resolve_inline_scalar(raw, continuation)
            parsed_commands, parsed_nested = _shell_parse(script)
            scripts.append(script)
            commands.extend(tuple(command) for command in parsed_commands)
            nested.extend(parsed_nested)
            continue
        value = _resolve_inline_scalar(raw, [])
        if key == "name":
            name = value
        elif key == "if":
            has_if = True
        elif key == "continue-on-error":
            continue_on_error = value
        elif key == "working-directory":
            working_directory = value
        line_index += 1
    return _WorkflowStep(
        job=job_name,
        job_has_if=job_has_if,
        index=index,
        name=name,
        has_if=has_if,
        continue_on_error=continue_on_error,
        working_directory=working_directory,
        scripts=tuple(scripts),
        commands=tuple(commands),
        nested=tuple(nested),
    )


def _run_commands(workflow: str) -> list[str]:
    return [
        " ".join(command)
        for job in _workflow_jobs(workflow)
        for step in job.steps
        for command in step.commands
    ]


def _executable(word: str) -> str:
    name = word.rsplit("/", 1)[-1].lower()
    if name.endswith(".exe"):
        name = name[:-4]
    return name


def _strip_redirections(words: list[str]) -> list[str]:
    kept: list[str] = []
    index = 0
    while index < len(words):
        word = words[index]
        match = REDIRECTION.match(word)
        if match is not None:
            index += 1 if len(word) > match.end() else 2
            continue
        cut = len(word)
        for position, character in enumerate(word):
            if character in "<>":
                cut = position
                break
            if (character == "&" and position + 1 < len(word)
                    and word[position + 1] == ">"):
                cut = position
                break
        if cut == len(word):
            kept.append(word)
            index += 1
            continue
        if cut:
            kept.append(word[:cut])
        suffix = word[cut:]
        operator = REDIRECTION.match(suffix)
        if operator is not None and len(suffix) == operator.end():
            index += 2
        else:
            index += 1
    return kept


def _env_options(words: list[str]) -> tuple[int, list[str]]:
    index = 1
    split_strings: list[str] = []
    while index < len(words):
        word = words[index]
        if ENV_ASSIGNMENT.match(word):
            index += 1
            continue
        if word == "--":
            index += 1
            break
        if not word.startswith("-") or word == "-":
            break
        if word in ("-u", "--unset", "-C", "--chdir", "--argv0"):
            index += 2 if index + 1 < len(words) else 1
            continue
        if word in ("-S", "--split-string"):
            if index + 1 < len(words):
                split_strings.append(words[index + 1])
                index += 2
            else:
                index += 1
            continue
        if word.startswith("--split-string="):
            split_strings.append(word.split("=", 1)[1])
            index += 1
            continue
        if word.startswith(("--unset=", "--chdir=", "--argv0=", "--")):
            index += 1
            continue
        consumed_argument = False
        split_text: str | None = None
        cursor = 1
        while cursor < len(word):
            option = word[cursor]
            if option in ("u", "C"):
                consumed_argument = cursor + 1 == len(word)
                break
            if option == "S":
                if cursor + 1 < len(word):
                    split_text = word[cursor + 1:]
                elif index + 1 < len(words):
                    split_text = words[index + 1]
                    consumed_argument = True
                break
            cursor += 1
        if split_text is not None:
            split_strings.append(split_text)
        index += 2 if consumed_argument else 1
    return index, split_strings


def _env_split_words(value: str) -> list[str]:
    arguments: list[str] = []
    word: list[str] = []
    has_word = False
    single_quote = False
    double_quote = False
    index = 0
    length = len(value)

    def start_word() -> None:
        nonlocal word, has_word
        if not has_word:
            word = []
            has_word = True

    def finish_word() -> None:
        nonlocal word, has_word
        if has_word:
            arguments.append("".join(word))
            word = []
            has_word = False

    while index < length:
        character = value[index]
        if single_quote:
            if character == "'":
                single_quote = False
                index += 1
                continue
            if (character == "\\" and index + 1 < length
                    and value[index + 1] in ("\\", "'")):
                start_word()
                word.append(value[index + 1])
                index += 2
                continue
            start_word()
            word.append(character)
            index += 1
            continue
        if double_quote:
            if character == '"':
                double_quote = False
                index += 1
                continue
        else:
            if character == "'":
                single_quote = True
                start_word()
                index += 1
                continue
            if character == '"':
                double_quote = True
                start_word()
                index += 1
                continue
            if character in " \t\n\v\f\r":
                finish_word()
                index += 1
                continue
            if character == "#" and not has_word:
                break
        if character == "\\":
            if index + 1 >= length:
                break
            escaped = value[index + 1]
            if escaped in ENV_S_ESCAPES:
                if double_quote:
                    start_word()
                    word.append(ENV_S_ESCAPES[escaped])
                else:
                    finish_word()
                index += 2
                continue
            if escaped in (" ", "_"):
                if double_quote:
                    start_word()
                    word.append(" ")
                else:
                    finish_word()
                index += 2
                continue
            if escaped == "c":
                break
            start_word()
            word.append(escaped)
            index += 2
            continue
        start_word()
        word.append(character)
        index += 1
    finish_word()
    return arguments


def _strip_wrappers(tokens: list[str]) -> list[str]:
    words = _strip_redirections(list(tokens))
    while words:
        while words and ENV_ASSIGNMENT.match(words[0]):
            words.pop(0)
        if not words:
            break
        executable = _executable(words[0])
        if words[0] in CONTROL_PREFIXES or executable in CONTROL_PREFIXES:
            words.pop(0)
            continue
        if executable not in WRAPPER_EXECUTABLES:
            break
        if executable == "env":
            index, split_strings = _env_options(words)
            if split_strings:
                expanded: list[str] = []
                for split_string in split_strings:
                    expanded.extend(_env_split_words(split_string))
                words = ["env", *expanded, *words[index:]]
            else:
                words = words[index:]
            continue
        index = 1
        if executable == "command":
            while index < len(words) and words[index].startswith("-"):
                index += 1
        elif executable == "exec":
            while index < len(words) and words[index].startswith("-"):
                if words[index] == "-a" and index + 1 < len(words):
                    index += 2
                else:
                    index += 1
        elif executable in ("sudo", "nohup", "time"):
            while index < len(words) and words[index].startswith("-"):
                if (executable == "sudo" and words[index] in
                        ("-u", "-g", "-C", "-h", "-p", "-r", "-t", "-U")
                        and index + 1 < len(words)):
                    index += 2
                elif (executable == "time" and words[index] in ("-f", "-o")
                        and index + 1 < len(words)):
                    index += 2
                else:
                    index += 1
        elif executable == "timeout":
            while index < len(words) and words[index].startswith("-"):
                if (words[index] in ("-s", "--signal", "-k", "--kill-after")
                        and index + 1 < len(words)):
                    index += 2
                else:
                    index += 1
            if index < len(words):
                index += 1
        elif executable == "xargs":
            argument_options = (
                "-a", "--arg-file", "-d", "--delimiter", "-E", "--eof",
                "-I", "--replace", "-L", "--max-lines", "-n", "--max-args",
                "-P", "--max-procs", "-s", "--max-chars",
            )
            while index < len(words) and words[index].startswith("-"):
                if words[index] in argument_options and index + 1 < len(words):
                    index += 2
                else:
                    index += 1
        elif executable == "nice":
            while index < len(words) and words[index].startswith("-"):
                if (words[index] in ("-n", "--adjustment")
                        and index + 1 < len(words)):
                    index += 2
                else:
                    index += 1
        elif executable == "setsid":
            while index < len(words) and words[index].startswith("-"):
                index += 1
        words = words[index:]
    return words


def _python_module(arguments: list[str]) -> str | None:
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument in ("--", "-") or not argument.startswith("-"):
            return None
        if argument.startswith("--"):
            if (argument == "--check-hash-based-pycs"
                    and index + 1 < len(arguments)):
                index += 2
            else:
                index += 1
            continue
        flags = argument[1:]
        cursor = 0
        while cursor < len(flags):
            flag = flags[cursor]
            if flag == "m":
                remainder = flags[cursor + 1:]
                if remainder:
                    return remainder
                return arguments[index + 1] if index + 1 < len(arguments) else None
            if flag == "c":
                return None
            if flag in ("W", "X", "Q"):
                if cursor + 1 == len(flags):
                    index += 1
                break
            cursor += 1
        index += 1
    return None


def _shell_c_script(tokens: list[str]) -> str | None:
    words = _strip_wrappers(tokens)
    if not words:
        return None
    executable = _executable(words[0])
    arguments = words[1:]
    if executable == "eval":
        return " ".join(arguments) if arguments else None
    if executable not in SHELL_EXECUTABLES:
        return None
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == "--":
            break
        if argument.startswith("--"):
            if (argument in ("--rcfile", "--init-file")
                    and index + 1 < len(arguments)):
                index += 2
                continue
            index += 1
            continue
        if len(argument) > 1 and argument[0] in "-+":
            flags = argument[1:]
            if "c" in flags:
                return arguments[index + 1] if index + 1 < len(arguments) else None
            if flags.endswith(("o", "O")) and index + 1 < len(arguments):
                index += 2
                continue
            index += 1
            continue
        break
    return None


def _embedded_scripts(tokens: list[str]) -> list[str]:
    script = _shell_c_script(tokens)
    return [script] if script is not None else []


def _forbidden_command_reason(tokens: list[str]) -> str | None:
    words = _strip_wrappers(tokens)
    if not words:
        return None
    executable = _executable(words[0])
    arguments = words[1:]
    python_like = bool(
        PYTHON_EXECUTABLE.fullmatch(executable)
        or "python" in executable
        or executable.startswith("$")
    )
    if python_like:
        module = _python_module(arguments)
        if module is not None:
            root = module.lower().strip("\"'").split(".", 1)[0]
            if root in FORBIDDEN_PYTHON_MODULES:
                return f"未固定的 Python 模块调用 -m {module}"
        if any(_executable(argument) == "setup.py" for argument in arguments):
            return "未固定的 setup.py 构建路径"
    if PIP_EXECUTABLE.fullmatch(executable):
        return "未固定的 pip 调用"
    if executable in FORBIDDEN_EXECUTABLES:
        return f"未固定的发布构建工具 {executable}"
    return None


def _release_command_tokens() -> tuple[tuple[str, ...], ...]:
    return tuple(
        tuple(_shell_parse(command)[0][0]) for command in RELEASE_TOOLCHAIN_COMMANDS
    )


def _artifact_command_tokens() -> tuple[str, ...]:
    return tuple(_shell_parse(ARTIFACT_VERIFY_COMMAND)[0][0])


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


def _truthy_flag(value: str | None) -> bool:
    if value is None:
        return False
    text = value.strip()
    while len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        text = text[1:-1].strip()
    expression = re.fullmatch(r"\$\{\{\s*(.*?)\s*\}\}", text)
    if expression is not None:
        text = expression.group(1).strip()
    return text.lower() not in ("false", "0", "no", "off")


def _toolchain_requirements(
    workflow: str,
) -> tuple[list[str], set[tuple[str, int, int]]]:
    problems: list[str] = []
    allowed: set[tuple[str, int, int]] = set()
    jobs = _workflow_jobs(workflow)
    build_jobs = [job for job in jobs if job.name == "build"]
    if len(build_jobs) != 1:
        return ["缺少唯一的 build 作业"], allowed
    job = build_jobs[0]
    if job.has_if:
        problems.append("build 作业不得声明 if 条件")
    for value in _defaults_working_directories(workflow.splitlines(), 0):
        problems.append(f"顶层 defaults.run.working-directory 必须位于仓库根目录：{value}")
    for value in job.defaults_working_directories:
        problems.append(f"build 作业 defaults.run.working-directory 必须位于仓库根目录：{value}")
    expected = _release_command_tokens()
    flattened: list[tuple[int, int, tuple[str, ...]]] = []
    for step in job.steps:
        for command_index, command in enumerate(step.commands):
            flattened.append((step.index, command_index, command))
    positions: list[int] = []
    for command_text, tokens in zip(RELEASE_TOOLCHAIN_COMMANDS, expected):
        matches = [
            index for index, (_, _, candidate) in enumerate(flattened)
            if candidate == tokens
        ]
        if not matches:
            problems.append(f"缺少固定发布工具链命令：{command_text}")
        elif len(matches) > 1:
            problems.append(f"固定发布工具链命令出现多次：{command_text}")
        else:
            positions.append(matches[0])
    if len(positions) != len(RELEASE_TOOLCHAIN_COMMANDS):
        return problems, allowed
    if positions != [positions[0], positions[0] + 1, positions[0] + 2]:
        problems.append("固定发布工具链命令必须按 install → check → build 连续执行")
        return problems, allowed
    hit_entries = [flattened[position] for position in positions]
    hit_steps = sorted({step_index for step_index, _, _ in hit_entries})
    if any(
        following != current + 1
        for current, following in zip(hit_steps, hit_steps[1:])
    ):
        problems.append("固定发布工具链命令所在步骤必须连续")
    for step_index in hit_steps:
        step = job.steps[step_index]
        label = step.name or f"#{step.index + 1}"
        if step.has_if:
            problems.append(f"固定发布工具链步骤不得声明 if 条件：{label}")
        if _truthy_flag(step.continue_on_error):
            problems.append(f"固定发布工具链步骤不得启用 continue-on-error：{label}")
        if step.working_directory not in (None, "", ".", "./"):
            problems.append(f"固定发布工具链步骤不得设置 working-directory：{label}")
        if any(command not in expected for command in step.commands):
            problems.append(f"固定发布工具链步骤不得混入其他 shell 命令：{label}")
        if any(_has_shell_chaining(script) for script in step.scripts):
            problems.append(f"固定发布工具链步骤不得使用 shell 连接、管道或子 shell：{label}")
    allowed = {
        (job.name, step_index, command_index)
        for step_index, command_index, _ in hit_entries
    }
    return problems, allowed


def _direct_command_problems(
    tokens: list[str], allow_toolchain: bool, allow_artifact: bool
) -> list[str]:
    display = " ".join(tokens)
    if tuple(tokens) in _release_command_tokens():
        if allow_toolchain:
            return []
        return [f"固定发布工具链命令必须直接位于 build 作业的连续固定步骤中：{display}"]
    if tuple(tokens) == _artifact_command_tokens():
        if allow_artifact:
            return []
        return [
            f"分发安装验证固定命令只能位于 build 作业的 {ARTIFACT_VERIFY_STEP} 步骤：{display}"
        ]
    reason = _forbidden_command_reason(tokens)
    if reason is not None:
        return [f"{reason}：{display}"]
    return []


def _embedded_script_problems(script: str, depth: int) -> list[str]:
    if depth > MAX_NESTED_DEPTH:
        return []
    commands, nested = _shell_parse(script)
    problems: list[str] = []
    for tokens in commands:
        display = " ".join(tokens)
        if (tuple(tokens) in _release_command_tokens()
                or tuple(tokens) == _artifact_command_tokens()):
            problems.append(f"固定命令不得嵌入 shell 包装或命令替换：{display}")
            continue
        reason = _forbidden_command_reason(tokens)
        if reason is not None:
            problems.append(f"{reason}：{display}")
            continue
        for sub_script in _embedded_scripts(tokens):
            problems.extend(_embedded_script_problems(sub_script, depth + 1))
    for nested_script in nested:
        problems.extend(_embedded_script_problems(nested_script, depth + 1))
    return problems


def _unfixed_command_problems(
    workflow: str,
    allowed_toolchain: set[tuple[str, int, int]] | None = None,
) -> list[str]:
    allowed = allowed_toolchain or set()
    artifact_tokens = _artifact_command_tokens()
    problems: list[str] = []
    for job in _workflow_jobs(workflow):
        for step in job.steps:
            for command_index, tokens in enumerate(step.commands):
                allow_toolchain = (job.name, step.index, command_index) in allowed
                allow_artifact = (
                    job.name == "build"
                    and step.name == ARTIFACT_VERIFY_STEP
                    and tuple(tokens) == artifact_tokens
                )
                problems.extend(
                    _direct_command_problems(tokens, allow_toolchain, allow_artifact)
                )
                for sub_script in _embedded_scripts(list(tokens)):
                    problems.extend(_embedded_script_problems(sub_script, 1))
            for nested_script in step.nested:
                problems.extend(_embedded_script_problems(nested_script, 1))
    return list(dict.fromkeys(problems))


def _release_toolchain_problems(workflow: str) -> list[str]:
    problems, allowed = _toolchain_requirements(workflow)
    problems.extend(_unfixed_command_problems(workflow, allowed))
    return list(dict.fromkeys(problems))


def _release_toolchain_self_check() -> int:
    fixed = list(RELEASE_TOOLCHAIN_COMMANDS)

    def step(
        command: str,
        *,
        name: str = "",
        condition: str | None = None,
        continue_on_error: str | None = None,
        working_directory: str | None = None,
        indent: int = 6,
    ) -> str:
        item = " " * indent
        field = " " * (indent + 2)
        content = " " * (indent + 4)
        lines = [f"{item}- name: {name or 'Toolchain step'}"]
        if condition is not None:
            lines.append(f"{field}if: {condition}")
        if continue_on_error is not None:
            lines.append(f"{field}continue-on-error: {continue_on_error}")
        if working_directory is not None:
            lines.append(f"{field}working-directory: {working_directory}")
        if "\n" in command:
            lines.append(f"{field}run: |")
            lines.extend(f"{content}{line}" for line in command.splitlines())
        else:
            lines.append(f"{field}run: {command}")
        return "\n".join(lines) + "\n"

    def compose(
        *steps: str, job: str = "build", job_condition: str | None = None
    ) -> str:
        header = f"jobs:\n  {job}:\n"
        if job_condition is not None:
            header += f"    if: {job_condition}\n"
        return header + "    steps:\n" + "".join(steps)

    def expect_clean(workflow: str, label: str) -> int:
        problems = _release_toolchain_problems(workflow)
        if problems:
            raise ValueError(
                f"发布工具链自检未通过 {label}：" + "；".join(problems)
            )
        return 1

    def expect_rejected(workflow: str, label: str) -> int:
        if not _release_toolchain_problems(workflow):
            raise ValueError(f"发布工具链自检应拒绝 {label}")
        return 1

    checked = 0
    checked += expect_clean(
        compose(*[step(command) for command in fixed]), "固定发布工具链"
    )
    for command in fixed:
        reduced = [item for item in fixed if item != command]
        checked += expect_rejected(
            compose(*[step(item) for item in reduced]),
            f"缺少固定命令 {command}",
        )
    block = (
        "      - name: Block toolchain\n"
        "        run: |2- # pinned\n"
        + "".join(f"          {command}\n" for command in fixed)
    )
    checked += expect_clean(compose(block), "块标量固定命令")
    all_in_one = (
        "      - name: Block toolchain\n"
        "        run: |\n"
        "          # pinned toolchain\n"
        + "".join(f"          {command}  # fixed\n" for command in fixed)
    )
    checked += expect_clean(compose(all_in_one), "单块内固定命令")
    split_two = compose(
        step(fixed[0] + "\n" + fixed[1]),
        step(fixed[2]),
    )
    checked += expect_clean(split_two, "相邻步骤中的固定命令")
    continued_block = (
        "      - name: Continued toolchain\n"
        "        run: |\n"
        "          python -m pip \\\n"
        "            install --disable-pip-version-check --no-deps \\\n"
        "            --requirement requirements-release.txt\n"
        "          python -m pip check\n"
        "          python -m build --no-isolation ./harness \\\n"
        "            --outdir dist/python\n"
    )
    continued_workflow = compose(continued_block)
    checked += expect_clean(continued_workflow, "续行固定命令")
    if _run_commands(continued_workflow) != fixed:
        raise ValueError("发布工具链自检未合并 shell 续行")
    checked += 1
    folded_block = (
        "      - name: Folded toolchain\n"
        "        run: >-\n"
        "          python -m pip install --disable-pip-version-check --no-deps\n"
        "          --requirement requirements-release.txt\n\n"
        "          python -m pip check\n\n"
        "          python -m build --no-isolation ./harness --outdir dist/python\n"
    )
    checked += expect_clean(compose(folded_block), "折叠块标量固定命令")
    artifact_step = (
        f"      - name: {ARTIFACT_VERIFY_STEP}\n"
        "        run: |\n"
        "          for artifact in dist/python/*.whl dist/python/*.tar.gz; do\n"
        f"            {ARTIFACT_VERIFY_COMMAND}\n"
        "          done\n"
    )
    checked += expect_clean(
        compose(*[step(command) for command in fixed], artifact_step),
        "分发安装验证固定命令",
    )
    checked += expect_clean(
        compose(*[step(command) for command in fixed], step("git commit -m build")),
        "非 Python 命令的 -m 参数",
    )
    checked += expect_clean(
        compose(*[step(command) for command in fixed], step('echo "pip install build"')),
        "引号内文本不是命令",
    )
    quoted_fields = (
        '"jobs" :\n'
        '  "build" :\n'
        '    "steps" :\n'
        '      - "name" : "Quoted toolchain"\n'
        '        "continue-on-error" : false\n'
        '        "working-directory" : ./\n'
        '        "run" : |\n'
        + "".join(f"          {command}\n" for command in fixed)
    )
    checked += expect_clean(quoted_fields, "引号与空格 YAML 字段")
    allowed_defaults = (
        "defaults:\n  run:\n    working-directory: .\n"
        + compose(*[step(command) for command in fixed]).replace(
            "  build:\n",
            "  build:\n"
            "    defaults:\n"
            "      run:\n"
            "        working-directory: ./\n",
            1,
        )
    )
    checked += expect_clean(allowed_defaults, "仓库根目录 defaults")
    checked += expect_clean(
        'defaults: {"run": {"working-directory" : "./"}}\n'
        + compose(*[step(command) for command in fixed]),
        "flow 形式仓库根目录 defaults",
    )
    checked += expect_clean(
        compose(*[step(command, indent=4) for command in fixed]),
        "4 空格步骤缩进",
    )
    checked += expect_clean(
        compose(*[step(command, indent=8) for command in fixed]),
        "8 空格步骤缩进",
    )
    bare_dash = compose(*[
        f"      -\n        run: {command}\n" for command in fixed
    ])
    checked += expect_clean(bare_dash, "裸连字符步骤")
    checked += expect_clean(
        compose(*[step(command) for command in fixed], step("echo $'a;b'")),
        "ANSI-C 引号中的分号不是 shell 连接",
    )
    checked += expect_clean(
        compose(*[step(command) for command in fixed], step(">/dev/null echo safe")),
        "普通命令前的重定向",
    )
    checked += expect_clean(
        compose(
            *[step(command) for command in fixed],
            step("env -S 'echo \"pip install build\"'"),
        ),
        "env -S 引号参数不是命令",
    )
    checked += expect_clean(
        compose(*[step(command) for command in fixed], step("python3 2>/dev/null -m pytest")),
        "python 参数间的重定向不产生误报",
    )
    checked += expect_clean(
        compose(*[step(command) for command in fixed], step("env 2>/dev/null -S 'echo hi'")),
        "env 参数间的重定向不产生误报",
    )

    cleanup_continued = (
        "jobs:\n  build:\n    steps:\n      - run: |\n"
        "          python -m pip \\\n"
        "            install build packaging\n"
    )
    if _run_commands(cleanup_continued) != ["python -m pip install build packaging"]:
        raise ValueError("发布工具链自检未合并块标量 shell 续行")
    checked += 1
    folded_hidden = (
        "jobs:\n  build:\n    steps:\n      - run: >-\n"
        "          python -m pip\n"
        "          install build packaging\n"
    )
    if _run_commands(folded_hidden) != ["python -m pip install build packaging"]:
        raise ValueError("发布工具链自检未合并折叠块标量")
    checked += 1
    literal_commands = (
        "jobs:\n  build:\n    steps:\n      - run: |\n"
        "          # comment\n"
        "          echo one\n"
        "          echo two\n"
    )
    if _run_commands(literal_commands) != ["echo one", "echo two"]:
        raise ValueError("发布工具链自检未正确拆分块标量命令")
    checked += 1
    literal_keep = compose(
        *[step(command) for command in fixed],
        "      - run: |+\n"
        "          echo one\n"
        "\n",
    )
    kept_steps = _workflow_jobs(literal_keep)[0].steps
    if kept_steps[-1].scripts != ("echo one\n\n",):
        raise ValueError("发布工具链自检未保留 |+ 末尾空行")
    checked += expect_clean(literal_keep, "字面块 + chomping")
    checked += 1

    legacy_variants = [
        "pip install ./harness",
        "pip install hatchling",
        "pip install pyproject-hooks",
        "python -m hatchling build",
        "hatchling build",
        "uv build ./harness",
        "uv pip install build",
        "pipx install build",
        "pyproject-build ./harness",
        "python setup.py bdist_wheel",
        "python -m ensurepip",
        "python -m pip install --no-deps --requirement requirements-release.txt",
        "python -m pip wheel ./harness",
        "python3 -m pip install build packaging",
        "python3 -m build ./harness --outdir dist/python",
        "python -m build --outdir ../dist/python",
        "env FOO=1 pip install build",
        "env -S 'pip install ./harness'",
        "env -S \"pip install ./harness\"",
        "env -S'pip install ./harness'",
        "env --split-string 'pip install ./harness'",
        "env -iS 'pip install ./harness'",
        "env -vS 'pip install ./harness'",
        "env -iS'pip install ./harness'",
        "env -S '-i pip install ./harness'",
        "env -S $'pip\\tinstall\\t./harness'",
        "env -S 'pip\\_install\\_./harness'",
        "env -S 'python\\t-m\\tpip install ./harness'",
        "env -S 'pip install ./harness\\c ignored'",
        "env $'p\\x69p' install ./harness",
        "command env -S 'pip install ./harness'",
        "timeout 30 env -S 'pip install ./harness'",
        "sudo env -S 'pip install ./harness'",
        "nice -n 5 env -S 'pip install ./harness'",
        ">/dev/null pip install ./harness",
        "2>/dev/null python -m pip install ./harness",
        "python3 2>/dev/null -m pip install ./harness",
        "python -m pip>/dev/null install ./harness",
        "pip3>/dev/null install ./harness",
        "uv>/dev/null build ./harness",
        "env 2>/dev/null -S 'pip install ./harness'",
        "sudo 2>/dev/null -u root pip install ./harness",
        "bash 2>/dev/null -c 'pip install ./harness'",
        "python setup.py>/dev/null bdist_wheel",
        "< /dev/null pip install ./harness",
        ">|out pip install ./harness",
        "exec 3>&1 pip install ./harness",
        "FOO+=1 pip install ./harness",
        "$'p\\x69p' install ./harness",
        "$'p\\151p' install ./harness",
        "$'pip\\0junk' install ./harness",
        "python -m $'pip\\x00junk' install ./harness",
        "command pip install build",
        "timeout 30 pip install ./harness",
        "xargs -I {} pip install {}",
        "if true; then pip install ./harness; fi",
        "{ pip install ./harness; }",
        "! pip install ./harness",
        "bash -c 'python -m pip install build packaging'",
        "bash --noprofile -c 'pip install ./harness'",
        "bash -O extglob -c 'pip install ./harness'",
        "bash +O extglob -c 'pip install ./harness'",
        'sh -c "uv build ./harness"',
        "python -um pip install ./harness",
        "python -Im pip install ./harness",
        "python --check-hash-based-pycs always -m pip install ./harness",
        'eval "pip install ./harness"',
        'echo "$(python -m pip install build packaging)"',
    ]
    for command in list(LEGACY_RELEASE_COMMANDS) + legacy_variants:
        checked += expect_rejected(
            compose(*[step(item) for item in fixed], step(command)),
            f"未固定命令 {command}",
        )
    hidden_continued = compose(
        *[step(item) for item in fixed],
        "      - name: Continued hidden\n"
        "        run: |\n"
        "          python -m pip \\\n"
        "            install build packaging\n",
    )
    checked += expect_rejected(hidden_continued, "块标量续行隐藏未固定命令")
    hidden_folded = compose(
        *[step(item) for item in fixed],
        "      - name: Folded hidden\n"
        "        run: >-\n"
        "          python -m pip\n"
        "          install build packaging\n",
    )
    checked += expect_rejected(hidden_folded, "折叠块标量隐藏未固定命令")
    for header in ("|#hidden", ">-#hidden"):
        hidden_header = compose(
            *[step(item) for item in fixed],
            f"      - run: {header}\n"
            "          pip install ./harness\n",
        )
        checked += expect_rejected(hidden_header, f"无空格块头注释 {header}")
    artifact_bypass = compose(
        *[step(item) for item in fixed],
        f"      - name: {ARTIFACT_VERIFY_STEP}\n"
        "        run: pip install ./harness\n",
    )
    checked += expect_rejected(artifact_bypass, "分发验证步骤中的未固定安装")
    wrong_artifact_step = compose(
        *[step(item) for item in fixed],
        "      - name: Other verification\n"
        f"        run: {ARTIFACT_VERIFY_COMMAND}\n",
    )
    checked += expect_rejected(wrong_artifact_step, "错误步骤中的分发验证固定命令")

    comments = "".join(f"      # {command}\n" for command in fixed)
    commented = (
        "jobs:\n  build:\n    steps:\n"
        + comments
        + "".join(f"      - run: {command}\n" for command in legacy_variants)
    )
    checked += expect_rejected(commented, "YAML 注释冒充固定命令")
    block_comments = compose(
        "      - name: Commented toolchain\n"
        "        run: |\n"
        + "".join(f"          # {command}\n" for command in fixed)
    )
    checked += expect_rejected(block_comments, "块内注释冒充固定命令")
    hidden = compose(
        *[step(item) for item in fixed],
        "      - run: |2- # hidden\n"
        "          python -m build --outdir ../dist/python\n",
    )
    checked += expect_rejected(hidden, "块标量隐藏旧命令")
    quoted_other_job = (
        compose(*[step(item) for item in fixed])
        + '  other:\n    "steps" :\n'
        '      - "run" : pip install ./harness\n'
    )
    checked += expect_rejected(quoted_other_job, "引号 steps 中的未固定命令")
    checked += expect_rejected(
        compose(
            step(fixed[0]),
            f'      - "if" : false\n        run: {fixed[1]}\n',
            step(fixed[2]),
        ),
        "引号 if 键",
    )
    checked += expect_rejected(
        compose(
            step(fixed[0]),
            f"      - if : false\n        run: {fixed[1]}\n",
            step(fixed[2]),
        ),
        "if 键冒号前空格",
    )
    checked += expect_rejected(
        compose(
            step(fixed[0]),
            f'      - "working-directory" : dist/python\n        run: {fixed[1]}\n',
            step(fixed[2]),
        ),
        "引号 working-directory 键",
    )
    checked += expect_rejected(
        compose(
            *[step(item) for item in fixed],
            '      - "run" : pip install ./harness\n',
        ),
        "引号 run 键隐藏命令",
    )
    quoted_job_if = compose(*[step(item) for item in fixed]).replace(
        "  build:\n", '  build:\n    "if" : false\n', 1
    )
    checked += expect_rejected(quoted_job_if, "build 作业引号 if")
    top_defaults = (
        'defaults:\n  "run":\n    "working-directory" : tools\n'
        + compose(*[step(item) for item in fixed])
    )
    checked += expect_rejected(top_defaults, "顶层 defaults 工作目录")
    top_flow_defaults = (
        'defaults: {"run": {"working-directory" : "tools"}}\n'
        + compose(*[step(item) for item in fixed])
    )
    checked += expect_rejected(top_flow_defaults, "顶层 flow defaults 工作目录")
    top_flow_quoted_defaults = (
        'defaults: {"run": {"working-directory" : "./,tools"}}\n'
        + compose(*[step(item) for item in fixed])
    )
    checked += expect_rejected(
        top_flow_quoted_defaults, "顶层 flow defaults 引号工作目录"
    )
    job_defaults = compose(*[step(item) for item in fixed]).replace(
        "  build:\n",
        '  build:\n    "defaults" :\n      "run" :\n'
        '        "working-directory" : tools\n',
        1,
    )
    checked += expect_rejected(job_defaults, "build 作业 defaults 工作目录")
    moved = compose(*[step(item) for item in fixed], job="other")
    checked += expect_rejected(moved, "固定命令离开 build 作业")
    duplicate_other_job = (
        compose(*[step(item) for item in fixed])
        + f"  other:\n    steps:\n      - run: {fixed[0]}\n"
    )
    checked += expect_rejected(duplicate_other_job, "其他作业重复固定命令")
    reordered = compose(step(fixed[1]), step(fixed[0]), step(fixed[2]))
    checked += expect_rejected(reordered, "固定命令乱序")
    interrupted = compose(
        step(fixed[0]),
        step(fixed[1]),
        step("echo between"),
        step(fixed[2]),
    )
    checked += expect_rejected(interrupted, "固定命令之间插入其他步骤")
    uses_between = compose(
        step(fixed[0]),
        step(fixed[1]),
        "      - uses: actions/setup-python@v7\n",
        step(fixed[2]),
    )
    checked += expect_rejected(uses_between, "固定步骤之间插入 uses 步骤")
    extra_command = compose(
        step("cd /tmp\n" + fixed[0]),
        step(fixed[1]),
        step(fixed[2]),
    )
    checked += expect_rejected(extra_command, "固定步骤混入额外命令")
    duplicated = compose(
        step(fixed[0]), step(fixed[0]), step(fixed[1]), step(fixed[2])
    )
    checked += expect_rejected(duplicated, "固定命令重复")
    wrapped = compose(step("bash -c '" + "; ".join(fixed) + "'"))
    checked += expect_rejected(wrapped, "shell 包装固定命令")
    chained = compose(step(" || ".join(fixed)))
    checked += expect_rejected(chained, "固定命令使用 || 连接")
    chained_and = compose(step(" && ".join(fixed)))
    checked += expect_rejected(chained_and, "固定命令使用 && 连接")
    for command in fixed:
        checked += expect_rejected(
            compose(
                step(fixed[0], condition="false") if command == fixed[0] else step(fixed[0]),
                step(fixed[1], condition="false") if command == fixed[1] else step(fixed[1]),
                step(fixed[2], condition="false") if command == fixed[2] else step(fixed[2]),
            ),
            f"固定步骤 if: false ({command})",
        )
    for condition in ("${{ false }}", "'false'", "github.ref == 'refs/heads/main'"):
        checked += expect_rejected(
            compose(
                step(fixed[0]),
                step(fixed[1], condition=condition),
                step(fixed[2]),
            ),
            f"固定步骤条件 {condition}",
        )
    checked += expect_rejected(
        compose(*[step(item) for item in fixed], job_condition="false"),
        "build 作业 if: false",
    )
    checked += expect_rejected(
        compose(
            step(fixed[0]),
            step(fixed[1], continue_on_error="true"),
            step(fixed[2]),
        ),
        "固定步骤 continue-on-error: true",
    )
    checked += expect_rejected(
        compose(
            step(fixed[0]),
            step(fixed[1]),
            step(fixed[2], working_directory="dist/python"),
        ),
        "固定步骤 working-directory",
    )
    return checked


def check_workflows() -> tuple[int, int, int, int, int, int]:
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
    workflow_texts: list[tuple[Path, str]] = []
    for path in paths:
        text = path.read_text(encoding="utf-8")
        combined.append(text)
        workflow_texts.append((path, text))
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
    sources: dict[str, str] = {}
    for name in sorted(scripts):
        try:
            sources[name] = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        except OSError:
            raise ValueError(f"无法读取 scripts/{name}") from None
    matrix = _matrix_problems(combined, sources)
    if matrix:
        raise ValueError("工作流矩阵兼容不一致：" + "；".join(matrix))
    if not any(path.name == "build.yml" for path in paths):
        raise ValueError("缺少 .github/workflows/build.yml")
    for path, text in workflow_texts:
        if path.name == "build.yml":
            problems = _release_toolchain_problems(text)
        else:
            problems = _unfixed_command_problems(text)
        if problems:
            relative = path.relative_to(ROOT).as_posix()
            raise ValueError(f"{relative} 发布工具链边界不一致：" + "；".join(problems))
    matrix_checks = _matrix_self_check()
    release_checks = _release_toolchain_self_check()
    try:
        reference = (ROOT / TECHNICAL_REFERENCE).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {TECHNICAL_REFERENCE}") from None
    marker = f"矩阵 {matrix_checks} 项、发布工具链 {release_checks} 项"
    if marker not in reference:
        raise ValueError(f"{TECHNICAL_REFERENCE} 缺少工作流自检计数：{marker}")
    return len(paths), checkouts, actions, len(scripts), matrix_checks, release_checks


def main() -> int:
    try:
        workflows, checkouts, actions, scripts, matrix_checks, release_checks = (
            check_workflows()
        )
    except (OSError, ValueError) as error:
        print(f"CI 工作流安全配置核对失败，{error}", file=sys.stderr)
        return 2
    print(
        f"CI 工作流安全配置一致：{workflows} 个工作流、{checkouts} 个 checkout、"
        f"{actions} 个 action、{scripts} 个检查脚本全覆盖、"
        f"矩阵自检 {matrix_checks} 项、发布工具链自检 {release_checks} 项"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
