import type { ReactNode } from "react";
import { CircleAlert } from "lucide-react";

import { cn } from "../../lib/cn";

type EmptyStateProps = {
  /**
   * The DS P17 recipe (preferred): ONE sentence naming the situation and the next step, e.g. "No items yet. Use
   * Add item above to start your inventory." Rendered as a polite status, with no heading or artwork.
   */
  message?: ReactNode;
  /** Older titled form: a short heading with an optional description. Use `message` in new code. */
  title?: ReactNode;
  /** One or two sentences, ideally the next step. `children` works too. */
  description?: ReactNode;
  children?: ReactNode;
  /** The next step as a button or link; name only controls that are actually visible and allowed. */
  action?: ReactNode;
  /** An optional small icon above a titled empty state. There is no default artwork (DS: no decorative imagery). */
  icon?: ReactNode;
  /** `error` marks a failed load with the danger alert icon. Prefer a persistent error with Retry over this. */
  tone?: "empty" | "error";
  className?: string;
};

/**
 * DS empty state (docs/components/empty-state.md): a non-interactive dashed container (min-h-32, 16px card
 * radius, p-6, gap-3) with a centred 15px muted sentence capped at max-w-md and an optional action. Show it only
 * after a successful load with zero results; filtered-empty says what to clear. Never leave a list blank.
 */
export function EmptyState({ message, title, description, children, action, icon, tone = "empty", className }: EmptyStateProps) {
  const mark = icon ?? (tone === "error" ? <CircleAlert className="text-danger" /> : null);
  return (
    <div
      className={cn(
        "flex min-h-32 flex-col items-center justify-center gap-3 rounded-lg border border-dashed border-line bg-panel p-6 text-center",
        className,
      )}
    >
      {mark ? <span aria-hidden="true" className="text-ink-muted [&_svg]:size-6">{mark}</span> : null}
      {message !== undefined && message !== null ? <p role="status" className="max-w-md text-body-ui text-ink-muted">{message}</p> : null}
      {title !== undefined && title !== null ? <h3 className="font-sans text-label text-ink">{title}</h3> : null}
      {description ? <p className="max-w-md text-body-ui text-ink-muted">{description}</p> : null}
      {children ? <div className="max-w-md text-body-ui text-ink-muted">{children}</div> : null}
      {action ? <div className="flex flex-wrap justify-center gap-2">{action}</div> : null}
    </div>
  );
}
