#!/usr/bin/env python3
"""核对 useSessionBranches 内部未消费类型导出的退役边界。"""

from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "apps/desktop/src/renderer/src/data/useSessionBranches.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"
DEAD_EXPORT = "export type SessionBranchControl = ReturnType<typeof useSessionBranches>;"
DEAD_EXPORT_PATTERN = re.compile(
    r"(?m)^\s*export\s+type\s+SessionBranchControl\s*=\s*ReturnType<\s*typeof\s+useSessionBranches\s*>\s*;\s*$"
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _strip_non_code(source: str) -> str:
    """保留换行并屏蔽注释、字符串，避免回流文本触发导出守卫。"""
    result: list[str] = []
    state = "normal"
    index = 0
    while index < len(source):
        character = source[index]
        next_character = source[index + 1] if index + 1 < len(source) else ""
        if state == "normal":
            if character == "/" and next_character == "/":
                result.extend((" ", " "))
                state = "line-comment"
                index += 2
                continue
            if character == "/" and next_character == "*":
                result.extend((" ", " "))
                state = "block-comment"
                index += 2
                continue
            if character in {"'", '"', "`"}:
                result.append(" ")
                state = character
                index += 1
                continue
            result.append(character)
            index += 1
            continue

        if character in {"\n", "\r"}:
            result.append(character)
            if state == "line-comment":
                state = "normal"
            index += 1
            continue

        if state == "line-comment":
            result.append(" ")
            index += 1
            continue
        if state == "block-comment":
            if character == "*" and next_character == "/":
                result.extend((" ", " "))
                state = "normal"
                index += 2
            else:
                result.append(" ")
                index += 1
            continue

        result.append(" ")
        if character == "\\":
            if next_character in {"\n", "\r"}:
                result.append(next_character)
                index += 2
            else:
                if next_character:
                    result.append(" ")
                    index += 2
                else:
                    index += 1
            continue
        if character == state:
            state = "normal"
        index += 1
    return "".join(result)


def _problems(source: str) -> list[str]:
    problems: list[str] = []
    if DEAD_EXPORT_PATTERN.search(_strip_non_code(source)):
        problems.append(f"仍保留无消费者类型导出：{DEAD_EXPORT}")
    return problems


def _expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def main() -> int:
    source = _read(SOURCE)
    docs = _read(DOCS)
    structural = 0
    structural += _expect("export function useSessionBranches(" in source, "useSessionBranches 实现缺失")
    structural += _expect("export interface BranchThreadControl" in source, "BranchThreadControl 真实类型契约缺失")
    structural += _expect("export interface SessionBranchState" in source, "SessionBranchState 真实类型契约缺失")
    structural += _expect("export interface BranchSupport" in source, "BranchSupport 真实类型契约缺失")
    structural += _expect(not _problems(source), "useSessionBranches 死导出未清理")
    structural += _expect("check_session_branches_dead_export.py" in docs, "技术参考缺少死导出守卫索引")
    structural += _expect("### `check_session_branches_dead_export.py`" in docs, "技术参考缺少死导出守卫小节")

    behavior = 0
    restored = source.rstrip() + f"\n{DEAD_EXPORT}\n"
    behavior += _expect(bool(_problems(restored)), "精确死导出回流未被拒绝")
    behavior += _expect(not _problems(source + "\nexport type SessionBranchControlPreview = ReturnType<typeof useSessionBranches>;\n"),
                        "相似类型名被错误拒绝")
    behavior += _expect(not _problems(source + "\n// export type SessionBranchControl = ReturnType<typeof useSessionBranches>;\n"),
                        "注释中的声明被错误拒绝")
    behavior += _expect(not _problems(source + "\n/*\nexport type SessionBranchControl = ReturnType<typeof useSessionBranches>;\n*/\n"),
                        "块注释中的声明被错误拒绝")
    behavior += _expect(not _problems(source + "\nconst template = `\nexport type SessionBranchControl = ReturnType<typeof useSessionBranches>;\n`;\n"),
                        "模板字符串中的声明被错误拒绝")
    behavior += _expect(not _problems(source + "\nconst note = \"SessionBranchControl\";\n"),
                        "字符串中的类型名被错误拒绝")

    summary = f"共 {structural} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"技术参考缺少检查计数：{summary}")
    print(f"SessionBranchControl dead export: {structural} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"SessionBranchControl dead export 检查失败：{error}")
        raise SystemExit(1) from None
