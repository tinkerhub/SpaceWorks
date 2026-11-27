import { Button, EmptyState, ErrorText, SkeletonRows, Table, TBody, TD, TH, THead, TR } from "../../../components/ui";
import { useMediaQuery } from "../../../lib/useMediaQuery";
import { StatusWord } from "./shared";
import type { Transfer } from "./StockTransferPanel";

const COLUMNS = ["ID", "Status", "Source", "Destination", "Reason", "Created", "Lines"];

export function TransferTable({
  transfers,
  loading,
  error,
  makerspaceNames,
  sourceContainerNames,
  destinationContainerNames,
  onCreate,
}: {
  transfers: Transfer[];
  loading: boolean;
  error?: string;
  makerspaceNames: Map<number, string>;
  sourceContainerNames: Map<number, string>;
  destinationContainerNames: Map<number, string>;
  onCreate?: () => void;
}) {
  // Below sm each transfer is a card (QueuesList pattern) instead of a 760px table.
  const phone = useMediaQuery("(max-width: 639.98px)");
  if (error) return <ErrorText message={error} />;
  if (!loading && !transfers.length) {
    return (
      <EmptyState
        title="No stock transfers yet"
        description="Transfers you create show up here with where the stock came from and went."
        action={onCreate ? <Button onClick={onCreate}>New transfer</Button> : undefined}
      />
    );
  }
  const source = (transfer: Transfer) => endpointLabel(transfer.source_makerspace ?? transfer.makerspace, transfer.source_container, makerspaceNames, sourceContainerNames);
  const destination = (transfer: Transfer) => endpointLabel(transfer.destination_makerspace ?? transfer.makerspace, transfer.destination_container, makerspaceNames, destinationContainerNames);
  if (phone) {
    if (loading) return <p className="rounded-lg border border-line bg-canvas p-4 text-body-ui text-ink-muted" aria-busy="true">Loading transfers…</p>;
    return (
      <ul aria-label="Stock transfers" className="grid gap-3">
        {transfers.map((transfer) => (
          <li key={transfer.id} className="grid min-w-0 gap-3 rounded-lg border border-line bg-canvas p-4 [overflow-wrap:anywhere]">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
              <span className="font-mono font-semibold text-ink">#{transfer.id}</span>
              {transfer.status ? <StatusWord status={transfer.status} /> : <span className="text-ink-muted">-</span>}
            </div>
            <dl className="grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-body-ui">
              <dt className="text-ink-muted">Source</dt>
              <dd className="min-w-0 text-ink">{source(transfer)}</dd>
              <dt className="text-ink-muted">Destination</dt>
              <dd className="min-w-0 text-ink">{destination(transfer)}</dd>
              <dt className="text-ink-muted">Reason</dt>
              <dd className="min-w-0 text-ink-secondary">{transfer.reason}</dd>
              <dt className="text-ink-muted">Created</dt>
              <dd className="text-ink-muted">{formatDate(transfer.created_at)}</dd>
              <dt className="text-ink-muted">Lines</dt>
              <dd className="tabular-nums text-ink">{transfer.lines.length}</dd>
            </dl>
          </li>
        ))}
      </ul>
    );
  }
  return (
    <Table label="Stock transfers" className="min-w-[760px]" aria-busy={loading}>
      <THead>
        <tr>{COLUMNS.map((column) => <TH key={column}>{column}</TH>)}</tr>
      </THead>
      <TBody>
        {loading ? <SkeletonRows rows={4} cols={COLUMNS.length} /> : transfers.map((transfer) => (
          <TR key={transfer.id}>
            <TD className="whitespace-nowrap font-mono">#{transfer.id}</TD>
            <TD>{transfer.status ? <StatusWord status={transfer.status} /> : "-"}</TD>
            <TD><span className="block max-w-56 break-words">{source(transfer)}</span></TD>
            <TD><span className="block max-w-56 break-words">{destination(transfer)}</span></TD>
            <TD className="min-w-48 text-ink-secondary"><span className="block max-w-64 break-words">{transfer.reason}</span></TD>
            <TD className="whitespace-nowrap text-ink-muted">{formatDate(transfer.created_at)}</TD>
            <TD className="whitespace-nowrap tabular-nums">{transfer.lines.length}</TD>
          </TR>
        ))}
      </TBody>
    </Table>
  );
}

function endpointLabel(spaceId: number, containerId: number | null, spaceNames: Map<number, string>, containerNames: Map<number, string>) {
  const space = spaceNames.get(spaceId) ?? `Makerspace #${spaceId}`;
  return containerId ? `${space} / ${containerNames.get(containerId) ?? `Container #${containerId}`}` : space;
}

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
