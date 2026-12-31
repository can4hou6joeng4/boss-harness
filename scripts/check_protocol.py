#!/usr/bin/env python3
"""核对内核注册表与协议常量，成功时输出各类常量数量。"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "packages/protocol/src/index.ts"
PROTOCOL_PY = "harness/src/boss_harness/protocol.py"
APPLICATION = "harness/src/boss_harness/application.py"
CAPABILITIES = "harness/src/boss_harness/models/capabilities.py"
EXPORT = "harness/src/boss_harness/session_export.py"
SECURITY = "apps/desktop/src/main/security.ts"
DESKTOP_SETTINGS = "apps/desktop/src/main/modelSettings.ts"
SOURCE_ROOT = "harness/src/boss_harness"
APP_CLIENT = "packages/app-client/src"
DESKTOP_ROOT = "apps/desktop/src"
RPC = "harness/src/boss_harness/rpc.py"
ENTRY = "harness/src/boss_harness/__main__.py"
APP_CLIENT_INDEX = "packages/app-client/src/index.ts"
FRAME_DEFAULT = re.compile(r"maxFrameBytes \?\?\s*(\d+(?:\s*\*\s*\d+)*)")
QUEUE_DEFAULT = re.compile(r"maxQueuedBytes \?\?\s*(\d+(?:\s*\*\s*\d+)*)")
EMITTERS = frozenset({"emit", "emit_until", "_emit_committed", "notify", "notify_event"})
METHOD_LITERAL = re.compile(r'method\s*(?:[!=]==?|:)\s*"([^"]+/[^"]*)"')
PROTOCOL_DEFAULT = re.compile(r'protocolVersion\s*\?\?\s*"(\d+\.\d+\.\d+)"')
WORKSPACE_IMPORT = re.compile(r'(?:from\s+|import\(\s*)"(@boss-harness/[^"]+)"')
# 内核经变量或元组发送、静态扫描无法识别的通知。新增此类路径时在此显式登记。
DYNAMIC_KERNEL_NOTIFICATIONS = frozenset({"thread/deleted", "turn/completed"})
# 经协议暴露、但不向渲染层开放的方法；由主进程或其它非渲染层宿主调用。新增此类方法时在此显式登记。
MAIN_ONLY_METHODS = frozenset({
    "initialize", "initialized", "shutdown",
    "platform/login/start", "platform/login/read", "platform/login/complete", "platform/login/cancel",
    "thread/export", "context/compact", "attachment/add", "attachment/read",
})
# 协议保留但明确禁止重新暴露给渲染层的遗留方法。即使登记为非渲染层方法，也不得回到渲染层白名单。
FORBIDDEN_RENDERER_METHODS = frozenset({
    "context/compact", "attachment/add", "attachment/read",
})


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _protocol_constants(text: str, name: str) -> set[str]:
    match = re.search(rf"export const {name} = \{{(.*?)\}} as const;", text, re.DOTALL)
    if match is None:
        raise ValueError(f"{PROTOCOL} 缺少 {name}")
    values = set(re.findall(r':\s*"([^"]+)"', match.group(1)))
    if not values:
        raise ValueError(f"{PROTOCOL} 的 {name} 没有常量")
    return values


def _desktop_methods(text: str, name: str) -> set[str]:
    match = re.search(rf"const {name} = new Set\(\[(.*?)\]\);", text, re.DOTALL)
    if match is None:
        raise ValueError(f"{SECURITY} 缺少 {name}")
    values = set(re.findall(r'"([^"]+)"', match.group(1)))
    if not values:
        raise ValueError(f"{SECURITY} 的 {name} 没有方法")
    return values


def _check_forbidden_renderer(
    client: set[str],
    renderer: set[str],
    thread: set[str],
    main_only: frozenset[str] = MAIN_ONLY_METHODS,
) -> int:
    outside = FORBIDDEN_RENDERER_METHODS - client
    if outside:
        raise ValueError("显式不可暴露方法不在协议中：" + "、".join(sorted(outside)))
    unregistered = FORBIDDEN_RENDERER_METHODS - main_only
    if unregistered:
        raise ValueError("显式不可暴露方法未登记为非渲染层宿主方法：" + "、".join(sorted(unregistered)))
    exposed_renderer = FORBIDDEN_RENDERER_METHODS & renderer
    if exposed_renderer:
        raise ValueError(
            "不可暴露方法不得出现在渲染层白名单（RENDERER_METHODS）："
            + "、".join(sorted(exposed_renderer))
        )
    exposed_thread = FORBIDDEN_RENDERER_METHODS & thread
    if exposed_thread:
        raise ValueError(
            "不可暴露方法不得出现在渲染层线程白名单（THREAD_METHODS）："
            + "、".join(sorted(exposed_thread))
        )
    return 4


def _probe_forbidden_renderer(client: set[str], renderer: set[str], thread: set[str]) -> int:
    """把禁暴露方法注入两份白名单，确认校验会明确拒绝重新暴露。"""
    checked = 0
    for label, candidate_renderer, candidate_thread in (
        ("RENDERER_METHODS", renderer | FORBIDDEN_RENDERER_METHODS, thread),
        ("THREAD_METHODS", renderer, thread | FORBIDDEN_RENDERER_METHODS),
    ):
        try:
            _check_forbidden_renderer(client, candidate_renderer, candidate_thread)
        except ValueError as error:
            message = str(error)
            if ("不可暴露方法不得出现在渲染层" not in message
                    or not all(method in message for method in FORBIDDEN_RENDERER_METHODS)):
                raise ValueError(f"不可暴露方法负向探针在 {label} 的拒绝原因不符：{message}") from None
            checked += 1
        else:
            raise ValueError(f"不可暴露方法负向探针未能拒绝 {label} 中的遗留入口")
    return checked


def _probe_renderer_validation(security: str) -> int:
    """加载真实 security.ts，确认附件 RPC 被白名单拒绝、恢复清单只接受无参请求。"""
    node = r"""
