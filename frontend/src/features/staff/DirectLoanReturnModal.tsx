import { useEffect, useState } from "react";
import type React from "react";
import { ScanLine } from "lucide-react";

import { Button, CheckboxField, Dropdown, ErrorText, Field, Input, Modal, Textarea } from "../../components/ui";
import QrScanner from "../../components/ui/QrScanner";
import { useHardwareQrVisit } from "./useHardwareQrVisit";
import { EvidenceUpload } from "./panels/EvidenceUpload";
import type { DirectLoan } from "./DirectLoanList";
import { DirectLoanReturnOutcomes, type AssetOutcome, type AssetState, type QtyState, type ReturnItem } from "./DirectLoanReturnOutcomes";

type QuantityResolution = { item_id: number; returned: number; damaged: number; missing: number };
type AssetResolution = QuantityResolution & { assets: { asset_id: number; outcome: AssetOutcome }[] };
export type DirectLoanResolution = QuantityResolution | AssetResolution;

type DirectLoanReturnModalProps = {
  loan: (DirectLoan & { partial_return_supported?: boolean; matching_return_scan_required?: boolean }) | null;
  makerspaceId: number;
  evidenceId: number | null;
  notes: string;
  qrPayload: string;
  pending: boolean;
  canEdit?: () => boolean;
  error: string;
  onEvidenceUploaded: (evidenceId: number | null) => void;
  onNotesChange: (notes: string) => void;
  onQrPayloadChange: (payload: string) => void;
  onCancel: () => void;
  onSubmit: (resolutions: DirectLoanResolution[], partial?: true) => void;
};

