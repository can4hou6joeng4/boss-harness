#!/usr/bin/env python3
"""核对渲染层内核错误文案的 Unicode 码点截断与 RPC 后缀。

`harnessBridge.ts` 的 `harnessErrorText()` 先用 `stripIpcErrorWrapper()` 去掉
Electron IPC 包装，再按 Unicode 码点最多保留 300 个码点；空消息回退为通用描述，
仅真正的 RPC 拒绝追加内核码与可选原因码。这里静态固定实现，并在临时目录用
Node 24 直接加载真实模块与真实共享工具核对边界行为。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = "apps/desktop/src/renderer/src/data/harnessBridge.ts"
DATA_DIR = "apps/desktop/src/renderer/src/data"
PROTOCOL = "packages/protocol/src/index.ts"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

FRAGMENTS = (
    'import { codePointLength, formatRelativeTime, stripIpcErrorWrapper } from "@boss-harness/shared";',
    "const HARNESS_ERROR_TEXT_LIMIT = 300;",
    r"const UNSAFE_ERROR_TEXT = /[\p{Cc}\p{Cf}]/gu;",
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    "export function harnessErrorText(error: unknown): string {",
    'const raw = typeof value?.message === "string" && value.message.trim() ? value.message : "";',
    'const stripped = raw ? stripIpcErrorWrapper(raw) : "";',
    "const message = raw",
    "? (codePointLength(stripped) > HARNESS_ERROR_TEXT_LIMIT ? sliceCodePoints(stripped, HARNESS_ERROR_TEXT_LIMIT) : stripped)",
    ': "无法读取本地内核响应";',
    'if (value?.rpcError === true && typeof value.code === "number") {',
    'return `${message}（内核 ${value.code}${typeof data?.code === "string" ? ` / ${data.code}` : ""}）`.replace(UNSAFE_ERROR_TEXT, " ");',
    'return message.replace(UNSAFE_ERROR_TEXT, " ");',
)

NODE_SCRIPT = r"""
const { harnessErrorText } = await import("./harnessBridge.ts");
const E = "😀";
const wrapped = body => `Error invoking remote method 'boss:request': Error: ${body}`;
const rpcWrapped = body => `Error invoking remote method 'boss:request': HarnessRpcError: ${body}`;
const emoji301 = harnessErrorText({ message: E.repeat(301) });
const result = {
  fallbacks: [
    harnessErrorText(undefined),
    harnessErrorText(null),
    harnessErrorText({}),
    harnessErrorText({ message: 42 }),
    harnessErrorText({ message: "" }),
    harnessErrorText({ message: "   " }),
    harnessErrorText(new Error("")),
    harnessErrorText(new Error("\n\t")),
    harnessErrorText("plain string"),
  ],
  plain: [
    harnessErrorText(new Error("boom")),
    harnessErrorText({ message: "plain object" }),
    harnessErrorText(new Error("  hi  ")),
    harnessErrorText({ message: "x".repeat(300) }),
    harnessErrorText({ message: "x".repeat(301) }),
    harnessErrorText({ message: E.repeat(151) }),
    harnessErrorText({ message: E.repeat(200) }),
    harnessErrorText({ message: E.repeat(300) }),
    harnessErrorText({ message: E.repeat(301) }),
    harnessErrorText({ message: "a" + E.repeat(299) }),
    harnessErrorText({ message: "ab" + E.repeat(299) }),
    harnessErrorText({ message: "a".repeat(299) + E.repeat(10) }),
    harnessErrorText({ message: "a".repeat(301) }),
  ],
  wrappers: [
    harnessErrorText(new Error(wrapped("boom"))),
    harnessErrorText(new Error(rpcWrapped("rpc boom"))),
    harnessErrorText(new Error(wrapped(""))),
    harnessErrorText(new Error(wrapped(E.repeat(200)))),
    harnessErrorText(new Error(wrapped(E.repeat(301)))),
    harnessErrorText(new Error(wrapped("a".repeat(301)))),
    harnessErrorText(new Error("Error invoking remote method 'boss:request': TypeError: plain")),
  ],
  rpc: [
    harnessErrorText({ rpcError: true, code: -32000, message: "failed", data: { code: "BAD" } }),
    harnessErrorText({ rpcError: true, code: -32602, message: "failed" }),
    harnessErrorText({ rpcError: true, code: -32000, message: "failed", data: { code: 42 } }),
    harnessErrorText({ rpcError: true, code: -32000, message: "failed", data: null }),
    harnessErrorText({ rpcError: true, code: -32000, message: "failed", data: ["x"] }),
    harnessErrorText({ rpcError: true, code: "32000", message: "failed", data: { code: "BAD" } }),
    harnessErrorText({ rpcError: "true", code: -32000, message: "failed", data: { code: "BAD" } }),
    harnessErrorText({ code: -32000, message: "failed", data: { code: "BAD" } }),
    harnessErrorText({ rpcError: false, code: -32000, message: "failed", data: { code: "BAD" } }),
    harnessErrorText({ rpcError: true, code: -32000, message: "   ", data: { code: "BAD" } }),
    harnessErrorText({ rpcError: true, code: -32000, message: E.repeat(301), data: { code: "BAD" } }),
    harnessErrorText({ rpcError: true, code: -32000, message: rpcWrapped(E.repeat(200)), data: { code: "BAD" } }),
  ],
  controls: [
    harnessErrorText({ message: "a\u0000b" }),
    harnessErrorText({ message: "a\u202Eb\u2066c\u200Bd" }),
    harnessErrorText(new Error("x\u001b[31my")),
    harnessErrorText({ message: "  x\u0085y  " }),
    harnessErrorText({ rpcError: true, code: -32000, message: "bad\u202E", data: { code: "C\u0000D" } }),
    harnessErrorText({ rpcError: true, code: -32000, message: "ok", data: { code: "B\u200B\u2066AD" } }),
  ],
  shapes: [
    [emoji301.isWellFormed(), emoji301.length, [...emoji301].length],
    [harnessErrorText({ rpcError: true, code: -32000, message: E.repeat(301), data: { code: "BAD" } }).endsWith("（内核 -32000 / BAD）")],
    [emoji301.endsWith("…")],
  ],
};
process.stdout.write(JSON.stringify(result));
"""

EMOJI = "😀"
FALLBACK = "无法读取本地内核响应"

EXPECTED = {
    "fallbacks": [FALLBACK] * 9,
    "plain": (
        "boom",
        "plain object",
        "  hi  ",
        "x" * 300,
        "x" * 300,
        EMOJI * 151,
        EMOJI * 200,
        EMOJI * 300,
        EMOJI * 300,
        "a" + EMOJI * 299,
        "ab" + EMOJI * 298,
        "a" * 299 + EMOJI,
        "a" * 300,
    ),
    "wrappers": (
        "boom",
        "rpc boom",
        "",
        EMOJI * 200,
        EMOJI * 300,
        "a" * 300,
        "Error invoking remote method 'boss:request': TypeError: plain",
    ),
    "rpc": (
        "failed（内核 -32000 / BAD）",
        "failed（内核 -32602）",
        "failed（内核 -32000）",
        "failed（内核 -32000）",
        "failed（内核 -32000）",
        "failed",
        "failed",
        "failed",
        "failed",
        f"{FALLBACK}（内核 -32000 / BAD）",
        f"{EMOJI * 300}（内核 -32000 / BAD）",
        f"{EMOJI * 200}（内核 -32000 / BAD）",
    ),
    "controls": (
        "a b",
        "a b c d",
        "x [31my",
        "  x y  ",
        "bad （内核 -32000 / C D）",
        "ok（内核 -32000 / B  AD）",
    ),
    "shapes": (
        [True, 600, 300],
        [True],
        [False],
    ),
}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _brief(value: object) -> str:
    text = repr(value)
    return text if len(text) <= 160 else f"{text[:157]}…"


def _run_node() -> dict:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        protocol_uri = (ROOT / PROTOCOL).as_uri()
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
            raise ValueError("Node 内核错误文案试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 内核错误文案试算失败，请核对 Node.js 24+ 与 harnessBridge.ts"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的内核错误文案结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回内核错误文案矩阵")
    return payload


def _compare(payload: dict) -> int:
    total = 0
    for key, expected in EXPECTED.items():
        actual = payload.get(key)
        if not isinstance(actual, list):
            raise ValueError(f"Node 未返回 {key} 列表")
        if len(actual) != len(expected):
            raise ValueError(f"内核错误文案 {key} 用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
        for index, (got, want) in enumerate(zip(actual, expected)):
            if got != want:
                raise ValueError(
                    f"内核错误文案 {key} 第 {index + 1} 个用例不符："
                    f"期望 {_brief(want)}，实际 {_brief(got)}"
                )
        total += len(expected)
    return total


def _check_structure() -> int:
    source = _read(BRIDGE)
    checked = _expect(FRAGMENTS, source, BRIDGE)
    if "safeSlice" in source:
        raise ValueError(f"{BRIDGE} 的内核错误文案必须按 Unicode 码点截断，不能退回 safeSlice")
    checked += 1
    if source.count("HARNESS_ERROR_TEXT_LIMIT") != 3:
        raise ValueError(f"{BRIDGE} 的 300 码点上限必须只定义一次并用于判断与截取")
    checked += 1
    start = source.find("export function harnessErrorText(")
    end = source.find("function contextRequest<", start)
    if start < 0 or end < 0:
        raise ValueError(f"{BRIDGE} 缺少 harnessErrorText 函数块")
    block = source[start:end]
    if ".length" in block:
        raise ValueError(f"{BRIDGE} 的 harnessErrorText 不得按 UTF-16 码元计数")
    if block.count("codePointLength(") != 1:
        raise ValueError(f"{BRIDGE} 的 harnessErrorText 必须恰好调用一次 codePointLength")
    checked += 3
    return checked


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_harness_error_text.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_harness_error_text.py")
    if "共 19 项结构、50 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_harness_error_text.py 检查 19 项结构、50 项行为")
    return 2


def check_harness_error_text() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _compare(_run_node())
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_harness_error_text()
    except (OSError, ValueError) as error:
        print(f"内核错误文案规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"内核错误文案规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
