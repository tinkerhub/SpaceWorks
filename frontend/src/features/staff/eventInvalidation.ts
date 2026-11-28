import type { QueryClient } from "@tanstack/react-query";

import { eventKeys } from "./eventsApiTypes";
import { organizedEventKeys } from "./organizedEventsApi";
import { invalidatePaymentViews } from "./paymentsApi";

/**
 * Every cached view that can show an event's status, counts, roster or charges.
 *
 * One helper because each event mutation fans out further than the drawer it runs in:
 * - `["event", id]` is a PREFIX, so it also refreshes that event's roster, eligible-member
 *   picker, feedback survey, collaborators and check-in panels.
 * - `["event-series"]` holds series occurrence lists and "next date / upcoming dates"
 *   columns, which move when an occurrence is edited, published, cancelled or completed.
 * - Payment views (Payments panel, the dashboard's pending-payments tile, reconciliation
 *   report): approving, promoting or registering raises a charge, and cancelling an event
 *   cancels its pending charges, so those screens change too.
 *
 * Pass no `eventId` when the change can touch many events at once (a series action): the
 * whole `["event"]` prefix is refreshed instead.
 */
export function invalidateEventViews(
  queryClient: QueryClient,
  makerspaceId: number,
  eventId?: number,
) {
  invalidatePaymentViews(queryClient, makerspaceId);
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: eventKeys.list(makerspaceId) }),
    queryClient.invalidateQueries({ queryKey: organizedEventKeys.all }),
    queryClient.invalidateQueries({ queryKey: ["event-series"] }),
    queryClient.invalidateQueries({
      queryKey: eventId === undefined ? ["event"] : eventKeys.detail(eventId),
    }),
  ]);
}
