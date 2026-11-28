import { useState } from "react";
import { QrCode, X } from "lucide-react";

import { Button, CheckboxField, Chip, Dropdown, ErrorText, Field, Input, Modal, SectionHeading, Textarea } from "../../../components/ui";
import QrScanner from "../../../components/ui/QrScanner";
import { staffRequest } from "../../../lib/api";
import { isQrNotRecognised, QR_NOT_RECOGNISED } from "../evidenceUi";
import { useHardwareQrVisit } from "../useHardwareQrVisit";
import { EvidenceUpload } from "./EvidenceUpload";
import { BoxCodeField, FormFooter, ShelfLine, submitForm } from "./QueuesModalShared";
import type { AssignIssueValues, FormModalProps, IssueReject } from "./QueuesModalTypes";

type Disposition = "needs_fix" | "remove";
// `reject` set: the scanned unit turned out broken and is kept back instead of issued.
type ScannedAsset = { payload: string; label: string; reject?: Disposition };
type RejectState = Record<number, { broken: number; disposition: Disposition }>;

export function AssignIssueModal({ row, open, pending, error, onClose, onSubmit, makerspaceId, assignedContainerCode = "", canEdit = () => !pending }: FormModalProps<AssignIssueValues> & { makerspaceId: number; assignedContainerCode?: string; canEdit?: () => boolean }) {
  const rowHasContainer = row?.assigned_box_id != null || (row?.assigned_box_id === undefined && Boolean(row?.assigned_box_label || row?.assigned_box));
  const hasAssignedContainer = rowHasContainer || Boolean(assignedContainerCode);
  const [useContainer, setUseContainer] = useState(rowHasContainer);
  const containerSelected = hasAssignedContainer || useContainer;
  const [boxCode, setBoxCode] = useState(row?.assigned_box?.code ?? "");
  const [evidenceId, setEvidenceId] = useState<number | null>(null);
  const [remark, setRemark] = useState("Issued from staff app.");
  const [rejects, setRejects] = useState<RejectState>({});
  const [scanned, setScanned] = useState<ScannedAsset[]>([]);
  const [showScanner, setShowScanner] = useState(false);
  const [validationError, setValidationError] = useState("");

  const requiredScans = (row?.items ?? []).filter((item) => item.requires_asset_qr).reduce((sum, item) => sum + item.accepted_quantity, 0);

  const qr = useHardwareQrVisit(`${makerspaceId}:${row?.id}:${open}`, () => open && !pending && canEdit());
  const cameraVisit = qr.cameraVisit;
  const closeScanner = () => { if (qr.canEdit() && qr.cameraCurrent(cameraVisit)) { qr.closeCamera(); setShowScanner(false); } };

  const handleScan = async (payload: string, camera?: number) => {
    const scan = qr.capture(camera);
    if (!scan) return;
    const clean = payload.trim();
    if (!clean || scanned.some((item) => item.payload === clean)) return;
    let label = "Scanned QR";
    try {
      const result = await staffRequest<{ target: { type: string; product?: string; asset_tag?: string } }>("/admin/qr/resolve", {
        method: "POST",
        body: JSON.stringify({ payload: clean }),
      });
      if (!qr.current(scan)) return;
      label = result.target.product || result.target.asset_tag || "Scanned QR";
    } catch (error) {
      if (!qr.current(scan)) return;
      // A tenant-origin 403 means the same as a 404: not a code of this site.
      label = isQrNotRecognised(error) ? QR_NOT_RECOGNISED : "Unrecognised QR";
    }
    if (!qr.current(scan)) return;
    setScanned((items) => (items.some((item) => item.payload === clean) ? items : [...items, { payload: clean, label }]));
  };

  const setBroken = (itemId: number, broken: number) => qr.canEdit() && setRejects((current) => ({
    ...current,
    [itemId]: { broken: Math.max(0, broken || 0), disposition: current[itemId]?.disposition ?? "needs_fix" },
  }));
  const setDisposition = (itemId: number, disposition: Disposition) => qr.canEdit() && setRejects((current) => ({
    ...current,
    [itemId]: { broken: current[itemId]?.broken ?? 0, disposition },
  }));

  // Live mirror of submitAssign's checks, so staff see what is still missing before they press Issue.
  const pickedCode = containerSelected ? (assignedContainerCode || boxCode).trim() : "";
  const overflowItem = (row?.items ?? []).find((item) => (rejects[item.id]?.broken ?? 0) > item.accepted_quantity);
  const keptScans = scanned.filter((item) => !item.reject);
  const countedKept = (row?.items ?? []).filter((item) => !item.requires_asset_qr).reduce((sum, item) => sum + item.accepted_quantity - (rejects[item.id]?.broken ?? 0), 0);
  // Units that leave the desk: counted units not rejected, plus every tracked unit not marked broken.
  const handingOver = Math.max(0, countedKept + requiredScans - (scanned.length - keptScans.length));
  const missing = [
    containerSelected && !pickedCode ? "scan or choose a container" : null,
    evidenceId === null ? "upload an issue photo" : null,
    overflowItem ? `reject no more than ${overflowItem.accepted_quantity} of ${overflowItem.product_name}` : null,
    scanned.length < requiredScans ? `scan ${requiredScans - scanned.length} more asset QR code${requiredScans - scanned.length === 1 ? "" : "s"}` : null,
    scanned.length > requiredScans ? `remove ${scanned.length - requiredScans} extra asset QR code${scanned.length - requiredScans === 1 ? "" : "s"}` : null,
    !overflowItem && scanned.length === requiredScans && countedKept + keptScans.length <= 0 ? "leave at least one unit to issue" : null,
  ].filter(Boolean);

  return (
    <Modal
      open={open}
      onClose={onClose}
      size="lg"
      title={row ? `Issue request #${row.id}` : "Issue request"}
      description="Check the items, scan each individually tracked unit, add a container if needed, then take the issue photo."
      footer={(
        <div className="grid gap-3">
          <p className="text-body-ui text-ink-muted" aria-live="polite">{missing.length ? `Before issuing: ${missing.join(", ")}.` : "Ready to issue."}</p>
          <FormFooter formId="assign-issue-form" pending={pending} submitLabel={`Issue ${handingOver} unit${handingOver === 1 ? "" : "s"}`} onCancel={onClose} />
        </div>
      )}
    >
      <form id="assign-issue-form" className="grid gap-5" onSubmit={(event) => submitForm(event, () => submitAssign())}>
        <IssueItems row={row} pending={pending} rejects={rejects} setBroken={setBroken} setDisposition={setDisposition} />
        {requiredScans > 0 ? <AssetScanList canEdit={qr.canEdit} scanned={scanned} requiredScans={requiredScans} pending={pending} onScan={() => { if (qr.canEdit()) { qr.openCamera(); setShowScanner(true); } }} onManual={(payload) => void handleScan(payload)} onRemove={(payload) => { if (qr.canEdit()) setScanned((items) => items.filter((item) => item.payload !== payload)); }} onReject={(payload, reject) => { if (qr.canEdit()) setScanned((items) => items.map((item) => (item.payload === payload ? { ...item, reject } : item))); }} /> : null}
        <CheckboxField label="Use a container" checked={containerSelected} disabled={pending || hasAssignedContainer} onCheckedChange={(checked) => { if (!qr.canEdit()) return; setUseContainer(checked === true); setValidationError(""); }} description={hasAssignedContainer ? "A container is already assigned to this request." : "Optional. Scan or choose a container to carry the items."} />
        {assignedContainerCode ? (
          <p className="text-caption text-ink-muted">Assigned container: <span className="font-mono text-ink">{assignedContainerCode}</span></p>
        ) : containerSelected ? (
          <>
            {row?.assigned_box_label ? <p className="text-caption text-ink-muted">Assigned container: <span className="font-semibold text-ink">{row.assigned_box_label}</span></p> : null}
            <BoxCodeField value={boxCode} canEdit={qr.canEdit} onChange={(code) => { if (!qr.canEdit()) return; setBoxCode(code); setValidationError(""); }} makerspaceId={makerspaceId} pending={pending} forRequestId={row?.id} />
          </>
        ) : null}
        <EvidenceUpload resourceContext={row?.id} makerspaceId={makerspaceId} evidenceType="issue" label="Issue photo" disabled={pending} onUploaded={(id) => { if (qr.canEdit()) setEvidenceId(id); }} />
        <Field label="Remark">
          <Textarea rows={3} value={remark} disabled={pending} onChange={(event) => { if (qr.canEdit()) setRemark(event.target.value); }} />
        </Field>
        {showScanner ? <QrScanner onScan={(payload) => handleScan(payload, cameraVisit)} onClose={closeScanner} /> : null}
        <ErrorText message={validationError || error} />
      </form>
    </Modal>
  );

  function submitAssign() {
    if (!qr.canEdit()) return;
    const selectedCode = containerSelected ? (assignedContainerCode || boxCode).trim() : "";
    if (containerSelected && !selectedCode) return setValidationError("Scan or choose a container before issuing.");
    if (evidenceId === null) return setValidationError("Upload an issue photo before issuing.");
    const overflow = (row?.items ?? []).find((item) => (rejects[item.id]?.broken ?? 0) > item.accepted_quantity);
    if (overflow) return setValidationError(`Can't reject more than ${overflow.accepted_quantity} of ${overflow.product_name}.`);
    if (scanned.length !== requiredScans) return setValidationError(`Scan exactly ${requiredScans} asset QR code(s) for the individually-tracked items (scanned ${scanned.length}).`);
    const issuedScans = scanned.filter((item) => !item.reject);
    const countedLeft = (row?.items ?? []).filter((item) => !item.requires_asset_qr).reduce((sum, item) => sum + item.accepted_quantity - (rejects[item.id]?.broken ?? 0), 0);
    if (countedLeft + issuedScans.length <= 0) return setValidationError("Every unit is marked broken, so nothing would be issued.");
    const rejectList: IssueReject[] = Object.entries(rejects).filter(([, value]) => value.broken > 0).map(([itemId, value]) => ({ item_id: Number(itemId), broken: value.broken, disposition: value.disposition }));
    // A broken individual unit is rejected by its own QR; the backend works out its line.
    scanned.forEach((item) => { if (item.reject) rejectList.push({ asset_qr_payload: item.payload, disposition: item.reject }); });
    setValidationError("");
    onSubmit({ boxCode: selectedCode, evidenceId, remark, rejects: rejectList, assetQrPayloads: issuedScans.map((item) => item.payload) });
  }
}