const { validateHarnessRequest } = await import("./security.ts");
function rejects(method, params) {
  try {
    validateHarnessRequest({ method, params });
    return false;
  } catch (error) {
    return String(error?.message || error) === "harness method is not exposed to the renderer";
  }
}
function rejectsWith(method, params, expected) {
  try {
    validateHarnessRequest({ method, params });
    return false;
  } catch (error) {
    return String(error?.message || error) === expected;
  }
}
function accepts(method, params) {
  try {
    const result = validateHarnessRequest({ method, params });
    return result?.method === method;
  } catch {
    return false;
  }
}
const checks = [
  rejects("attachment/add", { threadId: "th-1", path: "notes.txt" }),
  rejects("attachment/read", { threadId: "th-1", attachmentId: "a".repeat(32) }),
  rejects("context/compact", {}),
  accepts("config/read", {}),
  accepts("recovery/list", undefined),
  accepts("recovery/list", {}),
  rejectsWith("recovery/list", { threadId: "th-1" }, "recovery list does not accept params"),
];

// 恢复清单只读无参接口，渲染层不能借参数扩大查询范围。
if (!checks.every(Boolean)) {
  console.error(JSON.stringify(checks));
  process.exit(1);
}
console.log(`PASS ${checks.length}`);
"""
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(
            (ROOT / "packages/shared/src/index.ts").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (folder / "security.ts").write_text(
            security.replace('from "@boss-harness/shared"', 'from "./shared.ts"'),
            encoding="utf-8",
        )
        (folder / "probe.mjs").write_text(node, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(folder / "probe.mjs")],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("security.ts 渲染层附件方法探针超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "security.ts 渲染层附件方法探针失败"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    if "PASS 7" not in result.stdout:
        raise ValueError(f"security.ts 渲染层方法探针计数不符：{result.stdout.strip()}")
    return 4


def _check_desktop(client: set[str]) -> tuple[int, int]:
    security = _read(SECURITY)
    renderer = _desktop_methods(security, "RENDERER_METHODS")
    thread = _desktop_methods(security, "THREAD_METHODS")
    _check_forbidden_renderer(client, renderer, thread)
    _probe_forbidden_renderer(client, renderer, thread)
    _probe_renderer_validation(security)
    outside = renderer - client
    if outside:
        raise ValueError("RENDERER_METHODS 含协议之外的方法：" + "、".join(sorted(outside)))
    unlisted = client - renderer - MAIN_ONLY_METHODS
    if unlisted:
        raise ValueError("ClientMethods 中未暴露给渲染层且未登记为非渲染层宿主的方法：" + "、".join(sorted(unlisted)))
    promoted = MAIN_ONLY_METHODS - (client - renderer)
    if promoted:
        raise ValueError("非渲染层方法已暴露给渲染层或不在协议中：" + "、".join(sorted(promoted)))
    stray = thread - renderer
    if stray:
        raise ValueError("THREAD_METHODS 含未暴露给渲染层的方法：" + "、".join(sorted(stray)))
    return len(renderer), len(thread)


def _python_protocol_version() -> str:
    try:
        tree = ast.parse(_read(PROTOCOL_PY))
    except SyntaxError:
        raise ValueError(f"无法解析 {PROTOCOL_PY}") from None
    values = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        if any(isinstance(target, ast.Name) and target.id == "PROTOCOL_VERSION" for target in targets):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                values.append(node.value.value)
    if len(values) == 1 and values[0]:
        return values[0]
    raise ValueError(f"{PROTOCOL_PY} 必须包含唯一的顶层 PROTOCOL_VERSION 字符串声明")


def _typescript_protocol_version(text: str) -> str:
    match = re.search(r'export const PROTOCOL_VERSION = "([^"]+)";', text)
    if match is None:
        raise ValueError(f"{PROTOCOL} 缺少 PROTOCOL_VERSION")
    return match.group(1)


def _kernel_capabilities() -> set[str]:
    try:
        tree = ast.parse(_read(APPLICATION))
    except SyntaxError:
        raise ValueError(f"无法解析 {APPLICATION}") from None
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name != "on_initialize":
            continue
        for child in ast.walk(node):
            if not isinstance(child, ast.Dict):
                continue
            for key, value in zip(child.keys, child.values):
                if (isinstance(key, ast.Constant) and key.value == "capabilities"
                        and isinstance(value, ast.Dict)):
                    names = {
                        item.value for item in value.keys
                        if isinstance(item, ast.Constant) and isinstance(item.value, str)
                    }
                    if names:
                        return names
    raise ValueError(f"{APPLICATION} 未找到 on_initialize 的 capabilities 字典")


def _typescript_capabilities(text: str) -> set[str]:
    start = text.find("export interface InitializeResponse {")
    if start < 0:
        raise ValueError(f"{PROTOCOL} 缺少 InitializeResponse")
    marker = text.find("capabilities?: {", start)
    if marker < 0:
        raise ValueError(f"{PROTOCOL} 的 InitializeResponse 缺少 capabilities")
    tail = re.sub(r"/\*.*?\*/", "", text[marker:], flags=re.DOTALL)
    tail = re.sub(r"//.*", "", tail)
    opening = tail.find("{")
    depth = 0
    for index in range(opening, len(tail)):
        if tail[index] == "{":
            depth += 1
        elif tail[index] == "}":
            depth -= 1
            if depth == 0:
                names = set(re.findall(r"(\w+)\??:\s*boolean\b", tail[opening + 1:index]))
                if names:
                    return names
                break
    raise ValueError(f"{PROTOCOL} 的 capabilities 没有布尔字段")


def _check_capabilities(protocol: str) -> int:
    kernel = _kernel_capabilities()
    declared = _typescript_capabilities(protocol)
    if kernel != declared:
        raise ValueError("InitializeResponse.capabilities 与内核不一致：" + _describe(kernel - declared, declared - kernel))
    return len(kernel)


def _registered_methods() -> set[str]:
    try:
        tree = ast.parse(_read(APPLICATION))
    except SyntaxError:
        raise ValueError(f"无法解析 {APPLICATION}") from None
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name != "_register":
            continue
        for child in node.body:
            if (isinstance(child, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "methods" for target in child.targets)
                    and isinstance(child.value, ast.Dict)):
                methods = {
                    key.value for key in child.value.keys
                    if isinstance(key, ast.Constant) and isinstance(key.value, str)
                }
                if methods:
                    return methods
    raise ValueError(f"{APPLICATION} 未找到 _register() 的 methods 字典")


def _module_constants(tree: ast.Module) -> dict[str, str]:
    constants: dict[str, str] = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            constants[node.targets[0].id] = node.value.value
    return constants


def _called(value: ast.expr) -> str | None:
    if isinstance(value, ast.Attribute):
        return value.attr
    if isinstance(value, ast.Name):
        return value.id
    return None


def _is_server_request(value: ast.expr) -> bool:
    return (isinstance(value, ast.Attribute) and value.attr == "request"
            and isinstance(value.value, ast.Attribute) and value.value.attr == "server")


def _text(value: ast.expr, constants: dict[str, str]) -> str | None:
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value
    if isinstance(value, ast.Name):
        return constants.get(value.id)
    return None


def _static_messages() -> tuple[set[str], set[str]]:
    """扫描字面量或模块常量形式的消息；动态方法名无法静态核对。"""
    notifications: set[str] = set()
    requests: set[str] = set()
    for path in sorted((ROOT / SOURCE_ROOT).rglob("*.py")):
        relative = path.relative_to(ROOT).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            raise ValueError(f"无法解析 {relative}") from None
        constants = _module_constants(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            called = _called(node.func)
            if called in EMITTERS:
                message = _text(node.args[0], constants)
                if message and "/" in message:
                    notifications.add(message)
            elif called and called.startswith("_emit"):
                for argument in node.args:
                    message = _text(argument, constants)
                    if message and "/" in message:
                        notifications.add(message)
            elif _is_server_request(node.func):
                message = _text(node.args[0], constants)
                if message and "/" in message:
                    requests.add(message)
    return notifications, requests


def _host_notifications() -> set[str]:
    """宿主以字面量 `method` 发送的通知；动态方法名无法静态核对。"""
    messages: set[str] = set()
    try:
        for path in sorted((ROOT / APP_CLIENT).rglob("*.ts")):
            messages.update(re.findall(r'method:\s*"([^"]+)"', path.read_text(encoding="utf-8")))
    except OSError:
        raise ValueError(f"无法读取 {APP_CLIENT}") from None
    if not messages:
        raise ValueError(f"{APP_CLIENT} 未找到宿主通知字面量")
    return messages


def _desktop_method_literals() -> set[str]:
    """桌面比较或构造的协议方法字面量；类型判断等不含 ``/`` 的值不参与。"""
    literals: set[str] = set()
    try:
        paths = [*sorted((ROOT / DESKTOP_ROOT).rglob("*.ts")),
                 *sorted((ROOT / DESKTOP_ROOT).rglob("*.tsx"))]
        for path in paths:
            literals.update(METHOD_LITERAL.findall(path.read_text(encoding="utf-8")))
    except OSError:
        raise ValueError(f"无法读取 {DESKTOP_ROOT}") from None
    return literals


def _default_protocol_versions() -> list[tuple[str, str]]:
    """宿主与桌面不得为握手默认值另立协议版本字面量。"""
    found: list[tuple[str, str]] = []
    try:
        paths = [*sorted((ROOT / APP_CLIENT).rglob("*.ts")),
                 *sorted((ROOT / DESKTOP_ROOT).rglob("*.ts")),
                 *sorted((ROOT / DESKTOP_ROOT).rglob("*.tsx"))]
        for path in paths:
            for literal in PROTOCOL_DEFAULT.findall(path.read_text(encoding="utf-8")):
                found.append((path.relative_to(ROOT).as_posix(), literal))
    except OSError:
        raise ValueError("无法读取宿主或桌面源码") from None
    return found


def _workspace_dependencies() -> int:
    """工作区源码导入的 @boss-harness 包必须在其 package.json 中声明。"""
    try:
        root = json.loads(_read("package.json"))
    except (ValueError, json.JSONDecodeError):
        raise ValueError("无法解析根 package.json") from None
    patterns = root.get("workspaces") if isinstance(root, dict) else None
    if not isinstance(patterns, list) or not patterns:
        raise ValueError("根 package.json 缺少 workspaces")
    workspaces: list[Path] = []
    for pattern in patterns:
        if not isinstance(pattern, str) or not pattern:
            raise ValueError("根 package.json 的 workspaces 必须是字符串列表")
        workspaces.extend(sorted(path for path in ROOT.glob(pattern)
                                 if path.is_dir() and (path / "package.json").is_file()))
    if not workspaces:
        raise ValueError("根 package.json 的 workspaces 没有匹配到工作区")
    checked = 0
    for directory in workspaces:
        relative = directory.relative_to(ROOT).as_posix()
        try:
            manifest = json.loads((directory / "package.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise ValueError(f"无法解析 {relative}/package.json") from None
        name = manifest.get("name") if isinstance(manifest, dict) else None
        if not isinstance(name, str) or not name:
            raise ValueError(f"{relative}/package.json 缺少名称")
        declared: set[str] = set()
        for key in ("dependencies", "devDependencies"):
            values = manifest.get(key)
            if isinstance(values, dict):
                declared.update(values)
        imported: set[str] = set()
        source = directory / "src"
        if source.is_dir():
            try:
                for path in (*sorted(source.rglob("*.ts")), *sorted(source.rglob("*.tsx"))):
                    imported.update(WORKSPACE_IMPORT.findall(path.read_text(encoding="utf-8")))
            except OSError:
                raise ValueError(f"无法读取 {relative}/src") from None
        imported.discard(name)
        missing = imported - declared
        if missing:
            raise ValueError(f"{relative} 未声明工作区包依赖：" + "、".join(sorted(missing)))
        checked += len(imported)
    return checked


def _int_product(node: ast.AST) -> int | None:
    if isinstance(node, ast.Constant) and type(node.value) is int and node.value > 0:
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        left = _int_product(node.left)
        right = _int_product(node.right)
        if left is not None and right is not None:
            return left * right
    return None


def _module_int_constant(relative: str, name: str) -> int:
    try:
        tree = ast.parse(_read(relative))
    except SyntaxError:
        raise ValueError(f"无法解析 {relative}") from None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        if any(isinstance(target, ast.Name) and target.id == name for target in targets):
            value = _int_product(node.value)
            if value is None:
                raise ValueError(f"{relative} 的 {name} 必须是正整数常量表达式")
            return value
    raise ValueError(f"{relative} 缺少 {name}")


def _ts_product(literal: str) -> int:
    value = 1
    for part in literal.split("*"):
        value *= int(part.strip())
    return value


def _check_transport_limits() -> int:
    kernel = _module_int_constant(RPC, "MAX_FRAME_BYTES")
    text = _read(APP_CLIENT_INDEX)
    frames = sorted({_ts_product(value) for value in FRAME_DEFAULT.findall(text)})
    queues = sorted({_ts_product(value) for value in QUEUE_DEFAULT.findall(text)})
    if not frames:
        raise ValueError(f"{APP_CLIENT_INDEX} 缺少 maxFrameBytes 默认值")
    if frames != [kernel]:
        shown = "、".join(str(value) for value in frames)
        raise ValueError(f"app-client 帧上限 {shown} 与内核 MAX_FRAME_BYTES {kernel} 不一致")
    if not queues:
        raise ValueError(f"{APP_CLIENT_INDEX} 缺少 maxQueuedBytes 默认值")
    if len(queues) != 1:
        raise ValueError("app-client 的 maxQueuedBytes 默认值必须唯一")
    if queues[0] < kernel:
        raise ValueError(f"app-client 队列上限 {queues[0]} 不得小于帧上限 {kernel}")
    return 5


def _describe(missing: set[str], extra: set[str]) -> str:
    parts = []
    if missing:
        parts.append("缺少 " + "、".join(sorted(missing)))
    if extra:
        parts.append("多出 " + "、".join(sorted(extra)))
    return "；".join(parts)


def _check_error_redaction() -> int:
    """带文件名的 OSError 不得把本机路径写进错误响应或 stderr 诊断。"""
    text = _read(RPC)
    tree = ast.parse(text)
    function = next((node for node in tree.body
                     if isinstance(node, ast.FunctionDef) and node.name == "describe_failure"), None)
    if function is None:
        raise ValueError(f"{RPC} 缺少 describe_failure")
    body = ast.get_source_segment(text, function) or ""
    required = (
        "isinstance(exc, OSError)",
        "exc.filename is not None",
        "errno.errorcode.get(",
        "本地文件操作失败",
        "操作未完成",
    )
    missing = [fragment for fragment in required if fragment not in body]
    if missing:
        raise ValueError(f"{RPC} 的 describe_failure 缺少：" + "、".join(missing))
    reasons = ("ENOSPC", "EDQUOT", "EACCES", "EPERM", "EROFS", "EMFILE", "ENFILE", "ENOTDIR", "ENOENT")
    missing = [name for name in reasons if f'getattr(errno, "{name}", None)' not in text]
    if missing:
        raise ValueError(f"{RPC} 的错误原因未登记：" + "、".join(missing))
    if "redact_secrets(describe_failure(exc))" not in text:
        raise ValueError(f"{RPC} 的错误分发必须使用 describe_failure 后再脱敏")
    if "redact_secrets(str(exc))" in text:
        raise ValueError(f"{RPC} 不得直接把 str(exc) 作为错误响应")
    entry = _read(ENTRY)
    outputs = (
        "return redact_secrets(describe_failure(exc))",
        'print(f"[harness] 索引修复失败：{_failure_text(exc)}", file=sys.stderr)',
        'print(f"[harness] 启动失败（{type(exc).__name__}）：{_failure_text(exc)}", file=sys.stderr)',
        'print(f"[harness] 模型配置不可用（{type(exc).__name__}）：{_failure_text(exc)}", file=sys.stderr)',
        'print(f"[harness] 模型配置不可用（{exc.code}）：{_failure_text(exc)}", file=sys.stderr)',
        'print(f"[harness] 浏览器来源配置不可用（{type(exc).__name__}）：{_failure_text(exc)}", file=sys.stderr)',
    )
    missing = [fragment for fragment in outputs if entry.count(fragment) != 1]
    if missing:
        raise ValueError(f"{ENTRY} 的失败输出必须经过 _failure_text：" + "、".join(missing))
    raw = [line.strip() for line in entry.splitlines()
           if "file=sys.stderr" in line and ("{exc}" in line or "{describe_failure(exc)}" in line)]
    if raw:
        raise ValueError(f"{ENTRY} 不得把未脱敏的异常原文写到 stderr：" + "、".join(raw))
    return len(required) + len(reasons) + 2 + len(outputs)


def _check_reasoning_efforts(protocol: str) -> int:
    """协议档位枚举与内核 REASONING_EFFORTS 必须同源，防止枚举漂移。"""
    match = re.search(r'export type ModelEffortChoice = ((?:"[^"]*"|\s|\|)+);', protocol)
    if match is None:
        raise ValueError(f"{PROTOCOL} 缺少 ModelEffortChoice")
    choice = set(re.findall(r'"([^"]*)"', match.group(1)))
    match = re.search(r'export const MODEL_EFFORT_LEVELS = \[(.*?)\] as const;', protocol, re.DOTALL)
    if match is None:
        raise ValueError(f"{PROTOCOL} 缺少 MODEL_EFFORT_LEVELS")
    levels = re.findall(r'"([^"]*)"', match.group(1))
    if not levels:
        raise ValueError(f"{PROTOCOL} 的 MODEL_EFFORT_LEVELS 没有档位")
    kernel = _read(CAPABILITIES)
    match = re.search(r'^REASONING_EFFORTS = \((.*)\)$', kernel, re.MULTILINE)
    if match is None:
        raise ValueError(f"{CAPABILITIES} 缺少 REASONING_EFFORTS")
    kernel_levels = set(re.findall(r'"([^"]*)"', match.group(1)))
    if not kernel_levels:
        raise ValueError(f"{CAPABILITIES} 的 REASONING_EFFORTS 没有档位")
    if set(levels) != kernel_levels:
        raise ValueError("MODEL_EFFORT_LEVELS 与内核 REASONING_EFFORTS 不一致：" + _describe(
            kernel_levels - set(levels), set(levels) - kernel_levels))
    # 空串只存在于配置选择枚举，语义是「由模型服务决定」，不属于内核档位。
    if choice - (kernel_levels | {""}) or kernel_levels - choice:
        raise ValueError("ModelEffortChoice 与 MODEL_EFFORT_LEVELS 不一致：" + _describe(
            (kernel_levels | {""}) - choice, choice - kernel_levels))
    if "" in levels:
        raise ValueError("MODEL_EFFORT_LEVELS 不得包含「由模型服务决定」的空串")
    settings = _read(DESKTOP_SETTINGS)
    match = re.search(r'export const MODEL_EFFORTS: readonly ModelEffortChoice\[\] = \[(.*?)\];', settings)
    if match is None:
        raise ValueError(f"{DESKTOP_SETTINGS} 缺少 MODEL_EFFORTS")
    desktop_levels = set(re.findall(r'"([^"]*)"', match.group(1)))
    if desktop_levels != kernel_levels | {""}:
        raise ValueError("桌面 MODEL_EFFORTS 与内核档位（含空串）不一致：" + _describe(
            (kernel_levels | {""}) - desktop_levels, desktop_levels - kernel_levels))
    return len(choice) + len(levels)


def check_protocol() -> tuple[str, int, int, int, int, int, int, int, int, int]:
    protocol = _read(PROTOCOL)
    python_protocol = _python_protocol_version()
    typescript_protocol = _typescript_protocol_version(protocol)
    if python_protocol != typescript_protocol:
        raise ValueError(f"内核协议版本 {python_protocol} 与协议包 {typescript_protocol} 不一致")
    for relative in (APPLICATION, EXPORT):
        if re.search(r'PROTOCOL_VERSION\s*=\s*"', _read(relative)):
            raise ValueError(f"{relative} 不得重复定义 PROTOCOL_VERSION")
    defaults = _default_protocol_versions()
    if defaults:
        raise ValueError("协议版本默认值必须引用 PROTOCOL_VERSION：" + "、".join(
            f'{path} 的 "{literal}"' for path, literal in defaults))
    _workspace_dependencies()

    client = _protocol_constants(protocol, "ClientMethods")
    registered = _registered_methods()
    if client != registered:
        raise ValueError("ClientMethods 与内核注册方法不一致：" + _describe(registered - client, client - registered))

    notifications = _protocol_constants(protocol, "ServerNotifications")
    requests = _protocol_constants(protocol, "ServerRequests")
    emitted, requested = _static_messages()
    missing_notifications = emitted - notifications
    if missing_notifications:
        raise ValueError("ServerNotifications 缺少内核发送的通知：" + "、".join(sorted(missing_notifications)))
    missing_requests = requested - requests
    if missing_requests:
        raise ValueError("ServerRequests 缺少内核发送的请求：" + "、".join(sorted(missing_requests)))
    host = _host_notifications()
    unknown_host = host - notifications
    if unknown_host:
        raise ValueError("ServerNotifications 缺少宿主发送的通知：" + "、".join(sorted(unknown_host)))
    unused = notifications - emitted - host - DYNAMIC_KERNEL_NOTIFICATIONS
    if unused:
        raise ValueError("ServerNotifications 含未登记发送方的通知：" + "、".join(sorted(unused)))
    literals = _desktop_method_literals()
    unknown_literals = literals - client - notifications
    if unknown_literals:
        raise ValueError("桌面引用了协议之外的方法：" + "、".join(sorted(unknown_literals)))
    renderer, thread = _check_desktop(client)
    capabilities = _check_capabilities(protocol)
    limits = _check_transport_limits()
    redaction = _check_error_redaction()
    efforts = _check_reasoning_efforts(protocol)
    return (python_protocol, len(client), len(notifications), len(requests),
            capabilities, renderer, thread, limits, redaction, efforts)


def main() -> int:
    try:
        version, methods, notifications, requests, capabilities, renderer, thread, limits, redaction, efforts = check_protocol()
    except ValueError as error:
        print(f"协议常量核对失败，{error}", file=sys.stderr)
        return 2
    print(f"协议 {version}、{methods} 个方法、{notifications} 个通知、{requests} 个服务端请求、"
          f"{capabilities} 个能力、{renderer} 个渲染层方法、{thread} 个线程方法、"
          f"{limits} 项传输上限一致性、{redaction} 项错误脱敏防护、{efforts} 项推理档位对齐")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
