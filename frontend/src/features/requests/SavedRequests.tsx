import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { queryOptions, useQueries, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { Button, Callout, Card, EmptyState, Skeleton, StatusBadge } from "../../components/ui";
import { useAuthActionOwner } from "../auth/useAuthActionOwner";
import {
  forgetRequestCapabilities, revealRequestCapabilities,
  type CapabilityOutcome, type RequestCapability,
} from "./requestCapabilities";
import { fetchSavedRequest, savedRequestKey, type RequestStatus } from "./requestsApi";
import { requestError, RequestSummary } from "./RequestsListParts";
import { createSavedStatusQueue } from "./savedStatusQueue";

type Props = { slug: string; generation: number; basePath: string; hardwareOn: boolean; machineOn: boolean };
type StatusQueue = ReturnType<typeof createSavedStatusQueue>;
type Row = { record: RequestCapability; query: UseQueryResult<RequestStatus> };
type LoadedRow = Row & { data: RequestStatus };

export function SavedRequests({ slug, generation, basePath, hardwareOn, machineOn }: Props) {
  const client = useQueryClient();
  const owner = useAuthActionOwner(JSON.stringify([slug, generation]));
  const [revealed, setRevealed] = useState<CapabilityOutcome | null>(null);
  const [paused, setPaused] = useState(false);
  const queue = useRef<StatusQueue | null>(null);
  const retryAt = useRef(0);
  useLayoutEffect(() => () => queue.current?.abort(), []);

  const records = revealed?.records.filter((row) => row.kind === "hardware" ? hardwareOn : machineOn) ?? [];
  function reveal() {
    if (queue.current || !owner.isContextCurrent()) return;
    queue.current = createSavedStatusQueue(retryAt, setPaused);
    setRevealed(revealRequestCapabilities(slug));
  }
  function hide() {
    if (!owner.isContextCurrent()) return;
    for (const record of records) {
      void client.cancelQueries({ queryKey: savedRequestKey(slug, generation, record.kind, record.token), exact: true });
    }
    queue.current?.abort();
    queue.current = null;
    setRevealed(null);
  }
  function forget(target?: RequestCapability) {
    if (!queue.current || !owner.isContextCurrent()) return;
    const result = forgetRequestCapabilities(slug, target);
    const removed = target ? [target] : revealed?.records ?? [];
    // These keys identify one tenant/session/capability, never another account's history.
    for (const record of removed) {
      client.removeQueries({ queryKey: savedRequestKey(slug, generation, record.kind, record.token), exact: true });
      client.removeQueries({ queryKey: [record.kind === "hardware" ? "public-request-status" : "public-service-status", slug, record.token], exact: true });
      if (record.kind === "machine") client.removeQueries({ queryKey: ["public-service-status", slug, record.token, generation], exact: true });
    }
    if (result.saved) setRevealed(result);
    else setRevealed((current) => current ? { ...current, warning: result.warning } : result);
  }
  return <section aria-label="Saved on this browser" className="space-y-4">
    <Card className="space-y-4">
      <div><h2 className="text-h3 text-ink">Saved on this browser</h2>
        <p className="mt-2 text-body-ui text-ink-secondary">These private links let anyone holding them view a request. On a shared browser, they may belong to someone else. A check-in name does not prove ownership.</p></div>
      <p className="text-caption text-ink-muted">This browser keeps up to 50 links per makerspace, replacing the oldest when full. Forgetting a link removes it from this browser; it does not cancel the request.</p>
      {!revealed ? <Button variant="secondary" onClick={reveal}>Show requests saved on this browser</Button> : <div className="flex flex-wrap gap-3">
        <Button variant="quiet" onClick={hide}>Hide saved requests</Button>
        <Button variant="quiet" onClick={() => forget()}>Forget all saved links</Button>
      </div>}
      {revealed?.warning ? <Callout tone="warning" role="status">{revealed.warning}</Callout> : null}
    </Card>
    {revealed && queue.current ? <>
      {paused ? <Callout tone="warning" role="status">Too many status checks. Queued checks will resume automatically.</Callout> : null}
      {records.length ? <SavedRequestGroups slug={slug} generation={generation} basePath={basePath}
        records={records} queue={queue.current} onForget={forget} />
        : <EmptyState message="No saved links for the available request types" />}
    </> : null}
  </section>;
}

type GroupProps = Pick<Props, "slug" | "generation" | "basePath"> & {
  records: RequestCapability[]; queue: StatusQueue; onForget: (record: RequestCapability) => void;
};

function SavedRequestGroups({ slug, generation, basePath, records, queue, onForget }: GroupProps) {
  const owner = useAuthActionOwner(JSON.stringify([slug, generation]));
  const queries = useQueries({ queries: records.map(({ kind, token }) => queryOptions({
    queryKey: savedRequestKey(slug, generation, kind, token),
    queryFn: ({ signal }) => queue.enqueue(signal, async (requestSignal) => {
      if (!owner.isContextCurrent()) throw new Error("Request context changed.");
      const result = await fetchSavedRequest(slug, kind, token, requestSignal);
      if (requestSignal.aborted || !owner.isContextCurrent()) throw new Error("Request context changed.");
      return result;
    }),
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })) });

  const groups = { hardware: new Map<string, LoadedRow[]>(), machine: new Map<string, LoadedRow[]>() };
  const loading: Row[] = [];
  const failed: Row[] = [];
  records.forEach((record, index) => {
    const query = queries[index];
    if (query.isError) failed.push({ record, query });
    else if (!query.data) loading.push({ record, query });
    else {
      const { data } = query;
      const kindGroups = groups[record.kind];
      const rows = kindGroups.get(data.status) ?? [];
      rows.push({ record, query, data });
      kindGroups.set(data.status, rows);
    }
  });

  function renderRow({ record, query }: Row, data?: RequestStatus) {
    return <li key={`${record.kind}-${record.token}`}><Card className="space-y-3">
      {data ? <RequestSummary kind={record.kind} data={data} showStatus={false} /> : query.isError
        ? <Callout tone="warning">{requestError(query.error)}</Callout>
        : <Skeleton className="h-20 w-full" />}
      <Link className="inline-block text-body-ui text-ink underline underline-offset-4 pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center"
        to={`${basePath}/${record.kind === "hardware" ? "request" : "machine-service"}?token=${encodeURIComponent(record.token)}`}>Open private status link</Link>
      <div className="flex flex-wrap gap-3">
        {query.isError ? <Button variant="quiet" disabled={query.isFetching} onClick={() => {
          if (!queue.signal.aborted && owner.isContextCurrent()) void query.refetch();
        }}>Retry status</Button> : null}
        <Button variant="quiet" onClick={() => onForget(record)}>Forget this link</Button>
      </div>
    </Card></li>;
  }

  return <div className="space-y-5">
    {(["hardware", "machine"] as const).map((kind) => groups[kind].size ? <section key={kind} className="space-y-4">
      <h3 className="text-h4 text-ink">{kind === "hardware" ? "Hardware" : "Machine service"}</h3>
      {[...groups[kind]].map(([status, rows]) => <SavedStatusGroup key={status} status={status}
        rows={rows.sort((a, b) => Date.parse(b.data.created_at) - Date.parse(a.data.created_at)
          || b.data.created_at.localeCompare(a.data.created_at))} renderRow={renderRow} />)}
    </section> : null)}
    {loading.length ? <section className="space-y-3">
      <h3 className="text-h4 text-ink" role="status">Loading saved request statuses…</h3>
      <ul className="space-y-3">{loading.map((row) => renderRow(row))}</ul>
    </section> : null}
    {failed.length ? <section className="space-y-3">
      <h3 className="text-h4 text-ink">Couldn't load</h3>
      <ul className="space-y-3">{failed.map((row) => renderRow(row))}</ul>
    </section> : null}
  </div>;
}

function SavedStatusGroup({ status, rows, renderRow }: {
  status: string; rows: LoadedRow[]; renderRow: (row: Row, data: RequestStatus) => ReactNode;
}) {
  const id = useId();
  const [showAll, setShowAll] = useState(false);
  const visible = showAll ? rows : rows.slice(0, 3);
  return <section className="space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h4><StatusBadge status={status} /></h4>
      {rows.length > 3 ? <Button variant="quiet" aria-expanded={showAll} aria-controls={id} onClick={() => setShowAll(!showAll)}>
        {showAll ? "Show fewer" : `Show all (${rows.length})`}
      </Button> : null}
    </div>
    <ul id={id} className="space-y-3">{visible.map((row) => renderRow(row, row.data))}</ul>
  </section>;
}
