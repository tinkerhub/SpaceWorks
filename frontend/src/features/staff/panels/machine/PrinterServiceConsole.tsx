import { serviceConsumptionsBody, serializeServiceAction } from "./serviceActionValidation";
import { useServiceOperation } from "./useServiceOperation";
import { PublicPrinterQueueSetup } from "./PublicPrinterQueueSetup";
import { useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import type { MachineServiceRequest, MachineTypeAccess, PrinterPool, PrinterServiceReport, TypedManualUsageResponse } from "../../../../generated/api";
import { EmptyState, ErrorBlock, SectionHeading, Skeleton } from "../../../../components/ui";
import { staffRequest } from "../../../../lib/api";
import { machineKeys } from "../../machinesApi";
import type { Machine, MachineType } from "../../machinesApi";
import { invalidatePaymentViews } from "../../paymentsApi";
import { invalidateInventoryViews, invalidateMachineServiceViews } from "../../queryInvalidation";
import { useStaffGet } from "../shared";
import { ManualUsage, blankManualUsage } from "./ManualUsage";
import { invalidateMachineDetails } from "./invalidateMachineDetails";
import { manualPriceCell, useManualPrice } from "./manualPrice";
import { useNotify } from "./machineUi";
import { SERVICE_ACTION_COPY, ServiceQueue } from "./ServiceQueue";
import { clearedActionDraft } from "./serviceDrafts";
import type { ServiceActionName, ServiceDraft } from "./serviceDrafts";
import { poolQueryKey, printerStartPools, usablePools } from "./servicePools";

type Props = {
  makerspaceId: number;
  canManage: boolean;
  printingEnabled: boolean;
  showQueue?: boolean;
  reportsEnabled?: boolean;
  machineType: MachineType & Partial<Pick<MachineTypeAccess, "can_manage_public_queue">>;
  machines: Machine[];
  pools: PrinterPool[];
  draft: ServiceDraft;
  setDraft: (update: (draft: ServiceDraft) => ServiceDraft) => void;
};

// Mirrors backend `printer_capabilities.PRINTER_SLUG`.
const PRINTER_SLUG = "3d_printer";

export function PrinterServiceConsole({ makerspaceId, canManage, printingEnabled, showQueue = true, reportsEnabled = true, machineType, machines, pools, draft, setDraft }: Props) {
  const queryClient = useQueryClient();
  const notify = useNotify();
  // Filter by the stable machine-type ID, not the slug: slugs are not unique across the
  // global/tenant split, so a makerspace-local type sharing a built-in's slug would pull in
  // the other type's jobs and let a manager mutate them from the wrong section.
  const typeFilter = `machine_type_id=${machineType.id}`;
  const requests = useQuery({
    queryKey: ["machine-service-requests", makerspaceId, machineType.id],
    queryFn: () => staffRequest<MachineServiceRequest[]>(`/admin/makerspaces/${makerspaceId}/machine-service/requests?${typeFilter}`),
    enabled: canManage && showQueue,
    // Returning from equipment starts a new action lifetime and reads authoritative jobs.
    refetchOnMount: "always",
  });
  const manualUsage = useStaffGet<TypedManualUsageResponse[]>(
    ["machine-service-manual", makerspaceId, machineType.id],
    `/admin/makerspaces/${makerspaceId}/machine-service/typed-manual-usage?${typeFilter}`,
    canManage,
  );
  const report = useStaffGet<PrinterServiceReport>(
    ["printer-service-report", makerspaceId, machineType.id],
    // The REPORT endpoint is a different contract: it discriminates on the `machine_type`
    // SLUG to decide whether to emit `printer_metrics`. Sending the id instead silently
    // returns the generic report, and the render below dereferences `printer_metrics`, so
    // the whole Machines panel dies in its error boundary. This console only ever mounts
    // for the global built-in printer, so the literal slug is exactly right here.
    `/admin/makerspace/${makerspaceId}/machine-service-report?machine_type=${PRINTER_SLUG}`,
    canManage && printingEnabled && reportsEnabled,
  );
  const printerUsage = useMemo(
    () => (manualUsage.data ?? []).filter((entry) => entry.metering_unit === "weight"),
    [manualUsage.data],
  );
  const serviceMachines = machines.filter((machine) => (machine as Machine & { can_assign_service?: boolean }).can_assign_service ?? true);
  const activeRequest = requests.data?.find((request) => request.id === draft.action?.id);
  const automaticTypeId = draft.action?.name === "start" &&
    activeRequest?.allocation_policy === "first_idle" && !draft.actionValues.machine_id
    ? machineType.id : undefined;
  const actionPools = printerStartPools(
    usablePools(pools, "grams", draft.actionValues.machine_id, serviceMachines, makerspaceId, automaticTypeId),
    activeRequest?.capability_payload, machineType.capability_config ?? {},
  );
  const preference = activeRequest?.capability_payload as { requested_consumable_pool?: number } | undefined;
  const requestedPool = actionPools.find((pool) => pool.id === preference?.requested_consumable_pool);
  const actionValues = requestedPool && !draft.actionValues.consumable_pool_id
    ? { ...draft.actionValues, consumable_pool_id: String(requestedPool.id) } : draft.actionValues;
  const manualPools = usablePools(pools, "grams", draft.manual.machine_id, serviceMachines, makerspaceId);

  // One helper owns what a service transition makes stale: queues, handover, pools and
  // To Buy, reports, machine rows, the dashboard's print tiles and debited product stock.
  const invalidate = () => void invalidateMachineServiceViews(queryClient, makerspaceId);
  const manualPrice = useManualPrice(makerspaceId, machineType, draft.manual);
  const scope = `${makerspaceId}:${machineType.id}`;
  const submitManual = useServiceOperation<{ body: string; composition: string }>(`${scope}:manual:${draft.manual.machine_id}`, {
    dispatch: ({ body }) => staffRequest(`/admin/makerspaces/${makerspaceId}/machine-service/typed-manual-usage`, {
      method: "POST",
      body,
    }),
    success: async ({ composition }, isCurrent) => {
      await invalidateMachineDetails(queryClient, isCurrent);
      if (!isCurrent()) return;
      notify.success("Print logged");
      setDraft((current) => isCurrent() && JSON.stringify(current.manual) === composition ? { ...current, manual: blankManualUsage } : current);
      invalidate();
    },
    failure: (error) => notify.failure("Couldn't log the print.", error),
  });
  const runAction = useServiceOperation<{ id: number; name: ServiceActionName; body: string; composition: string; consumptionMachineId?: number }>(`${scope}:queue:${draft.action?.id}:${draft.action?.name}:${draft.actionValues.machine_id}`, {
    dispatch: (action) =>
      staffRequest(`/admin/machine-service/requests/${action.id}/${action.name}`, {
        method: "POST",
        body: action.body,
      }),
    success: async (action, isCurrent) => {
      await invalidateMachineDetails(queryClient, isCurrent);
      if (!isCurrent()) return;
      notify.success(SERVICE_ACTION_COPY[action.name].done);
      setDraft((current) => isCurrent() && JSON.stringify([current.action, current.actionValues]) === action.composition ? clearedActionDraft(current) : current);
      invalidate();
      if (action.name === "record-manual-payment" || action.name === "cancel" || action.name === "complete") invalidatePaymentViews(queryClient, makerspaceId);
      if (action.consumptionMachineId) {
        queryClient.invalidateQueries({ queryKey: machineKeys.consumables(action.consumptionMachineId) });
        invalidateInventoryViews(queryClient, makerspaceId);
      }
    },
    failure: (error, action) => notify.failure(SERVICE_ACTION_COPY[action.name].failed, error),
  });

  if (!canManage) return null;
  return (
    <div className="grid gap-8">
      {showQueue ? (
        <section className="grid gap-4">
          <SectionHeading title="3D-printer queue" description={printingEnabled
            ? "Accept jobs, reserve filament, start work, reconcile actual grams, then complete, fail, collect or reprint."
            : "Finish or close existing jobs. Print intake is disabled."} />
          {printingEnabled && machineType.can_manage_public_queue === true ? <PublicPrinterQueueSetup makerspaceId={makerspaceId} /> : null}
          <ServiceQueue
            makerspaceId={makerspaceId}
            requests={requests.data}
            loading={requests.isLoading}
            error={requests.error}
            fetching={requests.isFetching}
            onRefresh={() => {
              void requests.refetch();
              if (activeRequest?.assigned_machine) void queryClient.invalidateQueries({ queryKey: machineKeys.consumables(activeRequest.assigned_machine.id) });
              void queryClient.invalidateQueries({ queryKey: machineKeys.list(makerspaceId) });
              void queryClient.invalidateQueries({ queryKey: poolQueryKey(makerspaceId) });
            }}
            draft={{ ...draft, actionValues }}
            setDraft={setDraft}
            machines={serviceMachines}
            pools={actionPools}
            machineNoun="Printer"
            unitLabel="g"
            hasPool
            plannedOnAccept
            settlementOnly={!printingEnabled}
            meta={(request) => Number(request.planned_grams) > 0
              ? `Planned ${request.planned_grams} g`
              : request.status === "pending" || request.status === "accepted" ? "Filament plan pending" : null}
            pending={runAction.pending}
            canEdit={runAction.canEdit}
            onSubmit={(action) => runAction.submit({
              ...action,
              consumptionMachineId: (action.name === "complete" || action.name === "fail" || action.runningCancellation) &&
                Object.values(draft.actionValues.consumptions ?? {}).some((value) => value.trim())
                ? requests.data?.find((row) => row.id === action.id)?.assigned_machine?.id : undefined,
              body: serializeServiceAction(action, actionBody(action, actionValues)),
              composition: JSON.stringify([draft.action, draft.actionValues]),
            })}
          />
        </section>
      ) : null}
      <section className="grid gap-4">
        <SectionHeading title="Manual usage" description="Log a print that happened outside the queue." />
        <ManualUsage
          draft={draft}
          setDraft={setDraft}
          machines={serviceMachines.filter((machine) => machine.is_active)}
          pools={manualPools}
          machineNoun="Printer"
          unitLabel="g"
          hasPool
          pending={submitManual.pending}
          canEdit={submitManual.canEdit}
          onSubmit={() => submitManual.submit({
            body: JSON.stringify({
              machine_id: Number(draft.manual.machine_id),
              consumable_pool_id: draft.manual.consumable_pool_id ? Number(draft.manual.consumable_pool_id) : null,
              duration_minutes: Number(draft.manual.duration_minutes),
              grams: draft.manual.quantity || undefined,
              outcome: draft.manual.outcome,
              percent_complete: Number(draft.manual.percent_complete),
              reason: draft.manual.reason || undefined,
              note: draft.manual.note || undefined,
              price: draft.manual.price === "" ? undefined : draft.manual.price,
            }),
            composition: JSON.stringify(draft.manual),
          })}
          rows={printerUsage.map((entry) => ({
            id: entry.id,
            outcome: entry.outcome,
            used: `${entry.consumed_grams}g`,
            minutes: entry.duration_minutes,
            percent: entry.percent_complete,
            price: manualPriceCell(entry.price, manualPrice.currency),
          }))}
          price={manualPrice}
        />
      </section>
      {printingEnabled && reportsEnabled ? (
        <section className="grid gap-4">
          <SectionHeading title="Printer reports" description="Hours and filament per printer." />
          {report.isLoading ? <Skeleton className="h-20 w-full" /> : null}
          {report.data && report.data.printer_metrics.length === 0 ? (
            <EmptyState title="No completed printer activity yet" description="Finished, failed and manual prints are totted up here." />
          ) : null}
          {report.data?.printer_metrics.length ? (
            <ul className="grid gap-3 md:grid-cols-2">
              {report.data.printer_metrics.map((metric) => (
                <li className="grid gap-1 rounded-lg border border-line bg-canvas p-4" key={`${metric.makerspace_id ?? makerspaceId}:${metric.machine_id}`}>
                  <strong className="text-title text-ink">{metric.machine_name}</strong>
                  <span className="text-caption text-ink-muted">{metric.completed_hours}h complete · {metric.failed_partial_hours}h failed · {metric.manual_hours}h manual · {metric.consumed_grams}g used</span>
                </li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}
      <ErrorBlock error={[manualUsage.error, report.error, submitManual.error, runAction.error].find((item) => item instanceof Error)} />
    </div>
  );
}

function actionBody({ name: action, runningCancellation }: NonNullable<ServiceDraft["action"]>, values: ServiceDraft["actionValues"]) {
  if (action === "accept") return { accepted_copies: values.accepted_copies ? Number(values.accepted_copies) : undefined, estimated_minutes: Number(values.estimated_minutes), planned_grams: values.planned_quantity || undefined };
  if (action === "start") return { machine_id: values.machine_id ? Number(values.machine_id) : null, consumable_pool_id: values.consumable_pool_id ? Number(values.consumable_pool_id) : undefined, estimated_minutes: Number(values.estimated_minutes), planned_grams: values.planned_quantity || undefined };
  if (action === "complete") return { actual_minutes: Number(values.actual_minutes), ...serviceConsumptionsBody(values), actual_grams: values.actual_quantity || undefined };
  if (action === "fail" || runningCancellation) return { actual_minutes: Number(values.actual_minutes), ...serviceConsumptionsBody(values), actual_grams: values.actual_quantity || undefined, percent_complete: Number(values.percent_complete), reason: values.reason };
  return action === "reject" || action === "cancel" ? { reason: values.reason } : {};
}