export function DirectLoanReturnModal({
  loan,
  makerspaceId,
  evidenceId,
  notes,
  qrPayload,
  pending,
  canEdit = () => !pending,
  error,
  onEvidenceUploaded,
  onNotesChange,
  onQrPayloadChange,
  onCancel,
  onSubmit,
}: DirectLoanReturnModalProps) {
  const [showScanner, setShowScanner] = useState(false);
  const [partial, setPartial] = useState(false);
  const [includedAssets, setIncludedAssets] = useState<Record<number, boolean>>({});
  const [qtyState, setQtyState] = useState<QtyState>({});
  const [assetState, setAssetState] = useState<AssetState>({});
  const qr = useHardwareQrVisit(`${makerspaceId}:${loan?.id}`, () => Boolean(loan) && !pending && canEdit());
  const cameraVisit = qr.cameraVisit;
  const closeScanner = () => {
    if (qr.canEdit() && qr.cameraCurrent(cameraVisit)) { qr.closeCamera(); setShowScanner(false); }
  };
  const returnItems: ReturnItem[] = loan?.return_items ?? [];
  // Lines whose every unit was already settled (moved out of "issued" by staff) are shown
  // for the record but resolve nothing.
  const openItems = returnItems.filter((item) => item.remaining_quantity > 0);

  useEffect(() => {
    // A scanner left open when the dialog closed must not pop up over the next return.
    setShowScanner(false);
    setPartial(false);
    setIncludedAssets({});
    if (!loan) return;
    const items = loan.return_items ?? [];
    // Default a clean return: quantity items pre-fill returned = remaining; individual
    // items default every still-issued asset to "returned". Staff reclassify as needed.
    setQtyState(
      Object.fromEntries(
        items
          .filter((item) => item.tracking_mode !== "individual")
          .map((item) => [item.item_id, { returned: item.remaining_quantity, damaged: 0, missing: 0 }]),
      ),
    );
    setAssetState(
      Object.fromEntries(
        items
          .filter((item) => item.tracking_mode === "individual")
          .map((item) => [item.item_id, Object.fromEntries(item.assets.map((asset) => [asset.asset_id, "returned" as AssetOutcome]))]),
      ),
    );
  }, [loan?.id]);

  const canReturnPartially = Boolean(loan?.partial_return_supported && openItems.reduce((total, item) => total + item.remaining_quantity, 0) > 1);
  const isPartial = canReturnPartially && partial;
  const scanRequired = Boolean(isPartial
    ? loan?.matching_return_scan_required ?? loan?.return_scan_required
    : loan?.return_scan_required);
  const buildResolutions = (): DirectLoanResolution[] =>
    openItems.map((item) => {
      if (item.tracking_mode === "individual") {
        const outcomes = assetState[item.item_id] ?? {};
        const assets = item.assets.filter((asset) => !isPartial || includedAssets[asset.asset_id]).map((asset) => ({ asset_id: asset.asset_id, outcome: outcomes[asset.asset_id] ?? ("returned" as AssetOutcome) }));
        return {
          item_id: item.item_id,
          returned: assets.filter((a) => a.outcome === "returned").length,
          damaged: assets.filter((a) => a.outcome === "damaged").length,
          missing: assets.filter((a) => a.outcome === "missing").length,
          assets,
        };
      }
      const buckets = qtyState[item.item_id] ?? { returned: item.remaining_quantity, damaged: 0, missing: 0 };
      return { item_id: item.item_id, ...buckets };
    });

  const resolutions = buildResolutions();
  const totals = resolutions.map(({ returned, damaged, missing }) => returned + damaged + missing);
  const fullyResolved = openItems.every((item, index) => totals[index] === item.remaining_quantity);
  const validCounts = resolutions.every(({ returned, damaged, missing }, index) =>
    [returned, damaged, missing].every((count) => Number.isInteger(count) && count >= 0)
      && totals[index] <= openItems[index].remaining_quantity,
  );
  const validReturn = isPartial ? validCounts && !fullyResolved && totals.some((total) => total > 0) : validCounts && fullyResolved;
  const canSubmit = evidenceId !== null && notes.trim().length > 0 && (!scanRequired || qrPayload.trim().length > 0) && validReturn && !pending;
  const missing = [
    evidenceId === null ? "a return photo" : null,
    !notes.trim() ? "a return remark" : null,
    scanRequired && !qrPayload.trim() ? "the return QR scan" : null,
  ].filter(Boolean);

  const updateQty = (itemId: number, key: "returned" | "damaged" | "missing", value: string) => {
    if (!qr.canEdit()) return;
    setQtyState((current) => ({
      ...current,
      [itemId]: { ...(current[itemId] ?? { returned: 0, damaged: 0, missing: 0 }), [key]: Number(value) || 0 },
    }));
  };
  const updateAsset = (itemId: number, assetId: number, outcome: AssetOutcome) => {
    if (!qr.canEdit()) return;
    setAssetState((current) => ({ ...current, [itemId]: { ...(current[itemId] ?? {}), [assetId]: outcome } }));
  };

  return (
    <Modal
      open={Boolean(loan)}
      onClose={() => {
        if (qr.canEdit()) onCancel();
      }}
      title={loan ? `Return ${loan.target_label}` : "Return direct handout"}
      description="Add a photo and condition notes, and scan a matching return QR when required."
      size="lg"
      footer={
        <div className="flex flex-col-reverse gap-2.5 sm:flex-row sm:items-center sm:justify-end">
          {missing.length ? <p className="text-caption text-ink-muted sm:mr-auto">Still needed: {missing.join(", ")}.</p> : null}
          <Button disabled={pending} onClick={() => { if (qr.canEdit()) onCancel(); }}>Cancel</Button>
          <Button variant="primary" type="submit" form="direct-loan-return-form" disabled={!canSubmit} loading={pending} loadingLabel="Returning…">
            Record return
          </Button>
        </div>
      }
    >
      <form
        id="direct-loan-return-form"
        className="grid gap-5"
        onSubmit={(event: React.FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          if (!canSubmit || !qr.canEdit()) return;
          if (isPartial) onSubmit(resolutions.filter((_resolution, index) => totals[index] > 0), true);
          else onSubmit(resolutions);
        }}
      >
        {canReturnPartially ? (
          <CheckboxField label="Record a partial return" checked={isPartial} disabled={pending} onCheckedChange={(checked) => {
            if (!qr.canEdit()) return;
            setPartial(checked === true);
            setQtyState(Object.fromEntries(openItems.filter((item) => item.tracking_mode !== "individual").map((item) => [
              item.item_id, { returned: checked === true ? 0 : item.remaining_quantity, damaged: 0, missing: 0 },
            ])));
            setIncludedAssets({});
          }} />
        ) : null}
        {!isPartial || scanRequired ? <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
          <Field label="Return QR scan" optional={!scanRequired} className="min-w-0 flex-1">
            <Input className="font-mono text-sm" value={qrPayload} disabled={pending} onChange={(event) => { if (qr.canEdit()) { qr.closeCamera(); setShowScanner(false); onQrPayloadChange(event.target.value); } }} />
          </Field>
          <Button startIcon={<ScanLine />} disabled={pending} onClick={() => { if (qr.canEdit()) { qr.openCamera(); setShowScanner(true); } }}>Scan QR</Button>
        </div> : null}
        {isPartial ? (
          <fieldset className="grid gap-3">
            <legend className="mb-2 text-label text-ink">Return outcomes</legend>
            <p className="text-caption text-ink-muted">Units you leave out stay on the loan.</p>
            {openItems.map((item) => (
              <div className="grid gap-2 rounded-lg border border-line p-3" key={item.item_id}>
                <p className="text-label text-ink">{item.product_name} · {item.remaining_quantity} out</p>
                {item.tracking_mode === "individual" ? item.assets.map((asset) => (
                  <Field key={asset.asset_id} label={asset.asset_tag}>
                    <Dropdown disabled={pending} value={includedAssets[asset.asset_id] ? assetState[item.item_id]?.[asset.asset_id] ?? "returned" : ""} onChange={(event) => {
                      if (!qr.canEdit()) return;
                      const value = event.target.value;
                      setIncludedAssets((current) => ({ ...current, [asset.asset_id]: Boolean(value) }));
                      if (value) updateAsset(item.item_id, asset.asset_id, value as AssetOutcome);
                    }}>
                      <option value="">Keep on loan</option>
                      <option value="returned">Returned</option>
                      <option value="damaged">Damaged</option>
                      <option value="missing">Missing</option>
                    </Dropdown>
                  </Field>
                )) : (
                  <div className="grid gap-2 sm:grid-cols-3">
                    {(["returned", "damaged", "missing"] as const).map((outcome) => (
                      <Field key={outcome} label={outcome[0].toUpperCase() + outcome.slice(1)}>
                        <Input type="number" min="0" max={item.remaining_quantity} disabled={pending}
                          value={qtyState[item.item_id]?.[outcome] ?? 0}
                          onChange={(event) => updateQty(item.item_id, outcome, event.target.value)} />
                      </Field>
                    ))}
                  </div>
                )}
              </div>
            ))}
            {!validReturn ? <p className="text-caption text-warning-fg">Resolve at least one unit and leave at least one on loan. Use a full return to resolve all units.</p> : null}
          </fieldset>
        ) : <DirectLoanReturnOutcomes
          items={returnItems}
          qtyState={qtyState}
          assetState={assetState}
          disabled={pending}
          fullyResolved={fullyResolved}
          onQtyChange={updateQty}
          onAssetChange={updateAsset}
        />}
        <EvidenceUpload resourceContext={loan?.id} makerspaceId={makerspaceId} evidenceType="return" label="Return photo" disabled={pending} onUploaded={(id) => { if (qr.canEdit()) onEvidenceUploaded(id); }} />
        <Field label="Return remark" helperText="What came back, and in what condition.">
          <Textarea value={notes} disabled={pending} onChange={(event) => { if (qr.canEdit()) onNotesChange(event.target.value); }} />
        </Field>
        <ErrorText message={error} />
        {showScanner ? (
          <QrScanner
            onScan={(payload) => {
              const scan = qr.captureSingleCamera(cameraVisit);
              if (!qr.current(scan)) return;
              qr.closeCamera();
              onQrPayloadChange(payload.trim());
              setShowScanner(false);
            }}
            onClose={closeScanner}
          />
        ) : null}
      </form>
    </Modal>
  );
}
