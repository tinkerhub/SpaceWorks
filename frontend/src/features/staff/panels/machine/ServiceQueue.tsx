import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";

import { Button, Chip, Dropdown, EmptyState, ErrorBlock, ErrorText, Field, Input, Skeleton, type ChipTone } from "../../../../components/ui";
import { newSubmissionKey } from "../../../../lib/submissionKey";
import type { MachineServiceRequest, PrinterPool } from "../../../../generated/api";
import { getMachineConsumables, machineKeys, type Machine } from "../../machinesApi";
import { serviceActionAvailable, serviceActionProblem, serviceConsumptions } from "./serviceActionValidation";
import { ConsumptionReadError, ServiceConsumptionFields, validConsumption } from "./ServiceConsumptionFields";
import { formatMoney } from "../../paymentsApi";
import { ServiceStatusChip } from "./machineUi";
import { blankServiceDraft, clearedActionDraft } from "./serviceDrafts";
import type { ServiceActionName, ServiceDraft } from "./serviceDrafts";
import { paymentState } from "./servicePaymentState";
import { poolLabel } from "./servicePools";
import { useConsoleModule } from "./useConsoleModule";
import { ServiceRequestDetails } from "./ServiceRequestDetails";

/** Button, confirm and toast copy for each service transition. */
export const SERVICE_ACTION_COPY: Record<ServiceActionName, { confirm: string; done: string; failed: string; danger?: boolean }> = {
  accept: { confirm: "Accept job", done: "Job accepted", failed: "Couldn't accept the job." },
  reject: { confirm: "Reject job", done: "Job rejected", failed: "Couldn't reject the job.", danger: true },
  start: { confirm: "Start job", done: "Job started", failed: "Couldn't start the job." },
  complete: { confirm: "Complete job", done: "Job completed", failed: "Couldn't complete the job." },
  cancel: { confirm: "Cancel job", done: "Job cancelled", failed: "Couldn't cancel the job.", danger: true },
  fail: { confirm: "Mark as failed", done: "Job marked as failed", failed: "Couldn't mark the job as failed.", danger: true },
  "record-manual-payment": { confirm: "Record payment", done: "Payment recorded", failed: "Couldn't record the payment." },
  collect: { confirm: "Mark collected", done: "Job collected", failed: "Couldn't mark the job collected." },
  reprint: { confirm: "Queue reprint", done: "Reprint queued", failed: "Couldn't queue the reprint." },
};

export function paymentTone(request: Pick<MachineServiceRequest, "payment" | "payment_status" | "payment_amount">): ChipTone {
  const state = paymentState(request);
  if (state.startsWith("owed")) return "warning";
  if (state.startsWith("paid")) return "success";
  return "neutral";
}

// With `payments` off no charge is ever raised, so "Payment free" on every job is copy about a
// module that is not there. A real charge row (or a legacy amount) still shows either way.
export function showPaymentChip(request: Pick<MachineServiceRequest, "payment" | "payment_status" | "payment_amount">, paymentsOn: boolean) {
  return paymentsOn || paymentState(request) !== "free";
}

type Options = {
  /** "Machine" or "Printer": the start form's machine picker label. */
  machineNoun: string;
  /** Short unit the quantity fields are labelled in ("g", "items"); omitted for a minutes
   *  type, which has no quantity to type. A type without consumables still measures one. */
  unitLabel?: string;
  /** Show the pool picker: only types that use consumables have pools. */
  hasPool: boolean;
  /** The printer flow can plan grams at accept time and requires a plan and pool before start. */
  plannedOnAccept?: boolean;
  settlementOnly?: boolean;
};

type Props = Options & {
  makerspaceId: number;
  requests: MachineServiceRequest[] | undefined;
  loading: boolean;
  error?: unknown;
  fetching?: boolean;
  onRefresh?: () => void;
  draft: ServiceDraft;
  setDraft: (update: (draft: ServiceDraft) => ServiceDraft) => void;
  machines: Machine[];
  pools: PrinterPool[];
  meta: (request: MachineServiceRequest) => ReactNode;
  pending: boolean;
  canEdit?: () => boolean;
  onSubmit: (action: NonNullable<ServiceDraft["action"]>) => void;
};

