import type { ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Circle, Info, XCircle } from "lucide-react";

import { cn } from "../../lib/cn";

/**
 * Status-pill tones from the Space Works Design System (docs/components/status-pill.md, CR-STATUS-01).
 * Small status marks keep their solid fills and on-* labels in both themes; accent is the soft teal
 * pill, danger is a panel with the danger-line border and danger text, neutral is surface + line.
 * `accent`/`secondary` (Workshop Orange) distribute a repeating set (categories, machine types) by a
 * STABLE property, never by render order.
 */
export type ChipTone = "neutral" | "success" | "warning" | "danger" | "info" | "accent" | "secondary" | "outline";

export const chipToneClasses: Record<ChipTone, string> = {
  neutral: "border-line bg-surface text-ink",
  success: "bg-success text-on-success",
  warning: "bg-warn text-on-warn",
  danger: "border-danger-line bg-panel text-danger",
  info: "bg-info text-on-info",
  accent: "bg-accent-soft text-accent-ink",
  secondary: "bg-secondary text-on-secondary",
  outline: "border-line-strong bg-panel text-ink",
};

type ChipProps = {
  tone?: ChipTone;
  icon?: ReactNode;
  size?: "sm" | "md";
  className?: string;
  children: ReactNode;
};

/** Pill label, sentence case. One word where possible. */
export function Chip({ tone = "neutral", icon, size = "md", className, children }: ChipProps) {
  return (
    <span
      className={cn(
        // DS status pill: min-height 24px, 12px semibold, fully round, gap-1, px-2 py-0.5.
        "inline-flex min-h-6 min-w-0 max-w-full items-center gap-1 rounded-full border border-transparent font-semibold leading-snug whitespace-nowrap [&_svg]:size-3.5 [&_svg]:shrink-0",
        size === "sm" ? "px-2 py-0.5 text-xs" : "px-2.5 py-0.5 text-xs",
        chipToneClasses[tone],
        className,
      )}
    >
      {icon ? <span aria-hidden="true" className="inline-flex">{icon}</span> : null}
      <span className="min-w-0 truncate">{children}</span>
    </span>
  );
}

export type StatusTone = "success" | "warning" | "danger" | "info" | "neutral";

const statusIcons: Record<StatusTone, ReactNode> = {
  success: <CheckCircle2 />,
  warning: <AlertTriangle />,
  danger: <XCircle />,
  info: <Info />,
  neutral: <Circle />,
};

/** Status is never colour alone: a word plus a matching icon on a soft fill. */
export function StatusChip({ tone, children, size = "md", showIcon = true, className }: {
  tone: StatusTone;
  children: ReactNode;
  size?: "sm" | "md";
  showIcon?: boolean;
  className?: string;
}) {
  return (
    <Chip tone={tone} size={size} icon={showIcon ? statusIcons[tone] : undefined} className={className}>
      {children}
    </Chip>
  );
}
