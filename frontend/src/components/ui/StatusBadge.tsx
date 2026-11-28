import { Badge } from "./Badge";

export type StatusBadgeTone = "success" | "warn" | "danger" | "accent" | "info" | "emphasis" | "neutral";

/**
 * Backend status value -> pill tone, from the Space Works Design System's domain vocabulary (brand spec C,
 * CR-STATUS-01). Out on loan is the normal state of a lend, not a fault: `issued` and `checked_out` are accent.
 * Statuses whose tone differs by domain (`cancelled`, `completed`) are left to the default `neutral` here; a
 * domain screen passes its own tone.
 */
export const statusToneMap: Record<string, StatusBadgeTone> = {
  // Request / loan / return condition / asset
  draft: "neutral",
  pending_approval: "warn",
  accepted: "info",
  rejected: "danger",
  issued: "accent",
  checked_out: "accent",
  partially_returned: "warn",
  returned: "success",
  closed_with_issue: "danger",
  no_issue: "success",
  needs_fix: "warn",
  damaged: "danger",
  missing: "danger",
  available: "success",
  reserved: "info",
  maintenance: "warn",
  lost: "danger",
  retired: "neutral",
  // Public availability: Limited is the orange "N left" tag (DS D10); low stock is the same attention mark.
  limited: "emphasis",
  low: "emphasis",
  // Events, registrations, bookings, payments, refunds, machines, service requests, certificates
  published: "success",
  registered: "success",
  waitlisted: "info",
  attended: "accent",
  pending: "warn",
  confirmed: "success",
  no_show: "danger",
  paid_online: "success",
  paid_offline: "success",
  waived: "info",
  canceled: "neutral",
  succeeded: "success",
  failed: "danger",
  idle: "success",
  running: "accent",
  offline: "neutral",
  in_progress: "accent",
  collected: "neutral",
  rendering: "info",
  active: "success",
  revoked: "neutral",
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
