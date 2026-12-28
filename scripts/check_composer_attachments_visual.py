#!/usr/bin/env python3
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "apps/desktop/src/renderer/src/shell/ComposerAttachments.tsx"
PARENT = ROOT / "apps/desktop/src/renderer/src/shell/Composer.tsx"

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def component_problems(component: str) -> list[str]:
    required = (
        'type="button"',
        'aria-label={`移除附件 ${file.name}`}',
        'disabled={submitting}',
        'onClick={() => onRemove(file.id)}',
        'key={file.id}',
        'if (!attachments.length) return null;',
    )
    return [f"附件组件缺少：{token}" for token in required if token not in component]

def main() -> int:
    component = read(COMPONENT); parent = read(PARENT); checked = 0; behavior = 0
    required = (
        'import { IconClose, IconFolder } from "../components/Icons";',
        'import { attachmentSizeText } from "../data/attachmentSize";',
        'import type { DraftAttachment } from "../data/composerDraft";',
        'export interface ComposerAttachmentsProps {', 'attachments: readonly DraftAttachment[];', 'submitting: boolean;', 'onRemove: (id: string) => void;',
        'export function ComposerAttachments(', 'if (!attachments.length) return null;', 'className="attachment-list"', 'className="attachment-chip"', 'key={file.id}',
        'title={`${file.name} · ${attachmentSizeText(file.size)}`}', 'IconFolder size={15}', 'attachmentSizeText(file.size)} · 文本', 'type="button"', 'aria-label={`移除附件 ${file.name}`}',
        'disabled={submitting}', 'onClick={() => onRemove(file.id)}', 'IconClose size={12}',
    )
    for token in required:
        if token not in component: raise SystemExit(f"missing marker: {token}")
        checked += 1
    if component_problems(component): raise SystemExit("附件组件基线契约不完整")
    if '<ComposerAttachments attachments={attachments}' not in parent: raise SystemExit('parent wiring missing')
    if 'attachments.filter(item => item.id !== id)' not in parent: raise SystemExit('parent remove callback missing')
    if 'attachments.map(file =>' in parent or 'className="attachment-list"' in parent: raise SystemExit('attachment JSX leaked into parent')
    checked += 3
    for token in ('fetch(', 'window.boss', 'ipcRenderer', 'localStorage', 'sessionStorage', 'setTimeout(', 'setInterval(', 'document.', 'dangerouslySetInnerHTML', 'createPortal('):
        if token in component: raise SystemExit(f'dangerous runtime marker: {token}')
        behavior += 1
    for mutated in (component.replace('type="button"', '', 1), component.replace('aria-label={`移除附件 ${file.name}`}', '', 1), component.replace('disabled={submitting}', '', 1), component.replace('onClick={() => onRemove(file.id)}', '', 1), component.replace('key={file.id}', 'key={file.name}', 1), component.replace('if (!attachments.length) return null;', '')):
        if not component_problems(mutated): raise SystemExit("附件组件 mutation 未触发契约守卫")
        behavior += 1
    print(f"Composer attachments visual: {checked} structural checks, {behavior} behavior checks passed")
    return 0
if __name__ == "__main__": raise SystemExit(main())
