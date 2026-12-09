import { Link } from "react-router-dom";

import { MakerspaceSiteHeader } from "../../components/chrome/PublicHeaders";
import { PublicContainer, PublicShell } from "../../components/chrome/PublicShell";
import { MakerspaceBrand } from "../../components/MakerspaceBrand";
import { Card, EmptyState, PageHeader, Skeleton, buttonClasses } from "../../components/ui";
import { featureEnabled } from "../../lib/features";
import { useModules } from "../../lib/modules";
import { getSessionGeneration } from "../../lib/apiSession";
import { RequestAccountNotice } from "../requests/RequestAccountNotice";
import { useRequestAccount } from "../requests/useRequestAccount";
import { PublicSelfCheckoutView } from "./PublicSelfCheckoutView";
import { PublicSignInCallout, memberSignInHref } from "./PublicSignInCallout";
import { StartPresenceAction } from "./StartPresenceAction";
import { useMakerspacePublic } from "./useMakerspacePublic";
import { usePublicToolReturnAccess } from "./usePublicToolReturnAccess";
import { usePublicSession } from "./usePublicSession";

export function PublicSelfCheckoutPage() {
  const space = useMakerspacePublic();
  const { tenant, makerspaceSlug, tenantPath, bootstrapQuery, bootstrap, displayName } = space;
  const { moduleEnabled } = useModules();
  const features = tenant.mode === "single" ? tenant.bootstrap?.features ?? [] : bootstrap?.features ?? [];
  const requiresCheckin = bootstrap?.makerspace.request_access === "checked_in";
  // Off the check-in roster the backend demands membership, waiver and presence, which
  // nobody can hold with `membership` off, so the feature alone does not make it usable.
  const enabled =
    featureEnabled(features, "inventory.self_checkout") &&
    (requiresCheckin || moduleEnabled("membership"));
  // Off the roster the loan is the signed-in member's own.
  const ready = !bootstrapQuery.isLoading && !bootstrapQuery.isError;
  const signInAvailable = moduleEnabled("member_accounts") || moduleEnabled("membership");
  const session = usePublicSession(makerspaceSlug, ready && !requiresCheckin);
  const account = useRequestAccount(ready && session.authenticated, bootstrap?.makerspace.id);
  const returnAccess = usePublicToolReturnAccess(makerspaceSlug, ready && (!enabled || account.restricted)
    && !requiresCheckin && session.authenticated && !account.loading && !account.blocked);
  const returnOnly = account.restricted || (!enabled && (requiresCheckin || returnAccess.allowed));
  const waitingForReturnAccess = !enabled && !requiresCheckin && signInAvailable &&
    (!session.settled || returnAccess.pending);
  const needsSignIn = !requiresCheckin && session.signedOut && (enabled || signInAvailable);
  const checkingSignIn = !requiresCheckin && enabled && !session.settled;
  const needsReturnPresence = returnOnly && !requiresCheckin && returnAccess.allowed && returnAccess.active === false;
  const showCheckout = !checkingSignIn && !account.loading && !account.blocked && !needsReturnPresence && (account.restricted
    ? requiresCheckin || (returnAccess.allowed && returnAccess.active) : enabled || returnOnly);
  const memberHref = memberSignInHref(space.header.homePath, moduleEnabled("member_accounts"));

  return (
    <PublicShell header={<MakerspaceSiteHeader {...space.header} moduleEnabled={moduleEnabled} page={returnOnly ? "Tool return" : "Tool checkout"} />}>
      <PublicContainer width="sm">
        <PageHeader
          kicker={returnOnly ? "Public tool return" : "Public tool checkout"}
          title={<MakerspaceBrand name={displayName} logoUrl={bootstrap?.makerspace?.logo_url} size="lg" />}
          description={returnOnly
            ? "Add a return photo and scan the label on the tool you checked out."
            : "Scan a physical tool label to check it out or return it."}
        />

        <div className="mt-8">
          {bootstrapQuery.isLoading || (ready && waitingForReturnAccess) ? (
            <Card aria-busy="true" aria-label="Loading checkout access" className="space-y-3">
              <Skeleton className="h-10 w-full rounded-full" />
              <Skeleton className="h-24 w-full" />
              <Skeleton className="h-11 w-full rounded-full" />
            </Card>
          ) : null}

          {bootstrapQuery.isError ? (
            <EmptyState tone="error" title="Checkout access didn't load" description="Try again in a moment." />
          ) : null}

          {ready ? <RequestAccountNotice account={account} /> : null}
          {ready && checkingSignIn ? <p role="status">Checking your sign-in…</p> : null}
          {ready && needsReturnPresence ? <StartPresenceAction slug={makerspaceSlug} purpose="photo"
            onStarted={() => { void returnAccess.refresh(); }} /> : null}
          {ready && account.restricted && returnAccess.pending ? <p role="status">Checking return options…</p> : null}
          {ready && account.restricted && !account.blocked && !showCheckout && !needsReturnPresence && !returnAccess.pending ? (
            <p className="mt-3 text-body-ui text-ink-secondary">{returnAccess.allowed && memberHref
              ? <Link className="font-semibold underline" to={memberHref}>Open member area to return an outstanding tool</Link>
              : "Hand items back at the makerspace desk."}</p>
          ) : null}
          {ready && !account.loading && !account.blocked && !enabled && !returnOnly && !waitingForReturnAccess && !needsSignIn ? (
            <EmptyState
              title="Self-checkout is not enabled for this makerspace."
              description="Browse the inventory and send a borrow request instead."
              action={<Link className={buttonClasses({ variant: "secondary" })} to={tenantPath()}>Back to inventory</Link>}
            />
          ) : null}

          {ready && needsSignIn ? (
            <PublicSignInCallout href={memberHref}>
              {enabled ? "Self-checkout is recorded under your member account." : "Sign in to return an outstanding tool."}
            </PublicSignInCallout>
          ) : null}

          {ready && showCheckout && !needsSignIn ? (
            <PublicSelfCheckoutView
              key={JSON.stringify([makerspaceSlug, getSessionGeneration(), requiresCheckin, returnOnly])}
              makerspaceSlug={makerspaceSlug} requiresCheckin={requiresCheckin} returnOnly={returnOnly}
              sessionReady={session.settled && session.authenticated} />
          ) : null}
        </div>
      </PublicContainer>
    </PublicShell>
  );
}
