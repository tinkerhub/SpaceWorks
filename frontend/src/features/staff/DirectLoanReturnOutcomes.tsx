import { Dropdown, Field, Input } from "../../components/ui";
import type { DirectLoanReturnItem } from "./DirectLoanList";

// Loaned units staff moved out of "issued" while they were out (shelved, damaged, lost,
// retired). The return records them by that status itself; the form cannot resolve them.
export type DepartedAsset = { asset_id: number; asset_tag: string; status: string };
export type ReturnItem = DirectLoanReturnItem & { departed_assets?: DepartedAsset[] };

const STATUS_LABEL: Record<string, string> = {
  available: "back in stock", reserved: "back in stock", maintenance: "on the fix shelf",
  damaged: "marked damaged", retired: "retired", lost: "marked lost",
};

export type AssetOutcome = "returned" | "damaged" | "missing";
// Quantity buckets per item (non-individual): default everything to "returned".
export type QtyState = Record<number, { returned: number; damaged: number; missing: number }>;
// Per-asset outcome for individual-tracked items.
export type AssetState = Record<number, Record<number, AssetOutcome>>;

const BUCKETS = [
  { key: "returned", label: "Returned" },
  { key: "damaged", label: "Damaged" },
  { key: "missing", label: "Missing" },
] as const;

/** How each outstanding unit came back: per-asset outcome, or returned/damaged/missing counts. */
export function DirectLoanReturnOutcomes({
  items,
  qtyState,
  assetState,
  disabled,
  fullyResolved,
  onQtyChange,
  onAssetChange,
}: {
  items: ReturnItem[];
  qtyState: QtyState;
  assetState: AssetState;
  disabled: boolean;
  fullyResolved: boolean;
  onQtyChange: (itemId: number, key: "returned" | "damaged" | "missing", value: string) => void;
  onAssetChange: (itemId: number, assetId: number, outcome: AssetOutcome) => void;
}) {
  if (!items.length) return null;
  return (
    <fieldset className="grid gap-3">
      <legend className="mb-2 text-label text-ink">Return outcomes</legend>
      {items.map((item) =>
        item.tracking_mode === "individual" ? (
          <div key={item.item_id} className="grid gap-3 rounded-lg border border-line p-3">
            <p className="text-label text-ink">{item.product_name}</p>
            <UnitNotes item={item} />
            {item.assets.map((asset) => (
              <Field key={asset.asset_id} label={<span className="font-mono">{asset.asset_tag}</span>}>
                <Dropdown
                  value={(assetState[item.item_id] ?? {})[asset.asset_id] ?? "returned"}
                  disabled={disabled}
                  onChange={(event) => onAssetChange(item.item_id, asset.asset_id, event.target.value as AssetOutcome)}
                >
                  <option value="returned">Returned</option>
                  <option value="damaged">Damaged</option>
                  <option value="missing">Missing</option>
                </Dropdown>
              </Field>
            ))}
          </div>
        ) : (
          <div key={item.item_id} className="grid gap-3 rounded-lg border border-line p-3">
            <p className="text-label text-ink">
              {item.product_name} <span className="font-normal text-ink-muted">· {item.remaining_quantity} out</span>
            </p>
            <div className="grid gap-3 sm:grid-cols-3">
              {BUCKETS.map((bucket) => (
                <Field key={bucket.key} label={bucket.label}>
                  <Input
                    type="number"
                    inputMode="numeric"
                    min="0"
                    max={item.remaining_quantity}
                    value={(qtyState[item.item_id] ?? { returned: 0, damaged: 0, missing: 0 })[bucket.key]}
                    disabled={disabled}
                    onChange={(event) => onQtyChange(item.item_id, bucket.key, event.target.value)}
                  />
                </Field>
              ))}
            </div>
          </div>
        ),
      )}
      <p className="text-caption text-ink-muted">Damaged or missing units are recorded against the borrower in Accountability; the handout itself is marked returned.</p>
      {!fullyResolved ? <p className="text-caption text-warning-fg">Resolve every outstanding unit before submitting.</p> : null}
    </fieldset>
  );
}

/** Why an individual line has fewer units to resolve than were lent. */
function UnitNotes({ item }: { item: ReturnItem }) {
  const departed = item.departed_assets ?? [];
  const unmatched = item.remaining_quantity - item.assets.length;
  if (!departed.length && unmatched <= 0) return null;
  return (
    <div className="grid gap-1 text-caption">
      {departed.length ? (
        <p className="text-ink-muted">
          No longer out on this loan, recorded automatically:{" "}
          {departed.map((asset) => `${asset.asset_tag} (${STATUS_LABEL[asset.status] ?? asset.status})`).join(", ")}.
        </p>
      ) : null}
      {unmatched > 0 ? (
        <p className="text-warning-fg" role="alert">
          {unmatched} unit{unmatched === 1 ? " is" : "s are"} still owed on this loan but no longer recorded as issued, so this return can't resolve {unmatched === 1 ? "it" : "them"}. Ask an inventory manager to check this item's unit records.
        </p>
      ) : null}
    </div>
  );
}
