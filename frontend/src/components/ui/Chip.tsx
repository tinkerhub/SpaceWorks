import type { ReactNode } from "react";
import { AlertTriangle, ArrowUpRight, CheckCircle2, Circle, CircleAlert, Info, XCircle } from "lucide-react";

import { cn } from "../../lib/cn";

/**
 * Status-pill tones from the Space Works Design System (docs/components/status-pill.md, CR-STATUS-01).
 * Small status marks keep their solid fills and on-* labels in both themes; `emphasis` is solid Workshop
 * Orange (`secondary` is its older name), accent is the soft teal pill, danger is a panel with the
 * danger-line border and danger text, neutral is surface + line. `accent`/`secondary` also distribute a
 * repeating set (categories, machine types) by a STABLE property, never by render order.
 */
export type ChipTone = "neutral" | "success" | "warning" | "danger" | "info" | "accent" | "emphasis" | "secondary" | "outline";

export const chipToneClasses: Record<ChipTone, string> = {
  neutral: "border-line bg-surface text-ink",
  success: "bg-success text-on-success",
  warning: "bg-warn text-on-warn",
  danger: "border-danger-line bg-panel text-danger",
  info: "bg-info text-on-info",
  accent: "bg-accent-soft text-accent-ink",
  emphasis: "bg-emphasis-fill text-on-emphasis",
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
        // DS status pill: min-height 24px, 12/16 semibold, fully round, gap-1, px-2 (8-10) py-0.5. A long
        // word list wraps between words inside the bounded width instead of being cut off; letters never split.
        "inline-flex min-h-6 min-w-0 max-w-full items-center gap-1 rounded-full border border-transparent text-xs font-semibold leading-4 [&_svg]:size-3.5 [&_svg]:shrink-0",
        size === "sm" ? "px-2 py-0.5" : "px-2.5 py-0.5",
        chipToneClasses[tone],
        className,
      )}
    >
      {icon ? <span aria-hidden="true" className="inline-flex">{icon}</span> : null}
      <span className="min-w-0 [overflow-wrap:normal] [word-break:normal]">{children}</span>
    </span>
  );
}

export type StatusTone = "success" | "warning" | "danger" | "info" | "accent" | "emphasis" | "neutral";

const statusIcons: Record<StatusTone, ReactNode> = {
  success: <CheckCircle2 />,
  warning: <AlertTriangle />,
  danger: <XCircle />,
  info: <Info />,
  accent: <ArrowUpRight />,
  emphasis: <CircleAlert />,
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
