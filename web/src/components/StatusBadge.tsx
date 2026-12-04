interface StatusBadgeProps {
  label: string;
  tone: "success" | "danger" | "warning" | "neutral";
}

export function StatusBadge({ label, tone }: StatusBadgeProps) {
  return <span className={`badge badge-${tone}`}>{label}</span>;
}
