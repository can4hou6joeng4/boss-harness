export interface ContextEditBadgeProps {
  label: string;
  variant: "excluded" | "replaced";
}

export function ContextEditBadge({ label, variant }: ContextEditBadgeProps) {
  return <span className={`context-edit-badge ${variant}`}>{label}</span>;
}
