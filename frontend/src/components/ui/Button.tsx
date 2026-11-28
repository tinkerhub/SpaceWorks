import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Slot } from "@radix-ui/react-slot";

import { cn } from "../../lib/cn";
import { Spinner } from "./Spinner";

export type ButtonVariant = "primary" | "secondary" | "quiet" | "danger" | "danger-solid" | "danger-quiet" | "inverse" | "success" | "warn";
export type ButtonSize = "sm" | "md" | "lg";

// Space Works Design System button (docs/components/button.md, brand spec B): 10px control radius, Outfit 600,
// 44px minimum target at every size, opaque fills with their on-* labels in rest/hover/pressed, explicit opaque
// disabled state (CR-DISABLED-01) for both native `disabled` and a guarded `aria-disabled="true"` (which keeps the
// button focusable). Colour changes instantly; only the 0.98 press sink moves (motion/hover-press). The 44px
// target is a minimum width as well as height. Labels may wrap on phones rather than overflow a narrow card; from
// sm they stay on one line.
const base =
  "relative inline-flex min-w-11 max-w-full select-none items-center justify-center gap-2 whitespace-normal text-center sm:whitespace-nowrap rounded-control border border-transparent font-semibold transition-transform duration-fast ease-standard focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus enabled:active:scale-[0.98] disabled:cursor-not-allowed aria-disabled:pointer-events-none motion-reduce:enabled:active:scale-100";

const disabledFill = "disabled:border-line disabled:bg-surface disabled:text-muted aria-disabled:border-line aria-disabled:bg-surface aria-disabled:text-muted";

const variants: Record<ButtonVariant, string> = {
  // DS primary: Maker Teal.
  primary: `bg-accent text-on-accent hover:bg-accent-hover active:bg-accent-active ${disabledFill}`,
  // DS neutral: panel fill, essential boundary (boundary-strong), neutral hover/pressed layers.
  secondary: `border-line-strong bg-panel text-ink hover:bg-hover active:bg-line ${disabledFill}`,
  // DS ghost: accent ink, soft accent ground on hover.
  quiet: "text-accent-ink hover:bg-accent-soft active:bg-accent-soft active:text-ink disabled:bg-transparent disabled:text-muted aria-disabled:bg-transparent aria-disabled:text-muted",
  // DS danger outline: opens a consequential confirmation.
  danger: `border-danger bg-panel text-danger hover:border-danger-hover hover:text-danger-hover active:bg-hover ${disabledFill}`,
  // DS filled danger: the final, irreversible confirmation only (ConfirmDialog's destructive confirm).
  "danger-solid": `bg-danger text-on-danger hover:bg-danger-hover active:bg-danger-active ${disabledFill}`,
  "danger-quiet": "text-danger underline-offset-4 hover:text-danger-hover hover:underline disabled:text-muted aria-disabled:text-muted",
  inverse: `bg-panel text-ink hover:bg-hover active:bg-line ${disabledFill}`,
  success: `bg-success text-on-success hover:bg-success-hover active:bg-success-active ${disabledFill}`,
  warn: `bg-warn text-on-warn hover:bg-warn-hover active:bg-warn-active ${disabledFill}`,
};

// DS button (tokens component.button): 44px minimum, 12px inline and 8px block padding, 14/20 Outfit 600 label.
// The DS has one button size, so `sm` matches it; `lg` is the 50-52px full-width auth action (16/24 label).
const sizes: Record<ButtonSize, string> = {
  sm: "min-h-11 px-3 py-2 text-sm",
  md: "min-h-11 px-3 py-2 text-sm",
  lg: "min-h-[52px] px-6 py-3 text-base",
};

const quietSizes: Record<ButtonSize, string> = {
  sm: "min-h-11 px-2 text-sm",
  md: "min-h-11 px-3 text-sm",
  lg: "min-h-[52px] px-4 text-base",
};

export type ButtonClassOptions = { variant?: ButtonVariant; size?: ButtonSize; fullWidth?: boolean; className?: string };

/** Button look for elements that are not a <Button> (e.g. a react-router <Link>). */
export function buttonClasses({ variant = "secondary", size = "md", fullWidth = false, className }: ButtonClassOptions = {}) {
  const quiet = variant === "quiet" || variant === "danger-quiet";
  return cn(base, variants[variant], quiet ? quietSizes[size] : sizes[size], fullWidth && "w-full", className);
}

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  fullWidth?: boolean;
  /** Shows a spinner, disables the button and keeps its width. */
  loading?: boolean;
  /** Label shown while loading, e.g. "Saving…". Defaults to the children. */
  loadingLabel?: ReactNode;
  startIcon?: ReactNode;
  endIcon?: ReactNode;
  /** Render the single child element (e.g. a <Link>) with button styling. */
  asChild?: boolean;
};

/** Button (DS 10px control). One `primary` per view; destructive actions use `danger` and confirm first. */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", fullWidth, loading = false, loadingLabel, startIcon, endIcon, asChild = false, className, children, disabled, type, ...props },
  ref,
) {
  const classes = buttonClasses({ variant, size, fullWidth, className });
  if (asChild) {
    return (
      <Slot ref={ref} className={classes} {...props}>
        {children}
      </Slot>
    );
  }
  // DS icons render at 16px beside a 14px label and 20px beside the large 16px label (brand spec G).
  const iconSize = size === "lg" ? "[&>svg]:size-5" : "[&>svg]:size-4";
  const icon = (node: ReactNode) => (node ? <span aria-hidden="true" className={cn("inline-flex shrink-0", iconSize)}>{node}</span> : null);
  return (
    <button ref={ref} type={type ?? "button"} className={classes} disabled={disabled || loading} aria-busy={loading || undefined} {...props}>
      {/* The idle label stays in layout (transparent) while loading, so the width holds and,
          without a loadingLabel, it remains the accessible name next to aria-busy. */}
      <span className={loading ? "inline-flex items-center gap-2 opacity-0" : "contents"} aria-hidden={loading && loadingLabel ? true : undefined}>
        {icon(startIcon)}
        {children}
        {icon(endIcon)}
      </span>
      {loading ? (
        <span className="absolute inset-0 inline-flex items-center justify-center gap-2 px-3">
          <Spinner decorative mono className="size-4" />
          {loadingLabel ? <span className="truncate">{loadingLabel}</span> : null}
        </span>
      ) : null}
    </button>
  );
});