// A handheld (keyboard-wedge) scanner types the payload into a field: the fallback for a desk
// without a camera, as the container field and the direct-handout form already offer. It
// resolves exactly like a camera scan.
function AssetScanList({ scanned, requiredScans, pending, canEdit, onScan, onManual, onRemove, onReject }: { canEdit: () => boolean; scanned: ScannedAsset[]; requiredScans: number; pending: boolean; onScan: () => void; onManual: (payload: string) => void; onRemove: (payload: string) => void; onReject: (payload: string, reject: Disposition | undefined) => void }) {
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
        title={`Asset QR codes (${scanned.length}/${requiredScans})`}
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

function IssueItems({ row, pending, rejects, setBroken, setDisposition }: { row: FormModalProps<AssignIssueValues>["row"]; pending: boolean; rejects: RejectState; setBroken: (itemId: number, broken: number) => void; setDisposition: (itemId: number, disposition: Disposition) => void }) {
  return (
    <section className="grid gap-3">
      <SectionHeading as="h3" title="Items" description="Reject any broken units before they leave." />
      <ul className="grid gap-2">
        {row?.items.map((item) => (
          <li key={item.id} className="grid gap-3 rounded-lg border border-line px-4 py-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-label text-ink [overflow-wrap:anywhere]">{item.product_name} <span className="font-normal text-ink-muted">×{item.accepted_quantity}</span></p>
                <ShelfLine location={item.storage_location} />
              </div>
              {item.requires_asset_qr ? <Chip size="sm">Scan each unit</Chip> : null}
            </div>
            {item.requires_asset_qr ? (
              <p className="text-caption text-ink-muted">Individually tracked — issued by the asset QR scans below, where a broken unit can be marked.</p>
            ) : (
              <div className="grid gap-3 sm:grid-cols-[8rem_minmax(0,1fr)] sm:items-start">
                <Field label="Reject as broken">
                  <Input type="number" inputMode="numeric" min="0" max={item.accepted_quantity} value={rejects[item.id]?.broken ?? 0} disabled={pending} onChange={(event) => setBroken(item.id, Number(event.target.value))} />
                </Field>
                {(rejects[item.id]?.broken ?? 0) > 0 ? (
                  <Field label="Send broken units to">
                    <Dropdown value={rejects[item.id]?.disposition ?? "needs_fix"} disabled={pending} onChange={(event) => setDisposition(item.id, event.target.value as Disposition)}>
                      <option value="needs_fix">Fix shelf</option>
                      <option value="remove">Remove from inventory</option>
                    </Dropdown>
                  </Field>
                ) : null}
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
