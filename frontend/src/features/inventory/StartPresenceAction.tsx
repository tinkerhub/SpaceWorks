import { useMutation } from "@tanstack/react-query";

import { Button, Callout, ErrorText, useToast } from "../../components/ui";
import { bootstrapTenant, memberRequest } from "../../lib/api";
import { useAuthActionOwner, type AuthAction } from "../auth/useAuthActionOwner";
import { presenceStartLocation } from "../members/geolocation";

/**
 * A signed-in member can recover from a presence_required response without leaving the form.
 * Start the same two-hour session as the Member area, with location when configured.
 */
export function StartPresenceAction({ slug, onStarted, purpose = "borrow" }: {
  slug: string; onStarted: () => void; purpose?: "borrow" | "photo";
}) {
  const { showToast } = useToast();
  const owner = useAuthActionOwner(slug);
  const start = useMutation({
    mutationFn: async (action: AuthAction) => {
      if (!owner.isCurrent(action)) return;
      const bootstrap = await bootstrapTenant({ slug });
      const location = await presenceStartLocation(Boolean(bootstrap.makerspace.geofence_enabled));
      if (!owner.isCurrent(action)) return;
      return memberRequest(`/public/${slug}/presence-sessions`, {
        method: "POST",
        body: JSON.stringify({ duration_minutes: 120, ...location }),
      });
    },
    onSuccess: (_result, action) => {
      if (!owner.isCurrent(action)) return;
      showToast(purpose === "photo" ? "Presence started. You can now add a photo." : "Presence started. You can now send your request.", { tone: "success" });
      onStarted();
    },
    onSettled: (_result, _error, action) => { owner.finish(action); },
  });

  return (
    <Callout tone="info" role="alert" title={purpose === "photo" ? "Start your presence to upload the photo" : "Start your presence to borrow"}>
      <p>{purpose === "photo"
        ? "Start a presence session here before adding a photo."
        : "Borrowing needs an active presence session at the space. Start one here before sending your request."}</p>
      <Button className="mt-3" size="sm" loading={start.isPending} loadingLabel="Starting…" onClick={() => {
        const action = owner.begin();
        if (action) start.mutate(action);
      }}>
        Start 2-hour presence
      </Button>
      {start.error ? <div className="mt-3"><ErrorText message={start.error.message} /></div> : null}
    </Callout>
  );
}
