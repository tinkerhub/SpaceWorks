import { Badge } from "./Badge";

export type StatusBadgeTone = "success" | "warn" | "danger" | "accent" | "neutral";

export const statusToneMap: Record<string, StatusBadgeTone> = {
  accepted: "success",
  active: "success",
  available: "success",
  returned: "success",
  limited: "warn",
  low: "warn",
  partially_returned: "warn",
  pending_approval: "warn",
  reserved: "warn",
  // Out on loan is the normal state of a lend, not a fault (DS brand spec H.7): accent, not danger.
  checked_out: "accent",
  closed_with_issue: "danger",
  damaged: "danger",
  issued: "accent",
  lost: "danger",
  rejected: "danger",
};

type StatusBadgeProps = {
  status: string;
  label?: string;
};

/** Status word on its tone. The word is always shown, so colour is never the only signal. */
export function StatusBadge({ status, label }: StatusBadgeProps) {
  const normalized = status.toLowerCase();
  const words = normalized.replace(/_/g, " ");
  const display = label ?? words.charAt(0).toUpperCase() + words.slice(1);

  return <Badge tone={statusToneMap[normalized] ?? "neutral"}>{display}</Badge>;
}
