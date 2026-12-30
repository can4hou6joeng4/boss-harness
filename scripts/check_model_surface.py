#!/usr/bin/env python3
"""核对模型可见面的跨文件不变量：招聘系统提示枚举的工具集必须与实际工具允许清单一致。

`SYSTEM_INSTRUCTIONS` 是手写的中文提示文本，新增 / 删除 / 改名业务工具时若漏改它，
模型会被提示导向不存在的工具，或看不到已登记的工具。本守卫用标准库 AST 解析
`tools/boss_cli.py` 的 `TOOLS` 真源，与 `tools/recruitment.py` 的提示文本逐名比对，
并锁定两个审批工具的「需明确批准」措辞，防止提示与契约悄悄漂移。
"""

from __future__ import annotations

import ast
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
BOSS_CLI = ROOT / "harness/src/boss_harness/tools/boss_cli.py"
RECRUITMENT = ROOT / "harness/src/boss_harness/tools/recruitment.py"

#: 提示文本中出现的业务工具名形态（boss_ 前缀 + 小写字母 / 下划线）。
_TOOL_NAME_PATTERN = re.compile(r"\bboss_[a-z_]+\b")
#: 审批工具必须在提示里被描述为需要明确批准，且不得被宣称为只读。
_APPROVAL_TOOLS = ("boss_hr_greet", "boss_hr_resume")
_APPROVAL_PHRASES = ("需操作者明确批准", "明确批准", "需操作者明确批准，不得自动重试")


def _literal_tools(source: str) -> tuple[str, ...]:
    """从 `boss_cli.py` 的 `TOOLS` 元组字面量解析工具名，保持声明顺序。"""
    tree = ast.parse(source, filename=str(BOSS_CLI))
    for node in tree.body:
        target = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target = node.target.id
            value = node.value
        elif isinstance(node, ast.Assign) and node.targets and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
            value = node.value
        if target != "TOOLS" or not isinstance(value, (ast.Tuple, ast.List)):
            continue
        names: list[str] = []
        for element in value.elts:
            if not isinstance(element, ast.Dict):
                raise ValueError("TOOLS 成员必须是字典字面量")
            name_key = None
            for key, val in zip(element.keys, element.values):
                if isinstance(key, ast.Constant) and key.value == "name" and isinstance(val, ast.Constant):
                    name_key = val.value
            if not isinstance(name_key, str) or not name_key.strip():
                raise ValueError("TOOLS 成员缺少字符串 name")
            names.append(name_key)
        if not names:
            raise ValueError("TOOLS 元组为空")
        if len(names) != len(set(names)):
            raise ValueError("TOOLS 含重名工具")
        return tuple(names)
    raise ValueError("boss_cli.py 未找到 TOOLS 元组")


def _prompt_tool_names(source: str) -> set[str]:
    """从 `recruitment.py` 的 SYSTEM_INSTRUCTIONS 文本提取被枚举的工具名。"""
    tree = ast.parse(source, filename=str(RECRUITMENT))
    instructions = None
    for node in tree.body:
        target = None
        if isinstance(node, ast.Assign) and node.targets and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
        if target != "SYSTEM_INSTRUCTIONS":
            continue
        value = node.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            instructions = value.value
        elif isinstance(value, ast.JoinedStr):
            parts: list[str] = []
            for part in value.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    parts.append(part.value)
            instructions = "".join(parts)
        break
    if instructions is None:
        raise ValueError("recruitment.py 未找到 SYSTEM_INSTRUCTIONS 文本")
    return set(_TOOL_NAME_PATTERN.findall(instructions))


def check_model_surface() -> tuple[int, int, int]:
    """返回 (工具总数, 提示枚举数, 审批工具数)。任一不一致抛 ValueError。"""
    real = _literal_tools(BOSS_CLI.read_text(encoding="utf-8"))
    real_set = set(real)
    mentioned = _prompt_tool_names(RECRUITMENT.read_text(encoding="utf-8"))

    missing = sorted(real_set - mentioned)
    if missing:
        raise ValueError("SYSTEM_INSTRUCTIONS 未枚举已登记工具：" + "、".join(missing))
    extra = sorted(mentioned - real_set)
    if extra:
        raise ValueError("SYSTEM_INSTRUCTIONS 枚举了未登记工具：" + "、".join(extra))

    text = RECRUITMENT.read_text(encoding="utf-8")
    for tool in _APPROVAL_TOOLS:
        if tool not in text:
            raise ValueError(f"审批工具 {tool} 未在 SYSTEM_INSTRUCTIONS 出现")
    if not any(phrase in text for phrase in _APPROVAL_PHRASES):
        raise ValueError("审批工具缺少「需明确批准」措辞")
    approval_count = sum(1 for tool in _APPROVAL_TOOLS if tool in real_set)
    if approval_count != len(_APPROVAL_TOOLS):
        raise ValueError("审批工具集合与 TOOLS 不一致")

    return len(real), len(mentioned), approval_count


def main() -> int:
    try:
        total, mentioned, approval = check_model_surface()
    except (OSError, SyntaxError, ValueError) as error:
        print(f"模型可见面核对失败，{error}", file=sys.stderr)
        return 2
    print(
        f"模型可见面一致：SYSTEM_INSTRUCTIONS 枚举 {mentioned} 个工具，"
        f"与 TOOLS 允许清单 {total} 个逐名一致（含 {approval} 个审批工具的批准措辞）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
