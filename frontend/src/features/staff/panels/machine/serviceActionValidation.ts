import type { MachineServiceRequest } from "../../../../generated/api";
import type { ServiceActionName, ServiceDraft } from "./serviceDrafts";

export function serviceActionAvailable(
  request: MachineServiceRequest,
  action: NonNullable<ServiceDraft["action"]>,
  settlementOnly?: boolean,
  printer?: boolean,
) {
  const status = request.status;
  switch (action.name) {
    case "accept": return !settlementOnly && status === "pending";
    case "reject": return status === "pending";
    case "start": return !settlementOnly && status === "accepted";
    case "complete":
    case "fail": return status === "in_progress";
    case "cancel": return request.accepted_copies !== undefined &&
      status === (action.runningCancellation ? "in_progress" : "accepted");
    case "collect": return status === "completed" && request.can_collect !== false;
    case "record-manual-payment": return (status === "completed" || status === "collected") &&
      request.can_record_payment !== false && request.payment?.status === "pending";
    case "reprint": return !settlementOnly && (request.can_reprint ?? (Boolean(printer) && status === "failed"));
  }
}

const whole = (value: string, max = 2_147_483_647) =>
  /^\d+$/.test(value.trim()) && Number(value) <= max;

export function validServiceQuantity(value: string, min: number) {
  return /^(?:\d{1,10}(?:\.\d{0,2})?|\.\d{1,2})$/.test(value.trim()) && Number(value) >= min;
}

export function serviceActionProblem(name: ServiceActionName, values: ServiceDraft["actionValues"], measured: boolean, plannedOnAccept?: boolean, requestedCopies?: number, runningCancellation = false) {
  if ((name === "accept" || name === "start") && values.estimated_minutes.trim() && !whole(values.estimated_minutes)) {
    return "Estimated minutes must be a nonnegative whole number.";
  }
  if (name === "accept" && requestedCopies !== undefined && (!whole(values.accepted_copies, requestedCopies) || Number(values.accepted_copies) < 1)) {
    return `Enter a whole number of copies from 1 to ${requestedCopies}.`;
  }
  if (name === "start") {
    if (plannedOnAccept && Number(values.estimated_minutes) <= 0) return "Enter positive estimated minutes for the print.";
    if (plannedOnAccept && !values.consumable_pool_id) return "Choose a consumable pool for the print.";
    if (values.consumable_pool_id && !values.planned_quantity.trim()) return "Enter a planned quantity for the selected pool.";
  }
  if (measured && (name === "start" || (name === "accept" && plannedOnAccept)) && values.planned_quantity.trim()
    && !validServiceQuantity(values.planned_quantity, name === "start" ? 0.01 : 0)) {
    return name === "start" ? "Enter a positive planned quantity with at most two decimal places."
      : "Enter a nonnegative planned quantity with at most two decimal places.";
  }
  if (name === "complete" || name === "fail" || runningCancellation) {
    if (!whole(values.actual_minutes)) return "Actual minutes must be a nonnegative whole number.";
    if (measured && values.actual_quantity.trim() && !validServiceQuantity(values.actual_quantity, 0)) {
      return "Enter a nonnegative actual quantity with at most two decimal places.";
    }
  }
  if ((name === "fail" || runningCancellation) && !whole(values.percent_complete, 100)) return "Enter a whole percent from 0 to 100.";
  if ((name === "reject" || name === "fail" || name === "cancel") && !values.reason.trim()) return "Enter a reason.";
  return undefined;
}

export function serviceConsumptions(values: ServiceDraft["actionValues"]) {
  return Object.entries(values.consumptions ?? {}).filter(([, quantity]) => quantity.trim())
    .map(([id, quantity]) => ({ machine_consumable_id: Number(id), quantity: quantity.trim() }));
}

export function serviceConsumptionsBody(values: ServiceDraft["actionValues"]) {
  const consumptions = serviceConsumptions(values);
  return consumptions.length ? { consumptions } : {};
}

export function serializeServiceAction(action: NonNullable<ServiceDraft["action"]>, body: object) {
  return JSON.stringify(action.reprintKey ? { ...body, idempotency_key: action.reprintKey } : body);
}
