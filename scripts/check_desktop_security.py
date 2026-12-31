#!/usr/bin/env python3
"""核对桌面主进程、preload 与渲染层的静态安全边界。"""

from __future__ import annotations

from collections import Counter
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import section  # noqa: E402

MAIN = ROOT / "apps/desktop/src/main"
PRELOAD = ROOT / "apps/desktop/src/preload"
RENDERER = ROOT / "apps/desktop/src/renderer/src"
IPC_GUARD = ROOT / "scripts/desktop_ipc_guard.mjs"
EXTERNAL_SCHEMES = re.compile(r'EXTERNAL_SCHEMES\s*=\s*\[([^\]]*)\]')
IPC_RENDERER_METHODS = frozenset({
    "invoke", "send", "sendSync", "on", "once", "addListener", "removeListener", "off",
})
IPC_MAIN_METHODS = frozenset({
    "handle", "handleOnce", "on", "once", "addListener",
    "removeListener", "off", "removeHandler",
})
MAIN_PUSH_OWNER = "mainFramePush.ts"
EXPECTED: dict[str, dict[str, bool]] = {
    "window.ts": {
        "contextIsolation": True,
        "sandbox": True,
        "nodeIntegration": False,
        "nodeIntegrationInSubFrames": False,
        "webviewTag": False,
        "webSecurity": True,
        "allowRunningInsecureContent": False,
    },
    "platformLogin.ts": {
        "contextIsolation": True,
        "sandbox": True,
        "nodeIntegration": False,
        "nodeIntegrationInSubFrames": False,
        "webviewTag": False,
        "devTools": False,
        "webSecurity": True,
        "allowRunningInsecureContent": False,
        "safeDialogs": True,
        "navigateOnDragDrop": False,
    },
}
PRELOAD_FILES = frozenset({"window.ts"})
PRELOAD_EXPOSURE = re.compile(
    r'contextBridge\.exposeInMainWorld\(\s*"([^"]+)"\s*,\s*([A-Za-z_$][\w$]*)\s*\)'
)
PRELOAD_IMPORT = re.compile(r'(?:from\s+|import\s*\(\s*)["\']([^"\']+)["\']')
PRELOAD_ALLOWED_MODULES = frozenset({
    "electron",
    "@boss-harness/protocol",
    "@boss-harness/shared",
    "@boss-harness/app-client",
})
PERMISSION_ALLOWLIST = frozenset({"clipboard-sanitized-write"})
PERMISSION_FILES = ("window.ts", "platformLogin.ts")
PERMISSION_HANDLERS = ("setPermissionRequestHandler", "setPermissionCheckHandler")
NAVIGATION_HANDLERS: dict[str, dict[str, tuple[str, ...]]] = {
    "window.ts": {
        "will-navigate": ("isTrustedRendererUrl(url", "preventDefault()"),
        "will-frame-navigate": ("event.isMainFrame", "isTrustedRendererUrl(event.url", "preventDefault()"),
        "will-redirect": ("isMainFrame", "isTrustedRendererUrl(url", "preventDefault()"),
    },
    "platformLogin.ts": {
        "will-navigate": ("isOfficialLoginUrl(url", "preventDefault()"),
        "will-frame-navigate": ("event.isMainFrame", "isOfficialLoginUrl(event.url", "preventDefault()"),
        "will-redirect": ("mainFrame", "isOfficialLoginUrl(url", "preventDefault()"),
        "will-prevent-unload": ("preventDefault()",),
    },
}


def _blocks(text: str) -> list[str]:
    blocks: list[str] = []
    for match in re.finditer(r"\bwebPreferences\s*:\s*\{", text):
        start = match.end() - 1
        depth = 0
        for index in range(start, len(text)):
            character = text[index]
            if character == "{":
                depth += 1
            elif character == "}":
                depth -= 1
                if depth == 0:
                    blocks.append(text[start + 1:index])
                    break
    return blocks


def _boolean(block: str, key: str) -> bool | None:
    match = re.search(rf"\b{re.escape(key)}\s*:\s*(true|false)\b", block)
    return None if match is None else match.group(1) == "true"


def _check_file(name: str, expected: dict[str, bool]) -> int:
    path = MAIN / name
    if not path.is_file():
        raise ValueError(f"缺少桌面主进程文件 apps/desktop/src/main/{name}")
    blocks = _blocks(path.read_text(encoding="utf-8"))
    if not blocks:
        raise ValueError(f"apps/desktop/src/main/{name} 缺少 webPreferences")
    checked = 0
    for number, block in enumerate(blocks, 1):
        if name in PRELOAD_FILES and not re.search(r"\bpreload\s*:", block):
            raise ValueError(f"apps/desktop/src/main/{name} 第 {number} 个 webPreferences 缺少 preload")
        for key, value in expected.items():
            actual = _boolean(block, key)
            checked += 1
            if actual is not value:
                shown = "缺失" if actual is None else str(actual).lower()
                raise ValueError(
                    f"apps/desktop/src/main/{name} 第 {number} 个 webPreferences 的 "
                    f"{key} 应为 {str(value).lower()}，实际为 {shown}"
                )
    return checked


def _unregistered() -> list[str]:
    found: list[str] = []
    for path in sorted(MAIN.rglob("*.ts")):
        if path.name in EXPECTED:
            continue
        if re.search(r"\bwebPreferences\s*:", path.read_text(encoding="utf-8")):
            found.append(path.relative_to(ROOT).as_posix())
    return found


def _main_text(name: str) -> str:
    path = MAIN / name
    if not path.is_file():
        raise ValueError(f"缺少桌面主进程文件 apps/desktop/src/main/{name}")
    return path.read_text(encoding="utf-8")


def _arrow_body(text: str, start: int) -> str:
    """从 start 起找到箭头函数主体；块语句按大括号配对，单表达式取到行尾。"""
    arrow = text.find("=>", start)
    if arrow == -1:
        return ""
    index = arrow + 2
    while index < len(text) and text[index] in " \t\r\n":
        index += 1
    if index < len(text) and text[index] == "{":
        depth = 0
        for end in range(index, len(text)):
            if text[end] == "{":
                depth += 1
            elif text[end] == "}":
                depth -= 1
                if depth == 0:
                    return text[index:end + 1]
        return ""
    end = text.find("\n", index)
    return text[index:] if end == -1 else text[index:end]


def _assert_unique_registrations(
    label: str, calls: list[tuple[str, str, str]],
) -> None:
    counts = Counter(channel for _, _, channel in calls)
    duplicates = sorted(channel for channel, count in counts.items() if count > 1)
    if duplicates:
        raise ValueError(f"IPC 通道重复注册（{label}）：" + "、".join(duplicates))


def _handler_body(text: str, name: str) -> str:
    """取出事件处理器的主体：支持块语句与单表达式两种箭头函数。"""
    match = re.search(rf'\bon\(\s*"{re.escape(name)}"', text)
    return _arrow_body(text, match.end()) if match else ""


def _check_navigation_handlers() -> int:
    checked = 0
    for name, handlers in NAVIGATION_HANDLERS.items():
        text = _main_text(name)
        for handler, required in handlers.items():
            body = _handler_body(text, handler)
            if not body:
                raise ValueError(f"apps/desktop/src/main/{name} 缺少 {handler} 处理器")
            missing = [fragment for fragment in required if fragment not in body]
            if missing:
                raise ValueError(
                    f"apps/desktop/src/main/{name} 的 {handler} 处理器缺少："
                    + "、".join(missing)
                )
            checked += len(required)
    return checked


def _named_body(text: str, name: str) -> str:
    """按名称取出函数声明或箭头常量的大括号主体。"""
    match = re.search(
        rf'\b(?:function\s+{re.escape(name)}\s*\(|const\s+{re.escape(name)}\s*=)', text
    )
    if match is None:
        return ""
    start = text.find("{", match.end())
    if start == -1:
        return ""
    depth = 0
    for end in range(start, len(text)):
        if text[end] == "{":
            depth += 1
        elif text[end] == "}":
            depth -= 1
            if depth == 0:
                return text[start:end + 1]
    return ""


def _schemes(text: str, where: str) -> set[str]:
    match = re.search(r'\[([^\]]*)\]', text)
    if match is None:
        raise ValueError(f"{where} 缺少协议白名单")
    values = set(re.findall(r'"([^"]+)"', match.group(1)))
    if not values:
        raise ValueError(f"{where} 的协议白名单为空")
    return values


def _check_external_links() -> int:
    renderer = RENDERER / "components/RichMarkdown.tsx"
    if not renderer.is_file():
        raise ValueError("缺少渲染层链接组件 apps/desktop/src/renderer/src/components/RichMarkdown.tsx")
    renderer_text = renderer.read_text(encoding="utf-8")
    renderer_match = EXTERNAL_SCHEMES.search(renderer_text)
    if renderer_match is None:
        raise ValueError("apps/desktop/src/renderer/src/components/RichMarkdown.tsx 缺少 EXTERNAL_SCHEMES")
    renderer_schemes = _schemes(renderer_match.group(0), "RichMarkdown.tsx 的 EXTERNAL_SCHEMES")
    target_body = _named_body(renderer_text, "externalTarget")
    if not target_body:
        raise ValueError("apps/desktop/src/renderer/src/components/RichMarkdown.tsx 缺少 externalTarget")
    for fragment in ("EXTERNAL_SCHEMES.includes(", "new URL(url).protocol"):
        if fragment not in target_body:
            raise ValueError(f"RichMarkdown.tsx 的 externalTarget 缺少 {fragment}")
    main_body = _named_body(_main_text("security.ts"), "isAllowedExternalUrl")
    if not main_body:
        raise ValueError("apps/desktop/src/main/security.ts 缺少 isAllowedExternalUrl")
    if "new URL(url).protocol" not in main_body:
        raise ValueError("isAllowedExternalUrl 必须按 URL 解析后的协议判定")
    main_schemes = _schemes(main_body, "isAllowedExternalUrl 的协议白名单")
    if main_schemes != renderer_schemes:
        raise ValueError(
            "外部链接协议白名单不一致：渲染层 " + "、".join(sorted(renderer_schemes))
            + "；主进程 " + "、".join(sorted(main_schemes))
        )
    window = _main_text("window.ts")
    open_body = _named_body(window, "openExternal")
    if not open_body:
        raise ValueError("apps/desktop/src/main/window.ts 缺少 openExternal")
    for fragment in ("isAllowedExternalUrl(", "shell.openExternal("):
        if fragment not in open_body:
            raise ValueError(f"window.ts 的 openExternal 缺少 {fragment}")
    if re.search(r"setWindowOpenHandler\([\s\S]{0,240}?openExternal\(", window) is None:
        raise ValueError("window.ts 的 setWindowOpenHandler 应调用 openExternal")
    calls = [
        (path, count)
        for path in sorted(MAIN.rglob("*.ts"))
        if (count := path.read_text(encoding="utf-8").count("shell.openExternal("))
    ]
    if len(calls) != 1 or calls[0][0].name != "window.ts" or calls[0][1] != 1:
        shown = "、".join(f"{path.name} × {count}" for path, count in calls) or "无"
        raise ValueError(
            "shell.openExternal 只允许在 window.ts 的 openExternal 中调用一次，实际为 " + shown
        )
    return 9


