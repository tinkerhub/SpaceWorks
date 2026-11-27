import { useMutation } from "@tanstack/react-query";

import { Button, Callout, ErrorText, useToast } from "../../components/ui";
import { bootstrapTenant, memberRequest } from "../../lib/api";
import { presenceStartLocation } from "../members/geolocation";

/**
 * A member borrow refused with `presence_required` is fixable right here: the member is
 * signed in, so this starts the same 2-hour presence session the Member area does
 * (sending a location only when the space has a geofence) and asks them to submit again.
 */
export function StartPresenceAction({ slug, onStarted }: { slug: string; onStarted: () => void }) {
  const { showToast } = useToast();
  const start = useMutation({
    mutationFn: async () => {
      const bootstrap = await bootstrapTenant({ slug });
      const location = await presenceStartLocation(Boolean(bootstrap.makerspace.geofence_enabled));
      return memberRequest(`/public/${slug}/presence-sessions`, {
        method: "POST",
        body: JSON.stringify({ duration_minutes: 120, ...location }),
      });
    },
    onSuccess: () => {
      showToast("Presence started. Submit your request again.", { tone: "success" });
      onStarted();
    },
  });

  return (
    <Callout tone="info" role="alert" title="Start your presence to borrow">
      <p>Borrowing needs an active presence session at the space. Start one here, then submit your request again.</p>
      <Button className="mt-3" size="sm" loading={start.isPending} loadingLabel="Starting…" onClick={() => start.mutate()}>
        Start 2-hour presence
      </Button>
      {start.error ? <div className="mt-3"><ErrorText message={start.error.message} /></div> : null}
    </Callout>
  );
}
