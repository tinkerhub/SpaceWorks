import type React from "react";
import { createContext, useContext, useEffect, useState } from "react";
import { QrCode } from "lucide-react";

import QrScanner from "../../../components/ui/QrScanner";
import { Button, Chip, Dropdown, Field, Input } from "../../../components/ui";
import { staffRequest } from "../../../lib/api";
import { useAuthActionOwner } from "../../auth/useAuthActionOwner";
import { useHardwareQrVisit } from "../useHardwareQrVisit";
import { qrResolveErrorText } from "../evidenceUi";

// Existing return forms inherit the queue action fence without changing their DTO or controls.
export const QueueFormEditContext = createContext<() => boolean>(() => true);

// `forRequestId` opts into one-request-per-box marking: containers another open request holds are
// listed disabled with that request's number (the server refuses them anyway). The return form omits
// it, since there the request's own container must stay selectable.
export function BoxCodeField({ value, onChange, makerspaceId, pending, canEdit, forRequestId }: { value: string; onChange: (code: string) => void; makerspaceId: number; pending: boolean; canEdit?: () => boolean; forRequestId?: number }) {
  const [containers, setContainers] = useState<ContainerOption[]>([]);
  const [loadError, setLoadError] = useState(false);
  const [scanned, setScanned] = useState<{ code: string; label: string } | null>(null);
  const [scanOpen, setScanOpen] = useState(false);
  const [scanError, setScanError] = useState("");
  const [manualOpen, setManualOpen] = useState(false);

  const formEditable = useContext(QueueFormEditContext);
  const readOwner = useAuthActionOwner(makerspaceId);
  const qr = useHardwareQrVisit(String(makerspaceId), () => !pending && (canEdit ?? formEditable)());
  const cameraVisit = qr.cameraVisit;
  const closeScanner = () => { if (qr.canEdit() && qr.cameraCurrent(cameraVisit)) { qr.closeCamera(); setScanOpen(false); } };

  useEffect(() => {
    let cancelled = false;
    const load = readOwner.capture();
    if (!load) return;
    setLoadError(false);
    staffRequest<{ results: ContainerOption[] }>(`/admin/makerspace/${makerspaceId}/containers?page_size=1000`)
      .then((res) => {
        if (!cancelled && readOwner.isCurrent(load)) setContainers((res.results ?? []).filter((c) => c.is_active !== false && c.code));
      })
      .catch(() => {
        if (!cancelled && readOwner.isCurrent(load)) {
          setContainers([]);
          setLoadError(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [makerspaceId, readOwner.context]);

  const listed = containers.find((container) => container.code === value);
  const heldElsewhere = (container: ContainerOption) =>
    forRequestId !== undefined && container.held_by_request_id != null && container.held_by_request_id !== forRequestId ? container.held_by_request_id : null;
  const selectedHeldBy = listed ? heldElsewhere(listed) : null;
  const displayLabel = listed?.label ?? (scanned && scanned.code === value ? scanned.label : "");

  const handleScan = async (payload: string, camera: number) => {
    const scan = qr.captureSingleCamera(camera);
    if (!scan) return;
    setScanOpen(false);
    const clean = payload.trim();
    if (!clean) return;
    try {
      const res = await staffRequest<{ target: { type: string; code?: string; label?: string } }>("/admin/qr/resolve", {
        method: "POST",
        body: JSON.stringify({ payload: clean }),
      });
      if (!qr.current(scan)) return;
      if (res.target.type === "box" && res.target.code) {
        onChange(res.target.code);
        setScanned({ code: res.target.code, label: res.target.label ?? "" });
        setScanError("");
      } else {
        setScanError("That QR isn't a container. Scan the container's label.");
      }
    } catch (error) {
      if (!qr.current(scan)) return;
      setScanError(qrResolveErrorText(error, "Couldn't read that QR. Try again, or pick the container from the list."));
    }
  };

  return (
    <div className="grid gap-3">
      <div className="grid gap-1.5">
        <span className="text-label text-ink">Container</span>
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <div className="flex min-h-11 min-w-0 flex-1 items-center gap-2 rounded-md border border-line bg-subtle px-3.5 py-2">
            <span className={value ? "min-w-0 font-semibold text-ink [overflow-wrap:anywhere]" : "min-w-0 text-ink-muted"}>{value ? displayLabel || value : "No container selected"}</span>
            {value ? <Chip tone="success" size="sm">Selected</Chip> : null}
          </div>
          <Button startIcon={<QrCode />} disabled={pending} onClick={() => { if (qr.canEdit()) { qr.openCamera(); setScanOpen(true); } }}>Scan</Button>
        </div>
      </div>
      {containers.length ? (
        <Field label="Available container">
          <Dropdown value={listed ? value : ""} disabled={pending} onChange={(event) => { if (!qr.canEdit()) return; qr.closeCamera(); setScanOpen(false); if (event.target.value) onChange(event.target.value); }}>
            <option value="" disabled>Choose an available container…</option>
            {containers.map((container) => {
              const heldBy = heldElsewhere(container);
              return <option key={container.id} value={container.code ?? ""} disabled={heldBy !== null}>{heldBy !== null ? `${container.label} (in use by request #${heldBy})` : container.label}</option>;
            })}
          </Dropdown>
        </Field>
      ) : null}
      {selectedHeldBy !== null ? <p role="alert" className="text-caption text-danger-fg">This container is in use by request #{selectedHeldBy}. Choose another container, or finish that request first.</p> : null}
      {loadError ? <p className="text-caption text-ink-muted">Couldn't load the container list. Scan the container or enter its code.</p> : null}
      <Button variant="quiet" size="sm" className="justify-self-start" disabled={pending} onClick={() => { if (qr.canEdit()) setManualOpen((open) => !open); }}>
        {manualOpen ? "Hide manual code entry" : "Enter code manually"}
      </Button>
      {manualOpen ? <Field label="Container code"><Input className="font-mono" value={value} disabled={pending} onChange={(event) => { if (qr.canEdit()) { qr.closeCamera(); setScanOpen(false); onChange(event.target.value); } }} /></Field> : null}
      {scanError ? <p role="alert" className="text-caption text-danger-fg">{scanError}</p> : null}
      {scanOpen ? <QrScanner onScan={(payload) => handleScan(payload, cameraVisit)} onClose={closeScanner} /> : null}
    </div>
  );
}

export function FormFooter({ formId, pending, submitLabel, tone = "default", onCancel }: { formId: string; pending: boolean; submitLabel: string; tone?: "danger" | "default"; onCancel: () => void }) {
  return (
    <div className="flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
      <Button variant="secondary" disabled={pending} onClick={onCancel}>Cancel</Button>
      <Button variant={tone === "danger" ? "danger" : "primary"} type="submit" form={formId} loading={pending}>{submitLabel}</Button>
    </div>
  );
}

// The product's free-text storage location ("shelf") so staff know where to physically
// fetch or return the item during handover. Renders nothing when no shelf is recorded.
export function ShelfLine({ location }: { location?: string | null }) {
  return location ? (
    <p className="text-caption text-ink-muted">Shelf: <span className="font-semibold text-ink">{location}</span></p>
  ) : null;
}

export function submitForm(event: React.FormEvent<HTMLFormElement>, submit: () => void) {
  event.preventDefault();
  submit();
}

type ContainerOption = { id: number; code?: string | null; label: string; is_active?: boolean; held_by_request_id?: number | null };
