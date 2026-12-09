import { Button, Chip } from "../../../components/ui";
import { withCurrency } from "../paymentsApi";
import { canMovePurchase, formatDateTime, groupProcurementRows, ItemLink, MoveState, ProcurementStatus, type ToBuyItem } from "./ProcurementPanelRows";

/**
 * The To Buy list below sm: one card per item, grouped by machine type like the table, with
 * every column of the 1080px table kept as a labelled line and Move / Edit under the item.
 */
export function ProcurementCards({ rows, makerspaceSlug, currency, onEdit, onMove, printingEnabled }: {
  rows: ToBuyItem[];
  makerspaceSlug: string;
  currency: string;
  onEdit: (item: ToBuyItem) => void;
  onMove: (item: ToBuyItem) => void;
  printingEnabled?: boolean;
}) {
  return (
    <div className="grid gap-5">
      {groupProcurementRows(rows).map((group) => (
        <section key={group.key} className="grid gap-3">
          <h3 className="text-label text-ink-secondary">{group.label}</h3>
          <ul aria-label={group.label} className="grid gap-3">
            {group.rows.map((item) => {
              const movable = canMovePurchase(item, printingEnabled);
              return (
                <li key={item.id} className="grid min-w-0 gap-3 rounded-lg border border-line bg-canvas p-4 [overflow-wrap:anywhere]">
                  <div className="grid min-w-0 gap-1.5">
                    <button type="button" className="text-left font-semibold text-ink underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus" onClick={() => onEdit(item)}>
                      {item.name}
                    </button>
                    <span className="flex flex-wrap items-center gap-1.5">
                      <ProcurementStatus status={item.status} />
                      <Chip size="sm">{item.kind === "printing" ? "Printing" : "Hardware"}</Chip>
                      {item.source_pool ? <Chip size="sm" tone="warning">Auto · low stock</Chip> : null}
                      <ItemLink link={item.link} />
                    </span>
                  </div>
                  <dl className="grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-body-ui">
                    <dt className="text-ink-muted">Qty</dt>
                    <dd className="tabular-nums text-ink">{item.quantity}</dd>
                    <dt className="text-ink-muted">{withCurrency("Est. unit", currency)}</dt>
                    <dd className="tabular-nums text-ink-secondary">{item.estimated_unit_cost ?? "—"}</dd>
                    <dt className="text-ink-muted">{withCurrency("Actual unit", currency)}</dt>
                    <dd className="tabular-nums text-ink-secondary">{item.actual_unit_cost ?? "—"}</dd>
                    <dt className="text-ink-muted">Vendor</dt>
                    <dd className="min-w-0 text-ink-secondary">{item.vendor_name || "—"}</dd>
                    <dt className="text-ink-muted">Purchaser</dt>
                    <dd className="min-w-0 text-ink-secondary">{item.purchaser_username ?? "—"}</dd>
                    <dt className="text-ink-muted">Ordered</dt>
                    <dd className="text-ink-secondary">{formatDateTime(item.ordered_at)}</dd>
                    <dt className="text-ink-muted">Received</dt>
                    <dd className="text-ink-secondary">{formatDateTime(item.received_at)}</dd>
                    <dt className="text-ink-muted">Receipts</dt>
                    <dd className="tabular-nums text-ink-secondary">{item.receipts?.length ?? 0}</dd>
                    <dt className="text-ink-muted">Moved</dt>
                    <dd className="min-w-0 text-ink-secondary"><MoveState item={item} makerspaceSlug={makerspaceSlug} /></dd>
                  </dl>
                  <div className="flex flex-wrap gap-2 border-t border-line pt-3">
                    {movable ? <Button size="sm" onClick={() => onMove(item)}>Move</Button> : null}
                    <Button size="sm" onClick={() => onEdit(item)}>Edit</Button>
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
