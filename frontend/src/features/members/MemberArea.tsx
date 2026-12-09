import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";

import type { ArchivedPaymentSummary, MembershipOutcome, MembershipPolicyEnum } from "../../generated/api";
import { bootstrapTenant, memberRequest, publicV1Request, refreshAccessToken, StructuredApiError } from "../../lib/api";
import { NotFoundPage } from "../../components/NotFoundPage";
import { MakerspaceSiteHeader, PlatformSiteHeader } from "../../components/chrome/PublicHeaders";
import { PublicContainer, PublicShell } from "../../components/chrome/PublicShell";
import { Button, Callout, ErrorText, Loader, Spinner, useToast } from "../../components/ui";
import { moduleEnabled } from "../../lib/modules";
import { hasOidcBrowserCallback } from "../auth/socialSdk";
import { MemberEmailVerification } from "./MemberEmailVerification";
import { AccountCard } from "../account/AccountCard";
import { MemberAuthPanel } from "./MemberAuthPanel";
import { MemberPasswordRequired } from "./MemberAccountSection";
import { JoinMembershipCta } from "./JoinMembershipCta";
import { presenceStartLocation } from "./geolocation";
import type { MemberActivity } from "./MemberActivity";
import { ArchivedPaymentsNotice, MemberHeaderCard, type Membership, type Presence, type Waiver } from "./MemberAreaSections";
import { MemberAreaTabs } from "./MemberAreaTabs";
import { isAccountRestricted, RestrictedMemberArea } from "./RestrictedMemberArea";
import type { ClaimableInvitation } from "./MemberReferrals";
import type { MemberPayment } from "./MemberPayments";

type Memberships = { memberships: Membership[]; requests: { makerspace: { slug: string; name: string }; state: string; kind: string; claimed?: boolean }[] };
type Invitations = { invitations: ClaimableInvitation[] };
type Profile = { username: string; email?: string; email_verified: boolean; must_change_password: boolean };
type ReferralOutcome = { state: "invited" };
type ClaimOutcome = { id: number; outcome: "active" | "pending_approval" };
function message(error: unknown) {
  if (signInNeeded(error)) return "Sign in to manage your membership.";
  return error instanceof Error ? error.message : "Couldn't complete that action.";
}

function signInNeeded(error: unknown) {
  return error instanceof StructuredApiError && error.status === 401;
}

/** Being signed out is a state to act on, not a failure: it reads as neutral information. */
function ErrorOrSignIn({ error }: { error: unknown }) {
  return signInNeeded(error)
    ? <Callout tone="info" role="status">{message(error)}</Callout>
    : <ErrorText message={message(error)} />;
}

/**
 * The member area exists only where member accounts do. A makerspace that resolved and has
 * `member_accounts` off is a 404, like every other off-module page: its only accounts are
 * staff accounts, managed in the console, so nothing here (sign-in, membership card,
 * presence, invitations) would be true. Only a FAILED bootstrap falls through, because
 * that is how a member holding nothing but an archived space reaches the archived-payments
 * link (see `MemberAreaArchivedLink.test.tsx` and INVARIANTS "archival vs member money").
 */
export function MemberArea() {
  const { slug = "" } = useParams();
  const bootstrap = useQuery({ queryKey: ["member", slug, "bootstrap"], queryFn: () => bootstrapTenant({ slug: slug || undefined }), retry: false });
  // `isFetched`, not `isLoading`: the content invalidates `["member"]` on mount, and a
  // refetch of a FAILED bootstrap (central `/member`) goes back to pending -- gating on that
  // would unmount the content, whose mount invalidates again, forever.
  if (!bootstrap.isFetched) return <main className="grid min-h-dvh place-items-center bg-subtle"><Loader label="Loading member area" /></main>;
  if (bootstrap.data && !moduleEnabled(bootstrap.data.modules, "member_accounts")) return <NotFoundPage />;
  return <MemberAreaContent />;
}

