import { useEffect, useState } from "react";

import { CheckboxField, ConfirmDialog, ErrorText, Skeleton } from "../../components/ui";
import { useFutureOpenBookingCount } from "./bookingsApi";

function plural(count: number, word: string) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

/**
 * Deactivation hides the space, but it never silently strands bookings: the dialog says
 * how many upcoming bookings exist and lets staff close them in the same request. The
 * server closes them through the normal reject/cancel workflow (audit, requester email,
 * pending payment cancelled), so this is the same as handling each one by hand.
 */
export function DeactivateSpaceDialog({ open, spaceId, pending, onCancel, onConfirm }: {
  open: boolean;
  spaceId: number;
  pending: boolean;
  onCancel: () => void;
  onConfirm: (closeFutureBookings: boolean) => void;
}) {
  const counts = useFutureOpenBookingCount(spaceId, open);
  const [closeBookings, setCloseBookings] = useState(false);
  useEffect(() => { if (!open) setCloseBookings(false); }, [open]);
  const total = counts.data ? counts.data.pending + counts.data.confirmed : 0;

  return (
    <ConfirmDialog
      open={open}
      title="Deactivate space?"
      message="The public page will hide this space and no new bookings can be submitted or approved."
      confirmLabel={closeBookings && total ? `Deactivate and close ${plural(total, "booking")}` : "Deactivate"}
      tone="danger"
      pending={pending}
      onCancel={onCancel}
      onConfirm={() => onConfirm(closeBookings && total > 0)}
    >
      {counts.isLoading ? <Skeleton className="h-12 w-full" /> : null}
      <ErrorText message={counts.error ? "Couldn't count upcoming bookings. Deactivating leaves them as they are." : null} />
      {counts.data && total === 0 ? (
        <p className="text-body-ui text-ink-secondary">No upcoming bookings are pending or confirmed.</p>
      ) : null}
      {counts.data && total > 0 ? (
        <div className="grid gap-3">
          <p className="text-body-ui text-ink">
            {plural(counts.data.confirmed, "confirmed booking")} and {plural(counts.data.pending, "pending request")} have
            not started yet. Deactivating alone leaves them in place for you to handle.
          </p>
          <CheckboxField
            label={`Also close those ${plural(total, "booking")}`}
            description="Pending requests are rejected and confirmed bookings cancelled, as if done one by one: each is audited, requesters get the usual email when requester emails are on, and unpaid charges are cancelled."
            checked={closeBookings}
            disabled={pending}
            onCheckedChange={(checked) => setCloseBookings(checked === true)}
          />
        </div>
      ) : null}
    </ConfirmDialog>
  );
}