def _check_permission_allowlist() -> int:
    text = _main_text("permissionPolicy.ts")
    match = re.search(r"MAIN_WINDOW_PERMISSIONS[^=]*=\s*new Set\(\[(.*?)\]\)", text, re.DOTALL)
    if match is None:
        raise ValueError("apps/desktop/src/main/permissionPolicy.ts 缺少 MAIN_WINDOW_PERMISSIONS")
    values = set(re.findall(r'"([^"]+)"', match.group(1)))
    if values != PERMISSION_ALLOWLIST:
        raise ValueError(
            "主窗口权限白名单应恰为 " + "、".join(sorted(PERMISSION_ALLOWLIST))
            + "，实际为 " + ("、".join(sorted(values)) if values else "空")
        )
    body = _named_body(text, "allowsMainWindowPermission")
    if not body:
        raise ValueError("apps/desktop/src/main/permissionPolicy.ts 缺少 allowsMainWindowPermission")
    required = (
        "Boolean(requestingUrl)",
        "MAIN_WINDOW_PERMISSIONS.has(permission)",
        "isTrustedRendererUrl(requestingUrl!",
    )
    missing = [fragment for fragment in required if fragment not in body]
    if missing:
        raise ValueError("permissionPolicy.ts 的 allowsMainWindowPermission 缺少：" + "、".join(missing))
    return len(values) + len(required)


def _check_permission_handlers() -> int:
    checked = 0
    for name in PERMISSION_FILES:
        text = _main_text(name)
        for handler in PERMISSION_HANDLERS:
            if handler not in text:
                raise ValueError(f"apps/desktop/src/main/{name} 缺少 {handler}")
            checked += 1
        if not re.search(r"setWindowOpenHandler\([\s\S]{0,240}?action:\s*\"deny\"", text):
            raise ValueError(f"apps/desktop/src/main/{name} 的 setWindowOpenHandler 应返回 deny")
        checked += 1
        if not re.search(r"on\(\"will-attach-webview\",[^\n]*preventDefault\(\)", text):
            raise ValueError(f"apps/desktop/src/main/{name} 的 will-attach-webview 应 preventDefault")
        checked += 1
    window = _main_text("window.ts")
    if len(re.findall(r"allowsMainWindowPermission\(", window)) < 2:
        raise ValueError("apps/desktop/src/main/window.ts 的权限请求与检查处理器都应调用 allowsMainWindowPermission")
    checked += 1
    login = _main_text("platformLogin.ts")
    if "callback(false)" not in login:
        raise ValueError("apps/desktop/src/main/platformLogin.ts 的权限请求处理器应拒绝")
    if re.search(r"setPermissionCheckHandler\(\(\)\s*=>\s*false\)", login) is None:
        raise ValueError("apps/desktop/src/main/platformLogin.ts 的权限检查处理器应返回 false")
    checked += 2
    if "session.fromPartition(" not in login:
        raise ValueError("apps/desktop/src/main/platformLogin.ts 必须使用独立 session 分区")
    if "session.defaultSession" in login:
        raise ValueError("apps/desktop/src/main/platformLogin.ts 不得使用默认 session")
    checked += 2
    return checked


