import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { ApiPath } from "../../generated/api";
import { useSubmissionKey } from "../../lib/submissionKey";
import { staffRequest } from "../../lib/api";
import { invalidateEventViews } from "./eventInvalidation";
import { organizedEventKeys } from "./organizedEventsApi";
import {
  CHECK_IN_RESOLVE_PATH,
  EVENT_CANCEL_PATH,
  EVENT_COMPLETE_PATH,
  EVENT_DETAIL_PATH,
  EVENT_LIST_PATH,
  EVENT_ORGANIZERS_PATH,
  EVENT_PUBLISH_PATH,
  eventKeys,
  staffPath,
  type EventPatch,
  type EventPayload,
  type EventRegistrationStatus,
  type Paginated,
  type StaffEvent,
} from "./eventsApiTypes";

export {
  eligibleMemberKey,
  eventKeys,
  type EventPatch,
  type EventPayload,
  type EventRegistration,
  type EventRegistrationCounts,
  type EventRegistrationStatus,
  type EventStatus,
  type Paginated,
  type StaffEvent,
} from "./eventsApiTypes";
export {
  useApproveEventRegistration,
  useCancelEventRegistration,
  useEventEligibleMembers,
  useEventRegistrations,
  useMarkEventAttended,
  usePromoteEventRegistration,
  useRegisterMemberForEvent,
  useRejectEventRegistration,
  type EventEligibleMember,
} from "./eventsRegistrationApi";

export function useEvents(makerspaceId: number, page = 1) {
  return useQuery({ queryKey: [...eventKeys.list(makerspaceId), page], queryFn: () =>
    staffRequest<Paginated<StaffEvent>>(
      `${staffPath(EVENT_LIST_PATH, { makerspace_id: makerspaceId })}?page=${page}`,
    ) });
}

export function useEvent(eventId: number) {
  return useQuery({ queryKey: eventKeys.detail(eventId), queryFn: () =>
    staffRequest<StaffEvent>(staffPath(EVENT_DETAIL_PATH, { id: eventId })) });
}

// Publish/cancel/complete and image changes. Cancelling an event also cancels its
// registrants' pending charges and closes its survey, and every lifecycle change moves the
// series occurrence list, so this is the full fan-out, not just list + detail.
export function useEventInvalidation(makerspaceId: number, eventId?: number) {
  const queryClient = useQueryClient();
  return async () => {
    await invalidateEventViews(queryClient, makerspaceId, eventId);
  };
}

export function useCreateEvent(makerspaceId: number) {
  const queryClient = useQueryClient();
  const key = useSubmissionKey();
  return useMutation({
    mutationFn: (payload: EventPayload) => staffRequest<StaffEvent>(
      staffPath(EVENT_LIST_PATH, { makerspace_id: makerspaceId }),
      { method: "POST", body: JSON.stringify(payload), headers: { "Idempotency-Key": key.forPayload(makerspaceId, payload) } },
    ), onSuccess: async (created) => { key.clear(); await Promise.all([
      queryClient.invalidateQueries({ queryKey: eventKeys.list(makerspaceId) }),
      queryClient.invalidateQueries({ queryKey: eventKeys.detail(created.id) }),
      queryClient.invalidateQueries({ queryKey: organizedEventKeys.all }),
    ]); },
  });
}

export function useUpdateEvent(makerspaceId: number, eventId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: EventPatch) => staffRequest<StaffEvent>(
      staffPath(EVENT_DETAIL_PATH, { id: eventId }),
      { method: "PATCH", body: JSON.stringify(payload) },
    // Raising capacity auto-promotes the waitlist (which raises charges), and an edited
    // occurrence changes its series' date list.
    ), onSuccess: async () => { await invalidateEventViews(queryClient, makerspaceId, eventId); },
  });
}

export function useReplaceEventOrganizers(makerspaceId: number, eventId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (organizationIds: number[]) => staffRequest<{ organizers: StaffEvent["organizers"] }>(
      staffPath(EVENT_ORGANIZERS_PATH as ApiPath, { id: eventId }),
      { method: "PUT", body: JSON.stringify({ organization_ids: organizationIds }) },
    ),
    onSuccess: async () => Promise.all([
      queryClient.invalidateQueries({ queryKey: eventKeys.detail(eventId) }),
      queryClient.invalidateQueries({ queryKey: eventKeys.list(makerspaceId) }),
      queryClient.invalidateQueries({ queryKey: organizedEventKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["public-organization"] }),
    ]),
  });
}

function useLifecycle(makerspaceId: number, eventId: number, path: ApiPath) {
  const invalidate = useEventInvalidation(makerspaceId, eventId);
  return useMutation({ mutationFn: () => staffRequest<StaffEvent>(staffPath(path, { id: eventId }), {
    method: "POST", body: JSON.stringify({}),
  }), onSuccess: invalidate });
}

export function usePublishEvent(makerspaceId: number, eventId: number) {
  return useLifecycle(makerspaceId, eventId, EVENT_PUBLISH_PATH);
}
export function useCancelEvent(makerspaceId: number, eventId: number) {
  return useLifecycle(makerspaceId, eventId, EVENT_CANCEL_PATH);
}
export function useCompleteEvent(makerspaceId: number, eventId: number) {
  return useLifecycle(makerspaceId, eventId, EVENT_COMPLETE_PATH);
}

/** Deletes a DRAFT that nothing references (the API answers 409 otherwise). */
export function useDeleteDraftEvent(makerspaceId: number, eventId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => staffRequest<void>(staffPath(EVENT_DETAIL_PATH, { id: eventId }), { method: "DELETE" }),
    onSuccess: async () => {
      // The row is gone: drop its detail cache instead of refetching a 404.
      queryClient.removeQueries({ queryKey: eventKeys.detail(eventId) });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: eventKeys.list(makerspaceId) }),
        queryClient.invalidateQueries({ queryKey: organizedEventKeys.all }),
        queryClient.invalidateQueries({ queryKey: ["event-series"] }),
      ]);
    },
  });
}

export type EventCheckInResolution = {
  registration_id: number;
  name: string;
  status: EventRegistrationStatus;
  // Null when the event is free or no charge was raised. Shown to the staffer, never
  // used to block: cash is taken at the door and reconciled later.
  payment_status: string | null;
  // Reported, never enforced -- someone with missing evidence is exactly who the host wants
  // to hand a waiver to at the desk; not_required means the host has no active waiver.
  host_waiver_state: "not_required" | "on_file" | "missing";
  event_status: string;
  confirmable: boolean;
};

export function useResolveEventCheckIn(eventId: number) {
  // No invalidation: resolving is read-only by design. It turns a scanned token into a
  // name so the staffer can see who is in front of them; `useMarkEventAttended` is the
  // separate, explicitly-confirmed mutation.
  return useMutation({
    mutationFn: (checkinToken: string) => staffRequest<EventCheckInResolution>(
      staffPath(CHECK_IN_RESOLVE_PATH, { id: eventId }),
      { method: "POST", body: JSON.stringify({ checkin_token: checkinToken }) },
    ),
  });
}
