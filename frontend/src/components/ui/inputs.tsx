import { forwardRef, useState, type InputHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { Eye, EyeOff, Search, X } from "lucide-react";

import { cn } from "../../lib/cn";
import { controlClasses, markFieldControl, readOnlyClasses } from "./Field";

// A full 44px target (DS house minimum) that fills the field's height at its right edge. Its 2px focus ring is
// drawn inset so it stays visible inside the field's own edge; disabled is explicit (no hover layer).
const innerButton =
  "absolute right-0 top-1/2 inline-flex size-11 -translate-y-1/2 items-center justify-center rounded-md text-muted hover:bg-hover hover:text-ink focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:bg-transparent disabled:text-muted";

// A file input keeps the native control (labelled, keyboard and screen-reader friendly) but its
// "Choose file" part takes the DS secondary button look instead of the browser's grey default.
const fileClasses =
  "py-1.5 text-sm text-ink-muted file:mr-3 file:min-h-9 file:cursor-pointer file:rounded-control file:border file:border-solid file:border-line-strong file:bg-panel file:px-3 file:py-1.5 file:text-sm file:font-semibold file:text-ink hover:file:bg-hover disabled:file:cursor-not-allowed disabled:file:text-muted";

export const Input = markFieldControl(
  forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(function Input({ className, ...props }, ref) {
    return <input ref={ref} className={cn(controlClasses, readOnlyClasses, props.type === "file" && fileClasses, className)} {...props} />;
  }),
);

export const Textarea = markFieldControl(
  forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(function Textarea({ className, rows = 4, ...props }, ref) {
    return <textarea ref={ref} rows={rows} className={cn(controlClasses, readOnlyClasses, "min-h-24 resize-y", className)} {...props} />;
  }),
);

type PasswordInputProps = Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & {
  /** Accessible names for the toggle. */
  showLabel?: string;
  hideLabel?: string;
};

/** Password field with an inline show/hide button inside the same border. */
export const PasswordInput = markFieldControl(
  forwardRef<HTMLInputElement, PasswordInputProps>(function PasswordInput(
    { className, showLabel = "Show password", hideLabel = "Hide password", ...props },
    ref,
  ) {
    const [visible, setVisible] = useState(false);
    return (
      <div className="relative min-w-0">
        <input ref={ref} type={visible ? "text" : "password"} className={cn(controlClasses, "pr-12", className)} {...props} />
        <button
          type="button"
          onClick={() => setVisible((value) => !value)}
          aria-label={visible ? hideLabel : showLabel}
          aria-pressed={visible}
          disabled={props.disabled}
          className={innerButton}
        >
          {visible ? <EyeOff aria-hidden="true" className="size-5" /> : <Eye aria-hidden="true" className="size-5" />}
        </button>
      </div>
    );
  }),
);

type SearchInputProps = Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & {
  /** Shows the clear button while there is a value; Escape clears too. */
  onClear?: () => void;
  clearLabel?: string;
  /** Escape clears a non-empty query (DS SearchField). Pass false when Escape must close an enclosing popup. */
  clearOnEscape?: boolean;
};

/**
 * Pill search field with a leading icon and a clear button. Motion is the DS search field
 * (motion/search, SearchField.css imported by index.css): on focus the border eases to the focus colour
 * and the magnifier turns accent and nudges 2px; reduced motion keeps the colour change only.
 */
export const SearchInput = markFieldControl(
  forwardRef<HTMLInputElement, SearchInputProps>(function SearchInput(
    { className, onClear, clearLabel = "Clear search", clearOnEscape = true, value, onKeyDown, ...props },
    ref,
  ) {
    const hasValue = typeof value === "string" ? value.length > 0 : value !== undefined && value !== null;
    // DS SearchField: clearing needs an editable field; a read-only or disabled query shows no clear control.
    const clearable = Boolean(onClear) && hasValue && !props.readOnly && !props.disabled;
    return (
      <div className="sw-search relative min-w-0">
        <span aria-hidden="true" className="sw-search-icon">
          <Search className="sw-search-glyph size-[18px]" />
        </span>
        <input
          ref={ref}
          type="search"
          value={value}
          className={cn(controlClasses, "sw-search-input pl-10 pr-11 text-ellipsis [&::-webkit-search-cancel-button]:appearance-none", className)}
          {...props}
          onKeyDown={(event) => {
            onKeyDown?.(event);
            // Escape clears a non-empty query and keeps focus here; it stops there, so an enclosing dialog or
            // drawer only closes on the next Escape (it also honours defaultPrevented).
            if (event.key !== "Escape" || event.defaultPrevented || !clearOnEscape || !clearable) return;
            event.preventDefault();
            event.stopPropagation();
            onClear?.();
          }}
        />
        {clearable ? (
          // Pointer-only (tabIndex -1, as the DS SearchField): keyboard users clear with Escape or by editing.
          <button type="button" tabIndex={-1} onClick={onClear} aria-label={clearLabel} className={innerButton}>
            <X aria-hidden="true" className="size-4" />
          </button>
        ) : null}
      </div>
    );
  }),
);
