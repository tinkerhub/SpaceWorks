import { ConfirmDialog, ErrorText, Skeleton } from "../../../components/ui";
import { useStaffGet } from "./shared";
import type { StocktakeDetail, StocktakeRow } from "./StocktakeCountSection";

type ApplySummary = { items: number; units: number; assets: number; unknown: number };

const plural = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

// Mirrors how the server applies a stocktake: a quantity line moves its variance into the
// counted condition's bucket, a unit line sets that unit's status, and an "unknown"
// condition is never applied.
export function applySummary(detail: StocktakeDetail): ApplySummary {
  const lines = detail.lines ?? [];
  const known = lines.filter((line) => line.condition !== "unknown");
  const quantityLines = known.filter((line) => !line.asset && line.variance_quantity !== 0);
  return {
    items: quantityLines.length,
    units: quantityLines.reduce((sum, line) => sum + Math.abs(line.variance_quantity), 0),
    assets: known.filter((line) => line.asset).length,
    unknown: lines.length - known.length,
  };
}

export function applySummaryText({ items, units, assets, unknown }: ApplySummary) {
  const parts = [
    items ? `${plural(items, "counted item changes", "counted items change")} by ${plural(units, "unit", "units")} in total.` : "",
    assets ? `${plural(assets, "tagged unit takes", "tagged units take")} the counted status.` : "",
    unknown ? `${plural(unknown, "line has", "lines have")} an unknown condition and will be skipped.` : "",
  ].filter(Boolean);
  return parts.length ? parts.join(" ") : "No counted quantity differs from the record, so stock stays the same.";
}

// Apply writes the counted variance straight into inventory, so it asks first and says
// how much will move, like the item's Adjust quantities preview does.
export function StocktakeApplyConfirm({ target, pending, error, onCancel, onConfirm }: {
  target: StocktakeRow | null; pending: boolean; error?: string; onCancel: () => void; onConfirm: () => void;
}) {
  const detail = useStaffGet<StocktakeDetail>(["stocktake-detail", target?.id], `/admin/stocktakes/${target?.id}`, Boolean(target));
  return (
    <ConfirmDialog
      open={Boolean(target)}
      title={target ? `Apply stocktake #${target.id}?` : "Apply stocktake?"}
      message="Inventory changes as soon as you apply. Every adjustment is logged with this stocktake."
      confirmLabel="Apply adjustments"
      pending={pending}
      onCancel={onCancel}
      onConfirm={onConfirm}
    >
      {detail.isLoading ? <Skeleton className="h-5 w-full" /> : null}
      {detail.data ? <p role="status" className="text-body-ui tabular-nums text-ink-secondary">{applySummaryText(applySummary(detail.data))}</p> : null}
      {detail.error ? <p className="text-caption text-ink-muted">The counted changes could not be loaded; applying still uses the recorded counts.</p> : null}
      <p className="text-caption text-ink-muted">Lines whose item changed since the count are skipped and listed after applying.</p>
      <ErrorText message={error} />
    </ConfirmDialog>
  );
}
