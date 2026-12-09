import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { LogOut } from "lucide-react";
import { Link } from "react-router-dom";

import { Button, Callout, ErrorText, buttonClasses, useToast } from "../../components/ui";
import { logout, memberRequest, StructuredApiError } from "../../lib/api";
import { getSessionGeneration } from "../../lib/apiSession";
import { PublicSelfCheckoutView } from "../inventory/PublicSelfCheckoutView";
import { usePublicToolReturnAccess } from "../inventory/usePublicToolReturnAccess";
import { HeldHardwareRequests } from "../requests/HeldHardwareRequests";
import { presenceStartLocation } from "./geolocation";

/** The server's answer for any route outside a RESTRICTED member's return-only session. */
export function isAccountRestricted(error: unknown) {
  return error instanceof StructuredApiError && error.status === 403 && error.code === "account_restricted";
}

/**
 * What a RESTRICTED member sees instead of the member area. Their session can read their
 * own requests, keep presence, return their own self-checkout loan and sign out -- nothing
 * else -- so this page offers exactly that and nothing that would only 403.
 */
export function RestrictedMemberArea({ slug, hardwareOn, geofence, checkinReturnHref, onSignedOut }: {
  slug: string; hardwareOn: boolean; geofence: boolean; checkinReturnHref?: string; onSignedOut: () => void;
}) {
  const { showToast } = useToast();
  const [signingOut, setSigningOut] = useState(false);
  const returnAccess = usePublicToolReturnAccess(slug, Boolean(slug) && !checkinReturnHref);
  const start = useMutation({
    mutationFn: async () => memberRequest(`/public/${slug}/presence-sessions`, {
      method: "POST",
      body: JSON.stringify({ duration_minutes: 120, ...(await presenceStartLocation(geofence) ?? {}) }),
    }),
    onSuccess: () => { void returnAccess.refresh(); },
  });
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
    {hardwareOn && slug ? <HeldHardwareRequests slug={slug} generation={getSessionGeneration()} /> : null}
    {checkinReturnHref ? <div><Link className={buttonClasses({ variant: "secondary" })}
      to={checkinReturnHref}>Return a tool with check-in</Link></div>
      : returnAccess.allowed ? <section aria-label="Return an item" className="space-y-3">
      <h2 className="text-h4 text-ink">Return an item</h2>
      {returnAccess.active === false ? <Callout tone="info" role="status" title="Check in at the space first">
        <p>Returning a tool needs an active presence session at the space.</p>
        <Button className="mt-3" size="sm" loading={start.isPending} loadingLabel="Starting…" onClick={() => start.mutate()}>
          Start 2-hour presence
        </Button>
        {start.error ? <div className="mt-3"><ErrorText message={start.error.message} /></div> : null}
      </Callout> : null}
      {returnAccess.active ? <PublicSelfCheckoutView key={JSON.stringify([slug, getSessionGeneration()])}
        makerspaceSlug={slug} requiresCheckin={false} sessionReady returnOnly /> : null}
    </section> : returnAccess.pending ? <p role="status">Checking return options…</p>
      : <p className="text-body-ui text-ink-secondary">Hand items back at the makerspace desk.</p>}
    <div><Button startIcon={<LogOut />} loading={signingOut} onClick={() => { void signOut(); }}>Sign out</Button></div>
  </div>;
}
