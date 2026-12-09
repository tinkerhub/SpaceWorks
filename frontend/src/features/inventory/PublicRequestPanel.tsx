import { useState } from "react";
import { Link } from "react-router-dom";

import { Button, Callout, Card, buttonClasses } from "../../components/ui";
import { getSessionGeneration } from "../../lib/apiSession";
import type { RequestCartItem } from "../../types/inventory";
import { PublicBorrowCompletion, PublicBorrowRequest, type BorrowCompletion } from "./PublicBorrowRequest";
import { useAuthActionOwner } from "../auth/useAuthActionOwner";
import { RequestAccountNotice } from "../requests/RequestAccountNotice";
import { useRequestAccount } from "../requests/useRequestAccount";
import { PublicRequestHeader, type DeskIdentity } from "./PublicRequestHeader";
import { useBorrowMembership } from "./useBorrowMembership";
import { useCheckinProvider } from "./useCheckinProvider";
import { PublicSelfCheckoutView } from "./PublicSelfCheckoutView";
import { PublicSignInCallout } from "./PublicSignInCallout";
import { usePublicToolReturnAccess } from "./usePublicToolReturnAccess";
import { usePublicSession } from "./usePublicSession";
import { PublicToolScanPanel } from "./PublicToolScanPanel";
import { RequestDeskTabs, type ActiveTab } from "./RequestDeskTabs";
import { StartPresenceAction } from "./StartPresenceAction";

type PublicRequestPanelProps = {
  items: RequestCartItem[];
  makerspaceSlug: string;
  makerspaceId?: number;
  onClear: (admitted?: RequestCartItem[]) => void;
  disabled?: boolean;
  // The makerspace's policy, not the caller's state. Present only when the space opted
  // into account-less borrow requests.
  requestAccess?: "anyone" | "checked_in";
  // Whether the `membership` module is on: it decides between the `members` and
  // `accounts` policies when `requestAccess` is absent, and whether self-checkout can
  // work at all off the check-in roster (it needs membership, waiver and presence).
  membershipOn?: boolean;
  // The `inventory.self_checkout` feature. Off (or unusable) hides the scan tab.
  selfCheckout?: boolean;
  // The `member_accounts` module: whether a signed-out visitor has anywhere to sign in, and
  // where that is. Off, the only accounts are staff accounts.
  memberAccountsOn?: boolean;
  memberAreaHref?: string;
  requestStatusHref?: string;
  checkoutHref?: string;
};

export function PublicRequestPanel(props: PublicRequestPanelProps) {
  const session = usePublicSession(props.makerspaceSlug, props.requestAccess !== "checked_in" && !props.disabled);
  // The public selection is outside this boundary and may survive same-Maker sign-in.
  const scope = JSON.stringify([props.makerspaceSlug, getSessionGeneration(), props.requestAccess,
    props.membershipOn, props.disabled]);
  return <PublicRequestDesk key={scope} {...props} session={session} />;
}

