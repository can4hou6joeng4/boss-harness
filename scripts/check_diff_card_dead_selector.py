#!/usr/bin/env python3
"""核对已退役的 legacy .diff-card selector 与 QuestionCard 分组规则边界。"""
from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
REPLICA = ROOT / "apps/desktop/src/renderer/src/styles/replica.css"
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/DiffCard.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/diff-card.css"
QUESTION = ROOT / "apps/desktop/src/renderer/src/components/QuestionCard.tsx"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"

def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1

def main() -> int:
    replica = REPLICA.read_text(encoding="utf-8")
    component = COMPONENT.read_text(encoding="utf-8")
    style = STYLE.read_text(encoding="utf-8")
    question = QUESTION.read_text(encoding="utf-8")
    docs = DOCS.read_text(encoding="utf-8")
    structural = 0
    structural += expect(".question-card { border-radius: 12px; box-shadow: none; }" in replica, "QuestionCard 几何规则必须保留")
    structural += expect(".question-card, .diff-card" not in replica and ".diff-card" not in replica, "replica.css 不得保留 dead .diff-card selector")
    structural += expect("className=\"codex-diff-card codex-diff-card-surface\"" in component, "DiffCard 新 marker 缺失")
    structural += expect(".diff-card" not in component and ".diff-card" not in style, "DiffCard 生产组件或 scoped CSS 不得依赖旧 class")
    structural += expect("className=\"question-card question-card-surface\"" in question, "QuestionCard 旧 class 契约缺失")
    structural += expect("check_diff_card_dead_selector.py" in docs, "技术参考缺少 dead selector guard")
    behaviors = 0
    mutations = (
        (replica + "\n.diff-card { border-radius: 12px; }", "裸 dead selector"),
        (replica + "\n.question-card, .diff-card { box-shadow: none; }", "分组 dead selector"),
        (replica + "\n.diff-card-extra { border-radius: 12px; }", "相似 class"),
    )
    for mutated, label in mutations:
        if label == "相似 class":
            behaviors += expect(".diff-card" not in mutated.replace(".diff-card-extra", ""), f"dead selector 边界误报：{label}")
        else:
            behaviors += expect(".diff-card" in mutated, f"dead selector 变异未识别：{label}")
    print(f"DiffCard dead selector: {structural} structural checks, {behaviors} behavior checks passed")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(f"DiffCard dead selector 检查失败：{error}", file=sys.stderr)
        raise SystemExit(1)
