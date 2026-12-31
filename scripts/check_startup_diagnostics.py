#!/usr/bin/env python3
"""核对启动自检文本、桌面解析上限和运行参数诊断行为。"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.models import ModelConfig
from boss_harness.startup_check import (  # noqa: E402
    _directories_overlap,
    _insecure_base_url,
    _is_loopback_host,
    _model_check,
    _python_check,
    _runtime_check,
    _state_check,
    _state_directory_owned,
    render_text,
    startup_report,
)

STARTUP = "harness/src/boss_harness/startup_check.py"
CONFIG_ERRORS = "harness/src/boss_harness/models/config_errors.py"
APPLICATION = "harness/src/boss_harness/application.py"
DESKTOP = "apps/desktop/src/main/startupCheck.ts"
PROTOCOL = "packages/protocol/src/index.ts"
USER_GUIDE = "docs/USER_GUIDE.md"
SETUP_GUIDE = "SETUP.md"
ENTRY = "harness/src/boss_harness/__main__.py"
PROVIDER = "harness/src/boss_harness/models/provider.py"
CODEX_CONFIG = "harness/src/boss_harness/models/codex_config.py"
CAPABILITIES = "harness/src/boss_harness/models/capabilities.py"
COMPACTION = "harness/src/boss_harness/compaction.py"
LOOPBACK_ORDER = (
    "def _is_loopback_host(host: str) -> bool:",
    'normalized = host.rstrip(".").lower()',
    "if normalized in _LOOPBACK_HOSTS:",
    "return ipaddress.ip_address(normalized).is_loopback",
    "except ValueError:",
    'parts = normalized.split(".")',
    'if 2 <= len(parts) <= 4 and parts[0] == "127":',
    "return False",
)
INSECURE_ORDER = (
    "def _insecure_base_url(base_url: str | None) -> bool:",
    "if base_url is None:",
    'if parsed.scheme.lower() != "http":',
    'host = (parsed.hostname or "").rstrip(".").lower()',
    "return not _is_loopback_host(host)",
)
OVERLAP_ORDER = (
    "def _directories_overlap(left: Path, right: Path) -> bool:",
    "left = left.resolve()",
    "right = right.resolve()",
    "return left == right or left in right.parents or right in left.parents",
)
FREE_ORDER = (
    "def _free_space(path: Path) -> int | None:",
    "if current.exists():",
    "return shutil.disk_usage(current).free",
    "parent = current.parent",
    "if parent == current:",
    "current = parent",
)
TURN_LIMITS = "harness/src/boss_harness/turn_limits.py"
RESOURCES = "harness/src/boss_harness/resources.py"
RETRY = "harness/src/boss_harness/models/retry.py"
STRICT_ORDERED = (
    'parser.add_argument("--strict", action="store_true",',
    "if args.strict and not args.check:",
    'parser.error("--strict 只能与 --check 一起使用")',
    "if args.check:",
    'print(render_text(report) if args.format == "text" else json.dumps(report, ensure_ascii=False))',
    'if not report["ok"]:\n            return 2',
    'warned = any(check["status"] == "warning" for check in report["checks"])',
    "return 1 if args.strict and warned else 0",
)
LISTEN_ORDERED = (
    "if not args.state_dir.strip():",
    'print("[harness] --state-dir 不能为空；省略该参数即使用默认状态目录", file=sys.stderr)',
    'if args.listen != "stdio://":',
    'print("[harness] 暂不支持该 --listen 端点；当前仅支持 stdio://", file=sys.stderr)',
    "if args.check:",
    "if args.repair_state:",
)
STRICT_GUIDE = "存在错误仍为 2，没有错误但有警告为 1，全部通过为 0"
CONNECTION_NOTICE = "apps/desktop/src/renderer/src/data/connectionNotice.ts"
CONNECTION_SETTINGS = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,31}$")
CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
DESKTOP_LIMIT = re.compile(r"const MAX_TEXT_LENGTH = (\d+);")
TICKED_CODE = re.compile(r"`([A-Z][A-Z0-9_]{1,63})`")
CHECK_TITLE = re.compile(r'\["([A-Za-z][A-Za-z0-9]*)", "([^"]+)"\]')
DOC_CHECK_TABLE = "| 检查项 | 固定检查码 | 检查范围与限制 |"
SETUP_TABLE = "| 检查结果 | 让用户做什么 |"
SETUP_WILDCARD = re.compile(r"`([A-Z][A-Z0-9_]*_)\*`")
DOC_TABLES = (
    ("| 固定检查码 | 含义与处理 |", "模型配置错误码"),
    ("| 目录错误码 | 含义与处理 |", "目录错误码"),
    ("| 固定检查码 | 环境变量与处理 |", "运行参数错误码"),
)
STATUSES = frozenset({"ok", "warning", "error"})
# 自检文本会被复制到 Issue 或日志：渲染函数只允许读取已校验的报告字段。
TEXT_REPORT_KEYS = frozenset({"version", "protocolVersion", "pythonVersion", "unicodeVersion", "checks"})
TEXT_CHECK_KEYS = frozenset({"name", "status", "code", "message", "hint"})
TEXT_FORBIDDEN = ("os", "sys", "open", "Path", "environ", "subprocess", "socket")
# 与桌面 CONTROL_PATTERN 相同的码位：C0/C1 控制字符与行分隔符。
CONTROL_RANGES = ((0x00, 0x1F), (0x7F, 0x9F))
CONTROL_POINTS = frozenset({0x2028, 0x2029})
DESKTOP_FRAGMENTS = (
    "const MAX_REPORT_BYTES = 64 * 1024;",
    "const MAX_CHECKS = 16;",
    "const CHECK_TIMEOUT_MS = 10_000;",
    "const NAME_PATTERN = /^[A-Za-z][A-Za-z0-9]{0,31}$/;",
    "const CODE_PATTERN = /^[A-Z][A-Z0-9_]{1,63}$/;",
    "const CONTROL_PATTERN = /[\\u0000-\\u001f\\u007f-\\u009f\\u2028\\u2029]/;",
    'return typeof value === "string" && value.length > 0 && value.length <= MAX_TEXT_LENGTH',
    "&& !CONTROL_PATTERN.test(value);",
    'if (typeof name !== "string" || !NAME_PATTERN.test(name)) return null;',
    'if (typeof code !== "string" || !CODE_PATTERN.test(code)) return null;',
    'if (status !== "ok" && status !== "warning" && status !== "error") return null;',
    "if (!plainText(message) || !plainText(hint)) return null;",
    "report.schemaVersion !== 1 || typeof report.ok !== \"boolean\" || !Array.isArray(report.checks)",
    "report.ok !== checks.every((entry) => entry.status !== \"error\")",
    # kill 后 close 可能因孙进程持管道而不触发：限时强制释放队列槽位的结构守卫。
    "const CHECK_SHUTDOWN_TIMEOUT_MS = 2_000;",
    "let cancelReclaim: (() => void) | null = null;",
    "const reclaim = setTimeout(() => { child = null; release(); }, CHECK_SHUTDOWN_TIMEOUT_MS);",
    "cancelReclaim = () => clearTimeout(reclaim);",
    "cancelReclaim?.();",
)
PROTOCOL_FRAGMENTS = (
    "export interface StartupCheckEntry {",
    "name: string;",
    'status: "ok" | "warning" | "error";',
    "code: string;",
    "message: string;",
    "hint: string;",
)
STARTUP_FRAGMENTS = (
    'return {"name": name, "status": status, "code": code, "message": message, "hint": hint}',
    '"schemaVersion": 1,',
    '"ok": all(check["status"] != "error" for check in checks),',
    '"unicodeVersion": unicodedata.unidata_version,',
    'if "unicodeVersion" in report and report["unicodeVersion"]:',
    "version_line += f\" · Unicode {report['unicodeVersion']}\"",
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _parse(source: str, relative: str) -> ast.Module:
    try:
        return ast.parse(source)
    except SyntaxError:
        raise ValueError(f"无法解析 {relative}") from None


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _constant(node: ast.AST) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _assignment(tree: ast.Module, name: str) -> ast.AST:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        if any(isinstance(target, ast.Name) and target.id == name for target in targets):
            return value
    raise ValueError(f"缺少顶层赋值 {name}")


def _js_length(text: str) -> int:
    """按 JavaScript 的 UTF-16 码元计数，与桌面 `value.length` 同一口径。"""
    return len(text.encode("utf-16-le")) // 2


def _validate_text(label: str, value: str, limit: int) -> int:
    if not value:
        raise ValueError(f"{label} 为空")
    if _js_length(value) > limit:
        raise ValueError(f"{label} 超过桌面 {limit} 个 UTF-16 码元的文本上限")
    for char in value:
        point = ord(char)
        if any(low <= point <= high for low, high in CONTROL_RANGES) or point in CONTROL_POINTS:
            raise ValueError(f"{label} 包含桌面拒绝的控制字符")
    return 1


def _validate_code(label: str, value: str) -> int:
    if not CODE_PATTERN.fullmatch(value):
        raise ValueError(f"{label} 不符合桌面 CODE_PATTERN：{value}")
    return 1


def _parents(tree: ast.Module) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def _owner(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> str:
    while node in parents:
        node = parents[node]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return node.name
    return "<module>"


def _dynamic_allowed(owner: str, node: ast.AST, kind: str) -> bool:
    """动态文本只允许来自已单独校验的来源：配置错误诊断、运行参数表与回退提示常量。"""
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "exc":
        return owner == "_model_check" and node.attr == kind
    if isinstance(node, ast.Name):
        return owner == "_runtime_check" and node.id == kind
    return (kind == "hint" and owner == "_model_check" and isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name) and node.func.id == "_unconfigured_hint")


def _check_calls(tree: ast.Module, parents: dict[ast.AST, ast.AST], limit: int) -> int:
    checked = 0
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_check"):
            continue
        if len(node.args) != 5:
            raise ValueError("_check 必须接收名称、状态、检查码、说明与建议五个参数")
        name, status, code, message, hint = node.args
        owner = _owner(node, parents)
        name_value = _constant(name)
        if name_value is None or not NAME_PATTERN.fullmatch(name_value):
            raise ValueError(f"{owner} 的自检名称不符合桌面 NAME_PATTERN")
        status_value = _constant(status)
        if status_value not in STATUSES:
            raise ValueError(f"{owner} 的自检状态必须是 ok、warning 或 error 字面量")
        checked += 2
        for kind, argument in (("code", code), ("message", message), ("hint", hint)):
            value = _constant(argument)
            if value is not None:
                checked += (_validate_code if kind == "code" else
                            lambda label, text: _validate_text(label, text, limit))(f"{owner} 的{kind}", value)
            elif not _dynamic_allowed(owner, argument, kind):
                raise ValueError(f"{owner} 的自检 {kind} 必须是字面量或已登记的动态来源")
            else:
                checked += 1
    return checked


def _runtime_options(tree: ast.Module, limit: int) -> int:
    options = _assignment(tree, "_RUNTIME_OPTIONS")
    if not isinstance(options, ast.Tuple) or not options.elts:
        raise ValueError("_RUNTIME_OPTIONS 必须是非空元组字面量")
    checked = 0
    for entry in options.elts:
        if not isinstance(entry, ast.Tuple) or len(entry.elts) != 4:
            raise ValueError("_RUNTIME_OPTIONS 的每一项必须是四元组")
        code, message, hint = (_constant(entry.elts[0]), _constant(entry.elts[2]),
                               _constant(entry.elts[3]))
        if code is None or message is None or hint is None:
            raise ValueError("_RUNTIME_OPTIONS 的检查码、说明与建议必须是字符串字面量")
        checked += _validate_code("_RUNTIME_OPTIONS 的检查码", code)
        checked += _validate_text("_RUNTIME_OPTIONS 的说明", message, limit)
        checked += _validate_text("_RUNTIME_OPTIONS 的建议", hint, limit)
    return checked


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else ""
    return ""


def _environment_loader_calls(node: ast.AST, calls: list[str]) -> None:
    if isinstance(node, ast.Call):
        name = _dotted(node.func)
        if name.rsplit(".", 1)[-1].endswith("from_environment"):
            calls.append(name)
    for child in ast.iter_child_nodes(node):
        _environment_loader_calls(child, calls)


def _runtime_order(tree: ast.Module, application_tree: ast.Module) -> int:
    options = _assignment(tree, "_RUNTIME_OPTIONS")
    loaders = [_dotted(entry.elts[1]) for entry in options.elts
               if isinstance(entry, ast.Tuple) and len(entry.elts) == 4]
    if not loaders or any(not loader for loader in loaders):
        raise ValueError("_RUNTIME_OPTIONS 的加载函数必须是名称或属性访问")
    application = next((node for node in ast.walk(application_tree)
                        if isinstance(node, ast.ClassDef) and node.name == "ApplicationService"), None)
    if application is None:
        raise ValueError("缺少 ApplicationService")
    init = next((node for node in application.body
                 if isinstance(node, ast.FunctionDef) and node.name == "__init__"), None)
    if init is None:
        raise ValueError("缺少 ApplicationService.__init__")
    calls: list[str] = []
    _environment_loader_calls(init, calls)
    if calls != loaders:
        raise ValueError(f"自检运行参数顺序与应用启动不一致：自检 {loaders}，启动 {calls}")
    return len(loaders)


def _diagnostics(tree: ast.Module, limit: int) -> int:
    diagnostics = _assignment(tree, "_DIAGNOSTICS")
    if not isinstance(diagnostics, ast.Dict) or not diagnostics.keys:
        raise ValueError("_DIAGNOSTICS 必须是非空字典字面量")
    codes: set[str] = set()
    checked = 0
    for key, value in zip(diagnostics.keys, diagnostics.values):
        code = _constant(key)
        if code is None or not isinstance(value, ast.Tuple) or len(value.elts) != 2:
            raise ValueError("_DIAGNOSTICS 的每一项必须是检查码与两条说明的二元组")
        message, hint = _constant(value.elts[0]), _constant(value.elts[1])
        if message is None or hint is None:
            raise ValueError("_DIAGNOSTICS 的说明与建议必须是字符串字面量")
        codes.add(code)
        checked += _validate_code("模型配置诊断码", code)
        checked += _validate_text("模型配置诊断说明", message, limit)
        checked += _validate_text("模型配置诊断建议", hint, limit)
    literal = _assignment(tree, "ModelConfigErrorCode")
    if not (isinstance(literal, ast.Subscript) and isinstance(literal.value, ast.Name)
            and literal.value.id == "Literal" and isinstance(literal.slice, ast.Tuple)):
        raise ValueError("ModelConfigErrorCode 必须是 Literal 元组")
    declared = {value.value for value in literal.slice.elts
                if isinstance(value, ast.Constant) and isinstance(value.value, str)}
    if declared != codes or len(literal.slice.elts) != len(codes):
        raise ValueError("ModelConfigErrorCode 与 _DIAGNOSTICS 的检查码不一致")
    checked += len(declared)
    return checked


def _hint_constants(tree: ast.Module, limit: int) -> int:
    checked = 0
    for name in ("_UNCONFIGURED_HINT", "_OPENAI_AVAILABLE_HINT", "_OPENAI_SDK_MISSING_HINT"):
        value = _constant(_assignment(tree, name))
        if value is None:
            raise ValueError(f"{name} 必须是字符串字面量")
        checked += _validate_text(name, value, limit)
    function = next((node for node in tree.body
                     if isinstance(node, ast.FunctionDef) and node.name == "_unconfigured_hint"), None)
    if function is None:
        raise ValueError("缺少 _unconfigured_hint")
    returns = {node.value.id for node in ast.walk(function)
               if isinstance(node, ast.Return) and isinstance(node.value, ast.Name)}
    if returns != {"_UNCONFIGURED_HINT", "_OPENAI_AVAILABLE_HINT", "_OPENAI_SDK_MISSING_HINT"}:
        raise ValueError("_unconfigured_hint 必须只返回三条已登记的提示常量")
    return checked + 1


def _titles(tree: ast.Module, name: str) -> dict[str, str]:
    node = _assignment(tree, name)
    if not isinstance(node, ast.Dict):
        raise ValueError(f"{name} 必须是字典字面量")
    values: dict[str, str] = {}
    for key, value in zip(node.keys, node.values):
        label = _constant(key) if key is not None else None
        text = _constant(value) if value is not None else None
        if label is None or text is None:
            raise ValueError(f"{name} 的键值必须是字符串字面量")
        values[label] = text
    return values


def _text_output(tree: ast.Module, source: str, limit: int) -> int:
    """自检文本常被复制到 Issue：渲染函数只能使用报告字段，不读取环境或直接打印。"""
    function = next((node for node in tree.body
                     if isinstance(node, ast.FunctionDef) and node.name == "render_text"), None)
    if function is None:
        raise ValueError("缺少 render_text")
    labels = _assignment(tree, "_STATUS_TEXT")
    if not isinstance(labels, ast.Dict):
        raise ValueError("_STATUS_TEXT 必须是字典字面量")
    statuses: dict[str, str] = {}
    for key, value in zip(labels.keys, labels.values):
        name = _constant(key) if key is not None else None
        text = _constant(value) if value is not None else None
        if name is None or text is None:
            raise ValueError("_STATUS_TEXT 的键值必须是字符串字面量")
        statuses[name] = text
    if set(statuses) != STATUSES:
        raise ValueError("_STATUS_TEXT 的状态集合与桌面不一致")
    checked = sum(_validate_text(f"_STATUS_TEXT[{name}]", text, limit)
                  for name, text in statuses.items()) + 1
    titles = _titles(tree, "_CHECK_TITLES")
    checked += sum(_validate_text(f"_CHECK_TITLES[{name}]", text, limit)
                   for name, text in titles.items()) + 1
    checked += len(TEXT_FORBIDDEN)
    nodes = [node for statement in function.body for node in ast.walk(statement)]
    for node in nodes:
        if isinstance(node, ast.Name) and node.id in TEXT_FORBIDDEN:
            raise ValueError(f"render_text 不得访问 {node.id}")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
            raise ValueError("render_text 必须返回文本，不能直接打印")
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id in {"report", "check"}):
            raise ValueError("render_text 只能按固定字段读取报告")
        if isinstance(node, ast.Subscript):
            base = node.value.id if isinstance(node.value, ast.Name) else ""
            key = _constant(node.slice) if isinstance(node.slice, ast.Constant) else None
            allowed = {"report": TEXT_REPORT_KEYS, "check": TEXT_CHECK_KEYS}.get(base)
            if key is None or allowed is None or key not in allowed:
                raise ValueError(f"render_text 读取了未登记字段 {base}[{key!r}]")
    checked += 1
    # 错误与警告并存时结论行必须同时给出警告数量；只查行为不查文案，允许等价重构。
    error_branch = next((node for node in function.body
                         if isinstance(node, ast.If) and isinstance(node.test, ast.Name)
                         and node.test.id == "errors"), None)
    if error_branch is None:
        raise ValueError("render_text 缺少 errors 结论分支")
    if not any(isinstance(node, ast.Name) and node.id == "warnings"
               for statement in error_branch.body for node in ast.walk(statement)):
        raise ValueError("render_text 的 errors 结论分支必须同时给出 warnings 数量")
    checked += 1
    segment = ast.get_source_segment(source, function) or ""
    checked += _expect(("说明：", "建议：", "_STATUS_TEXT.get", "_CHECK_TITLES.get"), segment, "render_text")
    return checked


def _function_source(tree: ast.Module, source: str, name: str) -> str:
    function = next((node for node in tree.body
                     if isinstance(node, ast.FunctionDef) and node.name == name), None)
    if function is None:
        raise ValueError(f"缺少 {name}")
    return ast.get_source_segment(source, function) or ""


def _endpoint_boundaries(tree: ast.Module, source: str) -> int:
    checked = _expect(LOOPBACK_ORDER, _function_source(tree, source, "_is_loopback_host"),
                      "_is_loopback_host")
    checked += _expect(INSECURE_ORDER, _function_source(tree, source, "_insecure_base_url"),
                       "_insecure_base_url")
    checked += _expect(OVERLAP_ORDER, _function_source(tree, source, "_directories_overlap"),
                       "_directories_overlap")
    checked += _expect(FREE_ORDER, _function_source(tree, source, "_free_space"),
                       "_free_space")
    return checked


def _runtime_scope(guide: str) -> int:
    """重试与审批期限的无效取值由自检警告；指南不得把它们写成不在自检范围内。"""
    if "也不在[本地配置自检]" in guide:
        raise ValueError("用户指南不得声称重试与审批期限配置不在自检范围内")
    for fragment in ("`APPROVAL_TIMEOUT_DEFAULTED` 或 `RETRY_CONFIG_DEFAULTED` 警告",
                     "不会让启动失败"):
        if fragment not in guide:
            raise ValueError(f"用户指南必须说明无效取值回退后由自检警告：缺少 {fragment}")
    return 3


def _max_tokens(source: str) -> int:
    """输出上限与同组数值变量口径一致：去除首尾空白，空值用默认值。"""
    tree = _parse(source, "harness/src/boss_harness/models/provider.py")
    segment = _function_source(tree, source, "_max_tokens")
    for fragment in ('raw = (env.get("BOSS_HARNESS_MAX_TOKENS") or "").strip()',
                     "if not raw:", "return DEFAULT_MAX_TOKENS"):
        if fragment not in segment:
            raise ValueError(f"_max_tokens 必须去除首尾空白并把空值视为未设置：缺少 {fragment}")
    if 'raw = env.get("BOSS_HARNESS_MAX_TOKENS")' in segment:
        raise ValueError("_max_tokens 不得直接使用未规范化的输出上限取值")
    return 4


def _state_dir_defaults(source: str) -> int:
    """默认状态目录把空白变量视为未设置，继续回退旧变量与默认位置。"""
    tree = _parse(source, "harness/src/boss_harness/__main__.py")
    segment = _function_source(tree, source, "_default_state_dir")
    for fragment in ('for name in ("BOSS_HARNESS_DIR", "BOSS_CLI_HARNESS_DIR"):',
                     'value = os.environ.get(name) or ""', "if value.strip():", "return Path(value)"):
        if fragment not in segment:
            raise ValueError(f"_default_state_dir 必须忽略只有空白的变量：缺少 {fragment}")
    if 'os.environ.get("BOSS_HARNESS_DIR") or os.environ.get("BOSS_CLI_HARNESS_DIR")' in source:
        raise ValueError("_default_state_dir 不得把只有空白的变量当作有效路径")
    return 5


def _repo_walk(tree: ast.Module, source: str) -> int:
    """仓库归属按目标目录自身判断：工作目录在哪里不影响「位于仓库内」的结论。"""
    expectations = (
        ("_state_check", "_git_root(state_dir.resolve())"),
        ("_cli_check", "_git_root(Path(data_dir).resolve())"),
    )
    for name, fragment in expectations:
        segment = _function_source(tree, source, name)
        if fragment not in segment:
            raise ValueError(f"{name} 必须从目标目录自身向上查找仓库：缺少 {fragment}")
        if "Path.cwd()" in segment:
            raise ValueError(f"{name} 不得按当前工作目录判断仓库归属")
    return len(expectations)


def _warning_order(tree: ast.Module, source: str) -> int:
    """警告优先级写在使用指南里：更根本的问题先报，避免次要警告掩盖主因。"""
    checks = (
        ("_runtime_check", "APPROVAL_TIMEOUT_DEFAULTED", "RETRY_CONFIG_DEFAULTED"),
        ("_cli_check", "BOSS_CLI_UNAVAILABLE", "BOSS_CLI_BIN_IGNORED"),
        ("_state_check", "STATE_DIRECTORY_IN_REPO", "STATE_DIRECTORY_TILDE"),
        ("_state_check", "STATE_DIRECTORY_TILDE", "LEGACY_STATE_ENV_PRESENT"),
        ("_state_check", "LEGACY_STATE_ENV_PRESENT", "STATE_DIRECTORY_LOW_SPACE"),
    )
    for name, first, second in checks:
        segment = _function_source(tree, source, name)
        for code in (first, second):
            if code not in segment:
                raise ValueError(f"{name} 缺少 {code}")
        if segment.index(first) > segment.index(second):
            raise ValueError(f"{name} 必须先报告 {first} 再报告 {second}")
    return len(checks)


def _conclusion_fragments(tree: ast.Module) -> list[str]:
    """收集 render_text 结论文本的中文片段，作为桌面结论的对照基准。"""
    function = next((node for node in tree.body
                     if isinstance(node, ast.FunctionDef) and node.name == "render_text"), None)
    if function is None:
        raise ValueError("缺少 render_text")
    fragments: list[str] = []
    for node in ast.walk(function):
        if not (isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "conclusion"
                        for target in node.targets)):
            continue
        for part in ast.walk(node.value):
            if isinstance(part, ast.Constant) and isinstance(part.value, str) and part.value:
                if part.value not in fragments:
                    fragments.append(part.value)
    if len(fragments) < 4 or "通过" not in fragments or not any("错误" in item for item in fragments):
        raise ValueError("render_text 的结论片段不完整")
    return fragments


def _ts_function(source: str, name: str) -> str:
    """截取桌面顶层函数源码；模板字符串里的 ${...} 花括号成对，按花括号配对即可。"""
    start = source.find(f"export function {name}(")
    if start < 0:
        raise ValueError(f"connectionNotice.ts 缺少 {name}")
    opening = source.find("{", start)
    if opening < 0:
        raise ValueError(f"{name} 缺少函数体")
    depth = 0
    for index in range(opening, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    raise ValueError(f"{name} 的函数体不完整")


def _conclusion_parity(tree: ast.Module, notice: str, component: str) -> int:
    """内核文本结论与桌面手动自检结论各写一份：措辞与计数口径必须一致。"""
    fragments = _conclusion_fragments(tree)
    conclusion = _ts_function(notice, "startupConclusion")
    missing = [fragment for fragment in fragments if fragment not in conclusion]
    if missing:
        raise ValueError(f"startupConclusion 与内核文本结论不一致，缺少片段 {missing}")
    required = ('kind !== "report"', 'return ""',
                'check.status === "error"', 'check.status === "warning"')
    missing = [item for item in required if item not in conclusion]
    if missing:
        raise ValueError(f"startupConclusion 缺少结论口径 {missing}")
    if "startupConclusion" not in component or "自检结论：" not in component:
        raise ValueError("连接设置页必须使用 startupConclusion 展示自检结论")
    if "运行于 " not in component:
        raise ValueError("连接设置页必须展示手动自检的运行时间")
    if "diagnosis: manualUnavailable" not in component:
        raise ValueError("手动自检复制必须包含不可用说明")
    return len(fragments) + len(required) + 3


def _literal_codes(tree: ast.Module) -> set[str]:
    codes: set[str] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "_check" and len(node.args) == 5):
            code = _constant(node.args[2])
            if code is not None:
                codes.add(code)
    return codes


def _state_error_codes(tree: ast.Module) -> set[str]:
    function = next((node for node in tree.body
                     if isinstance(node, ast.FunctionDef) and node.name == "_state_check"), None)
    if function is None:
        raise ValueError("缺少 _state_check")
    codes: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_check":
            if len(node.args) != 5 or _constant(node.args[2]) is None:
                raise ValueError("_state_check 的检查码必须是五个参数中的字面量")
            if _constant(node.args[1]) == "error":
                codes.add(_constant(node.args[2]))
    if not codes:
        raise ValueError("_state_check 没有错误检查码")
    return codes


def _table(document: str, header: str, label: str) -> set[str]:
    lines = document.splitlines()
    try:
        start = lines.index(header)
    except ValueError:
        raise ValueError(f"使用指南缺少表格：{label}") from None
    codes: list[str] = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        codes.extend(TICKED_CODE.findall(line.strip().strip("|").split("|")[0]))
    if not codes:
        raise ValueError(f"使用指南表格没有检查码：{label}")
    if len(codes) != len(set(codes)):
        raise ValueError(f"使用指南表格有重复检查码：{label}")
    return set(codes)


def _report_names(tree: ast.Module) -> list[str]:
    report = next((node for node in tree.body
                   if isinstance(node, ast.FunctionDef) and node.name == "startup_report"), None)
    if report is None:
        raise ValueError("缺少 startup_report")
    checks = next((node.value for node in ast.walk(report)
                   if isinstance(node, ast.Assign)
                   and any(isinstance(target, ast.Name) and target.id == "checks"
                           for target in node.targets)), None)
    if not (isinstance(checks, ast.List) and checks.elts):
        raise ValueError("startup_report 的 checks 必须是列表字面量")
    names: list[str] = []
    for element in checks.elts:
        if not (isinstance(element, ast.Call) and isinstance(element.func, ast.Name)):
            raise ValueError("startup_report 的 checks 只允许直接调用检查函数")
        function = next((node for node in tree.body if isinstance(node, ast.FunctionDef)
                         and node.name == element.func.id), None)
        if function is None:
            raise ValueError(f"缺少检查函数 {element.func.id}")
        literals = {_constant(node.args[0]) for node in ast.walk(function)
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "_check" and len(node.args) == 5}
        if len(literals) != 1 or None in literals:
            raise ValueError(f"{element.func.id} 必须在所有分支返回同一个字面检查项名称")
        names.append(literals.pop())
    if len(names) != len(set(names)):
        raise ValueError("startup_report 的检查项名称必须唯一")
    return names


def _renderer_titles(source: str) -> list[tuple[str, str]]:
    line = next((line for line in source.splitlines() if "const CHECK_TITLES = new Map([" in line), None)
    if line is None:
        raise ValueError("connectionNotice.ts 缺少 CHECK_TITLES")
    titles = CHECK_TITLE.findall(line)
    if not titles or len({name for name, _ in titles}) != len(titles):
        raise ValueError("CHECK_TITLES 必须是非空且不重复的名称与标签对")
    return titles


def _doc_check_labels(guide: str) -> list[str]:
    lines = guide.splitlines()
    try:
        start = lines.index(DOC_CHECK_TABLE)
    except ValueError:
        raise ValueError("使用指南缺少检查项表格") from None
    labels: list[str] = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        labels.append(line.strip().strip("|").split("|")[0].strip())
    if not labels:
        raise ValueError("使用指南检查项表格为空")
    return labels


def _names_consistency(tree: ast.Module, guide: str, notice: str) -> int:
    names = _report_names(tree)
    titles = _renderer_titles(notice)
    labels = _doc_check_labels(guide)
    renderer_names = [name for name, _ in titles]
    if renderer_names != names:
        raise ValueError(f"桌面 CHECK_TITLES 与内核检查项顺序不一致：内核 {names}，桌面 {renderer_names}")
    renderer_labels = [label for _, label in titles]
    if renderer_labels != labels:
        raise ValueError(f"使用指南检查项与桌面标签不一致：桌面 {renderer_labels}，文档 {labels}")
    kernel_titles = _titles(tree, "_CHECK_TITLES")
    if kernel_titles != dict(titles):
        raise ValueError(f"内核 _CHECK_TITLES 与桌面 CHECK_TITLES 不一致：内核 {kernel_titles}，桌面 {dict(titles)}")
    return len(names) * 3


def _setup_codes(emitted: set[str], setup: str) -> int:
    """安装指南的检查结果表供 Agent 对照；表内检查码必须由内核实际产出。"""
    lines = setup.splitlines()
    try:
        start = lines.index(SETUP_TABLE)
    except ValueError:
        raise ValueError("安装指南缺少检查结果表格") from None
    codes: list[str] = []
    prefixes: list[str] = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        cell = line.strip().strip("|").split("|")[0]
        codes.extend(TICKED_CODE.findall(cell))
        prefixes.extend(SETUP_WILDCARD.findall(cell))
    if not codes:
        raise ValueError("安装指南检查结果表格没有检查码")
    if len(codes) != len(set(codes)) or len(prefixes) != len(set(prefixes)):
        raise ValueError("安装指南检查结果表格有重复检查码")
    stale = sorted(set(codes) - emitted)
    if stale:
        raise ValueError("安装指南检查结果表格残留内核未产出的检查码：" + "、".join(stale))
    for prefix in prefixes:
        if not any(code.startswith(prefix) for code in emitted):
            raise ValueError(f"安装指南检查结果表格的通配 {prefix}* 未匹配任何内核检查码")
    return len(codes) + len(prefixes)


def _strict_exit(entry: str, guide: str) -> int:
    """严格模式只改变退出码：报告先输出，错误优先于警告，且只能与 --check 一起使用。"""
    position = -1
    for fragment in STRICT_ORDERED:
        if entry.count(fragment) != 1:
            raise ValueError(f"__main__.py 的严格模式片段缺失或重复：{fragment.splitlines()[0]}")
        found = entry.index(fragment)
        if found < position:
            raise ValueError(f"__main__.py 的严格模式片段顺序不符：{fragment.splitlines()[0]}")
        position = found
    if STRICT_GUIDE not in guide:
        raise ValueError("使用指南缺少严格模式三种退出码的说明")
    # 状态目录非空与端点校验必须先于自检与索引修复：相同参数下自检结论要与实际启动一致。
    position = -1
    for fragment in LISTEN_ORDERED:
        if entry.count(fragment) != 1:
            raise ValueError(f"__main__.py 的参数前置校验片段缺失或重复：{fragment}")
        found = entry.index(fragment)
        if found < position:
            raise ValueError(f"__main__.py 的参数前置校验必须位于自检与索引修复之前：{fragment}")
        position = found
    return len(STRICT_ORDERED) + 1 + len(LISTEN_ORDERED)


def _docs_codes(tree: ast.Module, config_tree: ast.Module, guide: str, setup: str) -> int:
    diagnostics = _assignment(config_tree, "_DIAGNOSTICS")
    diagnostic_codes = {key.value for key in diagnostics.keys
                        if isinstance(key, ast.Constant) and isinstance(key.value, str)}
    options = _assignment(tree, "_RUNTIME_OPTIONS")
    runtime_codes = {entry.elts[0].value for entry in options.elts
                     if isinstance(entry, ast.Tuple) and entry.elts
                     and isinstance(entry.elts[0], ast.Constant)}
    if not diagnostic_codes or not runtime_codes:
        raise ValueError("模型配置诊断或运行参数表为空")
    tables = {
        "模型配置错误码": diagnostic_codes,
        "目录错误码": _state_error_codes(tree),
        "运行参数错误码": runtime_codes,
    }
    for header, label in DOC_TABLES:
        listed = _table(guide, header, label)
        if listed != tables[label]:
            missing = sorted(tables[label] - listed)
            stale = sorted(listed - tables[label])
            raise ValueError(f"使用指南{label}与内核不一致：缺少 {missing}，残留 {stale}")
    emitted = _literal_codes(tree) | diagnostic_codes | runtime_codes
    missing = sorted(emitted - set(TICKED_CODE.findall(guide)))
    if missing:
        raise ValueError("使用指南缺少检查码：" + "、".join(missing))
    return len(emitted) + _setup_codes(emitted, setup)


def _blank_json_config(capabilities: str, compaction: str, application: str) -> int:
    """空值或只有空白的 JSON 配置按未设置处理；占位行不能变成无效配置阻挡启动。"""
    checked = _expect((
        "if raw is _UNSET:\n            return cls()",
        'if isinstance(raw, str) and not raw.strip():\n            return cls()',
    ), capabilities, "capabilities.from_environment")
    if capabilities.find("if isinstance(raw, str) and not raw.strip():") > capabilities.find("json.loads(raw"):
        raise ValueError("模型容量的空白判定必须先于 JSON 解析")
    checked += 1
    checked += _expect((
        'raw = os.environ.get("BOSS_HARNESS_COMPACTION")',
        "if raw is None or not raw.strip():",
    ), compaction, "compaction.from_environment")
    compaction_environment = compaction[compaction.find('raw = os.environ.get("BOSS_HARNESS_COMPACTION")'):]
    if compaction_environment.find("if raw is None or not raw.strip():") > compaction_environment.find("json.loads(raw"):
        raise ValueError("自动压缩的空白判定必须先于 JSON 解析")
    checked += 1
    checked += _expect((
        'raw = os.environ.get("BOSS_HARNESS_PRECOMPACTION")',
        "if not raw or not raw.strip():",
    ), compaction, "PrecompactionPolicy.from_environment")
    precompaction_environment = compaction[compaction.find('raw = os.environ.get("BOSS_HARNESS_PRECOMPACTION")'):]
    if precompaction_environment.find("if not raw or not raw.strip():") > precompaction_environment.find("json.loads(raw"):
        raise ValueError("后台预压缩的空白判定必须先于 JSON 解析")
    checked += 1
    checked += _expect((
        'configured_compaction = (os.environ.get("BOSS_HARNESS_COMPACTION") or "").strip()',
        'else "environment" if configured_compaction',
    ), application, "autoCompactionSource 判定")
    if '"BOSS_HARNESS_COMPACTION" in os.environ' in application:
        raise ValueError("autoCompactionSource 不得按变量是否存在判定环境来源")
    return checked + 1


def _blank_runtime_limits(application: str, retry: str) -> int:
    """审批期限与重试配置只含空白时按未设置处理，不再当作显式无效值告警。"""
    segment = _function_source(_parse(application, APPLICATION), application,
                               "approval_timeout_from_environment")
    checked = _expect(('raw = source.get("BOSS_HARNESS_APPROVAL_TIMEOUT")',
                       "if raw is None or not raw.strip():"),
                      segment, "approval_timeout_from_environment")
    if 'raw == ""' in segment:
        raise ValueError("审批期限不得只把空字符串当作未设置")
    retry_segment = _function_source(_parse(retry, RETRY), retry, "retry_settings_from_environment")
    checked += _expect(('raw_attempts = source.get("BOSS_HARNESS_RETRY_ATTEMPTS")',
                        "if raw_attempts is None or not raw_attempts.strip():",
                        'raw_base_ms = source.get("BOSS_HARNESS_RETRY_BASE_MS")',
                        "if raw_base_ms is None or not raw_base_ms.strip():"),
                       retry_segment, "retry_settings_from_environment")
    if 'raw == ""' in retry_segment:
        raise ValueError("重试配置不得只把空字符串当作未设置")
    return checked + 1


def _blank_numeric_limits(turn_limits: str, resources: str) -> int:
    """数值上限先去空白再判空与校验：空值或只有空白用默认值，合法数字照常生效。"""
    checked = _expect((
        'raw = os.environ.get("BOSS_HARNESS_MAX_MODEL_REQUESTS")',
        'value = "" if raw is None else raw.strip()',
        "if not value:\n        return DEFAULT_MAX_MODEL_REQUESTS",
        'if len(value) > 2 or re.fullmatch(r"[1-9][0-9]?", value) is None:',
        "return model_request_limit(int(value))",
    ), turn_limits, "turn_limits")
    if "len(raw) > 2" in turn_limits:
        raise ValueError("BOSS_HARNESS_MAX_MODEL_REQUESTS 必须先去空白再检查长度")
    checked += 1
    checked += _expect((
        'value = (os.environ.get(name) or "").strip()',
        "if not value:\n            return default",
        "if len(value) > 19 or not value.isascii() or not value.isdecimal():",
        "limit = int(value)",
    ), resources, "AttachmentStore._read_limit")
    if "not raw or len(raw) > 19" in resources:
        raise ValueError("附件存储上限必须先去空白再检查长度")
    return checked + 1


# 孙进程持管道时 close 不触发的回收行为驱动：把真实 startupCheck.ts 的 spawn
# 替换为可控假进程，close 被无限期阻断，验证 kill 后限时强制释放队列槽位。
_SLOT_RECLAIM_DRIVER = r"""
import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import { runStartupCheck, __setSpawn, __probe } from "./startupCheck.ts";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

