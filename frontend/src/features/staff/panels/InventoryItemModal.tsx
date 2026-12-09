import type { ReactNode } from "react";

import { Button, CheckboxField, Dropdown, ErrorText, Field, Input, Modal, SectionHeading, Textarea } from "../../../components/ui";
import { StatusWord, type Category } from "./shared";
import type { AdminProduct, ItemForm } from "./inventoryForm";

export { QuantityAdjust } from "./InventoryQuantityAdjust";

// `readOnly` is for roles holding VIEW_INVENTORY without EDIT_INVENTORY: the product PATCH
// is EDIT_INVENTORY on the server, so they see the details with no Save to fail on.
// `trackingControl` replaces the tracking-mode dropdown when editing with a read-only
// display: an existing item changes mode only through the separate convert section,
// never through Save details.
export function ItemModal({ title, open, onClose, form, setForm, categories, includeQuantities = false, allowIndividual = true, readOnly = false, pending, error, onSubmit, trackingControl, children }: {
  title: string; open: boolean; onClose: () => void; form: ItemForm; setForm: (updater: (current: ItemForm) => ItemForm) => void; categories: Category[];
  includeQuantities?: boolean; allowIndividual?: boolean; readOnly?: boolean; pending: boolean; error?: string; onSubmit: () => void; trackingControl?: ReactNode; children?: ReactNode;
}) {
  const set = <K extends keyof ItemForm>(key: K, value: ItemForm[K]) => setForm((current) => ({ ...current, [key]: value }));
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      description={readOnly ? "You can view this item. Editing needs the edit inventory permission." : undefined}
      size="lg"
      footer={(
        <div className="flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
          <Button variant="secondary" disabled={pending} onClick={onClose}>{readOnly ? "Close" : "Cancel"}</Button>
          {readOnly ? null : <Button variant="primary" loading={pending} disabled={!form.name.trim()} onClick={onSubmit}>{includeQuantities ? "Save" : "Save details"}</Button>}
        </div>
      )}
    >
      <div className="grid gap-5">
        <fieldset className="grid min-w-0 gap-4" disabled={readOnly}>
          <Field label="Name"><Input placeholder="e.g. Soldering iron" value={form.name} onChange={(e) => set("name", e.target.value)} /></Field>
          <div className="grid gap-4 sm:grid-cols-2">
            {trackingControl ? (
              // Same skeleton as the Field beside it (label line, 44px control row, top-aligned),
              // so the read-only chip lines up with the Category select instead of stretching.
              <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-1.5">
                <p className="min-w-0"><span className="text-label text-ink">Tracking mode</span></p>
                <div className="flex min-h-11 items-center">{trackingControl}</div>
              </div>
            ) : (
              <Field label="Tracking mode" helperText="Individual tracks each unit by its own tag and QR.">
                <Dropdown value={form.tracking_mode} disabled={readOnly} onChange={(e) => set("tracking_mode", e.target.value)}>
                  <option value="quantity">Quantity</option>
                  {allowIndividual ? <option value="individual">Individual</option> : null}
                </Dropdown>
              </Field>
            )}
            <Field label="Category" helperText="Classify by primary function. The Categories tab has the full guide.">
              <Dropdown value={form.category} disabled={readOnly} onChange={(e) => set("category", e.target.value)}>
                <option value="">Uncategorised</option>
                {categories.map((category) => (
                  <option key={category.id} value={String(category.id)}>{category.code ? `${category.code} · ${category.name}` : category.name}</option>
                ))}
              </Dropdown>
            </Field>
          </div>
          <Field label="Description" optional><Textarea rows={3} placeholder="Notes for staff and borrowers" value={form.description} onChange={(e) => set("description", e.target.value)} /></Field>
          <Field label="Storage location" optional helperText="Staff only. Never shown on the public page."><Input placeholder="e.g. Shelf B3" value={form.storage_location} onChange={(e) => set("storage_location", e.target.value)} /></Field>
          {includeQuantities && form.tracking_mode !== "individual" ? (
            <Field label="Quantity" helperText="Every unit starts available. Record damaged or lost units with Adjust quantities after saving.">
              <Input type="number" min="0" inputMode="numeric" value={form.quantity} onChange={(e) => set("quantity", e.target.value)} />
            </Field>
          ) : null}
          <div className="grid gap-3 rounded-lg border border-line p-4">
            <SectionHeading as="h3" title="Public page" description="What members see on the public inventory." />
            <CheckboxField label="Public" checked={form.is_public} disabled={readOnly} onCheckedChange={(checked) => set("is_public", checked === true)} />
            <Field label="Public visibility">
              <Dropdown value={form.public_availability_mode} disabled={readOnly} onChange={(e) => set("public_availability_mode", e.target.value)}>
                <option value="status_only">Status only</option>
                <option value="exact_count">Exact count</option>
                <option value="hidden">Hidden</option>
              </Dropdown>
            </Field>
            {/* The count only shows in exact-count mode; elsewhere the saved value is kept untouched. */}
            {form.public_availability_mode === "exact_count" ? (
              <CheckboxField label="Show count" description="Without it, exact count falls back to status only." checked={form.show_public_count} disabled={readOnly} onCheckedChange={(checked) => set("show_public_count", checked === true)} />
            ) : null}
          </div>
          <div className="grid gap-3 rounded-lg border border-line p-4">
            <SectionHeading as="h3" title="Lending" description="How members can borrow this item." />
            <CheckboxField label="Self checkout" description="Also needs a public item, an active QR label, and self-checkout enabled for the makerspace. Individual units need their own eligibility flag." checked={form.public_self_checkout_enabled} disabled={readOnly} onCheckedChange={(checked) => set("public_self_checkout_enabled", checked === true)} />
          </div>
        </fieldset>
        {includeQuantities && form.tracking_mode === "individual" ? <p className="text-caption text-ink-muted">Individual items start with zero stock. After saving, verify physical units and generate their tags and QR codes in QR Tools.</p> : null}
        {includeQuantities ? <p className="text-caption text-ink-muted">You can add a photo after saving. The item opens for editing so you can upload one.</p> : null}
        <ErrorText message={error} />
        {children}
      </div>
    </Modal>
  );
}

export function InventoryAvailability({ product }: { product: AdminProduct }) {
  const isLowStock = product.available_quantity <= Math.ceil(product.total_quantity * 0.2);
  const badge = product.available_quantity <= 0
    ? <StatusWord status="unavailable" label="Unavailable" tone="danger" />
    : isLowStock
      ? <StatusWord status="limited" label="Limited" tone="warning" />
      : <StatusWord status="available" label="Available" tone="success" />;
  // Phone cards keep count and badge on one line; the desktop table stacks them so the column stays narrow.
  return <span className="inline-flex items-center gap-2 sm:flex-col sm:items-start sm:gap-1"><span className="inline-block w-8 font-semibold tabular-nums text-ink">{product.available_quantity}</span>{badge}</span>;
}
