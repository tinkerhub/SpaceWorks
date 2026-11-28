/**
 * Shared presentation formatters for dates, times and numbers (design system, voice and
 * content: "Use the shared product formatters"). They use the browser's language and
 * regional variant, and always spell the month out so a date is never the ambiguous
 * numeric "11/12/26". Machine-readable values (ISO strings, API params, CSV) must not go
 * through these.
 *
 * An unparsable date returns the input unchanged rather than "Invalid Date" or a thrown
 * RangeError, so a malformed server value stays visible for support.
 */
type DateInput = string | number | Date;

function format(value: DateInput, options: Intl.DateTimeFormatOptions): string {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString(undefined, options);
}

/** "27 Nov 2026" (order and month name follow the locale). */
export function formatDate(value: DateInput): string {
  return format(value, { dateStyle: "medium" });
}

/** "27 Nov 2026, 14:30". */
export function formatDateTime(value: DateInput): string {
  return format(value, { dateStyle: "medium", timeStyle: "short" });
}

/** "14:30" or "2:30 pm", by locale. */
export function formatTime(value: DateInput): string {
  return format(value, { timeStyle: "short" });
}

export function formatNumber(value: number, options?: Intl.NumberFormatOptions): string {
  return new Intl.NumberFormat(undefined, options).format(value);
}

/** Expects a fraction: 0.4 becomes "40%". */
export function formatPercent(fraction: number, maximumFractionDigits = 0): string {
  return new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits }).format(fraction);
}
