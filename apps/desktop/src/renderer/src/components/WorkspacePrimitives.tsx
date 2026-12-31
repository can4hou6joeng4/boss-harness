import type { ReactNode, Ref } from "react";
import "../styles/workspace-primitives.css";

export interface PageHeaderProps {
  title: string;
  description: string;
  action?: ReactNode;
}

export function PageHeader({ title, description, action }: PageHeaderProps) {
  return <div className="page-heading workspace-page-header-surface">
    <div>
      <h1>{title}</h1>
      <p>{description}</p>
    </div>
    {action}
  </div>;
}

export interface EmptyStateProps {
  className: string;
  icon?: ReactNode;
  title?: ReactNode;
  description: ReactNode;
  headingRef?: Ref<HTMLHeadingElement>;
  headingTabIndex?: number;
  "data-recents-empty"?: string;
  "data-library-empty"?: string;
  children?: ReactNode;
}

export function EmptyState({ className, icon, title, description, headingRef, headingTabIndex, "data-recents-empty": recentsEmpty, "data-library-empty": libraryEmpty, children }: EmptyStateProps) {
  return <div className={`${className} workspace-empty-state-surface`} data-recents-empty={recentsEmpty} data-library-empty={libraryEmpty}>
    {icon}
    {title !== undefined && <h2 ref={headingRef} tabIndex={headingTabIndex}>{title}</h2>}
    <p>{description}</p>
    {children}
  </div>;
}
