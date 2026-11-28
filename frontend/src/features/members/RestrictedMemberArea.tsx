import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOut } from "lucide-react";

import { Button, Callout, Card, EmptyState, ErrorText, Skeleton, useToast } from "../../components/ui";
import { logout, memberRequest, StructuredApiError } from "../../lib/api";
import { getSessionGeneration } from "../../lib/apiSession";
import { PublicSelfCheckoutView } from "../inventory/PublicSelfCheckoutView";
import { HardwareRequestItems } from "../requests/HardwareRequestItems";
import { fetchOwnRequests, ownRequestsKey, type OwnHardwareRequest } from "../requests/requestsApi";
import { presenceStartLocation } from "./geolocation";
import type { Presence } from "./MemberAreaSections";

/** The server's answer for any route outside a RESTRICTED member's return-only session. */
export function isAccountRestricted(error: unknown) {
  return error instanceof StructuredApiError && error.status === 403 && error.code === "account_restricted";
}

const HELD = new Set(["issued", "partially_returned"]);

/**
 * What a RESTRICTED member sees instead of the member area. Their session can read their
 * own requests, keep presence, return their own self-checkout loan and sign out -- nothing
 * else -- so this page offers exactly that and nothing that would only 403.
 */
export function RestrictedMemberArea({ slug, selfCheckoutOn, geofence, onSignedOut }: {
  slug: string; selfCheckoutOn: boolean; geofence: boolean; onSignedOut: () => void;
}) {
  const client = useQueryClient();
  const { showToast } = useToast();
  const [signingOut, setSigningOut] = useState(false);
  const loans = useQuery({
    queryKey: ownRequestsKey(slug, getSessionGeneration(), "hardware", 1),
    queryFn: ({ signal }) => fetchOwnRequests(slug, "hardware", 1, signal),
    enabled: Boolean(slug), retry: false,
  });
  const presence = useQuery({
    queryKey: ["member", slug, "presence"],
    queryFn: () => memberRequest<Presence>(`/public/${slug}/presence-sessions/current`),
    enabled: Boolean(slug) && selfCheckoutOn, retry: false,
  });
  const start = useMutation({
    mutationFn: async () => memberRequest(`/public/${slug}/presence-sessions`, {
      method: "POST",
      body: JSON.stringify({ duration_minutes: 120, ...(await presenceStartLocation(geofence) ?? {}) }),
    }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["member", slug, "presence"] }),
  });
  const held = (loans.data?.results ?? []).filter(
    (row): row is OwnHardwareRequest => "items" in row && HELD.has(row.status));
  const signOut = async () => {
    setSigningOut(true);
    try { await logout(); } catch (error) {
      showToast(error instanceof Error ? error.message : "Signed out on this device only.", { tone: "warning" });
    } finally { setSigningOut(false); onSignedOut(); }
  };

  return <div className="flex flex-col gap-6">
    <Callout tone="warning" role="alert" title="Your access is restricted">
      <p>You can only return items you have. Borrowing, requests, events and the rest of the member
        area are paused until staff restore your access. Contact makerspace staff if you think this is a mistake.</p>
    </Callout>
    <section aria-label="Items you have" className="space-y-3">
      <h2 className="text-h4 text-ink">Items you have</h2>
      {loans.isPending && slug ? <Card aria-busy="true" aria-label="Loading your items"><Skeleton className="h-16 w-full" /></Card>
        : loans.isError ? <ErrorText message="Your items couldn't be loaded. Try again in a moment." />
        : held.length ? <ul className="space-y-3">{held.map((row) => <li key={row.public_token}>
          <Card><HardwareRequestItems items={row.items} /></Card></li>)}</ul>
        : <EmptyState title="Nothing to return" description="You have no items out under this account here." />}
    </section>
    {selfCheckoutOn ? <section aria-label="Return an item" className="space-y-3">
      <h2 className="text-h4 text-ink">Return an item</h2>
      {presence.data && !presence.data.active ? <Callout tone="info" role="status" title="Check in at the space first">
        <p>Returning a tool needs an active presence session at the space.</p>
        <Button className="mt-3" size="sm" loading={start.isPending} loadingLabel="Starting…" onClick={() => start.mutate()}>
          Start 2-hour presence
        </Button>
        {start.error ? <div className="mt-3"><ErrorText message={start.error.message} /></div> : null}
      </Callout> : null}
      <PublicSelfCheckoutView key={JSON.stringify([slug, getSessionGeneration()])} makerspaceSlug={slug}
        requiresCheckin={false} sessionReady returnOnly />
    </section> : <p className="text-body-ui text-ink-secondary">Hand items back at the makerspace desk.</p>}
    <div><Button startIcon={<LogOut />} loading={signingOut} onClick={() => { void signOut(); }}>Sign out</Button></div>
  </div>;
}