function MemberAreaContent() {
  const { slug = "" } = useParams();
  const navigate = useNavigate();
  const client = useQueryClient();
  const { showToast } = useToast();
  const [returningFromProvider] = useState(hasOidcBrowserCallback);
  const [restoring, setRestoring] = useState(!returningFromProvider);
  const [showSignIn, setShowSignIn] = useState(returningFromProvider);
  useEffect(() => {
    // The provider callback establishes its own session. A cookie refresh could race it.
    if (returningFromProvider) return;
    refreshAccessToken().then(() => client.invalidateQueries({ queryKey: ["member"] })).finally(() => setRestoring(false));
  }, [client, returningFromProvider]);
  const bootstrap = useQuery({ queryKey: ["member", slug, "bootstrap"], queryFn: () => bootstrapTenant({ slug: slug || undefined }), retry: false });
  const resolvedSlug = slug || bootstrap.data?.makerspace.slug || "";
  const makerspaceId = bootstrap.data?.makerspace.id ?? -1;
  // Payments (receipts, history, archived payments) and staff-invitation claims are the
  // deliberate survivors (`test_offstate_d3_survivors.SURVIVORS`). The membership card,
  // waiver and presence are `membership`'s own surfaces and go with it.
  const membershipOn = moduleEnabled(bootstrap.data?.modules, "membership");
  const eventsOn = moduleEnabled(bootstrap.data?.modules, "events");
  // Present only when the deployment switched member accounts off. Then the only accounts
  // are staff accounts: no member sign-in, no email-verification chip and no member tabs.
  // What remains is the archived-payments link, whose page keeps its own sign-in.
  const config = useQuery({ queryKey: ["public-config"], queryFn: () => publicV1Request<{ member_accounts?: { enabled: boolean } }>("/config"), retry: false, staleTime: Infinity });
  const memberAccounts = config.data?.member_accounts?.enabled !== false;
  // Account reads wait for the session restore above: fired first, they race the refresh-cookie
  // exchange and 401 for a member who is in fact signed in.
  const sessionReady = !restoring && !(returningFromProvider && showSignIn);
  const memberships = useQuery({ queryKey: ["member", "memberships"], queryFn: () => memberRequest<Memberships>("/memberships/me"), enabled: sessionReady, retry: false });
  const unauthenticated = memberships.error instanceof StructuredApiError && memberships.error.status === 401;
  const accountMemberships = memberships.isSuccess ? memberships.data : undefined;
  const membership = accountMemberships?.memberships.find((row) => row.makerspace.slug === resolvedSlug);
  const active = membership?.membership_status === "active";
  // A claimed invitation waits on a manager exactly like a join request, so it reads the same.
  const requested = accountMemberships?.requests.some((row) => row.makerspace.slug === resolvedSlug
    && (row.state === "requested" || (row.state === "invited" && row.claimed === true)));
  const profile = useQuery({ queryKey: ["member", "profile"], queryFn: () => memberRequest<Profile>("/auth/me"), enabled: Boolean(accountMemberships), retry: false });
  const invitations = useQuery({ queryKey: ["member", "invitations"], queryFn: () => memberRequest<Invitations>("/memberships/invitations"), enabled: Boolean(accountMemberships), retry: false });
  const waiver = useQuery({ queryKey: ["member", resolvedSlug, "waiver"], queryFn: () => memberRequest<Waiver>(`/member/makerspaces/${makerspaceId}/waiver`), enabled: membershipOn && makerspaceId >= 0 && active, retry: false });
  const presence = useQuery({ queryKey: ["member", resolvedSlug, "presence"], queryFn: () => memberRequest<Presence>(`/public/${resolvedSlug}/presence-sessions/current`), enabled: membershipOn && Boolean(resolvedSlug) && active, retry: false });
  const activity = useQuery({ queryKey: ["member", resolvedSlug, "activity"], queryFn: () => memberRequest<MemberActivity>(`/member/makerspaces/${makerspaceId}/activity`), enabled: membershipOn && makerspaceId >= 0 && active, retry: false });
  const paymentsKey = ["member", resolvedSlug, "payments"];
  const payments = useQuery({ queryKey: paymentsKey, queryFn: () => memberRequest<MemberPayment[]>(`/member/makerspaces/${makerspaceId}/payments`), enabled: makerspaceId >= 0 && active, retry: false });
  // Deliberately NOT gated on `memberships.data`. A member whose only makerspace is archived
  // gets an empty `/memberships/me`, and a signed-out one gets a 401 -- gating on it meant the
  // people this recovery route exists for were exactly the people who never saw the link.
  const archivedPayments = useQuery({ queryKey: ["member", "archived-payments"], queryFn: () => memberRequest<ArchivedPaymentSummary[]>("/member/archived-payments"), enabled: sessionReady, retry: false });
  // A 404 means the payments app is TOMBSTONED on this deployment, so the recovery route is
  // genuinely gone -- advertising it would hand the member a link straight to a not-found
  // page. Every other error (401 signed-out, network) still warrants the fallback.
  const archivedRemoved = archivedPayments.error instanceof StructuredApiError && archivedPayments.error.status === 404;
  const archivedUnknown = !archivedRemoved && (archivedPayments.isError || (bootstrap.isError && !archivedPayments.data?.length));
  const refresh = () => client.invalidateQueries({ queryKey: ["member"] });
  // Every mutation confirms in a toast; failures also stay visible inline below.
  const done = (text: string) => () => { showToast(text, { tone: "success" }); return refresh(); };
  const failed = (text: string) => () => showToast(text, { tone: "error" });
  const request = useMutation({ mutationFn: () => memberRequest<MembershipOutcome>(`/public/${resolvedSlug}/membership-requests`, { method: "POST", body: JSON.stringify({}) }), onSuccess: done("Membership request sent"), onError: failed("Couldn't send the request") });
  const accept = useMutation({ mutationFn: () => memberRequest(`/member/makerspaces/${makerspaceId}/waiver/accept`, { method: "POST" }), onSuccess: done("Waiver accepted"), onError: failed("Couldn't accept the waiver") });
  const start = useMutation({ mutationFn: async () => {
    const location = await presenceStartLocation(Boolean(bootstrap.data?.makerspace.geofence_enabled));
    return memberRequest(`/public/${resolvedSlug}/presence-sessions`, {
      method: "POST",
      body: JSON.stringify({ duration_minutes: 120, ...(location ?? {}) }),
    });
  }, onSuccess: done("Presence started"), onError: failed("Couldn't start presence") });
  const end = useMutation({ mutationFn: () => memberRequest(`/public/${resolvedSlug}/presence-sessions/current/end`, { method: "POST" }), onSuccess: done("Presence ended"), onError: failed("Couldn't end presence") });
  const refer = useMutation({ mutationFn: (inviteEmail: string) => memberRequest<ReferralOutcome>(`/member/makerspaces/${makerspaceId}/referrals`, { method: "POST", body: JSON.stringify({ invite_email: inviteEmail }) }), onSuccess: done("Referral sent"), onError: failed("Referral not sent") });
  const claim = useMutation({ mutationFn: (id: number) => memberRequest<ClaimOutcome>(`/memberships/invitations/${id}/claim`, { method: "POST" }), onSuccess: done("Invitation claimed"), onError: failed("Couldn't claim the invitation") });
  const generatePaymentLink = useMutation({
    mutationFn: (id: number) => memberRequest<{ checkout_url: string }>(`/member/makerspaces/${makerspaceId}/payments/${id}/checkout`, { method: "POST" }),
    onSuccess: (data) => { void refresh(); window.location.assign(data.checkout_url); },
    onError: (error, id) => {
      if (error instanceof StructuredApiError && error.code === "payment_rail_conflict") {
        // The older API learns the rail only when it attempts checkout.
        client.setQueryData<MemberPayment[]>(paymentsKey, (rows) => rows?.map(
          (row) => row.id === id ? { ...row, checkout_eligible: false } : row,
        ));
      }
      failed("Couldn't create a payment link")();
    },
  });
  const spaceInvitations = accountMemberships ? invitations.data?.invitations?.filter((item) => item.makerspace.slug === resolvedSlug) ?? [] : [];
  const error = bootstrap.error ?? (!unauthenticated ? memberships.error : null) ?? request.error ?? accept.error ?? start.error ?? end.error ?? activity.error ?? generatePaymentLink.error;
  const policy: MembershipPolicyEnum | undefined = bootstrap.data?.makerspace.membership_policy;
  // An invitation waiting on THIS person is accepted, not joined around: the server refuses a
  // join while one is open, and on request-to-join spaces the join could never succeed anyway.
  const pendingInvitation = active ? undefined : spaceInvitations.find((item) => item.can_claim !== false);
  // A revoked member may ask to come back; the server turns that into a request staff approve.
  const rejoining = membership?.membership_status === "revoked";
  // The join POST is refused while the membership module is off, so the call to action goes too.
  const offerJoin = membershipOn && Boolean(policy) && (!membership || rejoining) && !requested && spaceInvitations.length === 0;

  const needsVerification = Boolean(accountMemberships) && profile.data?.email_verified === false;

  function closeSignIn() {
    setShowSignIn(false);
    if (returningFromProvider) {
      // Keep React Router's search state aligned with the browser callback cleanup.
      navigate({ search: window.location.search, hash: window.location.hash }, { replace: true });
    }
  }
  if (restoring) return <main className="grid min-h-dvh place-items-center bg-subtle"><Loader label="Restoring session" /></main>;
  if (showSignIn) return <MemberAuthPanel makerspaceSlug={resolvedSlug} onCancel={closeSignIn} onAuthenticated={() => {
    closeSignIn();
    void client.invalidateQueries({ queryKey: ["member"] });
  }} />;
  if (accountMemberships && profile.data?.must_change_password) return <MemberPasswordRequired username={profile.data.username} onChanged={refresh} />;

  const space = bootstrap.data;
  const spaceName = space ? space.branding?.display_name || space.makerspace.name : undefined;
  // Without a resolved makerspace (`/member` on the central portal) there is no space to brand.
  const siteHeader = space
    ? <MakerspaceSiteHeader homePath={slug ? `/m/${slug}` : "/"} name={spaceName ?? space.makerspace.name} logoUrl={space.makerspace.logo_url} moduleEnabled={(key) => moduleEnabled(space.modules, key)} statsEnabled={space.makerspace.public_stats_enabled} page="Member area" />
    : <PlatformSiteHeader page="Member area" />;
  // reset, not invalidate: a refetch that 401s keeps the old data, which would still look signed in.
  const signedOut = () => { void client.resetQueries({ queryKey: ["member"] }); };
  const signInButton = <Button variant="secondary" onClick={() => setShowSignIn(true)}>Sign in</Button>;
  // A RESTRICTED member signs in to a return-only session; every other member read 403s.
  if (isAccountRestricted(memberships.error)) return <PublicShell header={siteHeader}><PublicContainer width="md">
    <RestrictedMemberArea slug={resolvedSlug} hardwareOn={moduleEnabled(space?.modules, "request_workflow")}
      checkinReturnHref={space?.makerspace.request_access === "checked_in" ? (slug ? `/m/${slug}/checkout` : "/checkout") : undefined}
      geofence={Boolean(space?.makerspace.geofence_enabled)} onSignedOut={signedOut} />
  </PublicContainer></PublicShell>;

  const standing = <>
    {bootstrap.isLoading ? <AccountCard title="Joining options" description={<span className="inline-flex items-center gap-2"><Spinner decorative className="size-4" />Loading makerspace joining options…</span>} /> : null}
    {bootstrap.isError ? <Callout tone={signInNeeded(bootstrap.error) ? "info" : "danger"} role={signInNeeded(bootstrap.error) ? "status" : "alert"}>{message(bootstrap.error)}</Callout> : null}
    {offerJoin && memberships.isLoading ? <AccountCard title="Join this makerspace" description={<span className="inline-flex items-center gap-2"><Spinner decorative className="size-4" />Checking your sign-in status…</span>} /> : null}
    {offerJoin && needsVerification ? (
      <MemberEmailVerification emailEnabled={Boolean(bootstrap.data?.email_enabled && profile.data?.email !== "")} onVerified={refresh} />
    ) : null}
    {offerJoin && policy && !memberships.isLoading && (!accountMemberships || profile.data?.email_verified === true) ? <JoinMembershipCta policy={rejoining && policy === "open" ? "request" : policy} signedIn={Boolean(accountMemberships)} pending={request.isPending} onJoin={() => request.mutate()} onSignIn={() => setShowSignIn(true)} /> : null}
    {pendingInvitation && !requested ? (
      <AccountCard
        title="You're invited"
        description={`${pendingInvitation.inviter ? `${pendingInvitation.inviter} invited you` : "You have an invitation"} to join ${pendingInvitation.makerspace.name}${pendingInvitation.role ? ` as ${pendingInvitation.role}` : ""}.`}
        action={<Button variant="primary" loading={claim.isPending} loadingLabel="Accepting…" onClick={() => claim.mutate(pendingInvitation.id)}>Accept invitation</Button>}
      />
    ) : null}
    {requested ? <AccountCard title="Membership request sent" description="Staff will review your request." /> : null}
    {unauthenticated && policy?.startsWith("invite") ? <p className="text-body-ui text-ink-muted">Sign in to view memberships or claim an invitation.</p> : null}
  </>;

  return (
    <PublicShell header={siteHeader}>
      <PublicContainer width="md" className="flex flex-col gap-6">
        <MemberHeaderCard
          spaceName={spaceName}
          username={accountMemberships ? profile.data?.username : undefined}
          membership={membershipOn ? membership : undefined}
          emailVerified={memberAccounts && accountMemberships ? profile.data?.email_verified : undefined}
          action={memberships.isError && memberAccounts ? signInButton : null}
        />
        {archivedPayments.data?.length ? <ArchivedPaymentsNotice known /> : null}
        {archivedUnknown ? <ArchivedPaymentsNotice known={false} /> : null}
        {error && !bootstrap.isError ? <ErrorOrSignIn error={error} /> : null}
        {accountMemberships && memberAccounts ? (
          <MemberAreaTabs
            standing={standing}
            username={profile.data?.username}
            membership={membership}
            membershipOn={membershipOn}
            eventsOn={eventsOn}
            hardwareRequestsOn={moduleEnabled(bootstrap.data?.modules, "request_workflow")}
            machineRequestsOn={moduleEnabled(bootstrap.data?.modules, "machine_service")}
            makerspaceId={makerspaceId}
            makerspaceSlug={resolvedSlug}
            waiver={waiver.data}
            presence={presence.data}
            activity={activity.data}
            payments={payments.data}
            accepting={accept.isPending}
            presenceBusy={start.isPending || end.isPending}
            canStartPresence={presence.isSuccess}
            checkoutPaymentId={generatePaymentLink.isPending ? generatePaymentLink.variables : undefined}
            onAccept={() => accept.mutate()}
            onTogglePresence={() => (presence.data?.active ? end.mutate() : start.mutate())}
            onCheckout={(paymentId) => generatePaymentLink.mutate(paymentId)}
            onSignedOut={signedOut}
            referrals={Boolean(resolvedSlug) && makerspaceId >= 0 ? {
              canRefer: active && Boolean(membership?.can_refer),
              referralsEnabled: membershipOn && active && Boolean(membership?.referrals_enabled),
              emailVerified: profile.data?.email_verified,
              invitations: spaceInvitations,
              invitationsLoading: invitations.isLoading,
              invitationError: invitations.error instanceof Error ? invitations.error : null,
              onRefer: (email) => refer.mutateAsync(email),
              onClaim: (id) => claim.mutate(id),
              isReferring: refer.isPending,
              claimingId: claim.isPending ? claim.variables : null,
              referralError: refer.error instanceof Error ? refer.error : null,
              referralSuccess: refer.data ? "Referral invitation sent." : null,
              claimError: claim.error instanceof Error ? claim.error : null,
              claimSuccess: claim.data ? claim.data.outcome === "active" ? "You are now an active member." : "Your invitation is waiting for manager approval." : null,
            } : null}
          />
        ) : <div className="flex flex-col gap-5">{standing}</div>}
      </PublicContainer>
    </PublicShell>
  );
}
