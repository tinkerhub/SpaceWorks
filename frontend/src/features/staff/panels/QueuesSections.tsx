import { useEffect, type ReactNode } from "react";

import { Button, Chip, ErrorBlock, Pagination, SectionHeading } from "../../../components/ui";
import { StructuredApiError } from "../../../lib/api";
import type { HardwareRequest } from "./Queues";
import { RequestList } from "./QueuesList";
import { RequestListSkeleton } from "./QueuesSkeleton";

type QueuePage = {
  isLoading: boolean;
  error: unknown;
  results: HardwareRequest[];
  page: number;
  totalPages: number;
  count: number;
  pageSize: number;
  setPage: (page: number) => void;
  refetch: () => unknown;
};

/** One queue: heading with its count, the request table (or skeleton/empty state), errors and paging. */
export function QueueSection({
  title,
  description,
  query,
  emptyDescription,
  canViewAudit,
  canViewEvidence = true,
  actions,
  headingAction,
  collapsed = false,
}: {
  title: string;
  description?: string;
  query: QueuePage;
  emptyDescription: string;
  canViewAudit: boolean;
  canViewEvidence?: boolean;
  actions: (row: HardwareRequest) => ReactNode;
  headingAction?: ReactNode;
  /** Heading only; the list is neither shown nor counted. */
  collapsed?: boolean;
}) {
  const invalidPage = !collapsed && query.page > 1 && isMissingQueuePage(query.error);
  const { page, setPage } = query;
  useEffect(() => {
    if (invalidPage) setPage(page - 1);
  }, [invalidPage, page, setPage]);

  return (
    <section className="grid gap-3">
      <SectionHeading
        title={title}
        description={description}
        action={(
          <div className="flex flex-wrap items-center gap-2">
            {!collapsed && !query.isLoading && query.count > 0 ? <Chip size="sm">{query.count}</Chip> : null}
            {headingAction}
          </div>
        )}
      />
      {collapsed ? null : (
        <>
          {query.isLoading || invalidPage ? (
            <RequestListSkeleton />
          ) : query.error ? null : (
            <RequestList rows={query.results} canViewAudit={canViewAudit} canViewEvidence={canViewEvidence} label={title} emptyTitle={`Nothing in ${title.toLowerCase()}`} emptyDescription={emptyDescription} actions={actions} />
          )}
          {!invalidPage && query.error ? (
            <div className="grid gap-2">
              <ErrorBlock error={query.error} />
              <Button size="sm" className="justify-self-start" onClick={() => void query.refetch()}>Retry loading {title.toLowerCase()}</Button>
            </div>
          ) : null}
          {!query.error ? <Pagination page={query.page} totalPages={query.totalPages} onChange={query.setPage} count={query.count} pageSize={query.pageSize} /> : null}
        </>
      )}
    </section>
  );
}

export function isMissingQueuePage(error: unknown) {
  return error instanceof StructuredApiError && error.status === 404 &&
    (error.code === "invalid_page" || error.detail === "Invalid page.");
}

type Setter = (row: HardwareRequest | null) => void;
type QueueActionProps = { row: HardwareRequest; disabled: boolean; openModal: (setter: Setter, row: HardwareRequest) => void };

export function PendingActions({ row, disabled, openModal, setAcceptRow, setRejectRow }: QueueActionProps & { setAcceptRow: Setter | null; setRejectRow: Setter | null }) {
  if (row.status !== "pending_approval") return null;
  return (
    <>
      {setAcceptRow ? <Button size="sm" variant="secondary" disabled={disabled} onClick={() => openModal(setAcceptRow, row)}>Accept</Button> : null}
      {setRejectRow ? <Button size="sm" variant="danger-quiet" disabled={disabled} onClick={() => openModal(setRejectRow, row)}>Reject…</Button> : null}
    </>
  );
}

export function AcceptedActions({ row, disabled, openModal, setAssignIssueRow, setAssignBoxRow, canUpload = true, setDueRow, onCancel }: QueueActionProps & { setAssignIssueRow: Setter | null; setAssignBoxRow?: Setter | null; canUpload?: boolean; setDueRow: Setter | null; onCancel?: (() => void) | null }) {
  if (row.status !== "accepted") return null;
  return (
    <>
      {setAssignIssueRow ? <Button size="sm" variant="secondary" disabled={disabled || !canUpload} onClick={() => openModal(setAssignIssueRow, row)}>Issue</Button> : null}
      {setAssignBoxRow ? <Button size="sm" variant="quiet" disabled={disabled} onClick={() => openModal(setAssignBoxRow, row)}>Assign container</Button> : null}
      {setAssignIssueRow && !canUpload ? <p className="text-caption text-ink-muted">Issue requires evidence upload access.</p> : null}
      {setDueRow ? <Button size="sm" variant="quiet" disabled={disabled} onClick={() => openModal(setDueRow, row)}>Set due</Button> : null}
      {onCancel ? <Button size="sm" variant="danger-quiet" disabled={disabled} onClick={onCancel}>Cancel request…</Button> : null}
    </>
  );
}

export function ActiveActions({ row, disabled, openModal, setDueRow, setReturnRow, canUpload = true }: QueueActionProps & { setDueRow: Setter | null; setReturnRow: Setter | null; canUpload?: boolean }) {
  if (row.status !== "issued" && row.status !== "partially_returned") return null;
  return (
    <>
      {setReturnRow ? <Button size="sm" variant="secondary" disabled={disabled || !canUpload} onClick={() => openModal(setReturnRow, row)}>Return</Button> : null}
      {setReturnRow && !canUpload ? <p className="text-caption text-ink-muted">Return requires evidence upload access.</p> : null}
      {setDueRow ? <Button size="sm" variant="quiet" disabled={disabled} onClick={() => openModal(setDueRow, row)}>Set due</Button> : null}
    </>
  );
}

/** Closed requests are fetched only once someone asks for them. */
export function HistoryToggle({ show, onToggle }: { show: boolean; onToggle: () => void }) {
  return (
    <Button size="sm" variant="secondary" aria-expanded={show} onClick={onToggle}>
      {show ? "Hide history" : "Show history"}
    </Button>
  );
}