function PublicRequestDesk({
  items, makerspaceSlug, makerspaceId, onClear, disabled = false, requestAccess, membershipOn = false,
  selfCheckout = false, memberAccountsOn = true, memberAreaHref, requestStatusHref, checkoutHref, session,
}: PublicRequestPanelProps & { session: ReturnType<typeof usePublicSession> }) {
  const completionOwner = useAuthActionOwner(makerspaceSlug);
  const [completion, setCompletion] = useState<(BorrowCompletion & { context: typeof completionOwner.context }) | null>(null);
  const [draftVisit, setDraftVisit] = useState(0);
  const visibleCompletion = completion?.context === completionOwner.context ? completion : null;
  const clearCompletion = () => { if (completionOwner.isContextCurrent()) setCompletion(null); };
  const [selectedTab, setActiveTab] = useState<ActiveTab>("borrow");
  const scanAvailable = selfCheckout && (requestAccess === "checked_in" || membershipOn);

  const { authenticated, settled: sessionSettled } = session;
  const checkedIn = requestAccess === "checked_in";
  const account = useRequestAccount(!disabled && authenticated, makerspaceId);
  const needsMembership = !disabled && membershipOn && !checkedIn && authenticated &&
    !account.loading && !account.blocked && !account.restricted && !account.claim;
  const membership = useBorrowMembership(makerspaceSlug, needsMembership);
  const membershipReady = !needsMembership || (membership.isSuccess && membership.data === "eligible");
  const returnAccess = usePublicToolReturnAccess(makerspaceSlug, !disabled && (!selfCheckout || needsMembership) &&
    !checkedIn && authenticated && !account.loading && !account.blocked && !account.restricted);
  const activeTab = scanAvailable || returnAccess.allowed ? selectedTab : "borrow";
  const checkingPresence = needsMembership && returnAccess.pending;
  const needsPresence = (needsMembership || (!scanAvailable && activeTab === "scan")) && returnAccess.active === false;
  const accountLess = requestAccess === "anyone" && sessionSettled && !authenticated;
  const signedOut = !requestAccess && sessionSettled && !authenticated;
  const checkinProvider = useCheckinProvider(makerspaceSlug);
  const borrowIdentity: DeskIdentity = checkedIn ? "checkin" : accountLess ? "contact"
    : signedOut && !memberAccountsOn ? "desk" : signedOut && !membershipOn ? "signin"
      : requestAccess || !membershipOn ? "account" : "member";
  const restrictedReturnHref = checkedIn ? checkoutHref : memberAccountsOn ? memberAreaHref : checkoutHref;
  const startPresence = needsPresence ? <StartPresenceAction slug={makerspaceSlug}
    purpose={activeTab === "borrow" ? "borrow" : "photo"} onStarted={() => { void returnAccess.refresh(); }} /> : null;
  const membershipNotice = membership.isPending ? <p role="status">Checking membership…</p>
    : membership.isError ? <Callout role="alert" title="Membership couldn't be checked"
      action={<Button onClick={() => void membership.refetch()}>Try again</Button>} />
    : <Callout title={membership.data === "membership_required" ? "An active membership is required" : "Accept the current waiver"}
      action={memberAccountsOn && memberAreaHref ? <Link className={buttonClasses({ variant: "secondary" })}
        to={memberAreaHref}>Open member area</Link> : undefined}>
      {memberAccountsOn && memberAreaHref ? "Open the member area to check your borrowing access."
        : "Ask staff at the makerspace desk about borrowing access."}
    </Callout>;

  return (
    <aside className="min-w-0 space-y-4">
      {disabled ? (
        <Card>
          <p className="text-body-ui text-ink-muted">Requests</p>
          <h2 className="mt-1 text-h4 text-ink">Unavailable</h2>
          <p className="mt-2 text-body-ui text-ink-secondary">This makerspace is publishing inventory without public requests.</p>
          {checkoutHref && (checkedIn || authenticated || memberAccountsOn) ? <Link
            className={buttonClasses({ variant: "quiet", className: "mt-3" })} to={checkoutHref}>Return an outstanding tool</Link> : null}
        </Card>
      ) : account.loading || account.blocked || account.restricted ? (
        <>
          <RequestAccountNotice account={account} />
          {account.restricted && !account.blocked && restrictedReturnHref ? (
            <Link className={buttonClasses({ variant: "secondary" })}
              to={restrictedReturnHref}>Return a tool</Link>
          ) : null}
        </>
      ) : (
        <>
          <PublicRequestHeader appearsIn={checkinProvider.appearsIn} tab={activeTab}
            identity={activeTab === "scan" ? (checkedIn ? "checkin" : "member") : borrowIdentity}
            requestAccess={requestAccess} authenticated={authenticated} returnOnly={activeTab === "scan" && !scanAvailable}
            signInHref={activeTab === "borrow" && signedOut && memberAccountsOn ? memberAreaHref : undefined} />
          {!checkedIn && !sessionSettled && activeTab === "borrow" ? <p role="status">Checking your sign-in…</p> : null}
          {scanAvailable || returnAccess.allowed ? <RequestDeskTabs activeTab={activeTab} onChange={setActiveTab} returnOnly={!scanAvailable} /> : null}
          <div className="min-w-0">
            {activeTab === "borrow" ? (
              <div id="public-request-borrow-panel">
                {membershipReady ? <PublicBorrowRequest key={draftVisit} slug={makerspaceSlug} items={items} identity={borrowIdentity}
                  checkedIn={checkedIn} accountLess={accountLess}
                  ready={!signedOut && !checkingPresence && !needsPresence && (checkedIn || sessionSettled)}
                  showCheckinHistory={!account.claim}
                  onClear={onClear} onNewDraft={clearCompletion}
                  onComplete={(response, tokenOnly, persistence) => {
                    if (completionOwner.isContextCurrent()) setCompletion({ response, tokenOnly, persistence, context: completionOwner.context });
                  }} /> : membershipNotice}
                {membershipReady ? checkingPresence ? <p role="status">Checking presence…</p> : startPresence : null}
                {visibleCompletion ? <PublicBorrowCompletion completion={visibleCompletion} checkedIn={checkedIn} statusHref={requestStatusHref}
                  onStart={() => {
                    if (!completionOwner.isContextCurrent()) return;
                    clearCompletion(); setDraftVisit((current) => current + 1);
                  }} /> : null}
              </div>
            ) : null}
            {!scanAvailable && checkedIn && checkoutHref ? <Link className={buttonClasses({ variant: "quiet" })} to={checkoutHref}>Return a tool</Link> : null}
            {activeTab === "scan" ? (
              <div id="public-request-scan-panel">
                {!membershipReady ? membershipNotice
                  : checkingPresence ? <p role="status">Checking presence…</p>
                  : needsPresence ? startPresence
                  : !scanAvailable ? <PublicSelfCheckoutView makerspaceSlug={makerspaceSlug} requiresCheckin={false} sessionReady returnOnly />
                  : checkedIn || (sessionSettled && authenticated) ? <PublicToolScanPanel makerspaceSlug={makerspaceSlug} requiresCheckin={checkedIn} />
                    : sessionSettled ? <PublicSignInCallout href={memberAccountsOn ? memberAreaHref : undefined}>Sign in to check out or return tools.</PublicSignInCallout>
                      : <p role="status">Checking your sign-in…</p>}
              </div>
            ) : null}
          </div>
        </>
      )}
    </aside>
  );
}
