import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Link, type LinkProps } from "react-router-dom";

import { cn } from "../../lib/cn";

export type IconButtonVariant = "quiet" | "secondary" | "danger" | "primary";
export type IconButtonSize = "sm" | "md";

type IconControlOptions = { variant?: IconButtonVariant; size?: IconButtonSize; className?: string };

/**
 * DS icon button (docs/components/icon-button.md): at least 44x44 (min-h-11 min-w-11, px-2), never shrunk to the
 * icon; the icon renders at 20px (`md`) or 16px (`sm`, brand spec G). A transparent border keeps a visible edge in
 * forced colours. Hover and pressed use the B neutral layers; disabled is explicit and opaque (CR-DISABLED-01),
 * for native `disabled` and a guarded `aria-disabled="true"` alike.
 */
export function iconButtonClasses({ variant = "secondary", size = "md", className }: IconControlOptions = {}) {
  return cn(
    "inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-control border border-transparent px-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed aria-disabled:pointer-events-none [&_svg]:shrink-0",
    size === "sm" ? "[&_svg]:size-4" : "[&_svg]:size-5",
    variant === "quiet" && "text-ink hover:bg-hover active:bg-line disabled:bg-transparent disabled:text-muted aria-disabled:bg-transparent aria-disabled:text-muted",
    variant === "secondary" && "border-line-strong bg-panel text-ink hover:bg-hover active:bg-line",
    // A genuine on/off toggle (caller sets aria-pressed): accent-soft ground with an accent-ink edge when on.
    (variant === "quiet" || variant === "secondary") && "aria-pressed:border-accent-ink aria-pressed:bg-accent-soft aria-pressed:text-accent-ink",
    variant === "danger" && "text-danger hover:bg-hover hover:text-danger-hover active:bg-line disabled:bg-transparent disabled:text-muted aria-disabled:bg-transparent aria-disabled:text-muted",
    variant === "primary" && "bg-accent text-on-accent hover:bg-accent-hover active:bg-accent-active",
    (variant === "secondary" || variant === "primary") &&
      "disabled:border-line disabled:bg-surface disabled:text-muted aria-disabled:border-line aria-disabled:bg-surface aria-disabled:text-muted",
    className,
  );
}

type IconButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "aria-label" | "children" | "title"> &
  Omit<IconControlOptions, "className"> & {
    /** Required: icon-only controls must be named for assistive technology. */
    label: string;
    children: ReactNode;
  };

type IconLinkProps = Omit<LinkProps, "aria-label" | "children" | "title"> &
  Omit<IconControlOptions, "className"> & {
    label: string;
    children: ReactNode;
  };

/** Icon-only button; `label` becomes its accessible name and title (decorative icon children stay aria-hidden). */
export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { children, className, label, variant, size, type, ...props },
  ref,
) {
  return (
    <button
      {...props}
      ref={ref}
      aria-label={label}
      className={iconButtonClasses({ variant, size, className })}
      title={label}
      type={type ?? "button"}
    >
      {children}
    </button>
  );
});

export function IconLink({ children, className, label, variant, size, ...props }: IconLinkProps) {
  return (
    <Link {...props} aria-label={label} className={iconButtonClasses({ variant, size, className })} title={label}>
      {children}
    </Link>
  );
}