def _check_preload_bridge() -> int:
    relative = "apps/desktop/src/preload/index.ts"
    path = ROOT / relative
    if not path.is_file():
        raise ValueError(f"缺少桌面 preload 文件 {relative}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None
    if "contextBridge.exposeInMainWorld(" not in text:
        raise ValueError(f"{relative} 必须通过 contextBridge.exposeInMainWorld 暴露 API")
    if re.search(r"exposeInMainWorld\([^;]*\bipcRenderer\b", text):
        raise ValueError(f"{relative} 不得直接暴露 ipcRenderer")
    if 'from "./bridge"' not in text:
        raise ValueError(f"{relative} 必须引用 bridge.ts 的共享桥接类型")
    bridge = ROOT / "apps/desktop/src/preload/bridge.ts"
    if not bridge.is_file():
        raise ValueError("缺少桌面桥接类型文件 apps/desktop/src/preload/bridge.ts")
    if "export interface BossBridge" not in bridge.read_text(encoding="utf-8"):
        raise ValueError("apps/desktop/src/preload/bridge.ts 必须导出 BossBridge")
    if re.search(r"const api:\s*BossBridge\s*=", text) is None:
        raise ValueError(f"{relative} 的 api 必须标注为 BossBridge")
    declaration = ROOT / "apps/desktop/src/renderer/src/env.d.ts"
    if not declaration.is_file():
        raise ValueError("缺少渲染层声明 apps/desktop/src/renderer/src/env.d.ts")
    declared = declaration.read_text(encoding="utf-8")
    if 'from "../../preload/bridge"' not in declared:
        raise ValueError("env.d.ts 必须引用 preload/bridge.ts 的共享桥接类型")
    if "boss: BossBridge" not in declared:
        raise ValueError("env.d.ts 的 Window.boss 必须声明为 BossBridge")
    return 7


def _check_preload_exposure() -> int:
    relative = "apps/desktop/src/preload/index.ts"
    text = (ROOT / relative).read_text(encoding="utf-8")
    exposures = PRELOAD_EXPOSURE.findall(text)
    if exposures != [("boss", "api")]:
        shown = "、".join(f'"{name}" ← {target}' for name, target in exposures) or "无"
        raise ValueError(
            f'{relative} 必须恰好一次调用 contextBridge.exposeInMainWorld("boss", api)，实际为 {shown}'
        )
    return 1


def _check_preload_imports() -> int:
    checked = 0
    for name in ("index.ts", "bridge.ts"):
        relative = f"apps/desktop/src/preload/{name}"
        path = ROOT / relative
        if not path.is_file():
            raise ValueError(f"缺少桌面 preload 文件 {relative}")
        for specifier in PRELOAD_IMPORT.findall(path.read_text(encoding="utf-8")):
            if specifier.startswith("."):
                continue
            if specifier not in PRELOAD_ALLOWED_MODULES:
                raise ValueError(f"{relative} 不得导入未登记模块 {specifier}")
            checked += 1
    return checked


SESSION_EXPORT_FRAGMENTS = (
    "trustedSender(event)",
    "validateSessionExportRequest(payload)",
    "dialog.showMessageBox(parent, sessionExportPlaintextConfirmationContent())",
    "if (prompt.response !== 1) return { saved: false, canceled: true };",
    "validateThreadExportResponse(response, request)",
    "writeSessionExport(choice.filePath, exported.content)",
    "basename(choice.filePath)",
    "createDirectory",
    "showOverwriteConfirmation",
)
SESSION_EXPORT_CONFIRMATION_FRAGMENTS = (
    'type: "warning"',
    'message: "确认导出包含工具结果明文？"',
    'buttons: ["取消", "仍要包含明文"]',
    "defaultId: 0,",
    "cancelId: 0,",
    "noLink: true,",
)
SESSION_EXPORT_CONFIRMATION_SOURCE = "apps/desktop/src/main/sessionExportConfirmation.ts"

# 平台登录动作：入口统一判空/判销毁后再解引用父窗口；主进程禁止 fromWebContents 非空断言。
PLATFORM_LOGIN_PARENT_LOOKUP = "const parent = BrowserWindow.fromWebContents(event.sender);"
PLATFORM_LOGIN_PARENT_GUARD = 'if (!parent || parent.isDestroyed()) throw new Error("login parent was closed");'
PLATFORM_LOGIN_PARENT_RECHECK = 'if (parent.isDestroyed()) throw new Error("login parent was closed");'
FROM_WEB_CONTENTS_ASSERTION = re.compile(r"BrowserWindow\.fromWebContents\([^()]*\)\s*!")


PROCESS_BOUNDARIES = (
    ("apps/desktop/src/main", "../renderer", "主进程不得导入渲染层源码"),
    ("apps/desktop/src/preload", "../main", "preload 不得导入主进程源码"),
)
PROCESS_ROLE_SYMBOLS = (
    ("apps/desktop/src/main", "ipcRenderer", "主进程不得使用 ipcRenderer"),
    ("apps/desktop/src/preload", "ipcMain", "preload 不得使用 ipcMain"),
)
PROCESS_MAIN_FORBIDDEN = (
    ("executeJavaScript", "主进程不得向渲染层注入脚本"),
    ("debugger", "主进程不得挂载调试器或保留 debugger 语句"),
)
SPAWN_OWNER = "startupCheck.ts"
APP_CLIENT = ROOT / "packages/app-client/src"
APP_CLIENT_SPAWN_OWNER = "index.ts"
PRELOAD_FORBIDDEN = (
    ("process.env", "preload 不得读取环境变量"),
    ("process.exit", "preload 不得退出进程"),
    ("process.argv", "preload 不得读取启动参数"),
    ("process.cwd", "preload 不得读取工作目录"),
)
PROCESS_EXEC_AREAS = (
    (MAIN, "主进程"),
    (APP_CLIENT, "app-client"),
)
PROCESS_EXEC_NAMES = ("execFileSync", "execFile", "execSync", "spawnSync", "fork", "exec")
PROCESS_EXEC_CALL = re.compile(
    r"(?<![.\w$])(" + "|".join(PROCESS_EXEC_NAMES) + r")\s*\("
)
CHILD_PROCESS_IMPORT = re.compile(
    r'import\s*\{([^}]*)\}\s*from\s*"node:child_process"'
)
CHILD_PROCESS_SPECIFIER = re.compile(r'["\']node:child_process["\']')


def _check_process_boundaries() -> int:
    for area, marker, message in PROCESS_BOUNDARIES:
        for path in sorted((ROOT / area).rglob("*.ts")):
            for specifier in PRELOAD_IMPORT.findall(path.read_text(encoding="utf-8")):
                if marker in specifier:
                    raise ValueError(
                        f"{message}：{path.relative_to(ROOT).as_posix()} → {specifier}"
                    )
    for area, symbol, message in PROCESS_ROLE_SYMBOLS:
        for path in sorted((ROOT / area).rglob("*.ts")):
            if symbol in path.read_text(encoding="utf-8"):
                raise ValueError(f"{message}：{path.relative_to(ROOT).as_posix()}")
    for symbol, message in PROCESS_MAIN_FORBIDDEN:
        for path in sorted((ROOT / "apps/desktop/src/main").rglob("*.ts")):
            if symbol in path.read_text(encoding="utf-8"):
                raise ValueError(f"{message}：{path.relative_to(ROOT).as_posix()}")
    for symbol, message in PRELOAD_FORBIDDEN:
        for path in sorted((ROOT / "apps/desktop/src/preload").rglob("*.ts")):
            if symbol in path.read_text(encoding="utf-8"):
                raise ValueError(f"{message}：{path.relative_to(ROOT).as_posix()}")
    return (
        len(PROCESS_BOUNDARIES)
        + len(PROCESS_ROLE_SYMBOLS)
        + len(PROCESS_MAIN_FORBIDDEN)
        + len(PRELOAD_FORBIDDEN)
    )


def _check_spawn(area: Path, owner: str, label: str, display: str) -> int:
    callers = [
        path.name
        for path in sorted(area.rglob("*.ts"))
        if "spawn(" in path.read_text(encoding="utf-8")
    ]
    if callers != [owner]:
        raise ValueError(
            f"{label}只允许 {owner} 调用 spawn：" + ("、".join(callers) or "无")
        )
    if "shell: false" not in (area / owner).read_text(encoding="utf-8"):
        raise ValueError(f"{display}/{owner} 的 spawn 必须显式设置 shell: false")
    return 2


def _check_process_spawn() -> int:
    return _check_spawn(
        MAIN, SPAWN_OWNER, "主进程", "apps/desktop/src/main"
    ) + _check_spawn(
        APP_CLIENT, APP_CLIENT_SPAWN_OWNER, "app-client", "packages/app-client/src"
    )


def _check_process_exec() -> int:
    for area, label in PROCESS_EXEC_AREAS:
        for path in sorted(area.rglob("*.ts")):
            relative = path.relative_to(ROOT).as_posix()
            text = path.read_text(encoding="utf-8")
            match = PROCESS_EXEC_CALL.search(text)
            if match is not None:
                raise ValueError(
                    f"{label}子进程只允许 spawn，不得调用 {match.group(1)}：{relative}"
                )
            imports = CHILD_PROCESS_IMPORT.findall(text)
            if len(CHILD_PROCESS_SPECIFIER.findall(text)) != len(imports):
                raise ValueError(
                    f"{label}必须以具名导入引入 node:child_process：{relative}"
                )
            for names in imports:
                for name in names.split(","):
                    name = name.strip()
                    if not name or name == "spawn" or name.startswith("type "):
                        continue
                    raise ValueError(
                        f"{label}的 node:child_process 只允许导入 spawn 与类型："
                        f"{relative}（{name}）"
                    )
    return len(PROCESS_EXEC_AREAS) * (len(PROCESS_EXEC_NAMES) + 1)


def _check_platform_login_parent() -> int:
    """platform-login:action 入口必须判空/判销毁；主进程源码禁止 fromWebContents 非空断言。"""
    text = _main_text("harness.ts")
    match = re.search(r'ipcMain\.handle\(\s*"platform-login:action"', text)
    if match is None:
        raise ValueError("apps/desktop/src/main/harness.ts 缺少 platform-login:action 处理器")
    body = _arrow_body(text, match.end())
    if not body:
        raise ValueError("platform-login:action 处理器缺少主体")
    if PLATFORM_LOGIN_PARENT_GUARD not in body:
        raise ValueError("platform-login:action 处理器缺少父窗口判空/判销毁早退")
    if PLATFORM_LOGIN_PARENT_LOOKUP not in body:
        raise ValueError("platform-login:action 处理器缺少 fromWebContents 可空查询")
    if body.index(PLATFORM_LOGIN_PARENT_LOOKUP) > body.index(PLATFORM_LOGIN_PARENT_GUARD):
        raise ValueError("platform-login:action 必须在解引用父窗口前完成判空/判销毁")
    # open 分支在 await 之后仍须复查销毁状态，避免等待期间窗口被销毁。
    precheck = 'await host.request("thread/read"'
    if precheck in body:
        if body.find(PLATFORM_LOGIN_PARENT_RECHECK, body.index(precheck)) < 0:
            raise ValueError("platform-login:action 的 open 分支在预检后必须复查父窗口销毁状态")
    for path in sorted(MAIN.glob("*.ts")):
        if FROM_WEB_CONTENTS_ASSERTION.search(path.read_text(encoding="utf-8")):
            raise ValueError(f"{path.relative_to(ROOT)} 不得对 fromWebContents 结果做非空断言")
    return 4


def _check_session_export() -> int:
    text = _main_text("harness.ts")
    match = re.search(r'ipcMain\.handle\(\s*"session-export:save"', text)
    if match is None:
        raise ValueError("apps/desktop/src/main/harness.ts 缺少 session-export:save 处理器")
    body = _arrow_body(text, match.end())
    if not body:
        raise ValueError("session-export:save 处理器缺少主体")
    missing = [fragment for fragment in SESSION_EXPORT_FRAGMENTS if fragment not in body]
    if missing:
        raise ValueError("session-export:save 处理器缺少：" + "、".join(missing))
    confirmation = _main_text("sessionExportConfirmation.ts")
    missing = [fragment for fragment in SESSION_EXPORT_CONFIRMATION_FRAGMENTS if fragment not in confirmation]
    if missing:
        raise ValueError("sessionExportConfirmation.ts 缺少：" + "、".join(missing))
    # 原生确认必须在请求内核导出与进入保存流程之前；renderer 的 acknowledgePlaintext 不得挡在确认前。
    confirmation_at = body.find("dialog.showMessageBox(parent, sessionExportPlaintextConfirmationContent())")
    export_at = body.find('response = await host.request("thread/export"')
    save_at = body.find("dialog.showSaveDialog(")
    if confirmation_at < 0 or export_at < 0 or save_at < 0 or not confirmation_at < export_at < save_at:
        raise ValueError("session-export:save 必须先完成原生明文确认，再请求内核导出并进入保存流程")
    before_confirmation = body[:confirmation_at]
    if re.search(r"\b(?:request|payload)\.acknowledgePlaintext\b", before_confirmation):
        raise ValueError("session-export:save 不得把 renderer 的 acknowledgePlaintext 当作独立安全边界")
    security = _main_text("security.ts")
    if "payload.includeToolResults && payload.acknowledgePlaintext !== true" in security:
        raise ValueError("validateSessionExportRequest 不得以 acknowledgePlaintext 作为明文导出的独立安全边界")
    return len(SESSION_EXPORT_FRAGMENTS) + len(SESSION_EXPORT_CONFIRMATION_FRAGMENTS) + 3


def _channel_diff(label: str, expected: set[str], actual: set[str]) -> str:
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    return (label + "不一致；缺少：" + ("、".join(missing) or "无")
            + "；多出：" + ("、".join(extra) or "无"))


RENDERER_HTML = ROOT / "apps/desktop/src/renderer/index.html"
CSP_META = re.compile(
    r'<meta[^>]*http-equiv="Content-Security-Policy"[^>]*content="([^"]+)"', re.DOTALL
)
INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>", re.IGNORECASE)
EMBED_ELEMENT = re.compile(r"<\s*(?:iframe|webview|object|embed)\b", re.IGNORECASE)
REMOTE_RESOURCE = re.compile(
    r"""\b(?:src|href|action)\s*=\s*["'](?:https?:)?//""", re.IGNORECASE
)
RENDERER_BOUNDARY: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bipcRenderer\b"), "不得引用 ipcRenderer"),
    (re.compile(r'(?:from\s+|import\s*\(\s*)["\']electron["\']'), "不得直接导入 electron"),
    (re.compile(r"\brequire\s*\("), "不得使用 CommonJS require"),
    (re.compile(r'(?:from\s+|import\s*\(\s*)["\']node:'), "不得直接导入 node: 内置模块"),
    (re.compile(r"\bdangerouslySetInnerHTML\b"), "不得使用 dangerouslySetInnerHTML"),
    (re.compile(r"\binnerHTML\b"), "不得直接读写 innerHTML"),
    (re.compile(r"\b(?:outerHTML|insertAdjacentHTML)\b"), "不得直接写入 HTML"),
    (re.compile(r"\beval\s*\("), "不得使用 eval"),
    (re.compile(r"\bnew\s+Function\s*\("), "不得使用 new Function"),
)
REPLICA_SOURCE = "apps/desktop/src/renderer/src/data/harnessReplica.ts"
REPLICA_CONSTANTS = (
    "const MAX_PAGE_COUNT = 10_000;",
    "const MAX_CURSOR_LENGTH = 2048;",
    "const MIN_CONTENT_CHUNK_CHARS = 1024;",
    "const MAX_CONTENT_PAGE_READS = 10_000;",
)
REPLICA_FRAGMENTS = (
    'reference.encoding !== "text"',
    "/^[a-f0-9]{64}$/.test(reference.sha256)",
    "/^[a-f0-9]{12}$/.test(reference.threadId)",
    'reference.part !== "text" && reference.part !== "thinking"',
    "/^[a-f0-9]{32}$/.test(reference.snapshotId)",
    "reference.characterLength < 1",
    "reference.byteLength < reference.characterLength",
    "reference.byteLength > reference.characterLength * 4",
    "reference.byteLength > 16 * 1024 * 1024",
    "会话内容引用无效或超出自动恢复上限",
)


def _check_renderer_boundary() -> int:
    renderer = ROOT / "apps/desktop/src/renderer"
    for path in sorted(renderer.rglob("*")):
        if not path.is_file() or path.suffix not in {".ts", ".tsx"}:
            continue
        text = path.read_text(encoding="utf-8")
        relative = path.relative_to(ROOT).as_posix()
        for pattern, message in RENDERER_BOUNDARY:
            if pattern.search(text):
                raise ValueError(f"渲染层{message}：{relative}")
    return len(RENDERER_BOUNDARY)


def _check_restore_bounds() -> int:
    text = (ROOT / REPLICA_SOURCE).read_text(encoding="utf-8")
    missing = [
        fragment
        for fragment in (*REPLICA_CONSTANTS, *REPLICA_FRAGMENTS)
        if fragment not in text
    ]
    if missing:
        raise ValueError(f"{REPLICA_SOURCE} 的恢复边界缺少：" + "、".join(missing))
    return len(REPLICA_CONSTANTS) + len(REPLICA_FRAGMENTS)


def _csp_directives(content: str) -> dict[str, tuple[str, ...]]:
    directives: dict[str, tuple[str, ...]] = {}
    for part in content.split(";"):
        tokens = part.split()
        if tokens:
            directives[tokens[0].lower()] = tuple(tokens[1:])
    return directives


