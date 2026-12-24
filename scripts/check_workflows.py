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
USES = re.compile(r"(?m)^\s*(?:-\s*)?[{[]?\s*uses:\s*(\S+?)\s*(?:#.*)?$")
PERMISSIONS = re.compile(r"(?m)^( *)permissions:\s*(.*)$")
CHECK_SCRIPT = re.compile(r"scripts/(check_[A-Za-z0-9_]+\.py)")
FORBIDDEN_TRIGGERS = ("pull_request_target", "workflow_run")
JOB = re.compile(r"(?m)^  ([A-Za-z0-9_-]+):\s*$")
TIMEOUT = re.compile(r"(?m)^    timeout-minutes:\s*([1-9]\d*)\s*$")
MATRIX_JOB = "python-matrix"
TOMLIB_IMPORT = re.compile(r"(?m)^(?:from tomllib import|import tomllib)\b")
MATRIX_REQUIRED_CHECKS: tuple[str, ...] = (
    "check_model_types.py",
    "check_usage.py",
    "check_errors.py",
    "check_capabilities.py",
    "check_session_log.py",
    "check_rpc.py",
    "check_stream_pump.py",
    "check_turn_stream.py",
    "check_anthropic_stream.py",
    "check_openai_stream.py",
    "check_persistence.py",
    "check_session_fork.py",
    "check_export_privacy.py",
    "check_shutdown.py",
    "check_snapshot_store.py",
    "check_skill_catalog.py",
)
AUDIT_COMMANDS = (
    "npm audit --audit-level=moderate --omit=dev",
    "npm audit --audit-level=critical",
)
DEPENDENCY_REVIEW_ALLOWED_LICENSES = (
    "0BSD",
    "Apache-2.0",
    "BlueOak-1.0.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "CC0-1.0",
    "CC-BY-4.0",
    "ISC",
    "MIT",
    "MPL-2.0",
    "Unicode-3.0",
    "Zlib",
)
DEPENDENCY_REVIEW_FIRST_PARTY_PURL_EXCLUSIONS = (
    "pkg:npm/boss-harness-desktop",
    "pkg:npm/@boss-harness/app-client",
    "pkg:npm/@boss-harness/protocol",
    "pkg:npm/@boss-harness/shared",
)
THIRD_PARTY_NOTICES_PATH = "native/desktop/THIRD_PARTY_NOTICES.md"
THIRD_PARTY_NOTICES_REQUIRED_TEXT = (
    "## CPUI 0.4.3 — Apache-2.0",
    "Copyright 2026 Chenyme and DEEIX AI",
    "The rendering layer (crates/cpui-render) is derived from",
    "The license does not grant permission to use the CPUI name or logo",
    "## CPUI 0.4.3 — Apache-2.0 license text",
    "Apache License",
    "Version 2.0, January 2004",
    "You must cause any modified files to carry prominent notices",
    "If the Work includes a \"NOTICE\" text file",
    "Copyright 2026 Chenyme and DEEIX AI",
    "http://www.apache.org/licenses/LICENSE-2.0",
    "## arrayref 0.3.9 — BSD-2-Clause",
    "Copyright (c) 2015 David Roundy",
    "Redistribution and use in source and binary forms",
    "## foldhash 0.2.0 — Zlib",
    "Copyright (c) 2024 Orson Peters",
    "The origin of this software must not be misrepresented",
    "This notice may not be removed or altered from any source distribution.",
    "## ICU4X 2.4.0 — Unicode-3.0",
    "UNICODE LICENSE V3",
    "Copyright © 2020-2024 Unicode, Inc.",
    "this copyright and permission notice appear with all copies",
    "SPDX-License-Identifier: Unicode-3.0",
    "## tiny-keccak 2.0.2 — CC0-1.0",
    "CC0 1.0 Universal",
    "CC0 imposes no notice-retention requirement",
)
DEPENDENCY_REVIEW_WITH_INPUTS = frozenset({
    "allow-dependencies-licenses",
    "allow-licenses",
    "fail-on-severity",
    "license-check",
    "vulnerability-check",
})
ACTION_REFERENCE_TEXT = "actions/dependency-review-action@"
YAML_HEX_ESCAPE = re.compile(
    r"\\(?:x([0-9A-Fa-f]{2})|u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8}))"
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
    "python scripts/verify_distributions.py "
    "--dist-dir dist/python --version \"$SOURCE_VERSION\" --workdir \"$RUNNER_TEMP\""
)
ARTIFACT_VERIFY_SCRIPT = "scripts/verify_distributions.py"
ARTIFACT_VERIFY_FORBIDDEN_FRAGMENTS = (
    "STATE_DIR=",
    "--state-dir \"$STATE_DIR\"",
    "--state-dir $STATE_DIR",
    "for artifact in dist/python/",
)
ARTIFACT_VERIFY_SCRIPT_MARKERS = (
    '("--no-index", "--find-links")',
    'offline_flags',
    '"PIP_NO_INDEX": "1"',
    '"PIP_FIND_LINKS"',
    "--state-dir",
    "--check",
    "--provider",
    "'none'",
    "--format",
    "'json'",
    "payload.get('ok') is not True",
    "importlib.import_module",
    "run_imports.py",
    "IMPORT_SNIPPET",
    "shutil.rmtree",
    "ignore_errors=True",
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


@dataclass(frozen=True)
class _YamlEntry:
    indent: int
    key_indent: int
    sequence: bool
    key: str | None
    value: str
    block: str | None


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
    dependency_values = mapping.get("allow-dependencies-licenses")
    expected_dependencies = set(DEPENDENCY_REVIEW_FIRST_PARTY_PURL_EXCLUSIONS)
    if not dependency_values:
        problems.append("dependency-review 缺少第一方 workspace PURL 许可证排除清单")
    elif len(dependency_values) != 1:
        problems.append("dependency-review 的 allow-dependencies-licenses 重复")
    else:
        dependencies = [token.strip() for token in dependency_values[0].split(",")]
        if any(not token for token in dependencies):
            problems.append("dependency-review 的第一方 PURL 清单格式无效")
        else:
            actual_dependencies = set(dependencies)
            if actual_dependencies != expected_dependencies:
                problems.append("dependency-review 的第一方 workspace PURL 清单必须精确匹配")
            if len(dependencies) != len(actual_dependencies):
                problems.append("dependency-review 的第一方 workspace PURL 清单含重复项")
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


def _third_party_notices_problems(text: str) -> list[str]:
    missing = [
        marker for marker in THIRD_PARTY_NOTICES_REQUIRED_TEXT
        if marker not in text
    ]
    if not missing:
        return []
    return [
        f"{THIRD_PARTY_NOTICES_PATH} 缺少必需许可文本："
        + "、".join(missing)
    ]


def _third_party_notices_self_check() -> None:
    valid = "\n".join(THIRD_PARTY_NOTICES_REQUIRED_TEXT)
    if _third_party_notices_problems(valid):
        raise ValueError("第三方许可 notice 合成正例失败")
    missing_marker = THIRD_PARTY_NOTICES_REQUIRED_TEXT[-1]
    incomplete = valid.replace(missing_marker, "")
    if not _third_party_notices_problems(incomplete):
        raise ValueError("第三方许可 notice 合成缺失项未检出")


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
    first_party = ", ".join(DEPENDENCY_REVIEW_FIRST_PARTY_PURL_EXCLUSIONS)
    valid_with = (
        f"          allow-licenses: {allowed}\n"
        f"          allow-dependencies-licenses: {first_party}\n"
        "          fail-on-severity: high\n"
    )

    def workflow(with_block: str, *,
                 uses: str = "actions/dependency-review-action@v5",
                 include_first_party: bool = True) -> str:
        if include_first_party and "allow-dependencies-licenses:" not in with_block:
            with_block = (
                with_block
                + f"          allow-dependencies-licenses: {first_party}\n"
            )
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
    missing_purl_workflow = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        "      - name: Review\n"
        "        uses: actions/dependency-review-action@v5\n"
        "        with:\n"
        f"          allow-licenses: {allowed}\n"
        "          fail-on-severity: high\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([missing_purl_workflow])),
        1,
        "依赖审查要求第一方 PURL 排除",
    )
    wrong_purl = (
        "          allow-licenses: " + allowed + "\n"
        f"          allow-dependencies-licenses: {first_party}, pkg:npm/other\n"
        "          fail-on-severity: high\n"
    )
    checked += _expect_value(problems(wrong_purl), 1, "依赖审查拒绝额外 PURL 排除")
    duplicate_purl = (
        "jobs:\n"
        "  review:\n"
        "    steps:\n"
        "      - name: Review\n"
        "        uses: actions/dependency-review-action@v5\n"
        "        with:\n"
        + "          allow-licenses: " + allowed + "\n"
        + f"          allow-dependencies-licenses: {first_party}\n"
        + f"          allow-dependencies-licenses: {first_party}\n"
        + "          fail-on-severity: high\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([duplicate_purl])),
        2,
        "依赖审查拒绝重复 PURL 排除",
    )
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
        f'        with: {{allow-licenses: "{allowed}", allow-dependencies-licenses: "{first_party}", fail-on-severity: high}}\n'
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
        f'allow-dependencies-licenses: "{first_party}", '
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
        f"          ? allow-dependencies-licenses\n          : {first_party}\n"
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
        f"          allow-dependencies-licenses: {first_party}\n"
        "          fail-on-severity: high\n"
        "          license-check: true\n"
        "          vulnerability-check: true\n"
    )
    checked += _expect_value(
        problems(explicit_checks), 0, "依赖审查显式启用检查"
    )
    explicit_purl = (
        "          allow-licenses: " + allowed + "\n"
        "          ? allow-dependencies-licenses\n          : " + first_party + "\n"
        "          fail-on-severity: high\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([workflow(explicit_purl, include_first_party=False)])),
        0,
        "依赖审查显式映射 PURL 清单",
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
            f"          ? allow-dependencies-licenses\n          : {first_party}\n"
            "          fail-on-severity: high\n"
            "          ? allow-dependencies-licenses\n"
            "          : pkg:npm/other\n"
        ),
        2,
        "依赖审查显式键错误 PURL 清单",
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
        f'        with: {{allow-licenses: "{allowed}", allow-dependencies-licenses: "{first_party}", '
        "fail-on-severity: high, warn-only: true}\n"
    )
    checked += _expect_value(
        len(_dependency_review_problems([flow_warn_only])),
        1,
        "依赖审查 flow 映射绕过开关",
    )
    flow_step_warn_only = workflow(valid_with) + (
        "      - {uses: actions/dependency-review-action@v5, "
        f'with: {{allow-licenses: "{allowed}", allow-dependencies-licenses: "{first_party}", '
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
        f"          allow-dependencies-licenses: {first_party}\n"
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
        f"          allow-dependencies-licenses: {first_party}\n"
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
        f"          allow-dependencies-licenses: {first_party}\n"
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
    pin_problems = _action_pin_problems(text)
    if pin_problems:
        raise ValueError(f"{name} 的 action 引用未固定到完整提交 SHA：" + "；".join(pin_problems))
    return checkouts, len(actions)


USES_LINE = re.compile(
    r"(?m)^[ \t]*(?:-[ \t]+)?[{[]?[ \t]*uses:[ \t]*(?P<ref>[^\n]+?)"
    r"[ \t]*(?:#[ \t]*(?P<comment>[^\n]*))?[ \t]*$"
)
USES_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_.-])(?P<action>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)@"
    r"(?P<version>[^\s#,}\]]+)"
)


