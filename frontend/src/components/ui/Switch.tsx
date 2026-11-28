import { forwardRef, useId, type ComponentPropsWithoutRef, type ElementRef, type ReactNode } from "react";
import * as SwitchPrimitive from "@radix-ui/react-switch";

import { cn } from "../../lib/cn";

type SwitchRootProps = ComponentPropsWithoutRef<typeof SwitchPrimitive.Root>;

/**
 * On/off switch (role="switch", Space toggles; docs/components/switch.md). A 28px track inside a 44px hit
 * area; the thumb's position is the non-colour state cue. Off is a muted track, on is accent ink; disabled is
 * an explicit surface track with a line edge and a muted thumb (CR-DISABLED-01). In forced colours the track
 * keeps its border and the thumb draws in the system text colour. Keep the label the same in both states.
 */
export const Switch = forwardRef<ElementRef<typeof SwitchPrimitive.Root>, SwitchRootProps>(function Switch({ className, ...props }, ref) {
  return (
    <SwitchPrimitive.Root
      ref={ref}
      className={cn(
        "relative inline-flex h-7 w-12 shrink-0 cursor-pointer items-center rounded-full border border-transparent bg-muted after:absolute after:-inset-2 after:content-[''] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus data-[state=checked]:bg-accent-ink disabled:cursor-not-allowed disabled:border-line disabled:bg-surface data-[state=checked]:disabled:bg-surface",
        className,
      )}
      {...props}
    >
      <SwitchPrimitive.Thumb className="block size-[22px] translate-x-[2px] rounded-full border border-transparent bg-panel transition-transform duration-base ease-standard data-[state=checked]:translate-x-[22px] data-[disabled]:bg-muted forced-colors:bg-[CanvasText]" />
    </SwitchPrimitive.Root>
  );
});

/** Label + description on the left, switch on the right; the whole 44px row is clickable. */
export function SwitchRow({ label, description, className, id, ...props }: SwitchRootProps & { label: ReactNode; description?: ReactNode }) {
  const generatedId = useId();
  const controlId = id ?? generatedId;
  return (
    <div className={cn("flex min-h-11 items-center justify-between gap-4", className)}>
      <label htmlFor={controlId} className={cn("flex min-h-11 min-w-0 flex-1 cursor-pointer select-none flex-col justify-center", props.disabled && "cursor-not-allowed")}>
        <span className={cn("block text-label", props.disabled ? "text-muted" : "text-ink")}>{label}</span>
        {description ? <span id={`${controlId}-desc`} className="block text-caption text-ink-muted">{description}</span> : null}
      </label>
      <Switch id={controlId} aria-describedby={description ? `${controlId}-desc` : undefined} {...props} />
    </div>
  );
}
