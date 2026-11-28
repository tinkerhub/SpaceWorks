import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import * as ToggleGroupPrimitive from "@radix-ui/react-toggle-group";

import { cn } from "../../lib/cn";

export type SegmentedOption<T extends string> = { value: T; label: ReactNode; icon?: ReactNode; ariaLabel?: string; disabled?: boolean };

type SegmentedControlProps<T extends string> = {
  value: T;
  onValueChange: (value: T) => void;
  options: ReadonlyArray<SegmentedOption<T>>;
  /** Names the group for assistive technology. */
  ariaLabel: string;
  size?: "sm" | "md";
  className?: string;
};

/**
 * DS segmented control (docs/components/segmented-control.md): role="radiogroup" of role="radio" options,
 * 44px options on a surface track with a line edge and 4px padding/gap, the chosen option a panel thumb with an
 * outline edge, all at the 10px control radius (no shadow). Tab enters at the chosen option; arrows wrap and
 * select as they move (selection follows focus), Home/End choose the first/last. One option is always on.
 */
export function SegmentedControl<T extends string>({ value, onValueChange, options, ariaLabel, size = "md", className }: SegmentedControlProps<T>) {
  return (
    <ToggleGroupPrimitive.Root
      type="single"
      value={value}
      onValueChange={(next) => next && onValueChange(next as T)}
      aria-label={ariaLabel}
      className={cn("inline-flex max-w-full gap-1 rounded-control border border-line bg-surface p-1", className)}
    >
      {options.map((option) => (
        <ToggleGroupPrimitive.Item
          key={option.value}
          value={option.value}
          disabled={option.disabled}
          aria-label={option.ariaLabel}
          // Arrow-key focus moves (Radix roving focus) also choose the option, as a native radio group does.
          onFocus={() => {
            if (!option.disabled && option.value !== value) onValueChange(option.value);
          }}
          className={cn(
            "inline-flex min-w-0 items-center justify-center gap-1.5 rounded-control border border-transparent font-semibold text-muted hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:text-muted data-[state=on]:border-outline data-[state=on]:bg-panel data-[state=on]:text-ink [&_svg]:size-4",
            // DS segmented control: 44px options, px-4 py-2.
            size === "sm" ? "min-h-11 min-w-11 px-3 py-2 text-sm" : "min-h-11 min-w-11 px-4 py-2 text-sm",
          )}
        >
          {option.icon ? <span aria-hidden="true" className="inline-flex">{option.icon}</span> : null}
          {option.label}
        </ToggleGroupPrimitive.Item>
      ))}
    </ToggleGroupPrimitive.Root>
  );
}

type FilterChipProps = ButtonHTMLAttributes<HTMLButtonElement> & { selected: boolean };

/** Toggle chip for filters (aria-pressed). Selected: strong fill. */
export const FilterChip = forwardRef<HTMLButtonElement, FilterChipProps>(function FilterChip({ selected, className, children, type, ...props }, ref) {
  return (
    <button
      ref={ref}
      type={type ?? "button"}
      aria-pressed={selected}
      className={cn(
        "inline-flex min-h-11 items-center gap-1.5 rounded-control border px-3.5 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:border-line disabled:bg-surface disabled:text-muted [&_svg]:size-4",
        selected ? "border-accent-ink bg-accent text-on-accent" : "border-line-strong bg-panel text-ink hover:bg-hover",
        className,
      )}
      {...props}
    >
      {children}
    </button>
  );
});
