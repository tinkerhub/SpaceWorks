import { useId, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { Button, Callout, EmptyState } from "../../components/ui";
import { retryAfterSeconds, StructuredApiError } from "../../lib/apiErrors";
import { useAuthActionOwner, type AuthAction } from "../auth/useAuthActionOwner";
import { RecentRequestGroups } from "../requests/RecentRequestGroups";
import { fetchCheckinHistory, type CheckinMatch } from "./api";

function historyError(error: unknown) {
  if (error instanceof StructuredApiError) {
    if (error.status === 403) return error.code === "project_required"
      ? "Choose a project in the check-in app, then try again."
      : "You need an eligible check-in to view recent requests. Check in and try again.";
    if (error.status === 429) {
      const seconds = retryAfterSeconds(error);
      return seconds && seconds > 60
        ? `Too many requests for check-in history. Wait ${Math.ceil(seconds / 60)} minutes and try again.`
        : "Too many requests for check-in history. Wait a minute and try again.";
    }
    if (error.status === 503) return error.body.reason === "not_configured"
      ? "Check-in is not set up for this makerspace yet. Ask the staff at the desk."
      : "We couldn't check the check-in list. Try again.";
  }
  return "Recent requests couldn't be loaded. Try again.";
}

export function CheckinRequestHistory({ slug, confirmed }: { slug: string; confirmed: CheckinMatch }) {
  const visitId = useId();
  const owner = useAuthActionOwner(JSON.stringify([slug, confirmed.mid, confirmed.name]));
  const [action, setAction] = useState<AuthAction | null>(null);
  const revealed = owner.isCurrent(action);
  const query = useQuery({
    queryKey: ["checkin-history", slug, visitId],
    enabled: revealed,
    queryFn: async ({ signal }) => {
      if (!owner.isCurrent(action)) throw new Error("Request context changed.");
      const result = await fetchCheckinHistory(slug, confirmed.mid, confirmed.name, signal);
      if (signal.aborted || !owner.isCurrent(action)) throw new Error("Request context changed.");
      return result;
    },
    gcTime: 0,
    retry: false,
    refetchOnReconnect: false,
    refetchOnWindowFocus: false,
  });

  if (query.error instanceof StructuredApiError && query.error.status === 404) return null;

  return <section aria-label="Recent requests" className="mt-3 space-y-3">
    {!revealed || query.isPending ? <Button loading={revealed} loadingLabel="Loading recent requests…"
      onClick={() => { if (owner.isContextCurrent()) setAction(owner.capture()); }}>
      Show my recent requests
    </Button> : query.isError ? <Callout tone="warning" role="alert" action={
      <Button loading={query.isFetching} onClick={() => { if (owner.isCurrent(action)) void query.refetch(); }}>Try again</Button>
    }>{historyError(query.error)}</Callout> : query.data.groups.length ? <>
      <h3 className="text-h4 text-ink">Recent requests</h3>
      <RecentRequestGroups groups={query.data.groups} />
    </>
      : <EmptyState message="No recent requests for this check-in." />}
  </section>;
}
