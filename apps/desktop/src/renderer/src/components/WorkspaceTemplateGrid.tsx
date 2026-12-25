import { IconChevronRight, IconSparkles } from "./Icons";
import type { StrategyDomain } from "../data/mockData";
import "../styles/workspace-template-grid.css";

export interface WorkspaceTemplateGridProps {
  templates: StrategyDomain[];
  onDraft: (text: string) => void;
}

export function WorkspaceTemplateGrid({ templates, onDraft }: WorkspaceTemplateGridProps) {
  return <div className="workspace-template-grid-surface">
    {templates.map(template => <button key={template.id} onClick={() => onDraft(template.defaultPrompt)}>
      <span className="skill-icon"><IconSparkles size={23} /></span>
      <strong>{template.name}</strong>
      <p>{template.desc}</p>
      <span className="skill-action">在新聊天中使用<IconChevronRight size={12} /></span>
    </button>)}
  </div>;
}
