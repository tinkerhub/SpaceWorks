import { ChevronLeft, ChevronRight } from "lucide-react";

import { Button } from "./Button";

type PaginationProps = {
  page: number;
  totalPages: number;
  onChange: (page: number) => void;
  /** Total row count, shown as context when provided. */
  count?: number;
  pageSize?: number;
  disabled?: boolean;
};

/**
 * Shared prev/next pager for server-paginated staff lists (DS docs/components/pagination.md): a navigation
 * landmark named "Pagination", the "25–48 of 248" range at the start, Previous / "Page 2 of 11" / Next, wrapping
 * at 320px. Renders nothing when everything fits on one page; the parent shows that range itself.
 *
 * Previous and Next stay focusable when they are unavailable (aria-disabled, guarded), so focus stays on the
 * button that was pressed while the next page loads or after it reaches the first/last page, instead of
 * dropping to the page body. The page position is a polite live region, announced once per page change.
 * Pairs with `usePaginatedQuery`.
 */
export function Pagination({ page, totalPages, onChange, count, pageSize, disabled }: PaginationProps) {
  if (totalPages <= 1) {
    return null;
  }

  const rangeLabel =
    count != null && pageSize != null
      ? `${Math.min((page - 1) * pageSize + 1, count)}–${Math.min(page * pageSize, count)} of ${count}`
      : null;
  const previousOff = Boolean(disabled) || page <= 1;
  const nextOff = Boolean(disabled) || page >= totalPages;

  return (
    <nav aria-label="Pagination" className="flex flex-wrap items-center justify-end gap-2 text-sm text-ink-muted">
      {rangeLabel ? <span className="mr-auto">{rangeLabel}</span> : null}
      <Button
        size="sm"
        startIcon={<ChevronLeft />}
        aria-disabled={previousOff || undefined}
        onClick={() => {
          if (!previousOff) onChange(Math.max(1, page - 1));
        }}
      >
        Previous
      </Button>
      <span className="px-1 tabular-nums" aria-live="polite" aria-atomic="true">
        Page {page} of {totalPages}
      </span>
      <Button
        size="sm"
        endIcon={<ChevronRight />}
        aria-disabled={nextOff || undefined}
        onClick={() => {
          if (!nextOff) onChange(Math.min(totalPages, page + 1));
        }}
      >
        Next
      </Button>
    </nav>
  );
}
