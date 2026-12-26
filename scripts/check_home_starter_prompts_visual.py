#!/usr/bin/env python3
"""核对首页 starter prompt 建议卡的 CPUI scoped 视觉切片。"""
from __future__ import annotations
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/HomeView.tsx"
STYLE = ROOT / "apps/desktop/src/renderer/src/styles/home-starter-prompts.css"
DOCS = ROOT / "docs/TECHNICAL_REFERENCE.md"
SCOPE = '.home-screen[data-screen-label="新聊天"] .starter-prompts'

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def _rules(css: str) -> list[str]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    selectors: list[str] = []
    for prelude in re.findall(r"([^{}]+)\{", css):
        prelude = prelude.strip()
        if prelude.startswith("@"): continue
        selectors.extend(part.strip() for part in prelude.split(","))
    return selectors

def expect(condition: bool, message: str) -> int:
    if not condition: raise ValueError(message)
    return 1

def main() -> int:
    try:
        component = read(COMPONENT)
        style = read(STYLE)
        docs = read(DOCS)
        structures = 0
        structures += expect(component.count('import "../styles/home-starter-prompts.css";') == 1, "样式导入必须唯一")
        structures += expect('<div className="home-screen" data-screen-label="新聊天">' in component, "首页根节点契约缺失")
        structures += expect('<div className="starter-prompts">' in component and 'key={item.title}' in component, "建议卡列表契约缺失")
        structures += expect('onClick={() => applySuggestion(item.prompt)}' in component and '<item.icon size={18} />' in component, "建议卡回调或图标缺失")
        structures += expect(all(fragment in component for fragment in ('data-home-suggestion-confirm', 'data-home-template-confirm', 'data-home-new-task-confirm', 'useInlineConfirmFocus')), "确认条或焦点契约缺失")
        structures += expect(all(token in style for token in ('--cpui-surface', '--cpui-border', '--cpui-foreground', '--cpui-muted', '--cpui-accent', '--cpui-focus-ring-color', '--cpui-motion-fast')), "CPUI token 不完整")
        structures += expect(all(marker in style for marker in ('@media (max-width: 1199px)', '@media (max-width: 899px)', '@media (max-width: 699px)', '@media (max-height: 680px)', '@media (prefers-reduced-motion: reduce)')), "响应式或 reduced-motion 断点缺失")
        structures += expect(len(_rules(style)) >= 15, "建议卡视觉规则不足")
        behaviors = 0
        behaviors += expect(all(fragment in component for fragment in ('suggestionFillIntent(draftRef.current.text, prompt)', 'draftBusyNow()', 'withDraftText(previous, text)', 'ref.current?.focus()', 'role="alert"', 'disabled={draftBusy}')), "草稿确认/忙碌/焦点行为缺失")
        behaviors += expect(not re.search(r'(?:window\.boss|ipcRenderer|fetch\(|dangerouslySetInnerHTML|innerHTML)', component), "新增危险运行时能力")
        behaviors += expect(not re.search(r'@import\b|\burl\s*\(|!important|transition\s*:\s*none\b', style, re.I), "样式包含外部资源或无效动效")
        behaviors += expect(not re.search(r'#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla)\s*\(', style, re.I), "样式硬编码颜色")
        behaviors += expect(all(selector.startswith(SCOPE) for selector in _rules(style)), "样式越界选择器")
        behaviors += expect(':focus-visible' in style and 'outline:' in style, "焦点可见规则缺失")
        behaviors += expect('transition-duration: 0.01ms' in style, "reduced-motion 未使用近零时长")
        behaviors += expect('check_home_starter_prompts_visual.py' in docs and '首页建议卡' in docs, "技术参考缺少 visual guard 说明")
        behaviors += expect('grid-template-columns: minmax(0, 1fr)' in style, "窄窗未切换单列")
    except (OSError, ValueError) as error:
        print(f"首页建议卡视觉核对失败：{error}", file=sys.stderr)
        return 2
    print(f"首页建议卡视觉边界一致：{structures} 项结构、{behaviors} 项行为")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