class FakeChild extends EventEmitter {
  stdout = new PassThrough();
  exitCode: number | null = null;
  signalCode: string | null = null;
  killed = false;
  private closeEmitted = false;
  killBlockClose: boolean;
  constructor(killBlockClose: boolean) { super(); this.killBlockClose = killBlockClose; }
  kill(_sig?: string): boolean {
    this.killed = true; this.signalCode = "SIGKILL";
    if (!this.killBlockClose) this.emitClose();
    return true;
  }
  emitClose(): void {
    if (this.closeEmitted) return;
    this.closeEmitted = true; this.stdout.end(); this.emit("close", this.exitCode);
  }
}

let nextBlockClose = true;
const made: FakeChild[] = [];
__setSpawn(() => { const child = new FakeChild(nextBlockClose); made.push(child); return child as never; });

const REPORT = JSON.stringify({
  schemaVersion: 1, ok: true,
  checks: [{ name: "x", status: "ok", code: "X_OK", message: "m", hint: "h" }],
});

async function main() {
  const out: Record<string, unknown> = {};

  // 场景一：close 被孙进程无限期阻断。finish 触发 kill 后限时强制释放，
  // 后续排队的自检必须在有限时间内启动并完成，不能因 close 缺失而永久卡死。
  nextBlockClose = true;
  const ac = new AbortController();
  const first = runStartupCheck({ command: "x", args: [], env: {} } as never, ac.signal);
  await sleep(20);
  ac.abort();
  const firstResult = await first;
  out.firstDiagnosis = firstResult;
  out.firstKilled = made[0]?.killed === true;
  const startedAt = Date.now();
  const second = runStartupCheck({ command: "x", args: [], env: {} } as never);
  const deadline = Date.now() + 4000;
  while (made.length < 2 && Date.now() < deadline) await sleep(20);
  out.secondStartedAfterMs = made.length >= 2 ? Date.now() - startedAt : -1;
  made[1].stdout.write(REPORT);
  made[1].emitClose();
  const secondResult = await second;
  out.secondOk = (secondResult as { ok?: boolean }).ok === true;
  out.probeAfterSecond = __probe();

  // 场景二：正常 close 路径（未阻断）仍按现有逻辑释放，且无重复释放。
  nextBlockClose = false;
  const third = runStartupCheck({ command: "x", args: [], env: {} } as never);
  made[2].stdout.write(REPORT);
  made[2].emitClose();
  const thirdResult = await third;
  out.thirdOk = (thirdResult as { ok?: boolean }).ok === true;
  out.probeAfterThird = __probe();

  console.log(JSON.stringify(out));
}

