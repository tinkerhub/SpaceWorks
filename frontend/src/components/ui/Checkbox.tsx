import { forwardRef, useId, type ComponentPropsWithoutRef, type ElementRef, type ReactNode } from "react";
import * as CheckboxPrimitive from "@radix-ui/react-checkbox";
import { Check, Minus } from "lucide-react";

import { cn } from "../../lib/cn";

type CheckboxRootProps = ComponentPropsWithoutRef<typeof CheckboxPrimitive.Root>;

/**
 * DS checkbox (docs/components/checkbox.md): a 20px mark inside a 44px hit area, a 3:1 boundary-strong edge
 * that turns ink on hover, and a teal fill with an accent-ink edge when checked or mixed (aria-checked="mixed").
 * Disabled is explicit and opaque (CR-DISABLED-01), never faded. In forced colours the mark keeps a system
 * border and the check/minus glyph draws in the system text colour. Posts `name`/`value` in forms.
 */
export const Checkbox = forwardRef<ElementRef<typeof CheckboxPrimitive.Root>, CheckboxRootProps>(function Checkbox({ className, ...props }, ref) {
  return (
    <CheckboxPrimitive.Root
      ref={ref}
      className={cn(
        "peer relative inline-flex size-5 shrink-0 items-center justify-center rounded-[6px] border-[1.5px] border-line-strong bg-panel after:absolute after:-inset-3 after:content-[''] hover:border-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
        "data-[state=checked]:border-accent-ink data-[state=checked]:bg-primary data-[state=checked]:text-on-primary data-[state=indeterminate]:border-accent-ink data-[state=indeterminate]:bg-primary data-[state=indeterminate]:text-on-primary",
        "disabled:cursor-not-allowed disabled:border-line disabled:bg-surface disabled:text-muted",
        className,
      )}
      {...props}
    >
      <CheckboxPrimitive.Indicator className="flex items-center justify-center">
        {props.checked === "indeterminate" ? <Minus aria-hidden="true" className="size-3.5" strokeWidth={3} /> : <Check aria-hidden="true" className="size-3.5" strokeWidth={3} />}
      </CheckboxPrimitive.Indicator>
    </CheckboxPrimitive.Root>
  );
});

type LabelledCheckboxProps = CheckboxRootProps & { label: ReactNode; description?: ReactNode };

// The label is the 44px activation area (DS: "visible label with a 44 px activation area"): 11px above and
// below a 22px line. The box sits 12px down so it centres on that first line. A disabled control mutes its label.
const rowLabel = "min-h-11 min-w-0 flex-1 cursor-pointer select-none py-[11px] text-body-ui text-ink peer-disabled:cursor-not-allowed peer-disabled:text-muted";

/** Checkbox with its label (and optional description) on the right; the whole row is clickable. */
export function CheckboxField({ label, description, className, id, ...props }: LabelledCheckboxProps) {
  const generatedId = useId();
  const controlId = id ?? generatedId;
  return (
    <div className={cn("flex items-start gap-3", className)}>
      <Checkbox id={controlId} aria-labelledby={`${controlId}-label`} aria-describedby={description ? `${controlId}-desc` : undefined} className="mt-3" {...props} />
      <label htmlFor={controlId} className={rowLabel}>
        <span id={`${controlId}-label`}>{label}</span>
        {description ? <span id={`${controlId}-desc`} className="block text-caption text-ink-muted">{description}</span> : null}
      </label>
    </div>
  );
}

/** DS card choice (P19): the whole bordered card is the label; checked strengthens the boundary to 1.5px accent ink. */
export function CheckboxCard({ label, description, className, id, ...props }: LabelledCheckboxProps) {
  const generatedId = useId();
  const controlId = id ?? generatedId;
  return (
    <label
      htmlFor={controlId}
      className={cn(
        "flex cursor-pointer items-start gap-3 rounded-lg border border-line bg-panel p-4 hover:bg-hover has-[[data-state=checked]]:border-[1.5px] has-[[data-state=checked]]:border-accent-ink has-[:disabled]:cursor-not-allowed has-[:disabled]:bg-surface has-[:disabled]:text-muted",
        className,
      )}
    >
      <Checkbox id={controlId} aria-describedby={description ? `${controlId}-desc` : undefined} className="mt-0.5" {...props} />
      <span className="min-w-0">
        <span className="block text-label text-ink">{label}</span>
        {description ? <span id={`${controlId}-desc`} className="block text-caption text-ink-muted">{description}</span> : null}
      </span>
    </label>
  );
}