def _action_pin_problems(text: str) -> list[str]:
    """核对每个 action 引用固定到完整 40 位 SHA，并带行尾版本注释。"""
    problems: list[str] = []
    seen: set[tuple[str, str]] = set()
    for match in USES_LINE.finditer(text):
        number = text.count("\n", 0, match.start()) + 1
        ref = _unquote_yaml(match.group("ref").strip())
        comment = match.group("comment") or ""
        for token in USES_TOKEN.finditer(ref):
            action = token.group("action")
            if not action.startswith("actions/"):
                continue
            version = token.group("version")
            key = (action, version)
            duplicate = key in seen
            seen.add(key)
            if not re.fullmatch(r"[0-9a-f]{40}", version):
                if not duplicate:
                    problems.append(
                        f"第 {number} 行的 {action}@{version} 未固定到完整 40 位 SHA"
                    )
            elif not duplicate and not re.fullmatch(r"v[0-9]+(?:\.[0-9]+){0,3}", comment.strip()):
                problems.append(
                    f"第 {number} 行的 {action}@{version} 缺少行尾版本注释"
                )
    return problems


def _action_pin_self_check() -> int:
    """核对 SHA 固定守卫：合法、可变标签回潮、缺少注释、重复冲突都被检出。"""
    checkout_sha = "3d3c42e5aac5ba805825da76410c181273ba90b1"
    setup_node_sha = "8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce"

    def problems(workflow: str) -> int:
        return len(_action_pin_problems(workflow))

    checked = 0
    good = (
        "jobs:\n  build:\n    steps:\n"
        f"      - uses: actions/checkout@{checkout_sha} # v7\n"
        f"        with:\n          persist-credentials: false\n"
        f"      - uses: actions/setup-node@{setup_node_sha} # v7\n"
    )
    checked += _expect_value(problems(good), 0, "SHA 固定合法引用")
    mutable = (
        "jobs:\n  build:\n    steps:\n"
        "      - uses: actions/checkout@v7\n"
        "        with:\n          persist-credentials: false\n"
    )
    checked += _expect_value(
        problems(mutable), 1, "可变主版本标签回潮"
    )
    main_ref = (
        "jobs:\n  build:\n    steps:\n"
        "      - uses: actions/checkout@main\n"
        "        with:\n          persist-credentials: false\n"
    )
    checked += _expect_value(problems(main_ref), 1, "可变 main 引用回潮")
    short_sha = (
        "jobs:\n  build:\n    steps:\n"
        "      - uses: actions/checkout@3d3c42e # v7\n"
        "        with:\n          persist-credentials: false\n"
    )
    checked += _expect_value(
        problems(short_sha), 1, "短 SHA 不是完整 40 位"
    )
    missing_comment = (
        "jobs:\n  build:\n    steps:\n"
        f"      - uses: actions/checkout@{checkout_sha}\n"
        "        with:\n          persist-credentials: false\n"
    )
    checked += _expect_value(
        problems(missing_comment), 1, "缺少行尾版本注释"
    )
    flow_step = (
        "jobs:\n  build:\n    steps:\n"
        f"      - {{uses: actions/setup-node@{setup_node_sha}, with: {{a: 1}}}}\n"
    )
    checked += _expect_value(
        problems(flow_step), 1, "flow 步骤缺少版本注释"
    )
    flow_good = (
        "jobs:\n  build:\n    steps:\n"
        f"      - {{uses: actions/setup-node@{setup_node_sha}, with: {{a: 1}}}} # v7\n"
    )
    checked += _expect_value(problems(flow_good), 0, "flow 步骤带版本注释")
    return checked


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




