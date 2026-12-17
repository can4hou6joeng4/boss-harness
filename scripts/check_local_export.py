#!/usr/bin/env python3
"""核对本地 Markdown 导出的标题收敛、码点截断与拼装顺序。

内核不支持 `threadExport` 时，标题栏回退到渲染层 `exportMarkdown`。标题属于元数据：
必须折叠连续空白、去除首尾空白、按共享 `codePointLength` 判断 200 个 Unicode 码点、
按码点截断并在空标题时回退，不能把换行或超长标题带进 `#` 标题行，也不能按 UTF-16
码元提前截断 emoji 等补充平面字符。正文、段落、列表与工具复制文本保持原有顺序，
不改写用户或模型自己的 Markdown 正文。
"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXPORT = "apps/desktop/src/renderer/src/data/exportMarkdown.ts"
DATA = "apps/desktop/src/renderer/src/data"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"
MODULES = (
    "exportMarkdown.ts",
    "messageCopy.ts",
    "approvalCopy.ts",
    "toolOutcome.ts",
    "toolSource.ts",
    "toolTiming.ts",
    "timeFormat.ts",
    "turnTiming.ts",
)
EXPECTED_BEHAVIORS = 24

EXPORT_FRAGMENTS = (
    'import { codePointLength } from "@boss-harness/shared";',
    'import type { MessageItem } from "./mockData";',
    'import { messageCopyText } from "./messageCopy";',
    "export const LOCAL_EXPORT_TITLE_LIMIT = 200;",
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    'const collapsedTitle = title.replace(/\\s+/g, " ").trim();',
    "const exportedTitle = (codePointLength(collapsedTitle) > LOCAL_EXPORT_TITLE_LIMIT",
    "? sliceCodePoints(collapsedTitle, LOCAL_EXPORT_TITLE_LIMIT)",
    ': collapsedTitle) || "当前会话";',
    "const sections = messages.map(message => {",
    "const tool = message.toolUse || message.approval",
    "? messageCopyText({ toolUse: message.toolUse, approval: message.approval })",
    "const body = [",
    "message.content,",
    "...(message.paragraphs ?? []),",
    "...(message.bullets ?? []).map(line => `- ${line}`),",
    "tool,",
    '].filter(Boolean).join("\\n\\n");',
    'return `## ${message.role === "user" ? "你" : "BOSS Harness"}\\n\\n${body}`;',
    'return `# ${exportedTitle}\\n\\n${sections.join("\\n\\n")}`;',
)

ORDERED = (
    (
        'const collapsedTitle = title.replace(/\\s+/g, " ").trim();',
        "const exportedTitle =",
        "codePointLength(collapsedTitle) > LOCAL_EXPORT_TITLE_LIMIT",
        "sliceCodePoints(collapsedTitle, LOCAL_EXPORT_TITLE_LIMIT)",
        ': collapsedTitle) || "当前会话";',
        "const sections = messages.map(message => {",
        "const tool = message.toolUse || message.approval",
        "? messageCopyText({ toolUse: message.toolUse, approval: message.approval })",
        "const body = [",
        "message.content,",
        "...(message.paragraphs ?? []),",
        "...(message.bullets ?? []).map(line => `- ${line}`),",
        "tool,",
        'return `## ${message.role === "user" ? "你" : "BOSS Harness"}\\n\\n${body}`;',
        'return `# ${exportedTitle}\\n\\n${sections.join("\\n\\n")}`;',
    ),
)

NODE_SCRIPT = r'''
import { exportMarkdown } from "./exportMarkdown.ts";

let passed = 0;
function expect(name, ok) {
  if (!ok) throw new Error(`断言失败：${name}`);
  passed += 1;
}
const heading = (title) => exportMarkdown(title, []).split("\n", 1)[0].slice(2);
const emoji = "😀";
const cases = [
  ["空标题回退", "", "当前会话"],
  ["空白标题回退", " \n\t ", "当前会话"],
  ["折叠空白并 trim", "  标题\n\tA    B  ", "标题 A B"],
  ["ASCII 200 原样", "a".repeat(200), "a".repeat(200)],
  ["ASCII 201 截为 200", "a".repeat(201), "a".repeat(200)],
  ["60 个 emoji 原样", emoji.repeat(60), emoji.repeat(60)],
  ["100 个 emoji 原样", emoji.repeat(100), emoji.repeat(100)],
  ["101 个 emoji 原样", emoji.repeat(101), emoji.repeat(101)],
  ["120 个 emoji 原样", emoji.repeat(120), emoji.repeat(120)],
  ["200 个 emoji 原样", emoji.repeat(200), emoji.repeat(200)],
  ["201 个 emoji 截为 200", emoji.repeat(201), emoji.repeat(200)],
  ["混合 200 码点原样", "a😀".repeat(100), "a😀".repeat(100)],
  ["混合 201 码点截为 200", "a😀".repeat(100) + "b", "a😀".repeat(100)],
  ["199 ASCII + 末尾 emoji 原样", "a".repeat(199) + emoji, "a".repeat(199) + emoji],
  ["200 ASCII + 末尾 emoji 截为 200", "a".repeat(200) + emoji, "a".repeat(200)],
];
for (const [name, input, want] of cases) expect(name, heading(input) === want);

const emoji200 = heading(emoji.repeat(200));
expect("emoji 结果恰为 200 码点", [...emoji200].length === 200 && emoji200.length === 400);
expect("emoji 结果为合法 Unicode", emoji200.isWellFormed() === true);
const emoji201 = heading(emoji.repeat(201));
expect("201 emoji 截断结果恰为 200 码点", [...emoji201].length === 200 && emoji201.length === 400);
const mixed200 = heading("a😀".repeat(100));
expect("混合 200 码点保持 300 码元且合法", [...mixed200].length === 200 && mixed200.length === 300 && mixed200.isWellFormed() === true);
const mixed201 = heading("a😀".repeat(100) + "b");
expect("混合 201 码点截断为 200 码点", [...mixed201].length === 200 && mixed201 === "a😀".repeat(100));
const longWhitespace = heading("a" + " ".repeat(200) + "b");
expect("折叠空白后再判定 200 码点", longWhitespace === "a b");
const rawTitle = "  标题\nA   B  ";
heading(rawTitle);
expect("输入标题不被修改", rawTitle === "  标题\nA   B  ");

const messages = [
  { id: "u1", role: "user", content: "问题", paragraphs: ["第一段", "第二段"] },
  { id: "a1", role: "assistant", content: "结论", bullets: ["一", "二"] },
  { id: "t1", role: "assistant", content: "", toolUse: { name: "boss_hr_greet", executionState: "pending_approval" } },
];
const messagesSnapshot = JSON.stringify(messages);
const output = exportMarkdown("  导出\n标题  ", messages);
expect("正文顺序与工具复制保持一致", output === [
  "# 导出 标题",
  "",
  "## 你",
  "",
  "问题",
  "",
  "第一段\n\n第二段",
  "",
  "## BOSS Harness",
  "",
  "结论\n\n- 一\n\n- 二",
  "",
  "## BOSS Harness",
  "",
  "工具：boss_hr_greet\n\n状态：等待审批",
].join("\n"));
expect("输入消息不被修改", JSON.stringify(messages) === messagesSnapshot);
console.log(`PASS ${passed}`);
'''


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _rewrite(source: str) -> str:
    rewritten = "".join(
        line for line in source.splitlines(keepends=True) if not line.startswith("import type ")
    ).replace('from "@boss-harness/shared";', 'from "./shared.ts";')
    rewritten = re.sub(r'from "\./([^".]+)";', r'from "./\1.ts";', rewritten)
    if re.search(r"^import type ", rewritten, re.MULTILINE) or re.search(r'from "@boss-harness/', rewritten):
        raise ValueError(f"{EXPORT} 的依赖导入结构已变化，需要更新隔离副本改写")
    return rewritten


def _check_structure(source: str) -> int:
    checked = 0
    checked += _expect(EXPORT_FRAGMENTS, source, EXPORT)
    # 标题先收敛，再进入消息拼装与最终模板。
    for group in ORDERED:
        checked += _ordered(group, source, EXPORT)
    # 反向断言：标题不得直接进入模板，也不得绕过码点截断。
    for forbidden in ("`# ${title}`", "title.slice(", "substring("):
        if forbidden in source:
            raise ValueError(f"{EXPORT} 的本地导出不得包含 {forbidden}")
    if "safeSlice" in source or ".length" in source:
        raise ValueError(f"{EXPORT} 的标题上限与截断必须按 Unicode 码点，不能按 UTF-16 码元")
    if "codePointLength(collapsedTitle) <= LOCAL_EXPORT_TITLE_LIMIT" in source:
        raise ValueError(f"{EXPORT} 的 200 码点边界必须包含恰好等于上限的标题")
    return checked + 3


def _check_behaviors() -> int:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        for name in MODULES:
            (folder / name).write_text(_rewrite(_read(str(Path(DATA) / name))), encoding="utf-8")
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        harness = folder / "harness.mjs"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", str(harness)], capture_output=True, text=True, timeout=120
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("本地导出行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED_BEHAVIORS}" not in result.stdout:
        raise ValueError(f"本地导出行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED_BEHAVIORS


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_local_export.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_local_export.py")
    if f"共 {structure} 项结构、{behavior} 项行为" not in docs:
        raise ValueError(
            f"{DOCS} 需说明 check_local_export.py 检查 {structure} 项结构、{behavior} 项行为"
        )


def check_local_export() -> tuple[int, int]:
    structure = _check_structure(_read(EXPORT))
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_local_export()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"本地导出核对失败，{error}", file=sys.stderr)
        return 2
    print(f"本地导出一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
