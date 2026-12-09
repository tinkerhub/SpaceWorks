import type React from "react";
import { createContext, useContext, useEffect, useState } from "react";
import { QrCode } from "lucide-react";

import QrScanner from "../../../components/ui/QrScanner";
import { Button, Chip, Dropdown, Field, Input } from "../../../components/ui";
import { staffRequest, StructuredApiError } from "../../../lib/api";
import { useAuthActionOwner } from "../../auth/useAuthActionOwner";
import { useHardwareQrVisit } from "../useHardwareQrVisit";
import type { BoxCapture } from "./QueuesModalTypes";
import { qrResolveErrorText } from "../evidenceUi";

// Existing return forms inherit the queue action fence without changing their DTO or controls.
export const QueueFormEditContext = createContext<() => boolean>(() => true);

// Assignment uses the staff picker. A reviewed return already has its only eligible
// container in the scoped queue row. Physical confirmations go to the workflow.
export function BoxCodeField({ value, onChange, makerspaceId, pending, canEdit, forRequestId, legacy = false, physicalOnly = false, returnContainer }: { value: string; onChange: (code: string, capture?: BoxCapture) => void; makerspaceId: number; pending: boolean; canEdit?: () => boolean; forRequestId?: number; legacy?: boolean; physicalOnly?: boolean; returnContainer?: Pick<ContainerOption, "id" | "label"> }) {
  const [loadedContainers, setContainers] = useState<ContainerOption[]>([]);
  const [legacyAssignment, setLegacyAssignment] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [scanned, setScanned] = useState<{ code: string; label: string } | null>(null);
  const [scanOpen, setScanOpen] = useState(false);
  const [scanError, setScanError] = useState("");
  const [manualOpen, setManualOpen] = useState(false);

  const formEditable = useContext(QueueFormEditContext);
  const readOwner = useAuthActionOwner(makerspaceId);
  const qr = useHardwareQrVisit(String(makerspaceId), () => !pending && (canEdit ?? formEditable)());
  const forAssignment = forRequestId !== undefined;
  const assignmentPath = `/admin/qr/containers?makerspace_id=${makerspaceId}`;
  const legacyPath = `/admin/makerspace/${makerspaceId}/containers?page_size=1000`;
  const containers: ContainerOption[] = returnContainer ? [returnContainer] : loadedContainers;
  const assignmentById = forAssignment && !legacyAssignment;
  const selectionById = Boolean(returnContainer) || assignmentById;
  const optionValue = (entry: ContainerOption) => selectionById ? String(entry.id) : entry.code ?? "";
  const cameraVisit = qr.cameraVisit;
  const closeScanner = () => { if (qr.canEdit() && qr.cameraCurrent(cameraVisit)) { qr.closeCamera(); setScanOpen(false); } };

  useEffect(() => {
    let cancelled = false;
    const load = readOwner.capture();
    if (!load || physicalOnly || returnContainer) return;
    setLoadError(false);
    setContainers([]);
    setLegacyAssignment(false);
    const current = () => !cancelled && readOwner.isCurrent(load);
    const list = (path: string) => staffRequest<{ results: ContainerOption[] }>(path);
    async function loadContainers() {
      let fallback = !forAssignment;
      try {
        let result;
        if (forAssignment) {
          try {
            result = await list(`${assignmentPath}&page_size=1000`);
          } catch (error) {
            if (!pickerUnavailable(error)) throw error;
            fallback = true;
          }
        }
        if (!current()) return;
        if (fallback) {
          setLegacyAssignment(forAssignment);
          result = await list(legacyPath);
        }
        if (current()) setContainers((result?.results ?? []).filter((c) => c.is_active !== false && (!fallback || c.code)));
      } catch {
        if (current()) {
          setContainers([]);
          setLoadError(true);
        }
      }
    }
    void loadContainers();
    return () => {
      cancelled = true;
    };
  }, [assignmentPath, legacyPath, forAssignment, physicalOnly, returnContainer?.id, readOwner.context]);

  const listed = containers.find((container) => optionValue(container) === value);
  const heldElsewhere = (container: ContainerOption) =>
    forRequestId !== undefined && container.held_by_request_id != null && container.held_by_request_id !== forRequestId ? container.held_by_request_id : null;
  const unavailable = (container: ContainerOption) => heldElsewhere(container) !== null || container.has_active_tool_loan === true;
  const selectedHeldBy = listed ? heldElsewhere(listed) : null;
  const displayLabel = listed?.label ?? (scanned && scanned.code === value ? scanned.label : "");

  const handleScan = async (payload: string, camera: number) => {
    const scan = qr.captureSingleCamera(camera);
    if (!scan) return;
    setScanOpen(false);
    const clean = payload.trim();
    if (!clean) return;
    try {
      if (physicalOnly || returnContainer || legacy) {
        onChange(clean, legacy ? undefined : { source: "camera" });
        setScanError("");
        return;
      }
      if (assignmentById) {
        try {
          const result = await staffRequest<{ results: ContainerOption[] }>(`${assignmentPath}&payload=${encodeURIComponent(clean)}`);
          if (!qr.current(scan)) return;
          if (!result.results.length) {
            setScanError("That label does not match an active container in this makerspace.");
            return;
          }
          if (unavailable(result.results[0])) {
            setScanError("That container is already in use. Choose another container.");
            return;
          }
          onChange(clean, { source: "camera" });
          setScanned({ code: clean, label: result.results[0].label });
          setScanError("");
          return;
        } catch (error) {
          if (!pickerUnavailable(error)) throw error;
        }
      }
      if (!qr.current(scan)) return;
      const res = await staffRequest<{ target: { type: string; code?: string; label?: string } }>("/admin/qr/resolve", {
        method: "POST",
        body: JSON.stringify({ payload: clean }),
      });
      if (!qr.current(scan)) return;
      if (res.target.type === "box" && res.target.code) {
        onChange(res.target.code, legacy || forAssignment ? undefined : { source: "camera" });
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
      {!physicalOnly && containers.length ? (
        <Field label={returnContainer ? "Confirm assigned container" : "Available container"}>
          <Dropdown value={listed ? value : ""} disabled={pending} onChange={(event) => {
            if (!qr.canEdit()) return;
            qr.closeCamera();
            setScanOpen(false);
            const chosen = containers.find((entry) => optionValue(entry) === event.target.value);
            if (chosen && !unavailable(chosen)) {
              onChange(optionValue(chosen), legacy || legacyAssignment ? undefined : { source: "list", boxId: chosen.id });
              setManualOpen(false);
            }
          }}>
            <option value="" disabled>{returnContainer ? "Choose the matching container…" : "Choose an available container…"}</option>
            {containers.map((container) => {
              const heldBy = heldElsewhere(container);
              return <option key={container.id} value={optionValue(container)} disabled={unavailable(container)}>{heldBy !== null ? `${container.label} (in use by request #${heldBy})` : container.has_active_tool_loan ? `${container.label} (out on loan)` : container.label}</option>;
            })}
          </Dropdown>
        </Field>
      ) : null}
      {selectedHeldBy !== null ? <p role="alert" className="text-caption text-danger-fg">This container is in use by request #{selectedHeldBy}. Choose another container, or finish that request first.</p> : null}
      {!physicalOnly && loadError ? <p className="text-caption text-ink-muted">Couldn't load the container list. Scan the container or enter its code.</p> : null}
      <Button variant="quiet" size="sm" className="justify-self-start" disabled={pending} onClick={() => { if (qr.canEdit()) setManualOpen((open) => !open); }}>
        {manualOpen ? "Hide manual code entry" : "Enter code manually"}
      </Button>
      {manualOpen ? <Field label="Container code"><Input className="font-mono" value={value} disabled={pending} onChange={(event) => { if (qr.canEdit()) { qr.closeCamera(); setScanOpen(false); onChange(event.target.value, legacy || legacyAssignment ? undefined : { source: "manual" }); } }} /></Field> : null}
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

type ContainerOption = { id: number; code?: string | null; label: string; is_active?: boolean; held_by_request_id?: number | null; has_active_tool_loan?: boolean };

function pickerUnavailable(error: unknown) {
  return error instanceof StructuredApiError && (error.status === 404 || error.status === 405);
}
