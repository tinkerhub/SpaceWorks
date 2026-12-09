import { useState } from "react";
import { QrCode, X } from "lucide-react";
import { Button, Dropdown, Field, Input, SectionHeading } from "../../../components/ui";
import type { RequestItem } from "./Queues";

export type Disposition = "needs_fix" | "remove";
// `reject` set: the scanned unit turned out broken and is kept back instead of issued.
export type ScannedAsset = { payload: string; label: string; itemId?: number; needsItemChoice: boolean; reject?: Disposition };

// A handheld (keyboard-wedge) scanner types the payload into a field: the fallback for a desk
// without a camera, as the container field and the direct-handout form already offer. It
// resolves exactly like a camera scan.
export function AssetScanList({ scanned, trackedItems, requiredScans, pending, canEdit, onScan, onManual, onRemove, onReject, onAssignItem }: {
  canEdit: () => boolean; scanned: ScannedAsset[]; trackedItems: RequestItem[]; requiredScans: number; pending: boolean;
  onScan: () => void; onManual: (payload: string) => void; onRemove: (payload: string) => void;
  onReject: (payload: string, reject: Disposition | undefined) => void;
  onAssignItem: (payload: string, itemId: number | undefined) => void;
}) {
  const [manual, setManual] = useState("");
  const addManual = () => {
    if (!canEdit() || !manual.trim()) return;
    onManual(manual);
    setManual("");
  };
  return (
    <section className="grid gap-3">
      <SectionHeading
        as="h3"
        title={`Asset QR codes (${scanned.filter((scan) => !scan.reject).length}/${requiredScans})`}
        description="Scan each individually tracked unit. If a unit is broken, scan it and mark it broken: it is kept back and the request is issued one short."
        action={<Button size="sm" startIcon={<QrCode />} disabled={pending} onClick={onScan}>Scan asset QR</Button>}
      />
      {scanned.length ? (
        <ul className="grid gap-2">
          {scanned.map((item) => (
            <li key={item.payload} className="flex flex-wrap items-center gap-2 rounded-lg border border-line-strong bg-canvas py-0.5 pl-3 pr-0.5 text-body-ui text-ink">
              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{item.label}</span>
              <Dropdown
                aria-label={`Condition of ${item.label}`}
                className="w-auto min-w-[13rem]"
                value={item.reject ?? "issue"}
                disabled={pending}
                onChange={(event) => onReject(item.payload, event.target.value === "issue" ? undefined : (event.target.value as Disposition))}
              >
                <option value="issue">Issue this unit</option>
                <option value="needs_fix">Broken: fix shelf</option>
                <option value="remove">Broken: remove from inventory</option>
              </Dropdown>
              {item.reject && item.needsItemChoice ? (
                <Field label={`Request item for ${item.label}`}>
                  <Dropdown value={item.itemId ?? ""} disabled={pending}
                    onChange={(event) => onAssignItem(item.payload, Number(event.target.value) || undefined)}>
                    <option value="">Choose a request item</option>
                    {trackedItems.map((line) => (
                      <option key={line.id} value={line.id}>{line.product_name} · {line.storage_location || `line #${line.id}`}</option>
                    ))}
                  </Dropdown>
                </Field>
              ) : null}
              <button
                type="button"
                aria-label={`Remove ${item.label}`}
                disabled={pending}
                onClick={() => onRemove(item.payload)}
                className="inline-flex size-11 shrink-0 items-center justify-center rounded-control text-ink-muted hover:bg-emphasis hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed"
              >
                <X aria-hidden="true" className="size-4" />
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <div className="flex items-start gap-2">
        <Field label="Asset QR code" optional helperText="No camera? Scan into this field with a handheld scanner." className="min-w-0 flex-1">
          <Input className="font-mono" value={manual} disabled={pending} onChange={(event) => { if (canEdit()) setManual(event.target.value); }} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); addManual(); } }} />
        </Field>
        <Button className="mt-[26px]" disabled={pending || !manual.trim()} onClick={addManual}>Add code</Button>
      </div>
    </section>
  );
}
