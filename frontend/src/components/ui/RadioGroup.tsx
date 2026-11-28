import { forwardRef, useId, type ComponentPropsWithoutRef, type ElementRef, type ReactNode } from "react";
import * as RadioGroupPrimitive from "@radix-ui/react-radio-group";

import { cn } from "../../lib/cn";

/**
 * DS radio group (docs/components/radio.md): role="radiogroup" named by the caller (`aria-label` or
 * `aria-labelledby`, the legend), one Tab stop that enters at the chosen option, arrows move and select.
 * Each Radio row is a 44px label target, so rows stack without extra gap; OptionCards (direct button
 * children) keep a 12px gap. Posts `name` in forms.
 */
export const RadioGroup = forwardRef<ElementRef<typeof RadioGroupPrimitive.Root>, ComponentPropsWithoutRef<typeof RadioGroupPrimitive.Root>>(
  function RadioGroup({ className, ...props }, ref) {
    return <RadioGroupPrimitive.Root ref={ref} className={cn("flex flex-col [&:has(>button)]:gap-3", className)} {...props} />;
  },
);

// The selected dot and ring use accent ink (brand-boundary), never hue alone: the dot itself is the cue. In forced
// colours the dot draws in the system text colour, since background colours are removed there.
const dot = "block size-2.5 rounded-full bg-accent-ink data-[disabled]:bg-muted forced-colors:bg-[CanvasText]";

type RadioProps = { value: string; label: ReactNode; description?: ReactNode; id?: string; disabled?: boolean; className?: string };

/** One radio with a label (and optional description) on the right. Use inside RadioGroup. */
export function Radio({ value, label, description, id, disabled, className }: RadioProps) {
  const generatedId = useId();
  const controlId = id ?? generatedId;
  return (
    <div className={cn("flex items-start gap-3", className)}>
      <RadioGroupPrimitive.Item
        id={controlId}
        value={value}
        disabled={disabled}
        aria-describedby={description ? `${controlId}-desc` : undefined}
        className="peer mt-3 inline-flex size-5 shrink-0 items-center justify-center rounded-full border-[1.5px] border-line-strong bg-panel hover:border-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:border-line disabled:bg-surface data-[state=checked]:border-accent-ink data-[state=checked]:disabled:border-line"
      >
        <RadioGroupPrimitive.Indicator className={dot} />
      </RadioGroupPrimitive.Item>
      {/* The 44px activation area: 11px above and below a 22px line; the ring sits 12px down to centre on it. */}
      <label htmlFor={controlId} className="min-h-11 min-w-0 flex-1 cursor-pointer select-none py-[11px] text-body-ui text-ink peer-disabled:cursor-not-allowed peer-disabled:text-muted">
        {label}
        {description ? <span id={`${controlId}-desc`} className="block text-caption text-ink-muted">{description}</span> : null}
      </label>
    </div>
  );
}

type OptionCardProps = {
  value: string;
  title: ReactNode;
  description?: ReactNode;
  /** Icon shown in a 32px circle that fills when checked. */
  icon?: ReactNode;
  disabled?: boolean;
  className?: string;
};

/**
 * One choice among a few with consequences (visibility, policy). Use inside RadioGroup.
 * DS card choice (P19): the whole card is the target; checked strengthens the boundary to 2px accent ink and
 * shows the radio dot at the end, so the selection never rests on colour alone.
 */
export function OptionCard({ value, title, description, icon, disabled, className }: OptionCardProps) {
  return (
    <RadioGroupPrimitive.Item
      value={value}
      disabled={disabled}
      className={cn(
        "group flex w-full min-w-0 items-start gap-3 rounded-lg border border-line bg-panel p-4 text-left hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:bg-surface disabled:text-muted data-[state=checked]:border-accent-ink data-[state=checked]:shadow-[inset_0_0_0_1px_rgb(var(--color-accent-ink))]",
        className,
      )}
    >
      {icon ? (
        <span
          aria-hidden="true"
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-fill text-ink-secondary transition-colors group-data-[state=checked]:bg-primary group-data-[state=checked]:text-on-primary [&_svg]:size-4"
        >
          {icon}
        </span>
      ) : null}
      <span className="min-w-0 flex-1">
        <span className="block text-label text-ink">{title}</span>
        {description ? <span className="mt-0.5 block text-caption text-ink-muted">{description}</span> : null}
      </span>
      <span
        aria-hidden="true"
        className="mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-full border-[1.5px] border-line-strong group-data-[state=checked]:border-accent-ink group-disabled:border-line"
      >
        <span className="hidden size-2.5 rounded-full bg-accent-ink group-data-[state=checked]:block group-disabled:bg-muted forced-colors:bg-[CanvasText]" />
      </span>
    </RadioGroupPrimitive.Item>
  );
}
