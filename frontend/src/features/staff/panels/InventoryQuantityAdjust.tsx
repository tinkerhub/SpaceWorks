import type { ReactNode } from "react";

import { Button, Dropdown, ErrorText, Field, Input, Metric, SectionHeading, SegmentedControl } from "../../../components/ui";
import type { AdminProduct } from "./inventoryForm";
import {
  ADJUST_MODES,
  MOVE_OPTIONS,
  adjustDeltas,
  adjustPreview,
  adjustProblem,
  previewLine,
  type AdjustMode,
  type AdjustmentForm,
  type MoveKind,
} from "./inventoryAdjust";

// `unitControls` is the Add units control, passed in only for staff who may add units
// (manage QR, with the asset_units module on); everyone else gets the guidance alone.
export function QuantityAdjust({ product, form, setForm, pending, error, onSubmit, unitControls }: { product: AdminProduct; form: AdjustmentForm; setForm: (updater: (current: AdjustmentForm) => AdjustmentForm) => void; pending: boolean; error?: string; onSubmit: () => void; unitControls?: ReactNode }) {
  if (product.tracking_mode === "individual") return (
    <section className="grid gap-3 border-t border-line pt-5">
      <SectionHeading as="h3" title="Unit stock" description="Individual counts come from unit assets. Add units when new stock arrives (this needs QR management access), retire a unit or change its status in the list below, and print unit labels in QR Tools." />
      {unitControls}
    </section>
  );
  const set = <K extends keyof AdjustmentForm>(key: K, value: AdjustmentForm[K]) => setForm((current) => ({ ...current, [key]: value }));
  const deltas = adjustDeltas(form, product);
  const preview = deltas ? adjustPreview(product, deltas) : null;
  const problem = adjustProblem(deltas, preview?.after ?? null);
  return (
    <section className="grid gap-4 border-t border-line pt-5">
      <SectionHeading as="h3" title="Adjust quantities" description="Every adjustment is logged with its reason. Moving units between buckets keeps the total." />
      <div className="grid gap-2 sm:grid-cols-4">
        <Metric label="Total" value={product.total_quantity} />
        <Metric label="Available" value={product.available_quantity} />
        <Metric label="Damaged" value={product.damaged_quantity} />
        <Metric label="Lost" value={product.lost_quantity} danger={product.lost_quantity > 0} />
      </div>
      <SegmentedControl<AdjustMode> ariaLabel="Adjustment type" size="sm" options={ADJUST_MODES} value={form.mode} onValueChange={(mode) => set("mode", mode)} />
      {form.mode === "delta" ? (
        // Deltas may be negative: no inputMode="numeric", whose phone keypad has no minus key.
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Change available" helperText="New stock in, or stock gone for good."><Input type="number" value={form.delta_available} onChange={(e) => set("delta_available", e.target.value)} /></Field>
          <Field label="Change damaged"><Input type="number" value={form.delta_damaged} onChange={(e) => set("delta_damaged", e.target.value)} /></Field>
          <Field label="Change lost"><Input type="number" value={form.delta_lost} onChange={(e) => set("delta_lost", e.target.value)} /></Field>
        </div>
      ) : null}
      {form.mode === "set" ? (
        <Field label="Available count" helperText="What you counted on the shelf. The difference is added or removed as stock.">
          <Input type="number" min="0" inputMode="numeric" value={form.set_available} onChange={(e) => set("set_available", e.target.value)} />
        </Field>
      ) : null}
      {form.mode === "move" ? (
        <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_120px]">
          <Field label="Move">
            <Dropdown value={form.move_kind} onChange={(e) => set("move_kind", e.target.value as MoveKind)}>
              {MOVE_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
            </Dropdown>
          </Field>
          <Field label="Units"><Input type="number" min="1" inputMode="numeric" value={form.move_count} onChange={(e) => set("move_count", e.target.value)} /></Field>
        </div>
      ) : null}
      <p role="status" className="text-body-ui tabular-nums text-ink-secondary">{preview ? previewLine(preview) : "Enter whole numbers to see the result."}</p>
      <Field label="Adjustment reason"><Input placeholder="e.g. Recount after stocktake" value={form.reason} onChange={(e) => set("reason", e.target.value)} /></Field>
      <ErrorText message={preview && problem !== "Nothing changes yet." ? problem ?? undefined : undefined} />
      <ErrorText message={error} />
      <div className="flex justify-end">
        <Button variant="secondary" loading={pending} disabled={!form.reason.trim() || Boolean(problem)} onClick={onSubmit}>Apply adjustment</Button>
      </div>
    </section>
  );
}
