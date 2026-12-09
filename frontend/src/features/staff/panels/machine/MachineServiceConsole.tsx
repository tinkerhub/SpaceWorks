import { serviceConsumptionsBody, serializeServiceAction } from "./serviceActionValidation";
import { useServiceOperation } from "./useServiceOperation";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import type { MachineServiceRequest, PrinterPool, TypedManualUsageResponse } from "../../../../generated/api";
import { ErrorBlock, SectionHeading } from "../../../../components/ui";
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
import { poolQueryKey, quantityUnit, unitLabels, usablePools } from "./servicePools";
import { effectiveConfig, typePoolUnit } from "./typeConfig";

type Props = {
  makerspaceId: number;
  canManage: boolean;
  machineType: MachineType;
  machines: Machine[];
  pools: PrinterPool[];
  draft: ServiceDraft;
  setDraft: (update: (draft: ServiceDraft) => ServiceDraft) => void;
};

export function MachineServiceConsole({ makerspaceId, canManage, machineType, machines, pools, draft, setDraft }: Props) {
  const queryClient = useQueryClient();
  const notify = useNotify();
  const meteringUnit = effectiveConfig(machineType).metering_unit;
  const unitLabel = unitLabels[meteringUnit];
  const poolUnit = typePoolUnit(machineType);
  // Any non-minute type measures a quantity for pricing, consumables or not; only pools need poolUnit.
  const quantityLabel = quantityUnit(meteringUnit);
  // Filter by the stable machine-type ID, not the slug: slugs are not unique across the
  // global/tenant split, so a makerspace-local type sharing a built-in's slug would pull in
  // the other type's jobs and let a manager mutate them from the wrong section.
  const machineTypeFilter = `machine_type_id=${machineType.id}`;
  const requests = useQuery({
    queryKey: ["machine-service-requests", makerspaceId, machineType.id],
    queryFn: () => staffRequest<MachineServiceRequest[]>(`/admin/makerspaces/${makerspaceId}/machine-service/requests?${machineTypeFilter}`),
    enabled: canManage,
    // Returning from equipment starts a new action lifetime and reads authoritative jobs.
    refetchOnMount: "always",
  });
  const manualUsage = useStaffGet<TypedManualUsageResponse[]>(
    ["machine-service-manual", makerspaceId, machineType.id],
    `/admin/makerspaces/${makerspaceId}/machine-service/typed-manual-usage?${machineTypeFilter}`,
    canManage,
  );
  const serviceMachines = machines.filter((machine) => (machine as Machine & { can_assign_service?: boolean }).can_assign_service ?? true);
  const activeRequest = requests.data?.find((request) => request.id === draft.action?.id);
  const automaticTypeId = draft.action?.name === "start" &&
    activeRequest?.allocation_policy === "first_idle" && !draft.actionValues.machine_id
    ? machineType.id : undefined;
  const actionPools = usablePools(pools, poolUnit, draft.actionValues.machine_id, serviceMachines, makerspaceId, automaticTypeId);
  const manualPools = usablePools(pools, poolUnit, draft.manual.machine_id, serviceMachines, makerspaceId);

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
      notify.success("Usage logged");
      setDraft((current) => isCurrent() && JSON.stringify(current.manual) === composition ? { ...current, manual: blankManualUsage } : current);
      invalidate();
    },
    failure: (error) => notify.failure("Couldn't log usage.", error),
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
      <section className="grid gap-4">
        <SectionHeading
          title="Service queue"
          description={`This type is metered in ${unitLabel}. ${poolUnit ? "Choose a compatible consumable pool when starting a job." : "This type does not use consumable pools."}`}
        />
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
          draft={draft}
          setDraft={setDraft}
          machines={serviceMachines}
          pools={actionPools}
          machineNoun="Machine"
          unitLabel={quantityLabel}
          hasPool={!!poolUnit}
          meta={(request) => {
            const planned = meteringUnit === "minutes" ? request.estimated_minutes : request.planned_quantity;
            const actual = meteringUnit === "minutes" ? request.actual_minutes : request.actual_consumed_quantity;
            return `Planned ${planned ?? "0"} ${unitLabel} · actual ${actual ?? "0"} ${unitLabel}`;
          }}
          pending={runAction.pending}
          canEdit={runAction.canEdit}
          onSubmit={(action) => runAction.submit({
            ...action,
            consumptionMachineId: (action.name === "complete" || action.name === "fail" || action.runningCancellation) &&
              Object.values(draft.actionValues.consumptions ?? {}).some((value) => value.trim())
              ? requests.data?.find((row) => row.id === action.id)?.assigned_machine?.id : undefined,
            body: serializeServiceAction(action, actionBody(action, draft.actionValues, !!poolUnit, !!quantityLabel)),
            composition: JSON.stringify([draft.action, draft.actionValues]),
          })}
        />
      </section>
      <section className="grid gap-4">
        <SectionHeading title="Manual usage" description="Log a run that happened outside the queue." />
        <ManualUsage
          draft={draft}
          setDraft={setDraft}
          machines={serviceMachines.filter((machine) => machine.is_active)}
          pools={manualPools}
          machineNoun="Machine"
          unitLabel={quantityLabel}
          hasPool={!!poolUnit}
          pending={submitManual.pending}
          canEdit={submitManual.canEdit}
          onSubmit={() => submitManual.submit({
            body: JSON.stringify({
              machine_id: Number(draft.manual.machine_id),
              consumable_pool_id: poolUnit && draft.manual.consumable_pool_id ? Number(draft.manual.consumable_pool_id) : null,
              duration_minutes: Number(draft.manual.duration_minutes),
              quantity: quantityLabel && draft.manual.quantity ? draft.manual.quantity : undefined,
              metering_unit: meteringUnit,
              outcome: draft.manual.outcome,
              percent_complete: Number(draft.manual.percent_complete),
              reason: draft.manual.reason || undefined,
              note: draft.manual.note || undefined,
              price: draft.manual.price === "" ? undefined : draft.manual.price,
            }),
            composition: JSON.stringify(draft.manual),
          })}
          rows={(manualUsage.data ?? []).map((entry) => ({
            id: entry.id,
            outcome: entry.outcome,
            used: `${entry.consumed_quantity} ${unitLabel}`,
            minutes: entry.duration_minutes,
            percent: entry.percent_complete,
            price: manualPriceCell(entry.price, manualPrice.currency),
          }))}
          price={manualPrice}
        />
      </section>
      <ErrorBlock error={[manualUsage.error, submitManual.error, runAction.error].find((item) => item instanceof Error)} />
    </div>
  );
}

function actionBody({ name: action, runningCancellation }: NonNullable<ServiceDraft["action"]>, values: ServiceDraft["actionValues"], hasPool: boolean, measured: boolean) {
  const quantity = (value: string) => (measured && value ? value : undefined);
  if (action === "accept") return { estimated_minutes: Number(values.estimated_minutes) };
  if (action === "start") return { machine_id: values.machine_id ? Number(values.machine_id) : null, consumable_pool_id: hasPool && values.consumable_pool_id ? Number(values.consumable_pool_id) : undefined, estimated_minutes: Number(values.estimated_minutes), planned_quantity: quantity(values.planned_quantity) };
  if (action === "complete") return { actual_minutes: Number(values.actual_minutes), ...serviceConsumptionsBody(values), actual_quantity: quantity(values.actual_quantity) };
  if (action === "fail" || runningCancellation) return { actual_minutes: Number(values.actual_minutes), ...serviceConsumptionsBody(values), actual_quantity: quantity(values.actual_quantity), percent_complete: Number(values.percent_complete), reason: values.reason };
  return action === "reject" || action === "cancel" ? { reason: values.reason } : {};
}
