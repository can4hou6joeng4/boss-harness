import type { ReactNode, Ref } from "react";
import { formatRelativeTime } from "@boss-harness/shared";
import { IconChevronRight, IconHistory } from "./Icons";
import type { SessionItem } from "../data/mockData";
import "../styles/workspace-primitives.css";

export interface PageHeaderProps {
  title: ReactNode;
  description: ReactNode;
  action?: ReactNode;
}

export function PageHeader({ title, description, action }: PageHeaderProps) {
  return <div className="page-heading">
    <div><h1>{title}</h1><p>{description}</p></div>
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

export function EmptyState({
  className,
  icon,
  title,
  description,
  headingRef,
  headingTabIndex,
  "data-recents-empty": recentsEmpty,
  "data-library-empty": libraryEmpty,
  children,
}: EmptyStateProps) {
  return <div className={className} data-recents-empty={recentsEmpty} data-library-empty={libraryEmpty}>
    {icon}
    {title !== undefined && <h2 ref={headingRef} tabIndex={headingTabIndex}>{title}</h2>}
    <p>{description}</p>
    {children}
  </div>;
}

export interface RecentSessionRowProps {
  session: SessionItem;
  project: string;
  now: number;
  onSelect: (session: SessionItem) => void;
}

export function RecentSessionRow({ session, project, now, onSelect }: RecentSessionRowProps) {
  return <button className="recent-row" onClick={() => onSelect(session)}>
    <span className="recent-row-icon"><IconHistory size={18} /></span>
    <span><strong>{session.title}</strong><small>{project}</small></span>
    <time dateTime={session.updatedAt}>{session.updatedAt ? formatRelativeTime(session.updatedAt, now) : session.timeAgo}</time>
    <IconChevronRight size={14} />
  </button>;
}
