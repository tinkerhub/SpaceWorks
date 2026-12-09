import { useState, type Dispatch, type SetStateAction } from "react";
import { Plus, QrCode, ScanLine, Trash2, X } from "lucide-react";

import { Button, Dropdown, ErrorText, Field, IconButton, Input, SectionHeading, Textarea } from "../../components/ui";
import QrScanner from "../../components/ui/QrScanner";
import { MAX_HARDWARE_QR_BATCH } from "../../lib/hardwareQrBatch";
import { staffRequest } from "../../lib/api";
import {
  labelForTarget,
  type ContainerOption,
  type LineDraft,
  type ProductOption,
  type QrResolveResponse,
  type ScannedPayload,
} from "./DirectLoanTypes";
import { useHardwareQrVisit } from "./useHardwareQrVisit";
import { isQrNotRecognised, qrResolveErrorText } from "./evidenceUi";

type DirectLoanItemsProps = {
  disabled?: boolean;
  canEdit?: () => boolean;
  products: ProductOption[];
  productsLoading: boolean;
  /** `null` when the `containers` module is off: no container picker at all. */
  containers: ContainerOption[] | null;
  containersLoading: boolean;
  containerId: string;
  onContainerChange: (containerId: string) => void;
  lines: LineDraft[];
  lineErrors?: Record<number, string>;
  setLines: Dispatch<SetStateAction<LineDraft[]>>;
  scanned: ScannedPayload[];
  setScanned: Dispatch<SetStateAction<ScannedPayload[]>>;
  qrPayloads: string;
  onQrPayloadsChange: (value: string) => void;
};

/**
 * What goes out: counted items, scanned unit/item QR codes, and an optional container.
 * The parent remounts this (key) after each issue, which also clears scanner state.
 */