MANIFEST = "scripts/check_manifest.txt"
MANIFEST_LINE = re.compile(
    r"^(Verify [^\s].*?)  (scripts/check_[a-z0-9_]+\.py)(?:\|\d+\.\d+\+)?$"
)
RUNNER_WIRING = re.compile(
    r"run_checks_parallel\.py\b"
    r"(?:(?!run_checks_parallel\.py).)*?--manifest\s+" + re.escape(MANIFEST)
)


def _manifest_problems(workflow_texts: list[str], scripts: set[str]) -> list[str]:
    """核对并行执行器的清单接线：工作流引用、清单文件与脚本集合三方一致。

    build.yml 的脚本段改为 `scripts/run_checks_parallel.py --manifest` 并行调度后，
    「每个检查脚本都被 CI 执行」的完整双向核对由 `check_ci_script_coverage.py`
    负责（它以工作流的 `run:` 字面量并上清单条目核对全量脚本）。这里只做轻量守卫：
    工作流必须实际引用该清单防止其沦为摆设，清单每行保留原 `Verify <步骤名>` 前缀
    与脚本路径（可带 `|<主版本>.<次版本>+` 版本约束后缀，运行时由并行执行器
    按解释器版本跳过），且不重复、不登记不存在的脚本。串行元检查（如
    `check_versions.py`）仍走独立 `run:` 步骤，不要求进清单。
    """
    problems: list[str] = []
    wiring = [text for text in workflow_texts if RUNNER_WIRING.search(text)]
    if not wiring:
        problems.append(f"工作流未通过 run_checks_parallel.py --manifest {MANIFEST} 接线")
    manifest_path = ROOT / MANIFEST
    if not manifest_path.is_file():
        problems.append(f"缺少并行清单 {MANIFEST}")
        return problems
    known = {f"scripts/{name}" for name in scripts}
    listed: set[str] = set()
    for number, line in enumerate(manifest_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = MANIFEST_LINE.match(line)
        if match is None:
            problems.append(f"{MANIFEST} 第 {number} 行不是 Verify 步骤名加脚本路径形态")
            continue
        name, script = match.group(1), match.group(2)
        if script in listed:
            problems.append(f"{MANIFEST} 重复登记 {script}")
        listed.add(script)
        if name.removeprefix("Verify ").strip() == "":
            problems.append(f"{MANIFEST} 第 {number} 行缺少步骤名")
    unknown = sorted(listed - known)
    if unknown:
        problems.append("清单登记了不存在的脚本 " + "、".join(unknown))
    return problems


def _matrix_required_problems(workflows: list[str]) -> list[str]:
    """矩阵作业必须包含 MATRIX_REQUIRED_CHECKS 列出的全部检查脚本。"""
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
            matrix_text = jobs_text[job.end():end]
            referenced: set[str] = set()
            for line in matrix_text.splitlines():
                stripped = line.lstrip()
                if stripped.startswith("#"):
                    continue
                referenced.update(CHECK_SCRIPT.findall(line))
            for script in MATRIX_REQUIRED_CHECKS:
                if script not in referenced:
                    found.append(
                        f"{MATRIX_JOB} 缺少必需检查 {script}"
                    )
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
    # 矩阵必需检查守卫自检
    # 从 MATRIX_REQUIRED_CHECKS 动态生成矩阵步骤，新增脚本自动被回归覆盖，
    # 避免自检脚本与名单脱节；缺失 / 注释探针基于名单末项构造。
    matrix_steps = "".join(
        f"      - name: Verify {script[:-3].replace('_', ' ')}\n"
        f"        run: python scripts/{script}\n"
        for script in MATRIX_REQUIRED_CHECKS
    )
    required_workflow = (
        "jobs:\n"
        "  build:\n"
        "    steps:\n"
        "      - name: Verify versions\n"
        "        run: python scripts/check_versions.py\n"
        "  python-matrix:\n"
        "    steps:\n"
        f"{matrix_steps}"
    )
    checked += _expect_value(len(_matrix_required_problems([required_workflow])), 0, "矩阵必需检查齐全")
    last = MATRIX_REQUIRED_CHECKS[-1]
    incomplete = required_workflow.replace(
        f"      - name: Verify {last[:-3].replace('_', ' ')}\n"
        f"        run: python scripts/{last}\n",
        "",
    )
    checked += _expect_value(len(_matrix_required_problems([incomplete])), 1, "矩阵必需检查缺失一项")
    commented_out = required_workflow.replace(
        f"      - name: Verify {last[:-3].replace('_', ' ')}\n"
        f"        run: python scripts/{last}\n",
        f"      # - name: Verify {last[:-3].replace('_', ' ')}\n"
        f"      #   run: python scripts/{last}\n",
    )
    checked += _expect_value(len(_matrix_required_problems([commented_out])), 1, "矩阵必需检查被注释")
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


def _artifact_verify_problems(workflow: str,
                              build_jobs: list[_WorkflowJob] | None = None
) -> list[str]:
    jobs = build_jobs if build_jobs is not None else [
        job for job in _workflow_jobs(workflow) if job.name == "build"
    ]
    if len(jobs) != 1:
        return []
    job = jobs[0]
    matches = [
        step for step in job.steps if step.name == ARTIFACT_VERIFY_STEP
    ]
    if not matches:
        # 缺少验证步骤不在此报错（合成工具链工作流允许没有该步骤）；
        # 真实 build.yml 的缺失由 check_workflows 的主流程核对。
        return []
    if len(matches) != 1:
        return [f"{ARTIFACT_VERIFY_STEP} 步骤必须恰好出现一次"]
    problems: list[str] = []
    step = matches[0]
    label = f"{ARTIFACT_VERIFY_STEP} 步骤"
    expected = _artifact_command_tokens()
    if not any(tuple(command) == expected for command in step.commands):
        problems.append(
            f"{label} 必须调用固定命令 {ARTIFACT_VERIFY_COMMAND}")
    for script in step.scripts:
        for fragment in ARTIFACT_VERIFY_FORBIDDEN_FRAGMENTS:
            if fragment in script:
                problems.append(f"{label} 不得回退共享状态目录或内联安装：{fragment}")
    return problems


def _artifact_script_problems() -> list[str]:
    path = ROOT / ARTIFACT_VERIFY_SCRIPT
    try:
        source = path.read_text(encoding="utf-8")
    except OSError:
        return [f"缺少分发安装验证脚本 {ARTIFACT_VERIFY_SCRIPT}"]
    missing = [marker for marker in ARTIFACT_VERIFY_SCRIPT_MARKERS
               if marker not in source]
    return [
        f"{ARTIFACT_VERIFY_SCRIPT} 缺少隔离安装验证要素：{marker}"
        for marker in missing
    ]


def _release_toolchain_problems(workflow: str,
                                build_jobs: list[_WorkflowJob] | None = None
) -> list[str]:
    problems, allowed = _toolchain_requirements(workflow)
    problems.extend(_unfixed_command_problems(workflow, allowed))
    problems.extend(_artifact_verify_problems(workflow, build_jobs))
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
        jobs = [
            job for job in _workflow_jobs(workflow) if job.name == "build"
        ]
        problems = _release_toolchain_problems(workflow, jobs)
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
        "        shell: bash\n"
        "        env:\n"
        "          SOURCE_VERSION: ${{ steps.versions.outputs.python }}\n"
        "        run: |\n"
        f"          {ARTIFACT_VERIFY_COMMAND}\n"
    )
    checked += expect_clean(
        compose(*[step(command) for command in fixed], artifact_step),
        "分发安装验证固定命令",
    )
    for fragment, label in (
        ('STATE_DIR="$(mktemp -d "$RUNNER_TEMP/boss-harness-state.XXXXXX")"',
         "共享状态目录回潮"),
        ('"$venv/bin/boss-harness" --check --provider none '
         '--state-dir "$STATE_DIR" > /dev/null',
         "共享状态目录的 --check"),
        ('"$venv/bin/pip" install --quiet --disable-pip-version-check "$artifact"',
         "内联在线安装回潮"),
    ):
        regressed = (
            f"      - name: {ARTIFACT_VERIFY_STEP}\n"
            "        run: |\n"
            f"          {ARTIFACT_VERIFY_COMMAND}\n"
            f"          {fragment}\n"
        )
        checked += expect_rejected(
            compose(*[step(command) for command in fixed], regressed), label)
    duplicated_verify = (
        f"      - name: {ARTIFACT_VERIFY_STEP}\n"
        f"        run: {ARTIFACT_VERIFY_COMMAND}\n"
    )
    checked += expect_rejected(
        compose(*[step(command) for command in fixed],
                duplicated_verify, duplicated_verify),
        "分发安装验证步骤重复",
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
    listed = {
        match.group(2).removeprefix("scripts/")
        for match in (
            MANIFEST_LINE.match(line)
            for line in (ROOT / MANIFEST).read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )
        if match is not None
    }
    covered = referenced | listed
    missing = sorted(scripts - covered)
    unknown = sorted(covered - scripts)
    if missing or unknown:
        raise ValueError(
            "CI 检查脚本覆盖不一致：未接入 " + ("、".join(missing) or "无")
            + "；引用不存在 " + ("、".join(unknown) or "无")
        )
    absent = [command for command in AUDIT_COMMANDS if command not in "\n".join(combined)]
    if absent:
        raise ValueError("工作流缺少依赖审计命令：" + "、".join(absent))
    manifest_problems = _manifest_problems(combined, scripts)
    if manifest_problems:
        raise ValueError("检查脚本并行清单不一致：" + "；".join(manifest_problems))
    licenses = _dependency_review_problems(combined)
    if licenses:
        raise ValueError("依赖审查许可证策略不一致：" + "；".join(licenses))
    try:
        notices = (ROOT / THIRD_PARTY_NOTICES_PATH).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"缺少 {THIRD_PARTY_NOTICES_PATH}") from None
    notice_problems = _third_party_notices_problems(notices)
    if notice_problems:
        raise ValueError("第三方许可 notice 不完整：" + "；".join(notice_problems))
    sources: dict[str, str] = {}
    for name in sorted(scripts):
        try:
            sources[name] = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        except OSError:
            raise ValueError(f"无法读取 scripts/{name}") from None
    matrix = _matrix_problems(combined, sources)
    if matrix:
        raise ValueError("工作流矩阵兼容不一致：" + "；".join(matrix))
    matrix_required = _matrix_required_problems(combined)
    if matrix_required:
        raise ValueError("工作流矩阵必需检查缺失：" + "；".join(matrix_required))
    if not any(path.name == "build.yml" for path in paths):
        raise ValueError("缺少 .github/workflows/build.yml")
    script_problems = _artifact_script_problems()
    if script_problems:
        raise ValueError("；".join(script_problems))
    for path, text in workflow_texts:
        if path.name == "build.yml":
            jobs = [job for job in _workflow_jobs(text) if job.name == "build"]
            problems = _release_toolchain_problems(text, jobs)
        else:
            problems = _unfixed_command_problems(text)
        if problems:
            relative = path.relative_to(ROOT).as_posix()
            raise ValueError(f"{relative} 发布工具链边界不一致：" + "；".join(problems))
    matrix_checks = _matrix_self_check()
    _dependency_review_self_check()
    _third_party_notices_self_check()
    _action_pin_self_check()
    release_checks = _release_toolchain_self_check()
    try:
        reference = (ROOT / TECHNICAL_REFERENCE).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {TECHNICAL_REFERENCE}") from None
    if ARTIFACT_VERIFY_SCRIPT not in reference:
        raise ValueError(
            f"{TECHNICAL_REFERENCE} 缺少 {ARTIFACT_VERIFY_SCRIPT} 的说明")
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