export function ServiceQueue({ makerspaceId, requests, loading, error, fetching = false, onRefresh, draft, setDraft, machines, pools, meta, pending, canEdit = () => !pending, onSubmit, ...options }: Props) {
  const edit: Props["setDraft"] = (update) => {
    if (canEdit()) setDraft((current) => canEdit() ? update(current) : current);
  };
  const paymentsOn = useConsoleModule(makerspaceId, "payments");
  const choose = (request: MachineServiceRequest, name: ServiceActionName) => {
    const reprintKey = name === "reprint" && request.can_reprint !== undefined ? newSubmissionKey() : undefined;
    edit((current) => {
      if (current.action?.id === request.id && current.action.name === name) return current;
      const actionValues = blankServiceDraft().actionValues;
      if (name === "start") {
        actionValues.estimated_minutes = String(request.estimated_minutes ?? actionValues.estimated_minutes);
        if (options.plannedOnAccept && Number(request.planned_grams) > 0) {
          actionValues.planned_quantity = String(request.planned_grams);
        }
      }
      if (name === "accept" && options.plannedOnAccept && request.accepted_copies !== undefined) actionValues.accepted_copies = String(requestedPrintCopies(request));
      const runningCancellation = name === "cancel" && request.status === "in_progress";
      return { ...current, action: { id: request.id, name, reprintKey, ...(runningCancellation ? { runningCancellation } : {}) }, actionValues };
    });
  };
  const activeRequest = requests?.find((request) => request.id === draft.action?.id);
  const actionAvailable = !error && activeRequest && draft.action &&
    serviceActionAvailable(activeRequest, draft.action, options.settlementOnly, options.plannedOnAccept);
  const form = draft.action ? (
    <ServiceActionForm
      {...options}
      requestedCopies={options.plannedOnAccept && activeRequest?.accepted_copies !== undefined ? requestedPrintCopies(activeRequest) : undefined}
      assignedMachineId={activeRequest?.assigned_machine?.id}
      requireMachineSelection={activeRequest?.allocation_policy !== "first_idle"}
      action={draft.action}
      values={draft.actionValues}
      setValues={(actionValues) => edit((current) => ({ ...current, actionValues }))}
      machines={machines}
      pools={pools}
      pending={pending}
      unavailable={loading ? "Checking the current job…" : !actionAvailable ? "This action is no longer available for the job. Refresh requests to check its current status." : undefined}
      onSubmit={onSubmit}
      onCancel={() => edit(clearedActionDraft)}
    />
  ) : null;
  const formIsInline = Boolean(activeRequest);

  return (
    <div className="grid gap-2">
      {onRefresh ? <Button size="sm" className="justify-self-start" disabled={fetching} onClick={onRefresh}>Refresh requests</Button> : null}
      <ErrorBlock error={error} />
      {loading ? (
        <div className="grid gap-2" role="status" aria-label="Loading service queue">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : null}
      {!loading && !error && requests && !requests.length ? (
        <EmptyState title="The queue is clear" description="New service requests show up here." />
      ) : null}
      {requests?.map((request) => (
        <article className="grid gap-3 rounded-lg border border-line bg-canvas p-4" key={request.id}>
          <div className="flex flex-wrap items-start justify-between gap-2">
            <strong className="min-w-0 text-title text-ink">{request.title}</strong>
            <span className="flex flex-wrap items-center gap-1.5">
              <ServiceStatusChip status={request.status} />
              {showPaymentChip(request, paymentsOn) ? <Chip size="sm" tone={paymentTone(request)}>Payment {paymentState(request)}</Chip> : null}
            </span>
          </div>
          <p className="text-caption text-ink-muted">{meta(request)}</p>
          <ServiceRequestDetails makerspaceId={makerspaceId} request={request} printer={options.plannedOnAccept} />
          <fieldset disabled={pending || Boolean(error)} className="flex flex-wrap gap-2">
            <ServiceActions request={request} printer={options.plannedOnAccept} settlementOnly={options.settlementOnly} onAction={(name) => choose(request, name)} />
          </fieldset>
          {draft.action?.id === request.id ? form : null}
        </article>
      ))}
      {/* A draft whose job left the list (it moved on elsewhere) still shows, so typing is not lost. */}
      {!loading && form && !formIsInline ? form : null}
    </div>
  );
}

function requestedPrintCopies(request: MachineServiceRequest) {
  const payload = request.capability_payload as { quantity?: number } | undefined;
  return payload?.quantity ?? 1;
}

function ServiceActions({ request, printer, settlementOnly, onAction }: { request: MachineServiceRequest; printer?: boolean; settlementOnly?: boolean; onAction: (name: ServiceActionName) => void }) {
  if (request.status === "pending") {
    return <>{!settlementOnly ? <Button size="sm" onClick={() => onAction("accept")}>Accept</Button> : null}<Button size="sm" variant="danger-quiet" onClick={() => onAction("reject")}>Reject…</Button></>;
  }
  const cancel = request.accepted_copies !== undefined
    ? <Button size="sm" variant="danger-quiet" onClick={() => onAction("cancel")}>Cancel job…</Button> : null;
  if (request.status === "accepted") return <>{!settlementOnly ? <Button size="sm" onClick={() => onAction("start")}>Start</Button> : null}{cancel}</>;
  if (request.status === "in_progress") {
    return <><Button size="sm" onClick={() => onAction("complete")}>Complete</Button><Button size="sm" variant="danger-quiet" onClick={() => onAction("fail")}>Fail…</Button>{cancel}</>;
  }
  const capabilities = request as MachineServiceRequest & { can_record_payment?: boolean; can_reprint?: boolean; can_collect?: boolean };
  const payment = request.payment?.status === "pending" ? request.payment : null;
  return (
    <>
      {payment && serviceActionAvailable(request, { id: request.id, name: "record-manual-payment" }) ? (
        <Button size="sm" onClick={() => onAction("record-manual-payment")}>Record payment · {formatMoney(payment.amount, payment.currency)}</Button>
      ) : null}
      {request.status === "completed" && capabilities.can_collect !== false ? <Button size="sm" onClick={() => onAction("collect")}>Collect</Button> : null}
      {!settlementOnly && (capabilities.can_reprint ?? (printer && request.status === "failed")) ? <Button size="sm" onClick={() => onAction("reprint")}>Reprint</Button> : null}
    </>
  );
}

function ServiceActionForm({ requestedCopies, assignedMachineId, action, values, setValues, machines, pools, machineNoun, requireMachineSelection, unitLabel, hasPool, plannedOnAccept, pending, unavailable, onSubmit, onCancel }: Options & {
  requestedCopies?: number;
  assignedMachineId?: number;
  requireMachineSelection: boolean;
  action: NonNullable<ServiceDraft["action"]>;
  values: ServiceDraft["actionValues"];
  setValues: (values: ServiceDraft["actionValues"]) => void;
  machines: Machine[];
  pools: PrinterPool[];
  pending: boolean;
  onSubmit: (action: NonNullable<ServiceDraft["action"]>) => void;
  onCancel: () => void;
  unavailable?: string;
}) {
  const copy = SERVICE_ACTION_COPY[action.name];
  const input = (key: Exclude<keyof typeof values, "consumptions">, label: string, numeric = true) => (
    <Field label={label}>
      <Input inputMode={numeric ? "decimal" : undefined} value={values[key]} onChange={(event) => setValues({ ...values, [key]: event.target.value })} />
    </Field>
  );
  const name = action.name;
  const recordsUsage = name === "complete" || name === "fail" || action.runningCancellation;
  const idleMachines = machines.filter((machine) => machine.is_active && machine.status === "idle");
  const staleMachine = !!values.machine_id && !idleMachines.some((machine) => String(machine.id) === values.machine_id);
  const missingMachine = name === "start" && (staleMachine || (values.machine_id === "" && (requireMachineSelection || !idleMachines.length)));
  const links = useQuery({
    queryKey: assignedMachineId ? machineKeys.consumables(assignedMachineId) : ["machine-consumables", null],
    queryFn: () => getMachineConsumables(assignedMachineId as number),
    enabled: assignedMachineId !== undefined && Boolean(recordsUsage),
  });
  const consumables = Array.isArray(links.data) ? links.data : [];
  const invalidConsumption = recordsUsage && serviceConsumptions(values).some((row) => {
    const item = consumables.find(({ id }) => id === row.machine_consumable_id);
    return !item || !validConsumption(item, row.quantity);
  });
  const selectedPool = pools.find((pool) => String(pool.id) === values.consumable_pool_id);
  const poolProblem = name === "start" && hasPool && (plannedOnAccept || values.consumable_pool_id)
    ? !selectedPool && values.consumable_pool_id ? "Choose an available compatible consumable pool."
      : selectedPool && Number(values.planned_quantity) > Number(selectedPool.remaining_grams) ? "The selected pool has less stock than the planned quantity."
        : undefined
    : undefined;
  const problem = unavailable || poolProblem || serviceActionProblem(name, values, Boolean(unitLabel), plannedOnAccept, requestedCopies, action.runningCancellation) ||
    (invalidConsumption ? "Enter valid consumable quantities within the displayed stock." : undefined);
  const planned = unitLabel ? input("planned_quantity", `Planned quantity (${unitLabel})`) : null;
  return (
    <form
      className="grid gap-3 rounded-lg border border-line bg-subtle p-4"
      onSubmit={(event) => { event.preventDefault(); if (!missingMachine && !problem && !pending) onSubmit(action); }}
    >
      <fieldset disabled={pending} className="grid gap-3 sm:grid-cols-2 md:grid-cols-3">
        {name === "accept" ? <>{input("estimated_minutes", "Estimated minutes")}{requestedCopies !== undefined ? input("accepted_copies", "Accepted copies") : null}{plannedOnAccept ? planned : null}</> : null}
        {name === "start" ? (
          <>
            <Field label={machineNoun}>
              <Dropdown aria-label={machineNoun} required={requireMachineSelection} value={values.machine_id} onChange={(event) => setValues({ ...values, machine_id: event.target.value, consumable_pool_id: "" })}>
                <option value="">{requireMachineSelection ? "Choose a" : "Any idle"} {machineNoun.toLowerCase()}</option>
                {staleMachine ? <option value={values.machine_id} disabled>Previously selected {machineNoun.toLowerCase()} is unavailable</option> : null}
                {idleMachines.map((machine) => <option key={machine.id} value={String(machine.id)}>{machine.name}</option>)}
              </Dropdown>
            </Field>
            {hasPool ? (
              <Field label="Pool" helperText={values.machine_id ? undefined : requireMachineSelection
                ? `Choose a ${machineNoun.toLowerCase()} to see its pools.`
                : "Choose stock for this machine type."}>
                <Dropdown aria-label="Pool" value={values.consumable_pool_id} onChange={(event) => setValues({ ...values, consumable_pool_id: event.target.value })}>
                  <option value="">No pool</option>
                  {pools.map((pool) => <option key={pool.id} value={String(pool.id)}>{poolLabel(pool)}</option>)}
                </Dropdown>
                {plannedOnAccept && idleMachines.length > 0 && (values.machine_id || !requireMachineSelection) && !pools.length
                  ? <p role="status">No in-stock filament matches this request for the selected equipment.</p> : null}
              </Field>
            ) : null}
            {input("estimated_minutes", "Estimated minutes")}
            {planned}
          </>
        ) : null}
        {recordsUsage ? (
          <>
            {input("actual_minutes", "Actual minutes")}
            {unitLabel ? input("actual_quantity", `Actual quantity (${unitLabel})`) : null}
            {name !== "complete" ? input("percent_complete", "Percent complete") : null}
          </>
        ) : null}
        {name === "reject" || name === "fail" || name === "cancel" ? input("reason", "Reason", false) : null}
      </fieldset>
      {recordsUsage ? (
        <>
          <ConsumptionReadError error={links.error} />
          <ServiceConsumptionFields items={consumables} values={values.consumptions ?? {}} pending={pending}
            onChange={(id, value) => setValues({ ...values, consumptions: { ...values.consumptions, [id]: value } })} />
        </>
      ) : null}
      {problem ? <ErrorText message={problem} /> : null}
      {name === "start" && !idleMachines.length ? <p role="status" className="text-body-ui text-ink-muted">No active idle {machineNoun.toLowerCase()} is available. Refresh requests or wait for a machine to become idle; your draft is kept.</p> : null}
      {name === "start" && staleMachine ? <p role="alert" className="text-body-ui text-danger-fg">The selected {machineNoun.toLowerCase()} is no longer eligible. Choose an active idle machine{requireMachineSelection ? "." : " or Any idle."}</p> : null}
      {name === "record-manual-payment" || name === "collect" || name === "reprint" ? (
        <p className="text-body-ui text-ink-secondary">
          {name === "collect" ? "Confirm the requester has their finished job." : name === "reprint" ? "This creates a new, already accepted copy of the job, ready to start." : "Confirm the payment was taken at the desk."}
        </p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant={copy.danger ? "danger" : "primary"} size="sm" disabled={missingMachine || Boolean(problem)} loading={pending} loadingLabel="Saving…">{copy.confirm}</Button>
        <Button size="sm" variant="quiet" onClick={onCancel} disabled={pending}>Cancel</Button>
      </div>
    </form>
  );
}
