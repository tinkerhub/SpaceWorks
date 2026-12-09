import { Button } from "../../components/ui";
import type { Paginated } from "./eventsApiTypes";

export function EventPagination({ label, page, query, onPage }: {
  label: string;
  page: number;
  query: { data?: Paginated<unknown>; isFetching: boolean };
  onPage: (page: number) => void;
}) {
  if (page === 1 && !query.data?.next) return null;
  return (
    <nav aria-label={label} className="flex flex-wrap items-center justify-end gap-2 text-body-ui text-ink-muted">
      <Button size="sm" disabled={page === 1 || query.isFetching} onClick={() => onPage(page - 1)}>Previous</Button>
      <span className="tabular-nums">Page {page}</span>
      <Button size="sm" disabled={!query.data?.next || query.isFetching} onClick={() => onPage(page + 1)}>Next</Button>
    </nav>
  );
}
