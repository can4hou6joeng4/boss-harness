#!/usr/bin/env python3
"""核对桌面队列手动刷新结果的展示文案。

`queueRefresh.ts` 把不可信的刷新返回值收敛成三种界面结果：成功为 null，
不可读为保守提示，其余情况折叠空白、裁剪首尾并按 240 个 Unicode 码点上限截断原因。
这里静态核对模块结构，并用 Node 24 加载真实模块与真实共享工具试算边界用例。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/queueRefresh.ts"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"
IMPORT_LINE = 'import { codePointLength } from "@boss-harness/shared";\n'

FRAGMENTS = (
    IMPORT_LINE.rstrip("\n"),
    "/** 队列手动刷新的结果：成功时不带原因，失败时带回可展示的原因。 */",
    "export interface QueueRefreshResult {",
    "ok: boolean;",
    "message?: string;",
    "const MESSAGE_LIMIT = 240;",
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    "/** 折叠空白、裁剪首尾并按 Unicode 码点上限截断，不补省略号。 */",
    "function compactMessage(message: string): string {",
    r'const collapsed = message.replace(/\s+/g, " ").trim();',
    "return codePointLength(collapsed) > MESSAGE_LIMIT ? sliceCodePoints(collapsed, MESSAGE_LIMIT) : collapsed;",
    "export function queueRefreshErrorText(value: unknown): string | null {",
    'if (!value || typeof value !== "object") return "刷新结果未确认";',
    "const record = value as Record<string, unknown>;",
    "if (record.ok === true) return null;",
    'const message = typeof record.message === "string" ? compactMessage(record.message) : "";',
    'return message || "原因未知";',
)

NODE_SCRIPT = r"""
const E = "😀";
const { queueRefreshErrorText } = await import("./queueRefresh.ts");
const text = value => queueRefreshErrorText(value);
const truncated = text({ ok: false, message: E.repeat(241) });
const spacedTruncated = text({ ok: false, message: `  ${E.repeat(241)}  ` });
const result = {
  unconfirmed: [text(null), text(undefined), text(42), text("ok")],
  unknown: [
    text([]),
    text({}),
    text({ ok: "true" }),
    text({ message: "" }),
    text({ message: "   " }),
    text({ ok: false, message: ["x"] }),
    text({ ok: false, message: 42 }),
  ],
  success: [text({ ok: true }), text({ ok: true, message: "失败" })],
  whitespace: [
    text({ ok: false, message: "  失败  原因  " }),
    text({ ok: false, message: "\n失败\t原因\r\n下一行" }),
    text({ ok: false, message: `  ${E.repeat(121)}  ` }),
    text({ ok: false, message: ` ${E.repeat(120)}   x` }),
    spacedTruncated,
  ],
  ascii: [
    text({ message: "x".repeat(240) }),
    text({ message: "x".repeat(241) }),
    text({ message: "x".repeat(239) + E }),
    text({ message: "x".repeat(240) + E }),
  ],
  emoji: [
    text({ message: E.repeat(120) }),
    text({ message: E.repeat(120) + "x" }),
    text({ message: "x" + E.repeat(120) }),
    text({ message: E.repeat(240) }),
    text({ message: E.repeat(241) }),
    text({ message: "a" + E.repeat(239) }),
    text({ message: "ab" + E.repeat(239) }),
    text({ message: "a" + E.repeat(240) }),
    text({ message: E.repeat(239) + "ab" }),
    text({ message: E.repeat(119) + "x".repeat(122) }),
  ],
  cjk: [
    text({ message: "中".repeat(239) }),
    text({ message: "中".repeat(240) }),
    text({ message: "中".repeat(241) }),
  ],
  shapes: [
    [truncated.isWellFormed(), Array.from(truncated).length, truncated.length],
    [truncated.endsWith("…")],
    [spacedTruncated.isWellFormed(), Array.from(spacedTruncated).length],
  ],
};
process.stdout.write(JSON.stringify(result));
"""

UNCONFIRMED = "刷新结果未确认"
UNKNOWN = "原因未知"
EMOJI = "😀"
EXPECTED = {
    "unconfirmed": (UNCONFIRMED,) * 4,
    "unknown": (UNKNOWN,) * 7,
    "success": (None, None),
    "whitespace": (
        "失败 原因",
        "失败 原因 下一行",
        EMOJI * 121,
        f"{EMOJI * 120} x",
        EMOJI * 240,
    ),
    "ascii": (
        "x" * 240,
        "x" * 240,
        "x" * 239 + EMOJI,
        "x" * 240,
    ),
    "emoji": (
        EMOJI * 120,
        EMOJI * 120 + "x",
        "x" + EMOJI * 120,
        EMOJI * 240,
        EMOJI * 240,
        "a" + EMOJI * 239,
        "ab" + EMOJI * 238,
        "a" + EMOJI * 239,
        EMOJI * 239 + "a",
        EMOJI * 119 + "x" * 121,
    ),
    "cjk": (
        "中" * 239,
        "中" * 240,
        "中" * 240,
    ),
    "shapes": (
        [True, 240, 480],
        [False],
        [True, 240],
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
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        source = _read(TARGET)
        if IMPORT_LINE not in source:
            raise ValueError("目标模块缺少 codePointLength 导入，无法在隔离目录中试算")
        shared_uri = (folder / "shared.ts").as_uri()
        copied = source.replace(
            IMPORT_LINE,
            f"import {{ codePointLength }} from {json.dumps(shared_uri)};\n",
            1,
        )
        (folder / "queueRefresh.ts").write_text(copied, encoding="utf-8")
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
            raise ValueError("Node 刷新文案试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 刷新文案试算失败，请核对 Node.js 24+ 与 queueRefresh.ts"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的刷新文案结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回刷新文案矩阵")
    return payload


def _compare(payload: dict) -> int:
    total = 0
    for key, expected in EXPECTED.items():
        actual = payload.get(key)
        if not isinstance(actual, list):
            raise ValueError(f"Node 未返回 {key} 列表")
        if len(actual) != len(expected):
            raise ValueError(f"刷新文案 {key} 用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
        for index, (got, want) in enumerate(zip(actual, expected)):
            if got != want:
                raise ValueError(
                    f"刷新文案 {key} 第 {index + 1} 个用例不符："
                    f"期望 {_brief(want)}，实际 {_brief(got)}"
                )
        total += len(expected)
    return total


def _check_structure() -> int:
    source = _read(TARGET)
    checked = _expect(FRAGMENTS, source, TARGET)
    if "safeSlice" in source:
        raise ValueError(f"{TARGET} 的队列刷新原因必须按 Unicode 码点截断，不能退回 safeSlice")
    checked += 1
    if ".length" in source:
        raise ValueError(f"{TARGET} 不得按 UTF-16 码元长度截断刷新原因")
    checked += 1
    if source.count("MESSAGE_LIMIT") != 3:
        raise ValueError(f"{TARGET} 的 240 码点上限必须只定义一次并用于判断与截断")
    checked += 1
    if source.count("codePointLength(") != 1:
        raise ValueError(f"{TARGET} 必须恰好调用一次 codePointLength")
    checked += 1
    if source.count("sliceCodePoints(") != 2:
        raise ValueError(f"{TARGET} 应按码点截取一次并本地定义一次 sliceCodePoints")
    checked += 1
    if source.count("compactMessage(") != 2:
        raise ValueError(f"{TARGET} 的 compactMessage 必须定义一次并调用一次")
    checked += 1
    return checked


def _check_behaviors() -> int:
    return _compare(_run_node())


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_queue_refresh.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_queue_refresh.py")
    if "共 24 项结构、38 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_queue_refresh.py 检查 24 项结构、38 项行为")
    return 2


def check_queue_refresh() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_queue_refresh()
    except (OSError, ValueError) as error:
        print(f"队列刷新文案核对失败，{error}", file=sys.stderr)
        return 2
    print(f"队列刷新文案一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
