import type { PropsWithChildren } from "react";

import { Chip, type ChipTone } from "./Chip";

// The DS status-pill tones (CR-STATUS-01). `accent` and `secondary` also let a caller that distributes
// the palette across a repeating set (categories, machine types, sections) use the brand colours here
// rather than hand-rolling a span; `secondary` is the older name for `emphasis` (Workshop Orange).
type BadgeTone = "success" | "warn" | "danger" | "accent" | "info" | "emphasis" | "secondary" | "neutral";

type BadgeProps = PropsWithChildren<{
  tone: BadgeTone;
  className?: string;
}>;

const toneMap: Record<BadgeTone, ChipTone> = {
  success: "success",
  warn: "warning",
  danger: "danger",
  accent: "accent",
  info: "info",
  emphasis: "emphasis",
  secondary: "secondary",
  neutral: "neutral",
};

/** Older name for `Chip`; kept so existing call sites keep their API. */
export function Badge({ tone, className, children }: BadgeProps) {
  return (
    <Chip tone={toneMap[tone]} size="sm" className={className}>
      {children}
    </Chip>
  );
}
