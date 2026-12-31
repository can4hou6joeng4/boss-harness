import { IconChevronRight, IconHistory } from "./Icons";
import { formatRelativeTime } from "@boss-harness/shared";
import type { SessionItem } from "../data/mockData";

export interface RecentSessionRowProps {
  session: SessionItem;
  project: string;
  now: number;
  onSelect: (session: SessionItem) => void;
}

export function RecentSessionRow({ session, project, now, onSelect }: RecentSessionRowProps) {
  return <button className="recent-row recent-session-row-surface" onClick={() => onSelect(session)}>
    <span className="recent-row-icon"><IconHistory size={18} /></span>
    <span><strong>{session.title}</strong><small>{project}</small></span>
    <time dateTime={session.updatedAt}>{session.updatedAt ? formatRelativeTime(session.updatedAt, now) : session.timeAgo}</time>
    <IconChevronRight size={14} />
  </button>;
}