def _check_renderer_csp() -> int:
    if not RENDERER_HTML.is_file():
        raise ValueError("缺少渲染层入口 apps/desktop/src/renderer/index.html")
    text = RENDERER_HTML.read_text(encoding="utf-8")
    match = CSP_META.search(text)
    if match is None:
        raise ValueError("apps/desktop/src/renderer/index.html 缺少 Content-Security-Policy meta")
    directives = _csp_directives(match.group(1))
    if directives.get("default-src") != ("'self'",):
        raise ValueError("渲染层 CSP 的 default-src 应恰为 'self'")
    if directives.get("script-src") != ("'self'",):
        raise ValueError(
            "渲染层 CSP 的 script-src 应恰为 'self'，不得含 'unsafe-inline'、'unsafe-eval' 或远程来源"
        )
    for name, tokens in directives.items():
        if "'unsafe-eval'" in tokens or "*" in tokens or any("://" in token for token in tokens):
            raise ValueError(f"渲染层 CSP 的 {name} 不得包含 'unsafe-eval'、* 或远程来源")
    if INLINE_SCRIPT.search(text):
        raise ValueError("apps/desktop/src/renderer/index.html 不得包含无 src 的内联脚本")
    return 4


def _check_renderer_bootstrap() -> int:
    text = RENDERER_HTML.read_text(encoding="utf-8")
    tags = re.findall(r"<script\b([^>]*)>", text, re.IGNORECASE)
    if len(tags) != 1:
        raise ValueError("apps/desktop/src/renderer/index.html 应恰好包含一个 script 标签")
    attributes = tags[0]
    if 'type="module"' not in attributes:
        raise ValueError('渲染层入口的 script 必须标注 type="module"')
    match = re.search(r'\bsrc="([^"]+)"', attributes)
    if match is None or not match.group(1).startswith("./src/"):
        raise ValueError("渲染层入口的 script src 必须指向本地 ./src/ 模块")
    return 3


def _check_renderer_embed() -> int:
    text = RENDERER_HTML.read_text(encoding="utf-8")
    if EMBED_ELEMENT.search(text):
        raise ValueError("渲染层入口不得包含 iframe / webview / object / embed 嵌入元素")
    if REMOTE_RESOURCE.search(text):
        raise ValueError("渲染层入口的 src / href / action 不得引用远程或协议相对 URL")
    return 2


