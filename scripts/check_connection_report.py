#!/usr/bin/env python3
"""核对连接报告、握手线路与渲染层解析边界的 Unicode 码点校验。"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APPLICATION = "harness/src/boss_harness/application.py"
CONNECTIONS = "harness/src/boss_harness/connections.py"
PROTOCOL = "packages/protocol/src/index.ts"
REPORT = "apps/desktop/src/renderer/src/data/connectionReport.ts"
NOTICE = "apps/desktop/src/renderer/src/data/connectionNotice.ts"
DATA_DIR = "apps/desktop/src/renderer/src/data"
BRIDGE = "apps/desktop/src/renderer/src/data/harnessBridge.ts"
SECURITY = "apps/desktop/src/main/security.ts"
APP = "apps/desktop/src/renderer/src/App.tsx"
PROTOCOL_PATH = PROTOCOL
SHARED = "packages/shared/src/index.ts"
STATES = frozenset({"unchecked", "checking", "ready", "failed", "blocked", "disabled"})
BROWSER_SOURCES = frozenset({"inherit", "auto", "existing-browser", "stored-cookie", "httpx-only"})
AUTH_STATES = frozenset({"complete", "partial", "broken", "missing", "unknown"})
TEXT_FIELDS = frozenset({"provider", "model", "binarySource"})
OPTIONAL_FIELDS = frozenset({"checkedAt", "code", "requestRejected"})
PROTOCOL_FIELDS = STATES | BROWSER_SOURCES | AUTH_STATES | TEXT_FIELDS | OPTIONAL_FIELDS | frozenset({
    "state", "summary", "authState", "browserSourcePolicy", "ConnectionCheck", "ConnectionReport",
})
REPORT_FRAGMENTS = (
    'import { codePointLength } from "@boss-harness/shared";',
    "const SUMMARY_LIMIT = 4096;",
    "const CODE_LIMIT = 120;",
    "const NAME_LIMIT = 200;",
    "const TIME_LIMIT = 64;",
    'new Set(["unchecked", "checking", "ready", "failed", "blocked", "disabled"])',
    'new Set(["inherit", "auto", "existing-browser", "stored-cookie", "httpx-only"])',
    'new Set(["complete", "partial", "broken", "missing", "unknown"])',
    'const TEXT_FIELDS = ["provider", "model", "binarySource"] as const;',
    "if (typeof raw.state !== \"string\" || !STATES.has(raw.state)) return null;",
    "if (typeof raw.summary !== \"string\" || codePointLength(raw.summary) > SUMMARY_LIMIT) return null;",
    "typeof raw.checkedAt !== \"string\" || codePointLength(raw.checkedAt) > TIME_LIMIT",
    "typeof raw.code !== \"string\" || codePointLength(raw.code) > CODE_LIMIT",
    "if (typeof text !== \"string\" || codePointLength(text) > NAME_LIMIT) return null;",
    "if (typeof raw.authState !== \"string\" || !AUTH_STATES.has(raw.authState)) return null;",
    "if (typeof raw.browserSourcePolicy !== \"string\" || !BROWSER_SOURCES.has(raw.browserSourcePolicy)) return null;",
    "if (typeof raw.requestRejected !== \"boolean\") return null;",
    "if (!cli || !model || !platform) return null;",
)
APPLICATION_FRAGMENTS = (
    '"connection/read": lambda p: self.connections.read(),',
    '"connection/check": lambda p: self.connections.start(_text(p, "target")),',
)
CONNECTIONS_FRAGMENTS = (
    "report = deepcopy(self.report)",
    "return report",
    'self.report["cli"]',
    'self.report["model"]',
    'self.report["platform"]',
    'self.report["cli"]["browserSourcePolicy"] = browser_source_policy',
    'self.report["platform"]["browserSourcePolicy"] = browser_source_policy',
)
BRIDGE_FRAGMENTS = (
    "export async function connectionReport(target?: ConnectionTarget)",
    "ClientMethods.connectionCheck : ClientMethods.connectionRead",
    "connectionReportOf(response)",
    'if (!report) throw new Error("连接检查回执无法识别");',
    "if (typeof provider !== \"string\" || codePointLength(provider) > MODEL_BRIDGE_TEXT_LIMIT) return undefined;",
    "if (typeof model !== \"string\" || codePointLength(model) > MODEL_BRIDGE_TEXT_LIMIT) return undefined;",
    "return trimmed && codePointLength(trimmed) <= MODEL_BRIDGE_TEXT_LIMIT ? trimmed : undefined;",
)
NOTICE_FRAGMENTS = (
    'import { codePointLength } from "@boss-harness/shared";',
    "if (typeof record.provider === \"string\" && codePointLength(record.provider) <= 200",
    "&& typeof record.model === \"string\" && codePointLength(record.model) <= 200",
)
APP_READY_FRAGMENTS = (
    'const previous = connectionRef.current;',
    'if (event.params?.state === "ready") {',
    'const leftover = previous && !previous.running ? connectionNotice(previous) : "";',
    "showError(leftover);",
    "void refresh();",
    'const notice = view !== previous ? connectionNotice(view) : "";',
    "if (notice) showError(notice);",
)
SECURITY_FRAGMENTS = (
    '"connection/read", "connection/check",',
    'if (payload.method === "connection/check"',
    '[["local", "model", "platform"].includes(params.target)'.replace('[[', '['),
    "typeof params.model !== \"string\" || !/^[^\\s]{1,200}$/u.test(params.model)",
)

NODE_SCRIPT = r"""
let currentModel = "";
globalThis.window = { boss: {
  request: async () => { throw new Error("unexpected request"); },
  status: async () => ({ running: true, repoRoot: "", modelBridge: { provider: "openai", model: currentModel, driven: true } }),
  reconnect: async () => ({ running: true, repoRoot: "" }),
  onNotification: () => () => {},
} };
const { connectionReportOf } = await import("./connectionReport.ts");
const { connectionViewOf } = await import("./connectionNotice.ts");
const { harnessStatus } = await import("./harnessBridge.ts");
const emoji = "\u{1F600}";
const report = value => ({ state: "unchecked", summary: "ok", provider: "openai", model: value });
const reportAccepted = value => connectionReportOf({ cli: report("x"), model: report(value), platform: report("x") })?.model?.model === value;
const viewAccepted = value => connectionViewOf({ state: "ready", running: true, modelBridge: { provider: "openai", model: value, driven: true } })?.modelBridge?.model === value;
const handshakeAccepted = async value => {
  currentModel = value;
  return (await harnessStatus())?.modelBridge?.model === value;
};
const values = [
  "m".repeat(200), "m".repeat(201), emoji.repeat(101), emoji.repeat(200),
  emoji.repeat(201), emoji + "a".repeat(199), emoji + "a".repeat(200),
];
const result = [];
for (const value of values) {
  result.push([reportAccepted(value), viewAccepted(value), await handshakeAccepted(value)]);
}
process.stdout.write(JSON.stringify(result));
"""

EXPECTED_BEHAVIOR = (
    [True, True, True],
    [False, False, False],
    [True, True, True],
    [True, True, True],
    [False, False, False],
    [True, True, True],
    [False, False, False],
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _behavior() -> int:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        protocol_uri = (ROOT / PROTOCOL_PATH).as_uri()
        shared_uri = (ROOT / SHARED).as_uri()
        for path in (ROOT / DATA_DIR).glob("*.ts"):
            text = path.read_text(encoding="utf-8")
            text = re.sub(r'"\./([A-Za-z0-9_]+)"', r'"./\1.ts"', text)
            text = text.replace('"@boss-harness/protocol"', json.dumps(protocol_uri))
            text = text.replace('"@boss-harness/shared"', json.dumps(shared_uri))
            (folder / path.name).write_text(text, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 连接线路码点试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 连接线路码点试算失败，请核对 Node.js 24+ 与连接数据模块"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的连接线路码点结果") from None
    if payload != [list(row) for row in EXPECTED_BEHAVIOR]:
        raise ValueError(
            f"连接线路码点行为不符：期望 {[list(row) for row in EXPECTED_BEHAVIOR]!r}，实际 {payload!r}"
        )
    return len(EXPECTED_BEHAVIOR)


def check_connection_report() -> tuple[int, int]:
    checked = 0
    report = _read(REPORT)
    checked += _expect(REPORT_FRAGMENTS, report, "connectionReport.ts")
    if report.count("codePointLength(") != 4 or ".length > " in report:
        raise ValueError("connectionReport.ts 的四项文本上限必须都按 Unicode 码点计数")
    checked += 2
    app = _read(APP)
    checked += _expect(APP_READY_FRAGMENTS, app, "App.tsx")
    ready_start = app.find('if (event.params?.state === "ready") {')
    ready_end = app.find("        else {", ready_start)
    if ready_start < 0 or ready_end < 0:
        raise ValueError("App.tsx 缺少连接就绪分支")
    ready_block = app[ready_start:ready_end]
    if ready_block.count('showError("")') or ready_block.count("const leftover") != 1:
        raise ValueError("连接就绪分支必须保留上一次失败原因且只展示一次")
    if not (ready_block.find("const leftover") < ready_block.find("showError(leftover);") < ready_block.find("void refresh();")):
        raise ValueError("连接就绪分支必须在校验失败原因后再刷新")
    if "previous && !previous.running" not in ready_block or "connectionNotice(previous)" not in ready_block:
        raise ValueError("连接就绪分支应复用上一次非运行状态的通知")
    checked += 4
    notice = _read(NOTICE)
    checked += _expect(NOTICE_FRAGMENTS, notice, "connectionNotice.ts")
    if notice.count("codePointLength(") != 2 or "record.provider.length" in notice or "record.model.length" in notice:
        raise ValueError("connectionNotice.ts 的线路字段必须按 Unicode 码点计数")
    checked += 2
    checked += _expect(APPLICATION_FRAGMENTS, _read(APPLICATION), "application.py")
    checked += _expect(CONNECTIONS_FRAGMENTS, _read(CONNECTIONS), "connections.py")
    checked += _expect(BRIDGE_FRAGMENTS, _read(BRIDGE), "harnessBridge.ts")
    bridge = _read(BRIDGE)
    if "provider.length > MODEL_BRIDGE_TEXT_LIMIT" in bridge or "model.length > MODEL_BRIDGE_TEXT_LIMIT" in bridge:
        raise ValueError("harnessBridge.ts 的握手线路必须按 Unicode 码点计数")
    security = _read(SECURITY)
    checked += _expect(SECURITY_FRAGMENTS, security, "security.ts")
    if "/^[^\\s]{1,200}$/." in security:
        raise ValueError("security.ts 的 thread/model/set 正则缺少 u 标志，会按 UTF-16 码元计数")
    checked += 2
    protocol = _read(PROTOCOL)
    start = protocol.find("export interface ConnectionCheck {")
    end = protocol.find("export interface PlatformLoginStatus", start)
    if start < 0 or end < 0:
        raise ValueError("协议缺少 ConnectionCheck 段")
    block = protocol[start:end]
    for value in sorted(STATES | BROWSER_SOURCES):
        if f'"{value}"' not in block:
            raise ValueError(f"协议 ConnectionCheck 缺少枚举值 {value}")
        checked += 1
    if "authState?: string;" not in block:
        raise ValueError("authState 在协议中保持有界字符串，由渲染层白名单收口")
    checked += 1
    for field in sorted(TEXT_FIELDS | OPTIONAL_FIELDS):
        if f"{field}?:" not in block:
            raise ValueError(f"协议 ConnectionCheck 缺少可选字段 {field}")
        checked += 1
    if "cli: ConnectionCheck; model: ConnectionCheck; platform: ConnectionCheck" not in block:
        raise ValueError("ConnectionReport 必须固定三张卡片")
    checked += 1
    checked += _behavior()
    return 5, checked


def main() -> int:
    try:
        paths, guards = check_connection_report()
    except ValueError as error:
        print(f"连接报告字段边界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"连接报告字段边界一致：{paths} 条读取路径、{guards} 项字段与投影防护")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
