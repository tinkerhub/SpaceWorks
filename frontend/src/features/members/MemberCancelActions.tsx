import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button, ConfirmDialog, ErrorText, useToast } from "../../components/ui";
import { memberRequest } from "../../lib/api";

/** Registration states a member may withdraw from (mirrors `cancel_registration`). */
const LIVE_REGISTRATION = new Set(["pending_approval", "registered", "waitlisted"]);
/** Booking states a member may withdraw (mirrors `member_cancel_booking`). */
const LIVE_BOOKING = new Set(["pending", "confirmed"]);

function notStarted(startsAt: string) {
  return Date.parse(startsAt) > Date.now();
}

/**
 * One confirm-then-POST control for the member's own registration or booking.
 *
 * Both routes are only ever rendered from lists that exist solely while their module is on
 * (`activity.event_registrations` / `activity.bookings` are omitted by the API otherwise),
 * so with events or bookings switched off this control never appears.
 */
function CancelControl({ path, makerspaceSlug, label, keepLabel, message, success, extraKeys }: {
  path: string;
  makerspaceSlug: string;
  label: string;
  // Names the safe choice; a bare "Cancel" beside "Cancel booking" reads as the same action.
  keepLabel: string;
  message: string;
  success: string;
  extraKeys: readonly (readonly unknown[])[];
}) {
  const client = useQueryClient();
  const { showToast } = useToast();
  const [confirming, setConfirming] = useState(false);
  const cancel = useMutation({
    mutationFn: () => memberRequest<{ status: "cancelled" }>(path, { method: "POST", body: JSON.stringify({}) }),
    onSuccess: async () => {
      setConfirming(false);
      showToast(success, { tone: "success" });
      // Activity (the row itself), payments (charge cancelled or refund owed) and the
      // public listing whose capacity/availability just changed.
      await Promise.all([
        client.invalidateQueries({ queryKey: ["member", makerspaceSlug, "activity"] }),
        client.invalidateQueries({ queryKey: ["member", makerspaceSlug, "payments"] }),
        ...extraKeys.map((queryKey) => client.invalidateQueries({ queryKey: [...queryKey] })),
      ]);
    },
    onError: () => setConfirming(false),
  });
  return <div className="flex flex-col items-start gap-1">
    <Button size="sm" variant="danger-quiet" disabled={cancel.isPending || cancel.isSuccess} onClick={() => setConfirming(true)}>
      {cancel.isPending ? "Cancelling…" : cancel.isSuccess ? "Cancelled" : `${label}…`}
    </Button>
    {cancel.error ? <ErrorText message={cancel.error.message} /> : null}
    <ConfirmDialog
      open={confirming}
      title={`${label}?`}
      message={message}
      confirmLabel={label}
      cancelLabel={keepLabel}
      tone="danger"
      pending={cancel.isPending}
      onCancel={() => setConfirming(false)}
      onConfirm={() => cancel.mutate()}
    />
  </div>;
}

const MONEY_NOTE = "An unpaid charge is cancelled. If you already paid, the space records a refund owed to you.";

export function MemberEventCancel({ makerspaceId, makerspaceSlug, registrationId, status, startsAt }: {
  makerspaceId: number; makerspaceSlug: string; registrationId: number; status: string; startsAt: string;
}) {
  if (!LIVE_REGISTRATION.has(status) || !notStarted(startsAt)) return null;
  return <CancelControl
    path={`/member/makerspaces/${makerspaceId}/event-registrations/${registrationId}/cancel/`}
    makerspaceSlug={makerspaceSlug}
    label="Cancel registration"
    keepLabel="Keep registration"
    message={`Your place is released to the next person waiting. ${MONEY_NOTE}`}
    success="Registration cancelled"
    extraKeys={[["public-events", makerspaceSlug], ["member", makerspaceSlug, "partner-events"]]}
  />;
}

export function MemberBookingCancel({ makerspaceId, makerspaceSlug, bookingId, status, startsAt }: {
  makerspaceId: number; makerspaceSlug: string; bookingId: number | undefined; status: string; startsAt: string;
}) {
  if (bookingId === undefined || !LIVE_BOOKING.has(status) || !notStarted(startsAt)) return null;
  return <CancelControl
    path={`/member/makerspaces/${makerspaceId}/bookings/${bookingId}/cancel/`}
    makerspaceSlug={makerspaceSlug}
    label="Cancel booking"
    keepLabel="Keep booking"
    message={`The time slot is released. ${MONEY_NOTE}`}
    success="Booking cancelled"
    extraKeys={[["public-spaces", makerspaceSlug], ["public-space-availability", makerspaceSlug]]}
  />;
}