export function DirectLoanItems(props: DirectLoanItemsProps) {
  const { disabled = false, canEdit = () => !disabled, products, productsLoading, containers, containersLoading, containerId, onContainerChange, lines, lineErrors = {}, setLines, scanned, setScanned, qrPayloads, onQrPayloadsChange } = props;
  const [scanner, setScanner] = useState<"items" | "container" | null>(null);
  const [containerScanError, setContainerScanError] = useState("");
  const [itemScanError, setItemScanError] = useState("");
  const qr = useHardwareQrVisit("direct-loan-items", () => !disabled && canEdit());
  const cameraVisit = qr.cameraVisit;
  const closeScanner = () => {
    if (!qr.canEdit() || !qr.cameraCurrent(cameraVisit)) return;
    qr.closeCamera(); setScanner(null);
  };
  const openScanner = (kind: "items" | "container") => {
    if (!qr.canEdit()) return;
    qr.openCamera(); setScanner(kind);
  };
  const pastedCodes = qrPayloads.split("\n").map((value) => value.trim()).filter(Boolean);
  const atQrLimit = new Set([...scanned.map((item) => item.payload), ...pastedCodes]).size >= MAX_HARDWARE_QR_BATCH;
  const productById = new Map(products.map((product) => [product.id, product]));

  const addLine = () => qr.canEdit() && setLines((rows) => [...rows, { key: Math.max(0, ...rows.map((row) => row.key)) + 1, productId: "", quantity: "1" }]);
  const updateLine = (key: number, patch: Partial<LineDraft>) =>
    qr.canEdit() && setLines((rows) => rows.map((line) => (line.key === key ? { ...line, ...patch } : line)));
  const removeLine = (key: number) => qr.canEdit() && setLines((rows) => rows.filter((line) => line.key !== key));

  const handleScan = async (payload: string, camera?: number) => {
    const scan = qr.capture(camera);
    if (!scan) return;
    const cleanPayload = payload.trim();
    if (!cleanPayload || atQrLimit || scanned.some((item) => item.payload === cleanPayload)) return;
    let label = cleanPayload;
    try {
      const result = await staffRequest<QrResolveResponse>("/admin/qr/resolve", { method: "POST", body: JSON.stringify({ payload: cleanPayload }) });
      if (!qr.current(scan)) return;
      label = labelForTarget(result.target, cleanPayload);
    } catch (error) {
      if (!qr.current(scan)) return;
      // 403 and 404 both mean "not a code of this site" (see isQrNotRecognised): say so
      // and leave it out. Any other failure keeps the code as typed for the server to judge.
      if (isQrNotRecognised(error)) {
        setItemScanError(qrResolveErrorText(error));
        return;
      }
      label = cleanPayload;
    }
    if (!qr.current(scan)) return;
    setItemScanError("");
    setScanned((items) => (new Set([...items.map((item) => item.payload), ...pastedCodes, cleanPayload]).size > MAX_HARDWARE_QR_BATCH || items.some((item) => item.payload === cleanPayload) ? items : [...items, { payload: cleanPayload, label }]));
  };

  const handleContainerScan = async (payload: string, camera: number) => {
    const scan = qr.captureSingleCamera(camera);
    if (!scan) return;
    try {
      const result = await staffRequest<QrResolveResponse>("/admin/qr/resolve", { method: "POST", body: JSON.stringify({ payload }) });
      if (!qr.current(scan)) return;
      const target = result.target;
      if (target.type !== "box") {
        setContainerScanError("That QR code isn't a container. Scan the label on the container.");
        return;
      }
      if (!containers?.some((container) => container.id === target.id)) {
        setContainerScanError("That container isn't available for handout (inactive or not found).");
        return;
      }
      onContainerChange(String(target.id));
      setContainerScanError("");
    } catch (error) {
      if (!qr.current(scan)) return;
      setContainerScanError(qrResolveErrorText(error, "Couldn't read that QR code. Try again or pick the container from the list."));
    } finally {
      if (qr.current(scan)) { qr.closeCamera(); setScanner(null); }
    }
  };

  return (
    <div className="grid gap-6">
      <div className="grid gap-3">
        <SectionHeading as="h3" title="Items" action={<Button size="sm" startIcon={<Plus />} disabled={disabled} onClick={addLine}>Add item</Button>} />
        {lines.length === 0 ? <p className="text-body-ui text-ink-muted">No counted items. Add one, or scan QR codes below.</p> : null}
        {lines.map((line) => {
          const product = productById.get(Number(line.productId));
          const individual = product?.tracking_mode === "individual";
          return (
            <div key={line.key} className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_120px_auto] sm:items-start">
              <Dropdown aria-label="Product" value={line.productId} disabled={disabled || productsLoading} onChange={(event) => updateLine(line.key, { productId: event.target.value })}>
                <option value="">Inventory item</option>
                {products.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.name} · {option.available_quantity} available{option.storage_location ? ` · Shelf ${option.storage_location}` : ""}
                  </option>
                ))}
              </Dropdown>
              <Input aria-label="Quantity" aria-invalid={Boolean(lineErrors[line.key]) || undefined} min={1} max={product?.available_quantity} inputMode="numeric" type="number" value={line.quantity} disabled={disabled || individual} onChange={(event) => updateLine(line.key, { quantity: event.target.value })} />
              <IconButton label="Remove item" variant="quiet" disabled={disabled} onClick={() => removeLine(line.key)}>
                <Trash2 />
              </IconButton>
              {lineErrors[line.key] ? <div className="sm:col-span-3"><ErrorText message={lineErrors[line.key]} /></div> : null}
              {product ? (
                <p className="text-caption text-ink-muted sm:col-span-3">
                  {individual ? "Tracked per unit. Scan each unit's QR code below instead of entering a quantity." : "Counted by quantity."}
                </p>
              ) : null}
            </div>
          );
        })}
      </div>

      <div className="grid gap-3">
        <SectionHeading as="h3" title="QR codes" action={<Button size="sm" startIcon={<QrCode />} disabled={disabled || atQrLimit} onClick={() => { if (qr.canEdit()) { setItemScanError(""); openScanner("items"); } }}>Scan QR</Button>} />
        <ErrorText message={itemScanError} />
        {scanned.length ? (
          <ul className="flex flex-wrap gap-2" aria-label="Scanned QR codes">
            {scanned.map((item) => (
              <li key={item.payload} className="inline-flex min-w-0 max-w-full items-center gap-1 rounded-full bg-fill py-0.5 pl-3 pr-0.5 text-sm font-semibold text-ink-secondary">
                <span className="min-w-0 [overflow-wrap:anywhere]">{item.label}</span>
                <IconButton label={`Remove ${item.label}`} variant="quiet" size="sm" disabled={disabled} onClick={() => { if (qr.canEdit()) setScanned((items) => items.filter((entry) => entry.payload !== item.payload)); }}>
                  <X />
                </IconButton>
              </li>
            ))}
          </ul>
        ) : null}
        <Field label="QR payloads" optional helperText={`Paste one code per line. Use up to ${MAX_HARDWARE_QR_BATCH} scanned and pasted codes per handout.`}>
          <Textarea className="font-mono text-sm" rows={3} placeholder="One QR payload per line" value={qrPayloads} disabled={disabled} onChange={(event) => { if (qr.canEdit()) onQrPayloadsChange(event.target.value); }} />
        </Field>
      </div>

      {containers ? <div className="grid gap-2">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
          <Field label="Container" optional className="min-w-0 flex-1">
            <Dropdown id="direct-loan-container" value={containerId} disabled={disabled || containersLoading} onChange={(event) => { if (qr.canEdit()) { qr.closeCamera(); setScanner(null); onContainerChange(event.target.value); } }}>
              <option value="">No container</option>
              {containers.map((container) => (
                <option key={container.id} value={container.id}>{container.label}</option>
              ))}
            </Dropdown>
          </Field>
          <Button startIcon={<ScanLine />} disabled={disabled} onClick={() => { if (qr.canEdit()) { setContainerScanError(""); openScanner("container"); } }}>
            Scan container
          </Button>
        </div>
        <ErrorText message={containerScanError} />
      </div> : null}

      {scanner === "items" ? <QrScanner onScan={(payload) => handleScan(payload, cameraVisit)} onClose={closeScanner} /> : null}
      {scanner === "container" ? <QrScanner onScan={(payload) => handleContainerScan(payload, cameraVisit)} onClose={closeScanner} /> : null}
    </div>
  );
}
