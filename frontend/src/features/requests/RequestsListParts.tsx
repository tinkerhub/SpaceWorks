import { Link } from "react-router-dom";
import { Button, StatusBadge } from "../../components/ui";
import { StructuredApiError } from "../../lib/api";
import { StatusResult } from "../printing/PublicPrintRequestParts";
import type { RequestKind } from "./requestCapabilities";
import type { RequestStatus } from "./requestsApi";
import { HardwareRequestItems } from "./HardwareRequestItems";
import { formatDateTime } from "../../lib/format";

export function RequestSummary({ data, kind, token, basePath, showLink = true, showStatus = true }: {
  data: RequestStatus; kind: RequestKind; token?: string; basePath?: string; showLink?: boolean; showStatus?: boolean;
}) {
  return <div className="space-y-3">
    {kind === "hardware" && "items" in data ? <>
      <div className="flex flex-wrap items-center gap-3">
        {showStatus ? <StatusBadge status={data.status} /> : null}
        <p className="text-caption text-ink-muted">{data.status === "draft" ? "Created" : "Submitted"} {formatDateTime(data.created_at)}</p>
      </div>
      <HardwareRequestItems items={data.items} />
    </> : null}
    {kind === "machine" && "title" in data ? <StatusResult isPending={false} error={null} status={data} /> : null}
    {showLink && token && basePath !== undefined ? <Link className="inline-block text-body-ui font-semibold text-ink underline underline-offset-4 pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center"
      to={`${basePath}/${kind === "hardware" ? "request" : "machine-service"}?token=${encodeURIComponent(token)}`}>
      Open private status link
    </Link> : null}
  </div>;
}

export function requestError(error: unknown) {
  if (error instanceof StructuredApiError) {
    if (error.status === 401) return "Sign in with the account that made these requests.";
    if (error.status === 403) return "This account cannot access this request history.";
    if (error.status === 404) return "These requests are unavailable here.";
  }
  return "Requests couldn't be loaded. Try again.";
}

export function RequestsPagination({ page, count, size, busy = false, hasNext, onPage }: {
  page: number; count: number; size: number; busy?: boolean; hasNext: boolean; onPage: (page: number) => void;
}) {
  return <nav aria-label="Request pages" className="flex flex-wrap items-center justify-between gap-3">
    <p className="text-caption text-ink-muted">{count} {count === 1 ? "request" : "requests"} · Page {page} · Up to {size} per page</p>
    <div className="flex gap-2">
      <Button variant="quiet" disabled={busy || page <= 1} onClick={() => onPage(page - 1)}>Previous</Button>
      <Button variant="quiet" disabled={busy || !hasNext} onClick={() => onPage(page + 1)}>Next</Button>
    </div>
  </nav>;
}