main().then(() => process.exit(0)).catch((error) => { console.error(error); process.exit(1); });
"""


def _slot_reclaim_guard() -> int:
    """用真实桌面模块驱动 close 缺失场景：限时强制释放队列槽位，正常路径不受影响。"""
    node = shutil.which("node")
    if node is None:
        raise ValueError("未找到 node，无法核对 close 缺失时的槽位回收行为")
    desktop = _read(DESKTOP)
    # 仅改写类型与 spawn 注入点，保留 finish / close / release 的真实回收逻辑。
    module = desktop.replace(
        'import type { StartupCheckEntry, StartupDiagnosis } from "@boss-harness/protocol";',
        "type StartupCheckEntry = any; type StartupDiagnosis = any;",
    )
    module = module.replace(
        'import { spawn, type ChildProcess } from "node:child_process";',
        'import type { ChildProcess } from "node:child_process";\n'
        "let spawnImpl: ((...a: unknown[]) => ChildProcess) | null = null;\n"
        "export function __setSpawn(fn: (...a: unknown[]) => ChildProcess) { spawnImpl = fn; }\n"
        "const spawn = ((...a: unknown[]) => (spawnImpl as any)(...a)) as any;",
    )
    module += (
        "\nexport function __probe(): { pending: number; active: boolean } "
        "{ return { pending: pendingStartupChecks.length, active: activeStartupCheck !== null }; }\n"
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        folder = Path(directory)
        (folder / "startupCheck.ts").write_text(module, encoding="utf-8")
        (folder / "driver.ts").write_text(_SLOT_RECLAIM_DRIVER, encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(folder)}
        try:
            result = subprocess.run(
                [node, str(folder / "driver.ts")], capture_output=True, text=True,
                timeout=30, env=env, cwd=str(folder),
            )
        except subprocess.TimeoutExpired:
            raise ValueError("close 缺失回收驱动超时") from None
    if result.returncode != 0:
        raise ValueError(f"close 缺失回收驱动失败：{(result.stderr or result.stdout).strip()[:400]}")
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    if not lines:
        raise ValueError(f"close 缺失回收驱动没有输出结果：{result.stdout.strip()[:200]}")
    outcome = json.loads(lines[-1])
    if outcome.get("firstDiagnosis", {}).get("kind") != "unavailable":
        raise ValueError(f"close 阻断场景的首个自检诊断不符：{outcome.get('firstDiagnosis')!r}")
    if outcome.get("firstKilled") is not True:
        raise ValueError("close 阻断场景下首进程未被 kill")
    started_after = outcome.get("secondStartedAfterMs")
    if not isinstance(started_after, int) or not (0 < started_after <= 4000):
        raise ValueError(f"close 缺失时队列槽位未在有限时间内释放：{started_after!r} 毫秒")
    if outcome.get("secondOk") is not True:
        raise ValueError(f"强制释放后的后续自检未完成：{outcome!r}")
    if outcome.get("thirdOk") is not True:
        raise ValueError(f"正常 close 路径的自检未完成：{outcome!r}")
    for key in ("probeAfterSecond", "probeAfterThird"):
        probe = outcome.get(key)
        if not isinstance(probe, dict) or probe.get("pending") != 0 or probe.get("active") is not False:
            raise ValueError(f"自检队列未随结论清空，存在重复或泄漏：{key}={probe!r}")
    return 6


def check_startup_diagnostics() -> tuple[int, int]:
    desktop = _read(DESKTOP)
    guards = _expect(DESKTOP_FRAGMENTS, desktop, "startupCheck.ts")
    match = DESKTOP_LIMIT.search(desktop)
    if match is None:
        raise ValueError("startupCheck.ts 缺少 MAX_TEXT_LENGTH")
    limit = int(match.group(1))
    if not 0 < limit <= 4096:
        raise ValueError("startupCheck.ts 的 MAX_TEXT_LENGTH 超出可核对范围")
    guards += 1
    guards += _expect(PROTOCOL_FRAGMENTS, _read(PROTOCOL), "协议 StartupCheckEntry")
    startup = _read(STARTUP)
    startup_tree = _parse(startup, STARTUP)
    guards += _expect(STARTUP_FRAGMENTS, startup, "startup_check.py")
    config_source = _read(CONFIG_ERRORS)
    config_tree = _parse(config_source, CONFIG_ERRORS)
    checked = _check_calls(startup_tree, _parents(startup_tree), limit)
    checked += _runtime_options(startup_tree, limit)
    checked += _runtime_order(startup_tree, _parse(_read(APPLICATION), APPLICATION))
    checked += _hint_constants(startup_tree, limit)
    checked += _text_output(startup_tree, startup, limit)
    checked += _warning_order(startup_tree, startup)
    checked += _repo_walk(startup_tree, startup)
    checked += _state_dir_defaults(_read(ENTRY))
    checked += _max_tokens(_read(PROVIDER))
    codex = _read(CODEX_CONFIG)
    checked += _expect((
        'if tomllib is None:',
        'raise ModelConfigError("MODEL_CODEX_TOML_UNAVAILABLE")',
    ), _function_source(_parse(codex, CODEX_CONFIG), codex, "load_profile"), "load_profile")
    checked += _runtime_scope(_read(USER_GUIDE))
    checked += _blank_json_config(_read(CAPABILITIES), _read(COMPACTION), _read(APPLICATION))
    checked += _blank_numeric_limits(_read(TURN_LIMITS), _read(RESOURCES))
    checked += _blank_runtime_limits(_read(APPLICATION), _read(RETRY))
    checked += _diagnostics(config_tree, limit)
    checked += _endpoint_boundaries(startup_tree, startup)
    guide = _read(USER_GUIDE)
    checked += _docs_codes(startup_tree, config_tree, guide, _read(SETUP_GUIDE))
    checked += _strict_exit(_read(ENTRY), guide)
    checked += _names_consistency(startup_tree, guide, _read(CONNECTION_NOTICE))
    checked += _conclusion_parity(startup_tree, _read(CONNECTION_NOTICE), _read(CONNECTION_SETTINGS))
    checked += _unicode_version_parity(desktop, _read(CONNECTION_NOTICE), _read(PROTOCOL))
    checked += _version_line_order(_read(CONNECTION_NOTICE))
    checked += _slot_reclaim_guard()
    return 9, guards + checked


def _expect_value(actual: object, expected: object, label: str) -> None:
    if actual != expected:
        raise ValueError(f"启动自检行为变化 {label}：期望 {expected!r}，实际 {actual!r}")


def _report(checks: list[dict[str, str]]) -> dict:
    return {"version": "0.2.0", "protocolVersion": "0.2.0", "pythonVersion": "3.12.0",
            "unicodeVersion": "15.0.0", "checks": checks}


def _unicode_version_parity(desktop: str, notice: str, protocol: str) -> int:
    """内核生成、桌面解析、渲染展示三处的 Unicode 版本字段必须同名同形。"""
    checked = _expect((
        "const unicodeVersion = report.unicodeVersion;",
        "if (unicodeVersion !== undefined && !plainText(unicodeVersion)) return null;",
        "...(unicodeVersion !== undefined ? { unicodeVersion } : {}),",
    ), desktop, "startupCheck.ts unicodeVersion")
    checked += _expect((
        'typeof raw.unicodeVersion === "string" && raw.unicodeVersion',
        "...(unicodeVersion ? { unicodeVersion } : {}),",
        "diagnosis.unicodeVersion ? `Unicode ${diagnosis.unicodeVersion}` : \"\"",
    ), notice, "connectionNotice.ts unicodeVersion")
    checked += _expect(("unicodeVersion?: string",), protocol, "协议 unicodeVersion")
    return checked


def _version_line_order(notice: str) -> int:
    """CLI 与桌面的版本行字段顺序必须一致；任一端增删或调序都要被发现。"""
    start = notice.find("export function startupReportMeta")
    if start < 0:
        raise ValueError("connectionNotice.ts 缺少 startupReportMeta")
    end = notice.find("\n}\n", start)
    if end < 0:
        raise ValueError("startupReportMeta 缺少结束括号")
    labels = {"version": "内核", "protocolVersion": "协议",
              "pythonVersion": "Python", "unicodeVersion": "Unicode"}
    desktop = tuple(labels.get(field, field) for field in
                    re.findall(r"diagnosis\.([A-Za-z]+) \? `", notice[start:end]))
    line = render_text(_report([])).splitlines()[1]
    terminal = tuple(label for label in labels.values() if label in line)
    expected = ("内核", "协议", "Python", "Unicode")
    if desktop != expected or terminal != expected:
        raise ValueError(f"版本行字段顺序不一致：桌面 {desktop}，终端 {terminal}")
    return 2


def _behavior_checks() -> int:
    invalid = "diagnostic-sample-invalid"
    parsers = (
        ("BOSS_HARNESS_STEERING_MODE", "STEERING_MODE_INVALID"),
        ("BOSS_HARNESS_MAX_MODEL_REQUESTS", "MAX_MODEL_REQUESTS_INVALID"),
        ("BOSS_HARNESS_MAX_ATTACHMENT_STORAGE_BYTES", "ATTACHMENT_STORAGE_LIMIT_INVALID"),
        ("BOSS_HARNESS_MODEL_LIMITS", "MODEL_LIMITS_INVALID"),
        ("BOSS_HARNESS_COMPACTION", "COMPACTION_CONFIG_INVALID"),
        ("BOSS_HARNESS_PRECOMPACTION", "PRECOMPACTION_CONFIG_INVALID"),
    )
    approval = "BOSS_HARNESS_APPROVAL_TIMEOUT"
    retries = "BOSS_HARNESS_RETRY_ATTEMPTS"
    delay = "BOSS_HARNESS_RETRY_BASE_MS"
    cases = [(key, {key: invalid}, "error", code) for key, code in parsers]
    steering, steering_error = parsers[0]
    variables = [key for key, _ in parsers[1:]] + [approval, retries, delay]
    cases.extend((
        ("未设置", {}, "ok", "RUNTIME_OPTIONS_VALID"),
        ("空白回退", {steering: "", **dict.fromkeys(variables, " \t")}, "ok", "RUNTIME_OPTIONS_VALID"),
        ("转向模式保留空白校验", {steering: " all "}, "error", steering_error),
        ("有效配置", {"BOSS_HARNESS_STEERING_MODE": "one-at-a-time", "BOSS_HARNESS_MAX_MODEL_REQUESTS": "64",
                    "BOSS_HARNESS_MAX_ATTACHMENT_STORAGE_BYTES": "1024", "BOSS_HARNESS_MODEL_LIMITS": "{}",
                    "BOSS_HARNESS_COMPACTION": '{"enabled":false}', approval: "60", retries: "1", delay: "0"},
         "ok", "RUNTIME_OPTIONS_VALID"),
        ("审批期限回退", {approval: invalid}, "warning", "APPROVAL_TIMEOUT_DEFAULTED"),
        ("重试次数回退", {retries: invalid}, "warning", "RETRY_CONFIG_DEFAULTED"),
        ("重试退避越界", {delay: "-17"}, "warning", "RETRY_CONFIG_DEFAULTED"),
        ("审批警告优先", {approval: invalid, retries: invalid}, "warning", "APPROVAL_TIMEOUT_DEFAULTED"),
        ("解析错误优先", {"BOSS_HARNESS_COMPACTION": invalid, approval: invalid, retries: invalid},
         "error", "COMPACTION_CONFIG_INVALID"),
    ))
    for index, (key, code) in enumerate(parsers[:-1]):
        next_key, _ = parsers[index + 1]
        cases.append((f"{key} 先于 {next_key}", {key: invalid, next_key: invalid}, "error", code))

    conclusions = {"ok": "通过", "warning": "通过，1 项警告", "error": "发现 1 个错误"}
    checks = {}
    for label, environment, status, code in cases:
        with patch.dict(os.environ, environment, clear=True):
            check = _runtime_check()
        _expect_value((check["name"], check["status"], check["code"]), ("runtimeOptions", status, code), label)
        report = _report([check])
        text = render_text(report)
        _expect_value(text.splitlines()[0], f"本地配置自检：{conclusions[status]}", f"{label}终端结论")
        _expect_value(f"运行参数（{code}）" in text, True, f"{label}终端标题")
        if invalid in json.dumps(report, ensure_ascii=False) or invalid in text:
            raise ValueError(f"{label}报告包含无效配置原文")
        checks[status] = check
    version_line = render_text(_report([checks["ok"]])).splitlines()[1]
    _expect_value(version_line, "内核 0.2.0 · 协议 0.2.0 · Python 3.12.0 · Unicode 15.0.0", "文本版本行")
    legacy = _report([checks["ok"]])
    legacy.pop("unicodeVersion")
    _expect_value(render_text(legacy).splitlines()[1], "内核 0.2.0 · 协议 0.2.0 · Python 3.12.0", "旧报告版本行")
    empty_unicode = _report([checks["ok"]])
    empty_unicode["unicodeVersion"] = ""
    _expect_value(render_text(empty_unicode).splitlines()[1], "内核 0.2.0 · 协议 0.2.0 · Python 3.12.0", "空 Unicode 字段")
    with tempfile.TemporaryDirectory() as directory:
        generated = startup_report(lambda: ModelConfig(provider="none"), state_dir=Path(directory))
    _expect_value(generated["unicodeVersion"], unicodedata.unidata_version, "报告的 Unicode 版本")
    _expect_value(f"Unicode {unicodedata.unidata_version}" in render_text(generated), True, "文本 Unicode 版本")
    mixed = render_text(_report([checks["warning"], checks["error"]]))
    _expect_value(mixed.splitlines()[0], "本地配置自检：发现 1 个错误、1 项警告", "错误与警告并存")

    # 缺依赖与配置解析失败必须分开归码，且都不回显异常原文。
    import_failure = _model_check(lambda: (_ for _ in ()).throw(ModuleNotFoundError("secret-runtime-module")),
                                  "", None)
    _expect_value((import_failure["name"], import_failure["status"], import_failure["code"]),
                  ("model", "error", "MODEL_RUNTIME_DEPENDENCY_MISSING"), "模型读取缺依赖")
    _expect_value("secret-runtime-module" in json.dumps(import_failure, ensure_ascii=False), False,
                  "缺依赖不回显模块名")
    config_failure = _model_check(lambda: (_ for _ in ()).throw(ValueError("secret-config-value")), "", None)
    _expect_value((config_failure["status"], config_failure["code"]), ("error", "MODEL_CONFIG_INVALID"),
                  "模型解析失败保持原归码")
    with patch("boss_harness.startup_check.sys.version_info", (3, 10, 14)):
        low_python = _python_check()
    _expect_value((low_python["name"], low_python["status"], low_python["code"]),
                  ("python", "warning", "PYTHON_VERSION_LOW"), "Python 低于 3.11")
    with patch("boss_harness.startup_check.sys.version_info", (3, 11, 0)):
        good_python = _python_check()
    _expect_value((good_python["name"], good_python["status"], good_python["code"]),
                  ("python", "ok", "PYTHON_VERSION_VALID"), "Python 满足 3.11")
    with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
        state = Path(directory)
        _expect_value(_state_check(state)["code"], "STATE_DIRECTORY_VALID", "无锁无残留状态目录通过")
        _expect_value((state / ".owner.lock").exists(), False, "自检不创建占用锁")
        lock_path = state / ".owner.lock"
        lock_path.write_bytes(b"")
        import fcntl
        holder = os.open(lock_path, os.O_RDWR)
        try:
            fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _expect_value(_state_directory_owned(state), True, "只读探测发现占用锁")
            owned = _state_check(state)
        finally:
            os.close(holder)
        _expect_value((owned["status"], owned["code"]), ("error", "STATE_DIRECTORY_OWNED"),
                      "占用锁报目录错误")
        _expect_value(lock_path.read_bytes(), b"", "占用锁探测不改写锁文件")
        _expect_value(_state_directory_owned(state), False, "锁释放后可探测")
        repair = state / "repairs" / "20260101T000000Z-abcd1234"
        repair.mkdir(parents=True)
        (repair / "intent.json").write_text("[\"state.sqlite3\"]\n", encoding="utf-8")
        _expect_value(_state_check(state)["code"], "STATE_REPAIR_INTERRUPTED", "缺完成清单的修复残留")
        (repair / "manifest.json").write_text("[]\n", encoding="utf-8")
        _expect_value(_state_check(state)["code"], "STATE_DIRECTORY_VALID", "有完成清单的修复残留通过")
    return len(cases) + 19


def _boundary_checks() -> int:
    cases = 0
    for host, expected in (
        ("127.0.0.1", True),
        ("127.1.2.3", True),
        ("127.1", True),
        ("127.000.000.001", True),
        ("127.evil.example", False),
        ("127.0.0.1.example.com", False),
        ("127." + "1" * 5000, False),
        ("localhost", True),
        ("LOCALHOST.", True),
        ("::1", True),
        ("[::1]", False),
        ("0.0.0.0", False),
        ("host.docker.internal", False),
        ("", False),
        ("localhost.evil", False),
    ):
        _expect_value(_is_loopback_host(host), expected, f"回环 {host!r}")
        cases += 1
    for url, expected in (
        (None, False),
        ("https://api.example.com", False),
        ("http://localhost:1", False),
        ("http://127.0.0.1:8000", False),
        ("http://[::1]:8000", False),
        ("http://api.example.com", True),
        ("http://127.evil.example", True),
        ("  http://example.com  ", True),
        ("HTTP://EXAMPLE.COM", True),
        ("example.com", False),
        ("http://[::1", False),
        ("ftp://example.com", False),
        ("http://0.0.0.0:1", True),
        ("http://LOCALHOST.:8000", False),
    ):
        _expect_value(_insecure_base_url(url), expected, f"明文端点 {url!r}")
        cases += 1
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        (root / "a").mkdir()
        (root / "b").mkdir()
        for label, left, right, expected in (
            ("相同", root, root, True),
            ("子目录", root / "a", root, True),
            ("反向", root, root / "a", True),
            ("兄弟", root / "a", root / "b", False),
            ("点点", root / "a" / "..", root, True),
        ):
            _expect_value(_directories_overlap(left, right), expected, f"目录重叠 {label}")
            cases += 1
    return cases


def main() -> int:
    try:
        paths, guards = check_startup_diagnostics()
        scenarios = _behavior_checks()
        boundaries = _boundary_checks()
    except (ValueError, SyntaxError) as error:
        print(f"启动自检字段核对失败，{error}", file=sys.stderr)
        return 2
    print(f"启动自检字段一致：{paths} 条读取路径、{guards} 项结构防护、"
          f"{scenarios} 个行为场景、{boundaries} 项端点与目录边界")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