def _run_ipc_guard(*arguments: str) -> str:
    if not IPC_GUARD.is_file():
        raise ValueError("缺少桌面 IPC AST 门禁 scripts/desktop_ipc_guard.mjs")
    try:
        result = subprocess.run(
            ["node", "--no-warnings", str(IPC_GUARD), *arguments],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("桌面 IPC AST 门禁执行超时") from None
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
        raise ValueError(
            "桌面 IPC AST 门禁失败" + (f"：{detail[:500]}" if detail else "")
        ) from None
    return result.stdout.strip()


_IPC_ANALYSIS: dict[str, list[dict[str, str]]] | None = None


def _ipc_analysis() -> dict[str, list[dict[str, str]]]:
    global _IPC_ANALYSIS
    if _IPC_ANALYSIS is None:
        try:
            analysis = json.loads(_run_ipc_guard())
        except json.JSONDecodeError:
            raise ValueError("桌面 IPC AST 门禁返回了无效 JSON") from None
        if not isinstance(analysis, dict):
            raise ValueError("桌面 IPC AST 门禁返回结构无效")
        _IPC_ANALYSIS = analysis
    return _IPC_ANALYSIS


def _check_ipc_ast_probes() -> int:
    output = _run_ipc_guard("--probes")
    match = re.fullmatch(r"PASS (\d+)", output)
    if match is None:
        raise ValueError(f"桌面 IPC AST 探针输出无效：{output[:200]}")
    count = int(match.group(1))
    if count < 15:
        raise ValueError(f"桌面 IPC AST 探针数量不足：{count}")
    return count


def _check_ipc_channels() -> int:
    analysis = _ipc_analysis()
    invokes = [item["channel"] for item in analysis["invokes"]]
    sends = [item["channel"] for item in analysis["sends"]]
    subscriptions = [item["channel"] for item in analysis["subscriptions"]]
    subscription_removals = [
        item["channel"] for item in analysis["subscriptionRemovals"]
    ]
    subscription_calls = [
        (item["file"], f'ipcRenderer.{item["method"]}', item["channel"])
        for item in analysis["subscriptions"]
    ]
    if not invokes or not subscriptions:
        raise ValueError("preload 缺少 ipcRenderer.invoke 或事件订阅通道")
    _assert_unique_registrations("preload 订阅", subscription_calls)

    handlers = [item["channel"] for item in analysis["handlers"]]
    receivers = [item["channel"] for item in analysis["receivers"]]
    event_removals = [item["channel"] for item in analysis["eventRemovals"]]
    handler_removals = [item["channel"] for item in analysis["handlerRemovals"]]
    registrations = [
        (item["file"], f'ipcMain.{item["method"]}', item["channel"])
        for item in (*analysis["handlers"], *analysis["receivers"])
    ]
    _assert_unique_registrations("主进程 IPC 注册", registrations)

    sent = [item["channel"] for item in analysis["sentChannels"]]
    if set(invokes) != set(handlers):
        raise ValueError(_channel_diff(
            "preload invoke 与 ipcMain.handle / handleOnce 通道",
            set(invokes), set(handlers),
        ))
    if set(sends) != set(receivers):
        raise ValueError(_channel_diff(
            "preload send / sendSync 与 ipcMain 事件接收通道",
            set(sends), set(receivers),
        ))
    sent_channels = set(sent)
    if set(subscriptions) != sent_channels:
        raise ValueError(_channel_diff(
            "preload 事件订阅与主进程发送通道",
            set(subscriptions), sent_channels,
        ))
    unknown_subscription_removals = set(subscription_removals) - set(subscriptions)
    if unknown_subscription_removals:
        raise ValueError(
            "preload 退订通道未注册："
            + "、".join(sorted(unknown_subscription_removals))
        )
    unknown_event_removals = set(event_removals) - set(receivers)
    if unknown_event_removals:
        raise ValueError(
            "ipcMain 事件退订通道未注册："
            + "、".join(sorted(unknown_event_removals))
        )
    unknown_handler_removals = set(handler_removals) - set(handlers)
    if unknown_handler_removals:
        raise ValueError(
            "ipcMain.removeHandler 通道未注册："
            + "、".join(sorted(unknown_handler_removals))
        )
    return (
        len(handlers) * 2 + len(receivers) * 2
        + len(subscriptions) + len(sent_channels) + 7
    )


def _check_channel_literals() -> int:
    _ipc_analysis()
    probes = _check_ipc_ast_probes()
    return len(IPC_RENDERER_METHODS) + len(IPC_MAIN_METHODS) + probes + 7


ORIGIN_POLICIES: dict[str, tuple[str, ...]] = {
    "isTrustedRendererUrl": (
        'actual.protocol === "file:"',
        "fileURLToPath(actual) === resolve(entryFile)",
        "actual.origin === expected.origin",
        "actual.pathname === expected.pathname",
        'actual.protocol === "http:"',
        'actual.protocol === "https:"',
    ),
    "isOfficialLoginUrl": (
        'parsed.protocol === "https:"',
        "!parsed.username",
        "!parsed.password",
        'parsed.port === "443"',
        'parsed.hostname === "zhipin.com"',
        'parsed.hostname.endsWith(".zhipin.com")',
    ),
}

TRUSTED_SENDER_FRAGMENTS = (
    "event.senderFrame !== event.sender.mainFrame",
    "event.senderFrame.url",
    "isTrustedRendererUrl(",
    "webContents === event.sender",
)

MAIN_FRAME_PUSH_FRAGMENTS = (
    "export function sendToTrustedMainFrame(",
    "export function sendToTrustedMainFrameWhenLoaded(",
    "window.isDestroyed() || window.webContents.isDestroyed()",
    "window.webContents.mainFrame.url",
    "isTrustedRendererUrl(",
    "window.webContents.send(channel, payload)",
    "if (window.isDestroyed()) return;",
    "try {\n    webContents = window.webContents;\n  } catch {\n    return;\n  }",
    "if (webContents.isDestroyed()) return;",
    "webContents.isLoadingMainFrame()",
    'webContents.once("did-finish-load", deliver)',
    "if (webContents.isDestroyed()) return;\n    sendToTrustedMainFrame(window, channel, payload, entryFile, devUrl);",
)

# 主窗口推送必须先核对当前主框架；只有统一发送器可以直接调用 webContents.send。
MAIN_PUSH_DIRECT_SEND = re.compile(r"\bwebContents\.send\s*\(")


def _check_origin_policies() -> int:
    text = _main_text("security.ts")
    checked = 0
    for name, required in ORIGIN_POLICIES.items():
        body = _named_body(text, name)
        if not body:
            raise ValueError(f"apps/desktop/src/main/security.ts 缺少 {name}")
        missing = [fragment for fragment in required if fragment not in body]
        if missing:
            raise ValueError(f"security.ts 的 {name} 缺少：" + "、".join(missing))
        checked += len(required)
    return checked


def _check_trusted_sender() -> int:
    relative = "apps/desktop/src/main/trustedIpc.ts"
    text = _main_text("trustedIpc.ts")
    for fragment in (
        'import type { BrowserWindow, IpcMainEvent, IpcMainInvokeEvent } from "electron";',
        'import { isTrustedRendererUrl } from "./security";',
    ):
        if fragment not in text:
            raise ValueError(f"{relative} 缺少受信依赖：{fragment}")
    signature = re.search(
        r"export function\s+trustedSender\s*\(\s*event\s*:\s*([^)]+)\)", text,
    )
    types = (
        {item.strip() for item in signature.group(1).split("|")}
        if signature is not None else set()
    )
    if types != {"IpcMainEvent", "IpcMainInvokeEvent"}:
        raise ValueError(
            f"{relative} 的 trustedSender 必须同时接受 IpcMainEvent 与 IpcMainInvokeEvent"
        )
    harness = _main_text("harness.ts")
    if 'import { setTrustedIpcWindows, trustedSender } from "./trustedIpc";' not in harness:
        raise ValueError(
            "apps/desktop/src/main/harness.ts 必须从 ./trustedIpc 精确导入 trustedSender"
        )
    if "setTrustedIpcWindows(windows);" not in harness:
        raise ValueError(
            "apps/desktop/src/main/harness.ts 必须把窗口集合同步给受信 IPC 模块"
        )
    if re.search(r"\bfunction\s+trustedSender\s*\(", harness):
        raise ValueError("apps/desktop/src/main/harness.ts 不得本地定义 trustedSender")
    body = _named_body(text, "trustedSender")
    if not body:
        raise ValueError(f"{relative} 缺少 trustedSender")
    missing = [fragment for fragment in TRUSTED_SENDER_FRAGMENTS if fragment not in body]
    if missing:
        raise ValueError(f"{relative} 的 trustedSender 缺少：" + "、".join(missing))
    if len(re.findall(r"\bthrow new Error\(", body)) < 2:
        raise ValueError(
            f"{relative} 的 trustedSender 必须分别拒绝非主窗口 / 非主框架与非受信来源"
        )
    return len(TRUSTED_SENDER_FRAGMENTS) + 7


def _check_main_frame_push() -> int:
    text = _main_text("mainFramePush.ts")
    missing = [fragment for fragment in MAIN_FRAME_PUSH_FRAGMENTS if fragment not in text]
    if missing:
        raise ValueError(
            "apps/desktop/src/main/mainFramePush.ts 的受信主框架推送缺少："
            + "、".join(missing)
        )
    when_loaded = _named_body(text, "sendToTrustedMainFrameWhenLoaded")
    ordered = (
        "if (window.isDestroyed()) return;",
        "webContents = window.webContents;",
        "if (webContents.isDestroyed()) return;",
        "webContents.isLoadingMainFrame()",
        'webContents.once("did-finish-load", deliver)',
    )
    positions = [when_loaded.find(fragment) for fragment in ordered]
    if not when_loaded or any(position < 0 for position in positions) or positions != sorted(positions):
        raise ValueError(
            "apps/desktop/src/main/mainFramePush.ts 的延迟推送必须先检查窗口销毁，"
            "再获取、核对并复用同一个 webContents 引用"
        )
    for path in sorted(MAIN.rglob("*.ts")):
        if path.name == MAIN_PUSH_OWNER:
            continue
        if MAIN_PUSH_DIRECT_SEND.search(path.read_text(encoding="utf-8")):
            raise ValueError(
                "主进程推送必须经 mainFramePush.sendToTrustedMainFrame，"
                f"不得直接调用 webContents.send：{path.relative_to(ROOT).as_posix()}"
            )
    harness = _main_text("harness.ts")
    for fragment in (
        'import { sendToTrustedMainFrame, sendToTrustedMainFrameWhenLoaded } from "./mainFramePush";',
        "function sendChannel(window: BrowserWindow, channel: string, payload: unknown): void {",
        "sendToTrustedMainFrame(",
        "sendToTrustedMainFrameWhenLoaded(",
    ):
        if fragment not in harness:
            raise ValueError(
                "apps/desktop/src/main/harness.ts 的主窗口推送缺少：" + fragment
            )
    for channel in (
        "harness:notification",
        "platform-login:status",
        "harness:focus-approval",
        "harness:focus-thread",
    ):
        if channel not in harness:
            raise ValueError(f"apps/desktop/src/main/harness.ts 缺少主窗口推送通道 {channel}")
    for channel in ("platform-login:status", "harness:notification"):
        if f'sendChannel(window, "{channel}"' not in harness:
            raise ValueError(
                f"apps/desktop/src/main/harness.ts 缺少经受信发送器的 {channel} 推送"
            )
    send_when_loaded = _named_body(harness, "sendWhenLoaded")
    if "sendToTrustedMainFrameWhenLoaded(" not in send_when_loaded:
        raise ValueError("harness.ts 的 sendWhenLoaded 必须经受信延迟发送器校验当前主框架")
    if "webContents.send" in send_when_loaded or "webContents.once(" in send_when_loaded:
        raise ValueError("harness.ts 的 sendWhenLoaded 不得绕过统一受信延迟发送器")
    send_channel = _named_body(harness, "sendChannel")
    if "sendToTrustedMainFrame(" not in send_channel:
        raise ValueError("harness.ts 的 sendChannel 必须经受信主框架发送器")
    if any(
        marker in send_channel
        for marker in ("webContents.send", "event.reply", "event.sender.send")
    ):
        raise ValueError("harness.ts 的 sendChannel 不得绕过统一受信主框架发送器")
    return len(MAIN_FRAME_PUSH_FRAGMENTS) + 11


MAIN_FRAME_PUSH_NODE = r"""
const { isTrustedRendererUrl } = await import("./security.ts");
const { sendToTrustedMainFrame, sendToTrustedMainFrameWhenLoaded } = await import("./mainFramePush.ts");
let passed = 0;
function expect(label, actual, expected) {
  if (actual !== expected) {
    console.error(`FAIL ${label}: expected ${expected}, got ${actual}`);
    process.exit(1);
  }
  passed += 1;
}
const entry = "/app/out/renderer/index.html";
const dev = "http://127.0.0.1:5173/";
expect("file trusted", isTrustedRendererUrl("file:///app/out/renderer/index.html", entry), true);
expect("file other path", isTrustedRendererUrl("file:///app/out/renderer/other.html", entry), false);
expect("dev trusted", isTrustedRendererUrl("http://127.0.0.1:5173/", entry, dev), true);
expect("dev other path", isTrustedRendererUrl("http://127.0.0.1:5173/redirect", entry, dev), false);
expect("dev other origin", isTrustedRendererUrl("http://127.0.0.1:5174/", entry, dev), false);
expect("dev https scheme", isTrustedRendererUrl("https://127.0.0.1:5173/", entry, dev), false);
function windowWith(url, send, destroyed = false) {
  return {
    isDestroyed: () => destroyed,
    webContents: {
      isDestroyed: () => false,
      isLoadingMainFrame: () => false,
      mainFrame: { url },
      send,
    },
  };
}
function loadingWindowWith(url, send, finished = []) {
  const window = {
    isDestroyed: () => false,
    webContents: {
      isDestroyed: () => false,
      isLoadingMainFrame: () => true,
      mainFrame: { url },
      once: (event, listener) => {
        if (event !== "did-finish-load") throw new Error(`unexpected event ${event}`);
        finished.push(listener);
      },
      send,
    },
  };
  return window;
}
let sent = [];
sendToTrustedMainFrame(windowWith("http://127.0.0.1:5173/", (channel, payload) => sent.push([channel, payload])), "test:allowed", { ok: true }, entry, dev);
expect("trusted push", sent.length, 1);
expect("trusted channel", sent[0][0], "test:allowed");
sent = [];
sendToTrustedMainFrame(windowWith("http://127.0.0.1:5174/", (channel, payload) => sent.push([channel, payload])), "test:blocked", true, entry, dev);
expect("blocked cross origin", sent.length, 0);
sendToTrustedMainFrame(windowWith("http://127.0.0.1:5173/redirect", (channel, payload) => sent.push([channel, payload])), "test:blocked", true, entry, dev);
expect("blocked cross path", sent.length, 0);
sendToTrustedMainFrame(windowWith("http://127.0.0.1:5173/", (channel, payload) => sent.push([channel, payload]), true), "test:blocked", true, entry, dev);
expect("blocked destroyed", sent.length, 0);
sendToTrustedMainFrame(windowWith("http://127.0.0.1:5173/", () => { throw new Error("closed"); }), "test:throws", true, entry, dev);
expect("send exception swallowed", true, true);
let finished = [];
sent = [];
const loading = loadingWindowWith("http://127.0.0.1:5174/", (channel, payload) => sent.push([channel, payload]), finished);
sendToTrustedMainFrameWhenLoaded(loading, "test:deferred", { ok: true }, entry, dev);
expect("deferred waiting for load", sent.length, 0);
expect("deferred registered once", finished.length, 1);
loading.webContents.mainFrame.url = "http://127.0.0.1:5173/";
finished[0]();
expect("deferred trusted delivered", sent.length, 1);
expect("deferred trusted channel", sent[0][0], "test:deferred");
finished = [];
sent = [];
const redirected = loadingWindowWith("http://127.0.0.1:5173/", (channel, payload) => sent.push([channel, payload]), finished);
sendToTrustedMainFrameWhenLoaded(redirected, "test:deferred-blocked", { ok: true }, entry, dev);
redirected.webContents.mainFrame.url = "http://127.0.0.1:5174/";
finished[0]();
expect("deferred redirected blocked", sent.length, 0);
finished = [];
sent = [];
const redirectedPath = loadingWindowWith("http://127.0.0.1:5173/", (channel, payload) => sent.push([channel, payload]), finished);
sendToTrustedMainFrameWhenLoaded(redirectedPath, "test:deferred-path", { ok: true }, entry, dev);
redirectedPath.webContents.mainFrame.url = "http://127.0.0.1:5173/landing";
finished[0]();
expect("deferred redirected path blocked", sent.length, 0);
sent = [];
sendToTrustedMainFrameWhenLoaded(windowWith("http://127.0.0.1:5173/", (channel, payload) => sent.push([channel, payload])), "test:immediate", { ok: true }, entry, dev);
expect("loaded immediate delivered", sent.length, 1);
expect("loaded immediate channel", sent[0][0], "test:immediate");
let getterThrew = false;
try {
  sendToTrustedMainFrameWhenLoaded({
    isDestroyed: () => false,
    get webContents() { throw new TypeError("Object has been destroyed"); },
  }, "test:getter-destroyed", { ok: true }, entry, dev);
} catch {
  getterThrew = true;
}
expect("destroyed getter does not throw", getterThrew, false);
let destroyedWindowRegistrations = 0;
let destroyedWindowSent = 0;
let destroyedWindowThrew = false;
try {
  sendToTrustedMainFrameWhenLoaded({
    isDestroyed: () => true,
    webContents: {
      isDestroyed: () => false,
      isLoadingMainFrame: () => { destroyedWindowRegistrations += 1; return true; },
      once: () => { destroyedWindowRegistrations += 1; },
      mainFrame: { url: "http://127.0.0.1:5173/" },
      send: () => { destroyedWindowSent += 1; },
    },
  }, "test:destroyed-window", { ok: true }, entry, dev);
} catch {
  destroyedWindowThrew = true;
}
expect("destroyed window does not throw", destroyedWindowThrew, false);
expect("destroyed window registers no listener", destroyedWindowRegistrations, 0);
expect("destroyed window sends nothing", destroyedWindowSent, 0);
let loadingDestroyedQueries = 0;
let loadingDestroyedRegistrations = 0;
let loadingDestroyedSent = 0;
let loadingDestroyedThrew = false;
try {
  sendToTrustedMainFrameWhenLoaded({
    isDestroyed: () => false,
    webContents: {
      isDestroyed: () => true,
      isLoadingMainFrame: () => { loadingDestroyedQueries += 1; return true; },
      once: () => { loadingDestroyedRegistrations += 1; },
      mainFrame: { url: "http://127.0.0.1:5173/" },
      send: () => { loadingDestroyedSent += 1; },
    },
  }, "test:loading-destroyed", { ok: true }, entry, dev);
} catch {
  loadingDestroyedThrew = true;
}
expect("loading destroyed webContents does not throw", loadingDestroyedThrew, false);
expect("loading destroyed webContents skips load query", loadingDestroyedQueries, 0);
expect("loading destroyed webContents registers no listener", loadingDestroyedRegistrations, 0);
expect("loading destroyed webContents sends nothing", loadingDestroyedSent, 0);
let destroyedContentsRegistrations = 0;
let destroyedContentsSent = 0;
let destroyedContentsThrew = false;
try {
  sendToTrustedMainFrameWhenLoaded({
    isDestroyed: () => false,
    webContents: {
      isDestroyed: () => true,
      isLoadingMainFrame: () => false,
      once: () => { destroyedContentsRegistrations += 1; },
      mainFrame: { url: "http://127.0.0.1:5173/" },
      send: () => { destroyedContentsSent += 1; },
    },
  }, "test:contents-destroyed", { ok: true }, entry, dev);
} catch {
  destroyedContentsThrew = true;
}
expect("destroyed webContents does not throw", destroyedContentsThrew, false);
expect("destroyed webContents registers no listener", destroyedContentsRegistrations, 0);
expect("destroyed webContents sends nothing", destroyedContentsSent, 0);
let destroyedWhileLoadingSent = 0;
const destroyedWhileLoadingContents = {
  destroyed: false,
  isDestroyed() { return this.destroyed; },
  isLoadingMainFrame() { return true; },
  mainFrame: { url: "http://127.0.0.1:5173/" },
  listeners: [],
  once(event, listener) {
    if (event !== "did-finish-load") throw new Error(`unexpected event ${event}`);
    this.listeners.push(listener);
  },
  send() { destroyedWhileLoadingSent += 1; },
};
const destroyedWhileLoadingWindow = {
  isDestroyed: () => false,
  webContents: destroyedWhileLoadingContents,
};
sendToTrustedMainFrameWhenLoaded(destroyedWhileLoadingWindow, "test:destroyed-while-loading", { ok: true }, entry, dev);
expect("destroyed while loading registers once", destroyedWhileLoadingContents.listeners.length, 1);
destroyedWhileLoadingContents.destroyed = true;
Object.defineProperty(destroyedWhileLoadingWindow, "webContents", {
  get() { throw new Error("destroyed window must use validated webContents"); },
});
let destroyedWhileLoadingThrew = false;
try {
  destroyedWhileLoadingContents.listeners[0]();
} catch {
  destroyedWhileLoadingThrew = true;
}
expect("destroyed while loading delivery does not throw", destroyedWhileLoadingThrew, false);
expect("destroyed while loading delivery sends nothing", destroyedWhileLoadingSent, 0);
console.log(`PASS ${passed}`);
"""


def _check_main_frame_push_behavior() -> int:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(
            (ROOT / SHARED_INDEX).read_text(encoding="utf-8"), encoding="utf-8"
        )
        for name in ("security.ts", "mainFramePush.ts"):
            source = _main_text(name)
            source = source.replace('from "@boss-harness/shared"', 'from "./shared.ts"')
            source = source.replace('from "electron"', 'from "./electronStub.ts"')
            source = source.replace('from "./security"', 'from "./security.ts"')
            (folder / name).write_text(source, encoding="utf-8")
        (folder / "electronStub.ts").write_text(
            "export type BrowserWindow = { isDestroyed(): boolean; webContents: {"
            " isDestroyed(): boolean; mainFrame: { url: string }; send(...args: unknown[]): void; } };\n",
            encoding="utf-8",
        )
        harness = folder / "mainFramePushProbe.ts"
        harness.write_text(MAIN_FRAME_PUSH_NODE, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 主框架推送行为试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 主框架推送行为试算失败"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    if "PASS 34" not in result.stdout:
        raise ValueError(f"主框架推送行为用例数量不符：{result.stdout.strip()}")
    return 34


WINDOW_REDIRECT_NODE = r"""
globalThis.__dirname = "/app/out/main";
process.env.ELECTRON_RENDERER_URL = "http://127.0.0.1:5173/";
const { createMainWindow } = await import("./window.ts");
const { sendToTrustedMainFrame, sendToTrustedMainFrameWhenLoaded } = await import("./mainFramePush.ts");
const { createdWindows } = await import("./electronStub.ts");
let passed = 0;
function expect(label, actual, expected) {
  if (actual !== expected) {
    console.error(`FAIL ${label}: expected ${expected}, got ${actual}`);
    process.exit(1);
  }
  passed += 1;
}
const entry = "/app/out/renderer/index.html";
const dev = "http://127.0.0.1:5173/";

function redirect(win, url, isMainFrame = true) {
  const event = { prevented: false, preventDefault() { this.prevented = true; } };
  win.webContents.emit("will-redirect", event, url, false, isMainFrame);
  if (!event.prevented && isMainFrame) {
    win.webContents.mainFrame.url = url;
    win.webContents.loadedTargets.push(url);
    win.webContents.preloadRuns += 1;
  }
  return event.prevented;
}

createdWindows.length = 0;
const win = createMainWindow();
const crossOrigin = redirect(win, "http://127.0.0.1:5174/landing");
expect("cross-origin 302 blocked", crossOrigin, true);
expect("blocked origin target never mounted", win.webContents.loadedTargets.includes("http://127.0.0.1:5174/landing"), false);
expect("blocked origin target never ran preload", win.webContents.preloadRuns, 1);
const crossPath = redirect(win, "http://127.0.0.1:5173/landing");
expect("cross-path 302 blocked", crossPath, true);
expect("blocked path target never mounted", win.webContents.loadedTargets.includes("http://127.0.0.1:5173/landing"), false);
expect("blocked path target never ran preload", win.webContents.preloadRuns, 1);
const subframe = redirect(win, "http://127.0.0.1:5174/iframe", false);
expect("subframe redirect left to navigation policy", subframe, false);
expect("subframe redirect leaves main document untouched", win.webContents.preloadRuns, 1);
const sameOrigin = redirect(win, "http://127.0.0.1:5173/");
expect("same-origin redirect allowed", sameOrigin, false);
expect("allowed target mounts renderer", win.webContents.loadedTargets.at(-1), "http://127.0.0.1:5173/");
expect("allowed target runs preload", win.webContents.preloadRuns, 2);

win.webContents.emit("did-fail-load", {}, -102, "CONNECTION_FAILED", "http://127.0.0.1:5173/", true);
expect("failure page uses data URL", win.webContents.loaded, 2);
expect("failure page still visible", win.isVisible(), true);
expect("failed page not loaded as trusted renderer", win.webContents.mainFrame.url.startsWith("data:text/html"), true);

delete process.env.ELECTRON_RENDERER_URL;
const production = createMainWindow();
const productionEntry = redirect(production, "file:///app/out/renderer/index.html");
expect("production file entry allowed", productionEntry, false);
const productionOther = redirect(production, "file:///app/out/renderer/other.html");
expect("production other file blocked", productionOther, true);
expect("production blocked file never mounted",
  production.webContents.loadedTargets.includes("file:///app/out/renderer/other.html"), false);
expect("production other file never ran preload", production.webContents.preloadRuns, 2);

const received = [];
win.webContents.send = (channel, payload) => received.push([channel, payload]);
win.webContents.mainFrame.url = "http://127.0.0.1:5174/landing";
for (const channel of [
  "harness:notification",
  "platform-login:status",
  "harness:focus-approval",
  "harness:focus-thread",
]) {
  sendToTrustedMainFrame(win, channel, { channel }, entry, dev);
}
expect("redirected main frame receives no pushes", received.length, 0);

win.webContents.mainFrame.url = "http://127.0.0.1:5173/";
win.webContents.isLoadingMainFrame = () => true;
sendToTrustedMainFrameWhenLoaded(win, "harness:focus-approval", { ok: true }, entry, dev);
sendToTrustedMainFrameWhenLoaded(win, "harness:focus-thread", { ok: true }, entry, dev);
expect("deferred focus waits for load", received.length, 0);
win.webContents.mainFrame.url = "http://127.0.0.1:5174/landing";
win.webContents.emit("did-finish-load");
expect("deferred focus rechecks redirected frame", received.length, 0);

win.webContents.mainFrame.url = "http://127.0.0.1:5173/";
sendToTrustedMainFrameWhenLoaded(win, "harness:focus-thread", { ok: true }, entry, dev);
win.webContents.emit("did-finish-load");
expect("trusted deferred focus delivered", received.length, 1);
expect("trusted deferred channel", received[0][0], "harness:focus-thread");

// 预算耗尽后的崩溃页保留唯一固定锚点：主进程只接受该页的 main-frame 同页锚点，
// 重置自动重载预算并重新加载渲染层；手动重试不受 2 次自动重载上限限制。
const crashBase = "data:text/html;charset=utf-8,";
const rendererEntry = "file:///app/out/renderer/index.html";
const crashUrlOf = (target) => target.webContents.loadedTargets.at(-1);
const crashGone = (target) => target.webContents.emit(
  "render-process-gone", {}, { reason: "crashed", exitCode: 1 });
const manualNavigate = (target, url, isMainFrame = true) =>
  target.webContents.emit("did-navigate-in-page", {}, url, isMainFrame);
const crashed = createMainWindow();
crashGone(crashed);
crashGone(crashed);
crashGone(crashed);
expect("crash page shown after budget exhausted", crashUrlOf(crashed).startsWith(crashBase), true);
expect("crash page waits for manual reload", crashed.webContents.loaded, 4);
const crashPage = crashUrlOf(crashed);
const crashHtml = decodeURIComponent(crashPage.slice(crashBase.length));
expect("crash page manual reload anchor", crashHtml.includes('href="#boss-harness-manual-reload"'), true);
const beforeIgnored = crashed.webContents.loaded;
manualNavigate(crashed, `${crashPage}#boss-harness-manual-reload`, false);
manualNavigate(crashed, `${crashPage}#other`);
manualNavigate(crashed, `http://127.0.0.1:5173/#boss-harness-manual-reload`);
expect("ignored in-page navigations do not reload", crashed.webContents.loaded, beforeIgnored);
expect("ignored in-page navigations stay on crash page",
  crashUrlOf(crashed).startsWith(crashBase), true);
manualNavigate(crashed, `${crashPage}#boss-harness-manual-reload`);
expect("manual reload returns to renderer", crashUrlOf(crashed), rendererEntry);
expect("manual reload counts as load", crashed.webContents.loaded, beforeIgnored + 1);
crashGone(crashed);
crashGone(crashed);
crashGone(crashed);
const repeatedCrash = crashUrlOf(crashed);
expect("second crash page shown", repeatedCrash.startsWith(crashBase), true);
manualNavigate(crashed, `${repeatedCrash}#boss-harness-manual-reload`);
expect("manual reload repeats after exhausted budget", crashUrlOf(crashed), rendererEntry);
const failureWin = createMainWindow();
crashGone(failureWin);
crashGone(failureWin);
crashGone(failureWin);
const failingCrash = crashUrlOf(failureWin);
failureWin.loadFile = () => Promise.reject(new Error("manual boom"));
manualNavigate(failureWin, `${failingCrash}#boss-harness-manual-reload`);
await new Promise(resolve => setImmediate(resolve));
expect("manual reload failure shows crash page",
  crashUrlOf(failureWin).startsWith(crashBase), true);
const failureHtml = decodeURIComponent(crashUrlOf(failureWin).slice(crashBase.length));
expect("manual reload failure reason shown", failureHtml.includes("手动重新加载失败"), true);
console.log(`PASS ${passed}`);
"""


WINDOW_REDIRECT_STUB = """\
export class Emitter {
  listeners = new Map<string, ((...args: unknown[]) => void)[]>();
  on(event: string, listener: (...args: unknown[]) => void) {
    const list = this.listeners.get(event) ?? [];
    list.push(listener);
    this.listeners.set(event, list);
    return this;
  }
  once(event: string, listener: (...args: unknown[]) => void) {
    const wrapped = (...args: unknown[]) => {
      this.listeners.set(event, (this.listeners.get(event) ?? []).filter(item => item !== wrapped));
      listener(...args);
    };
    return this.on(event, wrapped);
  }
  emit(event: string, ...args: unknown[]) {
    for (const listener of [...(this.listeners.get(event) ?? [])]) listener(...args);
    return undefined;
  }
}

export class FakeWebContents extends Emitter {
  destroyed = false;
  loaded = 0;
  mainFrame = { url: "" };
  loadedTargets = [];
  preloadRuns = 1;
  isLoadingMainFrameValue = false;
  isDestroyed() { return this.destroyed; }
  isLoadingMainFrame() { return this.isLoadingMainFrameValue; }
  setWindowOpenHandler(_handler: unknown) {}
  send(_channel: string, _payload: unknown) {}
}

export class FakeWindow extends Emitter {
  destroyed = false;
  visible = false;
  preloadLoaded = 0;
  webContents = new FakeWebContents();
  constructor(options: { webPreferences?: { preload?: string } } = {}) {
    super();
    this.preloadLoaded = options.webPreferences?.preload ? 1 : 0;
  }
  isDestroyed() { return this.destroyed; }
  isVisible() { return this.visible; }
  show() { this.visible = true; }
  maximize() {}
  loadURL(url: string) {
    this.webContents.mainFrame.url = url;
    this.webContents.loadedTargets.push(url);
    this.webContents.loaded += 1;
    return Promise.resolve();
  }
  loadFile(file: string) {
    const url = `file://${file}`;
    this.webContents.mainFrame.url = url;
    this.webContents.loadedTargets.push(url);
    this.webContents.loaded += 1;
    return Promise.resolve();
  }
}

export const createdWindows: FakeWindow[] = [];
export class BrowserWindow extends FakeWindow {
  static getFocusedWindow() { return null; }
  constructor(options: { webPreferences?: { preload?: string } }) {
    super(options);
    createdWindows.push(this);
  }
}

export const dialog = { showMessageBox: async () => ({ response: 0 }) };
export const nativeTheme = { shouldUseDarkColors: false };
export const shell = { openExternal: async () => {} };
export const session = {
  defaultSession: {
    setPermissionRequestHandler(_handler: unknown) {},
    setPermissionCheckHandler(_handler: unknown) {},
  },
};
"""


def _check_window_redirect_behavior() -> int:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(
            (ROOT / SHARED_INDEX).read_text(encoding="utf-8"), encoding="utf-8"
        )
        for name in (
            "security.ts",
            "mainFramePush.ts",
            "permissionPolicy.ts",
            "rendererFailure.ts",
            "rendererLoadFailure.ts",
            "rendererRecovery.ts",
            "windowState.ts",
            "windowChrome.ts",
            "window.ts",
        ):
            source = _main_text(name)
            source = source.replace('from "@boss-harness/shared"', 'from "./shared.ts"')
            source = source.replace('from "electron"', 'from "./electronStub.ts"')
            source = source.replace('from "./security"', 'from "./security.ts"')
            source = source.replace('from "./mainFramePush"', 'from "./mainFramePush.ts"')
            source = source.replace('from "./permissionPolicy"', 'from "./permissionPolicy.ts"')
            source = source.replace('from "./rendererFailure"', 'from "./rendererFailure.ts"')
            source = source.replace('from "./rendererLoadFailure"', 'from "./rendererLoadFailure.ts"')
            source = source.replace('from "./rendererRecovery"', 'from "./rendererRecovery.ts"')
            source = source.replace('from "./windowState"', 'from "./windowState.ts"')
            source = source.replace('from "./windowChrome"', 'from "./windowChrome.ts"')
            (folder / name).write_text(source, encoding="utf-8")
        (folder / "electronStub.ts").write_text(WINDOW_REDIRECT_STUB, encoding="utf-8")
        harness = folder / "windowRedirectProbe.ts"
        harness.write_text(WINDOW_REDIRECT_NODE, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 主窗口重定向行为试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 主窗口重定向行为试算失败"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    if "PASS 34" not in result.stdout:
        raise ValueError(f"主窗口重定向行为用例数量不符：{result.stdout.strip()}")
    return 34


STARTUP_CHECK_SIGNATURE = re.compile(
    r'ipcMain\.handle\(\s*"harness:startup-check"\s*,\s*'
    r"\(\s*event\s*\)\s*:\s*Promise<StartupDiagnosis>\s*=>"
)
STARTUP_CHECK_FRAGMENTS = (
    "trustedSender(event);",
    "const target = startupCheckTarget;",
    'if (!target) return Promise.resolve({ kind: "unavailable", reason: "spawn" });',
    "return manualStartupCheck.request(async (signal) => {",
    "await diagnostics?.settled();",
    "return runStartupCheck(target, signal);",
)
# 超时计时器随主进程结束：退出时必须取消在途的手动自检，否则卡住的进程无人回收。
MANUAL_CHECK_FRAGMENTS = (
    "export class ManualStartupCheck {",
    "if (this.#flight) return this.#flight;",
    "const flight = run(controller.signal).finally(() => {",
    "cancel(): void { this.#controller?.abort(); }",
)
STARTUP_CHECK_PRELOAD_CALL = (
    'ipcRenderer.invoke("harness:startup-check") as Promise<StartupDiagnosis>'
)


def _check_startup_check_target() -> int:
    """手动自检是进程执行边界：目标只能来自主进程，渲染层不得传参或并发启动。"""
    relative = "apps/desktop/src/main/harness.ts"
    text = _main_text("harness.ts")
    match = STARTUP_CHECK_SIGNATURE.search(text)
    if match is None:
        raise ValueError(
            f"{relative} 的 harness:startup-check 处理器必须只声明 event 参数，"
            "并返回 Promise<StartupDiagnosis>"
        )
    body = _arrow_body(text, match.start())
    if not body:
        raise ValueError(f"{relative} 的 harness:startup-check 处理器缺少函数体")
    missing = [fragment for fragment in STARTUP_CHECK_FRAGMENTS if fragment not in body]
    if missing:
        raise ValueError(
            f"{relative} 的 harness:startup-check 处理器缺少："
            + "、".join(missing)
            + "（自检目标必须来自主进程、在途请求去重并先等启动自检退出）"
        )
    manual = _main_text("startupCheck.ts")
    missing = [fragment for fragment in MANUAL_CHECK_FRAGMENTS if fragment not in manual]
    if missing:
        raise ValueError(
            "apps/desktop/src/main/startupCheck.ts 的手动自检缺少：" + "、".join(missing)
        )
    quit_at = text.find('app.on("before-quit"')
    quit_body = _arrow_body(text, quit_at) if quit_at >= 0 else ""
    if "manualStartupCheck.cancel();" not in quit_body:
        raise ValueError(f"{relative} 退出时必须取消在途的手动自检")
    if quit_body.find("manualStartupCheck.cancel();") < quit_body.find("confirmQuit(event)"):
        raise ValueError(f"{relative} 只能在确认退出之后取消手动自检")
    preload = (ROOT / "apps/desktop/src/preload/index.ts").read_text(encoding="utf-8")
    if "runStartupCheck(): Promise<StartupDiagnosis> {" not in preload:
        raise ValueError(
            "apps/desktop/src/preload/index.ts 的 runStartupCheck 必须无参数"
        )
    if STARTUP_CHECK_PRELOAD_CALL not in preload:
        raise ValueError(
            "preload 的 runStartupCheck 只能调用 harness:startup-check 且不得附带实参"
        )
    bridge = (ROOT / "apps/desktop/src/preload/bridge.ts").read_text(encoding="utf-8")
    if "runStartupCheck(): Promise<StartupDiagnosis>;" not in bridge:
        raise ValueError("apps/desktop/src/preload/bridge.ts 的 runStartupCheck 必须无参数")
    renderer_path = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
    renderer = (ROOT / renderer_path).read_text(encoding="utf-8")
    calls = list(re.finditer(r"runStartupCheck\s*\(", renderer))
    if not calls:
        raise ValueError(f"{renderer_path} 必须调用 runStartupCheck")
    for call in calls:
        if not renderer[call.end():].lstrip().startswith(")"):
            raise ValueError(f"{renderer_path} 调用 runStartupCheck 时不得传参")
    return len(STARTUP_CHECK_FRAGMENTS) + len(MANUAL_CHECK_FRAGMENTS) + len(calls) + 7


SHARED_INDEX = "packages/shared/src/index.ts"

MODEL_SELECTION_NODE = r"""
const { validateHarnessRequest } = await import("./security.ts");
let passed = 0;
function expect(label, actual, expected) {
  if (actual !== expected) {
    console.error(`FAIL ${label}: expected ${expected}, got ${actual}`);
    process.exit(1);
  }
  passed += 1;
}
const accepts = value => {
  try {
    validateHarnessRequest({ method: "thread/model/set", params: { threadId: "th-1", provider: "openai", model: value } });
    return true;
  } catch { return false; }
};
const emoji = "\u{1F600}";
expect("ASCII 200", accepts("m".repeat(200)), true);
expect("ASCII 201", accepts("m".repeat(201)), false);
expect("emoji 101", accepts(emoji.repeat(101)), true);
expect("emoji 200", accepts(emoji.repeat(200)), true);
expect("emoji 201", accepts(emoji.repeat(201)), false);
expect("mixed 200", accepts(emoji + "a".repeat(199)), true);
expect("mixed 201", accepts(emoji + "a".repeat(200)), false);
expect("空白拒绝", accepts("bad model"), false);
expect("空值拒绝", accepts(""), false);
console.log(`PASS ${passed}`);
"""


def _check_model_selection_codepoints() -> int:
    source = _main_text("security.ts")
    regex = "/^[^\\s]{1,200}$/u.test(params.model)"
    if regex not in source:
        raise ValueError("apps/desktop/src/main/security.ts 的 thread/model/set 必须使用带 u 标志的 1–200 码点正则")
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text((ROOT / SHARED_INDEX).read_text(encoding="utf-8"), encoding="utf-8")
        security = source.replace('from "@boss-harness/shared"', 'from "./shared.ts"')
        (folder / "security.ts").write_text(security, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(MODEL_SELECTION_NODE, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 模型选择码点试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 模型选择码点试算失败，请核对 Node.js 24+ 与 security.ts"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    if "PASS 9" not in result.stdout:
        raise ValueError(f"模型选择码点行为用例数量不符：{result.stdout.strip()}")
    return 9


WORKSPACE_INSTRUCTIONS_WRITE_NODE = r"""
const { validateHarnessRequest } = await import("./security.ts");
let passed = 0;
function expect(label, actual, expected) {
  if (actual !== expected) {
    console.error(`FAIL ${label}: expected ${expected}, got ${actual}`);
    process.exit(1);
  }
  passed += 1;
}
const accepts = params => {
  try {
    validateHarnessRequest({ method: "context/instructions/write", params });
    return true;
  } catch { return false; }
};
const digest = "0123456789abcdef".repeat(4);
expect("合法创建", accepts({ content: "", expectedDigest: null }), true);
expect("合法覆盖", accepts({ content: "更新", expectedDigest: digest }), true);
expect("8192 ASCII", accepts({ content: "a".repeat(8192), expectedDigest: digest }), true);
expect("8192 UTF-8", accepts({ content: "é".repeat(4096), expectedDigest: digest }), true);
expect("空原型对象", accepts(Object.assign(Object.create(null), { content: "x", expectedDigest: null })), true);
expect("缺 content", accepts({ expectedDigest: null }), false);
expect("缺 expectedDigest", accepts({ content: "x" }), false);
expect("额外键", accepts({ content: "x", expectedDigest: null, extra: true }), false);
expect("额外 symbol 键", accepts({ [Symbol("extra")]: true, content: "x", expectedDigest: null }), false);
expect("数组 params", accepts(["x", null]), false);
expect("null params", accepts(null), false);
expect("字符串 params", accepts("x"), false);
expect("content 非字符串", accepts({ content: 42, expectedDigest: null }), false);
expect("content null", accepts({ content: null, expectedDigest: null }), false);
expect("8193 ASCII", accepts({ content: "a".repeat(8193), expectedDigest: digest }), false);
expect("8193 UTF-8", accepts({ content: "é".repeat(4096) + "a", expectedDigest: digest }), false);
expect("expectedDigest 数字", accepts({ content: "x", expectedDigest: 0 }), false);
expect("expectedDigest 字符串 null", accepts({ content: "x", expectedDigest: "null" }), false);
expect("expectedDigest 大写", accepts({ content: "x", expectedDigest: "A".repeat(64) }), false);
expect("expectedDigest 63 位", accepts({ content: "x", expectedDigest: "a".repeat(63) }), false);
expect("expectedDigest 65 位", accepts({ content: "x", expectedDigest: "a".repeat(65) }), false);
expect("expectedDigest 非 hex", accepts({ content: "x", expectedDigest: "g".repeat(64) }), false);
expect("expectedDigest undefined", accepts({ content: "x", expectedDigest: undefined }), false);
expect("继承属性", accepts(Object.create({ content: "x", expectedDigest: null })), false);
expect("混合继承", accepts(Object.assign(Object.create({ expectedDigest: null }), { content: "x" })), false);
expect("自定义原型", accepts(Object.assign(Object.create({ inherited: true }), { content: "x", expectedDigest: null })), false);
console.log(`PASS ${passed}`);
"""


def _check_workspace_instructions_write() -> int:
    source = _main_text("security.ts")
    required = (
        "const keys = Reflect.ownKeys(params);",
        'Object.hasOwn(params, "content") && Object.hasOwn(params, "expectedDigest")',
    )
    missing = [fragment for fragment in required if fragment not in source]
    if missing:
        raise ValueError("apps/desktop/src/main/security.ts 的工作区说明写入白名单缺少：" + "、".join(missing))
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text((ROOT / SHARED_INDEX).read_text(encoding="utf-8"), encoding="utf-8")
        security = source.replace('from "@boss-harness/shared"', 'from "./shared.ts"')
        (folder / "security.ts").write_text(security, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(WORKSPACE_INSTRUCTIONS_WRITE_NODE, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 工作区说明写入白名单试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 工作区说明写入白名单试算失败，请核对 Node.js 24+ 与 security.ts"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    cases = 26
    if f"PASS {cases}" not in result.stdout:
        raise ValueError(f"工作区说明写入白名单行为用例数量不符：{result.stdout.strip()}")
    return cases + len(required)


def _check_python_interpreter() -> int:
    """空白变量按未设置，自动选择的虚拟环境解释器须为可执行的普通文件。"""
    shared = (ROOT / SHARED_INDEX).read_text(encoding="utf-8")
    fragments = (
        "export function choosePythonInterpreter(",
        'const trimmed = (configured ?? "").trim();',
        'return trimmed || (venvUsable ? venvPython : "python3");',
    )
    missing = [fragment for fragment in fragments if fragment not in shared]
    if missing:
        raise ValueError("packages/shared 缺少空白解释器回退：" + "、".join(missing))
    text = _main_text("harness.ts")
    usage = "choosePythonInterpreter(process.env.BOSS_HARNESS_PYTHON, venvPython, isExecutableFile(venvPython))"
    if usage not in text:
        raise ValueError("apps/desktop/src/main/harness.ts 必须经 choosePythonInterpreter 选择解释器")
    if "process.env.BOSS_HARNESS_PYTHON ??" in text:
        raise ValueError("apps/desktop/src/main/harness.ts 不得用 ?? 直接读取 BOSS_HARNESS_PYTHON")
    if "existsSync(venvPython)" in text:
        raise ValueError("apps/desktop/src/main/harness.ts 不得只按路径是否存在判断解释器可用性")
    python_file = (ROOT / "apps/desktop/src/main/pythonFile.ts").read_text(encoding="utf-8")
    file_fragments = (
        "export function isExecutableFile(path: string): boolean {",
        "if (!statSync(path).isFile()) return false;\n    accessSync(path, constants.X_OK);\n    return true;",
        "} catch {\n    return false;\n  }",
    )
    missing = [fragment for fragment in file_fragments if fragment not in python_file]
    if missing:
        raise ValueError("apps/desktop/src/main/pythonFile.ts 缺少普通文件或执行权限判定：" + "、".join(missing))
    if 'import { isExecutableFile } from "./pythonFile";' not in text:
        raise ValueError("apps/desktop/src/main/harness.ts 必须从 pythonFile 引入 isExecutableFile")
    return len(fragments) + len(file_fragments) + 3


def _check_provider_override() -> int:
    """线路覆盖值与内核同口径：空白变量按未设置，回退桌面默认 openai。"""
    shared = (ROOT / SHARED_INDEX).read_text(encoding="utf-8")
    fragments = (
        "export function chooseProviderOverride(configured: string | undefined): string {",
        'const trimmed = (configured ?? "").trim();',
        'return trimmed || "openai";',
    )
    missing = [fragment for fragment in fragments if fragment not in shared]
    if missing:
        raise ValueError("packages/shared 缺少空白线路回退：" + "、".join(missing))
    text = _main_text("harness.ts")
    usage = "chooseProviderOverride(process.env.BOSS_HARNESS_PROVIDER)"
    if usage not in text:
        raise ValueError("apps/desktop/src/main/harness.ts 必须经 chooseProviderOverride 选择线路")
    if "process.env.BOSS_HARNESS_PROVIDER ??" in text:
        raise ValueError("apps/desktop/src/main/harness.ts 不得用 ?? 直接读取 BOSS_HARNESS_PROVIDER")
    return len(fragments) + 2


def check_desktop_security() -> tuple[int, int, int]:
    checked = 0
    for name, expected in EXPECTED.items():
        checked += _check_file(name, expected)
    unregistered = _unregistered()
    if unregistered:
        raise ValueError("未登记的 webPreferences：" + "、".join(unregistered))
    allowlist = _check_permission_allowlist()
    handlers = _check_permission_handlers()
    navigation = _check_navigation_handlers()
    external = _check_external_links()
    preload = _check_preload_bridge()
    exposure = _check_preload_exposure()
    imports = _check_preload_imports()
    boundaries = _check_process_boundaries()
    spawn = _check_process_spawn()
    exec_guard = _check_process_exec()
    export = _check_session_export()
    login_parent = _check_platform_login_parent()
    ipc = _check_ipc_channels()
    literals = _check_channel_literals()
    boundary = _check_renderer_boundary()
    restore = _check_restore_bounds()
    csp = _check_renderer_csp()
    bootstrap = _check_renderer_bootstrap()
    embed = _check_renderer_embed()
    trusted = _check_trusted_sender()
    main_frame_push = _check_main_frame_push()
    main_frame_push_behavior = _check_main_frame_push_behavior()
    window_redirect_behavior = _check_window_redirect_behavior()
    origins = _check_origin_policies()
    startup_check = _check_startup_check_target()
    interpreter = _check_python_interpreter()
    provider = _check_provider_override()
    model_selection = _check_model_selection_codepoints()
    workspace_instructions = _check_workspace_instructions_write()
    return (len(EXPECTED), checked,
            allowlist + handlers + navigation + external + preload + exposure + imports
            + boundaries + spawn + exec_guard + export + ipc + literals + boundary + restore
            + csp + bootstrap + embed + trusted + origins + startup_check + interpreter + provider
            + model_selection + main_frame_push + main_frame_push_behavior + login_parent
            + window_redirect_behavior + workspace_instructions)


def _check_documentation(guards: int) -> None:
    """技术参考必须写出与实跑一致的防护计数，避免描述停在旧版本。"""
    docs = (ROOT / "docs/TECHNICAL_REFERENCE.md").read_text(encoding="utf-8")
    body = section(docs, "check_desktop_security.py", "docs/TECHNICAL_REFERENCE.md")
    summary = f"当前共 {guards} 项防护"
    if summary not in body:
        raise ValueError(
            f"docs/TECHNICAL_REFERENCE.md 的 check_desktop_security.py 小节需写出 {summary}"
        )


def main() -> int:
    try:
        blocks, checked, guards = check_desktop_security()
        _check_documentation(guards)
    except (OSError, ValueError) as error:
        print(f"桌面安全配置核对失败，{error}", file=sys.stderr)
        return 2
    print(f"桌面安全配置一致：{blocks} 个 webPreferences 块、{checked} 项布尔值、{guards} 项权限、导航、桥接、IPC 与渲染层隔离防护")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
