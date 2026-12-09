import { useState } from "react";

import { CheckboxField, Chip, Dropdown, ErrorText, Field, Input, Modal, SectionHeading, Textarea } from "../../../components/ui";
import QrScanner from "../../../components/ui/QrScanner";
import { staffRequest } from "../../../lib/api";
import { isQrNotRecognised, QR_NOT_RECOGNISED } from "../evidenceUi";
import { useHardwareQrVisit } from "../useHardwareQrVisit";
import { IssueQuantityField, ShortReasonField, issueQuantity, validIssueQuantity, SHORT_REASON_LIMIT } from "../handover/IssueQuantityFields";
import { AssetScanList, type Disposition, type ScannedAsset } from "./QueuesIssueAssetScans";
import { EvidenceUpload } from "./EvidenceUpload";
import { BoxCodeField, FormFooter, ShelfLine, submitForm } from "./QueuesModalShared";
import type { BoxCapture, AssignIssueValues, FormModalProps, IssueReject } from "./QueuesModalTypes";

type RejectState = Record<number, { broken: number; disposition: Disposition }>;

export function AssignIssueModal({ row, open, pending, error, onClose, onSubmit, makerspaceId, assignedContainerCode = "", needsContainerLabel, canAssignBox = true, canEdit = () => !pending }: FormModalProps<AssignIssueValues> & { makerspaceId: number; assignedContainerCode?: string; needsContainerLabel?: boolean; canAssignBox?: boolean; canEdit?: () => boolean }) {
  const rowHasContainer = row?.assigned_box_id != null || (row?.assigned_box_id === undefined && Boolean(row?.assigned_box_label || row?.assigned_box));
  const hasAssignedContainer = rowHasContainer || Boolean(assignedContainerCode);
  const [useContainer, setUseContainer] = useState(rowHasContainer);
  const savedCapture = row?.assignment_capture_source;
  const hasScannedAssignment = rowHasContainer && row?.assignment_revision != null && savedCapture !== "list";
  const needsAssignment = rowHasContainer && row?.assignment_revision === null && !assignedContainerCode;
  const chooseContainer = canAssignBox && useContainer && !hasScannedAssignment && !assignedContainerCode;
  const [boxCapture, setBoxCapture] = useState<BoxCapture>();
  const [boxCode, setBoxCode] = useState("");
  const [label, setLabel] = useState<{ code: string; capture?: BoxCapture }>({ code: "" });
  const [evidenceId, setEvidenceId] = useState<number | null>(null);
  const [remark, setRemark] = useState("Issued from staff app.");
  const [quantities, setQuantities] = useState<Record<number, string>>({});
  const [shortReason, setShortReason] = useState("");
  const [rejects, setRejects] = useState<RejectState>({});
  const [scanned, setScanned] = useState<ScannedAsset[]>([]);
  const [showScanner, setShowScanner] = useState(false);
  const [validationError, setValidationError] = useState("");
  const requiresLabel = needsContainerLabel ?? row?.assignment_capture_source === "list";
  const canIssueShort = row?.assignment_revision !== undefined;

  const items = row?.items ?? [];
  const trackedItems = items.filter((item) => item.requires_asset_qr && item.accepted_quantity > 0);
  const keptScans = scanned.filter((scan) => !scan.reject);
  const lines = items.map((item) => {
    const broken = item.requires_asset_qr
      ? scanned.filter((scan) => scan.reject && scan.itemId === item.id).length
      : rejects[item.id]?.broken ?? 0;
    const max = Math.max(0, item.accepted_quantity - broken);
    const quantity = canIssueShort ? issueQuantity(quantities[item.id], max) : max;
    return { item, max, quantity, valid: Number.isInteger(broken) && broken <= item.accepted_quantity && validIssueQuantity(quantity, max) };
  });
  // Only sound units selected for handover contribute to the issue count.
  const handingOver = lines.reduce((sum, line) => sum + (line.valid ? line.quantity : 0), 0);
  const requiredScans = lines.reduce((sum, line) => sum + (line.item.requires_asset_qr && line.valid ? line.quantity : 0), 0);
  const needsReason = lines.some((line) => line.valid && line.quantity < line.max);
  const wrongLineScans = lines.some(({ item, quantity, valid }) =>
    valid && item.requires_asset_qr && keptScans.filter((scan) => scan.itemId === item.id).length > quantity);
  const unmappedBrokenScan = scanned.some((scan) => scan.reject && scan.itemId === undefined);
  const invalidLine = lines.find((line) => !line.valid);
  const reason = needsReason ? shortReason.trim() : "";

  const qr = useHardwareQrVisit(`${makerspaceId}:${row?.id}:${open}`, () => open && !pending && canEdit());
  const cameraVisit = qr.cameraVisit;
  const closeScanner = () => { if (qr.canEdit() && qr.cameraCurrent(cameraVisit)) { qr.closeCamera(); setShowScanner(false); } };

  const handleScan = async (payload: string, camera?: number) => {
    const scan = qr.capture(camera);
    if (!scan) return;
    const clean = payload.trim();
    if (!clean || scanned.some((item) => item.payload === clean)) return;
    let label = "Scanned QR";
    let itemId: number | undefined;
    try {
      const result = await staffRequest<{ target: { type: string; product_id?: number; product?: string; asset_tag?: string } }>("/admin/qr/resolve", {
        method: "POST",
        body: JSON.stringify({ payload: clean, issue_request_id: row?.id }),
      });
      if (!qr.current(scan)) return;
      const target = result.target;
      if (target.type !== "asset") {
        setValidationError("Scan the QR label on an individually tracked unit.");
        return;
      }
      label = target.asset_tag || target.product || "Scanned QR";
      const matches = trackedItems.filter((item) => target.product_id != null
        ? item.product_id === target.product_id
        : !target.product || item.product_name === target.product);
      if (matches.length === 1) itemId = matches[0].id;
      if (target.product_id != null && itemId === undefined) {
        setValidationError("That asset does not belong to an approved item on this request.");
        return;
      }
    } catch (error) {
      if (!qr.current(scan)) return;
      // A tenant-origin 403 means the same as a 404: not a code of this site.
      setValidationError(isQrNotRecognised(error) ? QR_NOT_RECOGNISED : "Couldn't check the asset label. Scan it again.");
      return;
    }
    if (!qr.current(scan)) return;
    setValidationError("");
    setScanned((items) => (items.some((item) => item.payload === clean) ? items : [...items, { payload: clean, label, itemId, needsItemChoice: itemId === undefined }]));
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
  const pickedCode = requiresLabel ? label.code.trim() : chooseContainer ? boxCode.trim() : "";
  const missing = [
    needsAssignment && !canAssignBox ? "ask staff with container assignment access to confirm the assigned container" : null,
    (chooseContainer || requiresLabel) && !pickedCode ? (requiresLabel ? "confirm the physical container label" : "scan or choose a container") : null,
    evidenceId === null ? "upload an issue photo" : null,
    invalidLine ? `enter valid quantities for ${invalidLine.item.product_name}` : null,
    handingOver <= 0 ? "leave at least one unit to issue" : null,
    keptScans.length < requiredScans ? `scan ${requiredScans - keptScans.length} more asset QR code${requiredScans - keptScans.length === 1 ? "" : "s"}` : null,
    keptScans.length > requiredScans ? `remove ${keptScans.length - requiredScans} extra asset QR code${keptScans.length - requiredScans === 1 ? "" : "s"}` : null,
    unmappedBrokenScan ? "choose a request item for each broken asset" : null,
    wrongLineScans ? "match the asset scans to the items being handed over" : null,
    needsReason && (!reason || reason.length > SHORT_REASON_LIMIT) ? "enter a reason for giving fewer" : null,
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
        <IssueItems lines={lines} pending={pending} rejects={rejects} setBroken={setBroken} setDisposition={setDisposition}
          quantities={quantities} onQuantity={canIssueShort ? (id, value) => { if (qr.canEdit()) setQuantities((current) => ({ ...current, [id]: value })); } : undefined} />
        {needsReason ? <ShortReasonField value={shortReason} disabled={pending} onChange={(value) => { if (qr.canEdit()) setShortReason(value); }} /> : null}
        {trackedItems.length || scanned.length ? (
          <AssetScanList canEdit={qr.canEdit} scanned={scanned} trackedItems={trackedItems} requiredScans={requiredScans} pending={pending}
            onScan={() => { if (qr.canEdit()) { qr.openCamera(); setShowScanner(true); } }}
            onManual={(payload) => void handleScan(payload)}
            onRemove={(payload) => { if (qr.canEdit()) setScanned((items) => items.filter((item) => item.payload !== payload)); }}
            onReject={(payload, reject) => { if (qr.canEdit()) setScanned((items) => items.map((item) => (item.payload === payload ? { ...item, reject } : item))); }}
            onAssignItem={(payload, itemId) => { if (qr.canEdit()) setScanned((items) => items.map((item) => (item.payload === payload ? { ...item, itemId } : item))); }} />
        ) : null}
        {canAssignBox ? <CheckboxField label="Use a container" checked={hasAssignedContainer || useContainer} disabled={pending || hasAssignedContainer} onCheckedChange={(checked) => { if (!qr.canEdit()) return; setUseContainer(checked === true); setValidationError(""); }} description={hasAssignedContainer ? "A container is already assigned to this request." : "Optional. Scan or choose a container to carry the items."} /> : null}
        {requiresLabel ? (
          <>
            <p className="text-caption text-ink-muted">Confirm the physical label on {assignedContainerCode || row?.assigned_box_label || "the assigned container"}.</p>
            <BoxCodeField value={label.code} canEdit={qr.canEdit} physicalOnly
              onChange={(code, capture) => { setLabel({ code, capture }); setValidationError(""); }}
              makerspaceId={makerspaceId} pending={pending} />
          </>
        ) : assignedContainerCode || hasScannedAssignment || (hasAssignedContainer && !canAssignBox) ? (
          <p className="text-caption text-ink-muted">Assigned container: <span className="font-mono text-ink">{assignedContainerCode || row?.assigned_box_label || row?.assigned_box?.label}</span></p>
        ) : chooseContainer ? (
          <>
            {row?.assigned_box_label ? <p className="text-caption text-ink-muted">Assigned container: <span className="font-semibold text-ink">{row.assigned_box_label}</span></p> : null}
            <BoxCodeField value={boxCode} canEdit={qr.canEdit} onChange={(code, capture) => { if (!qr.canEdit()) return; setBoxCode(code); setBoxCapture(capture); setValidationError(""); }} makerspaceId={makerspaceId} pending={pending} forRequestId={row?.id} />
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
    const selectedCode = requiresLabel ? label.code.trim() : chooseContainer ? boxCode.trim() : "";
    const capture = requiresLabel ? label.capture : boxCapture;
    if (needsAssignment && !canAssignBox) return setValidationError("Ask staff with container assignment access to scan or enter the assigned label before issuing.");
    if (requiresLabel && !selectedCode) return setValidationError("Scan or enter the physical container label before issuing.");
    if (chooseContainer && !selectedCode) return setValidationError("Scan or choose a container before issuing.");
    if (evidenceId === null) return setValidationError("Upload an issue photo before issuing.");
    if (unmappedBrokenScan) return setValidationError("Choose a request item for each broken asset.");
    if (invalidLine) return setValidationError(`Enter valid quantities for ${invalidLine.item.product_name}.`);
    if (handingOver <= 0) return setValidationError("Hand over at least one unit.");
    if (keptScans.length !== requiredScans) return setValidationError(`Scan exactly ${requiredScans} asset QR code(s) for the individually-tracked items (scanned ${keptScans.length}).`);
    if (wrongLineScans) return setValidationError("Match the asset scans to the items being handed over.");
    if (needsReason && (!reason || reason.length > SHORT_REASON_LIMIT)) return setValidationError("Enter a reason for giving fewer.");
    const rejectList: IssueReject[] = Object.entries(rejects).filter(([, value]) => value.broken > 0).map(([itemId, value]) => ({ item_id: Number(itemId), broken: value.broken, disposition: value.disposition }));
    // A broken individual unit is rejected by its own QR; the backend works out its line.
    scanned.forEach((item) => { if (item.reject) rejectList.push({ asset_qr_payload: item.payload, disposition: item.reject }); });
    setValidationError("");
    onSubmit({
      boxCode: selectedCode, ...(selectedCode && capture ? { boxCapture: capture } : {}), evidenceId, remark, rejects: rejectList,
      assetQrPayloads: keptScans.map((scan) => scan.payload),
      issueQuantities: Object.fromEntries(lines.map(({ item, quantity }) => [item.id, quantity])),
      shortReason: reason,
    });
  }
}

function IssueItems({ lines, pending, rejects, setBroken, setDisposition, quantities, onQuantity }: {
  lines: { item: NonNullable<FormModalProps<AssignIssueValues>["row"]>["items"][number]; max: number }[];
  pending: boolean; rejects: RejectState; setBroken: (itemId: number, broken: number) => void;
  setDisposition: (itemId: number, disposition: Disposition) => void;
  quantities: Record<number, string>; onQuantity?: (id: number, value: string) => void;
}) {
  return (
    <section className="grid gap-3">
      <SectionHeading as="h3" title="Items" description="Reject any broken units before they leave." />
      <ul className="grid gap-2">
        {lines.map(({ item, max }) => (
          <li key={item.id} className="grid gap-3 rounded-lg border border-line px-4 py-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-label text-ink [overflow-wrap:anywhere]">{item.product_name} <span className="font-normal text-ink-muted">×{item.accepted_quantity}</span></p>
                <ShelfLine location={item.storage_location} />
              </div>
              {item.requires_asset_qr ? <Chip size="sm">Scan each unit</Chip> : null}
            </div>
            {onQuantity ? <IssueQuantityField name={item.product_name} max={max} value={quantities[item.id]} disabled={pending} onChange={(value) => onQuantity(item.id, value)} /> : null}
            {item.requires_asset_qr ? (
              <p className="text-caption text-ink-muted">Scan one asset QR for each unit being handed over. Scan broken units to record their disposition.</p>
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
