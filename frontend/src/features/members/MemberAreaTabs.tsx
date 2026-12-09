import { useLocation, useSearchParams } from "react-router-dom";
import type { ComponentProps, ReactNode } from "react";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui";
import { useMediaQuery } from "../../lib/useMediaQuery";
import { MyRequestsPanel } from "../requests/MyRequestsPanel";
import { AccountCard } from "../account/AccountCard";
import { MemberAccountSection } from "./MemberAccountSection";
import { MemberActivityPanel, type MemberActivity } from "./MemberActivity";
import { MemberBottomTabs } from "./MemberBottomTabs";
import { MembershipCards, type Membership, type Presence, type Waiver } from "./MemberAreaSections";
import { MemberDirectory } from "./MemberDirectory";
import { MemberPaymentRows, type MemberPayment } from "./MemberPayments";
import { MemberProfilePanel } from "./MemberProfilePanel";
import { MemberReferrals } from "./MemberReferrals";
import { MemberVerifications } from "./MemberVerifications";
import { PartnerEvents } from "./PartnerEvents";

type MemberAreaTabsProps = {
  /** Join / request / loading cards for this makerspace, shown first on the overview. */
  standing: ReactNode;
  username?: string;
  membership?: Membership;
  membershipOn: boolean;
  eventsOn: boolean;
  hardwareRequestsOn?: boolean;
  machineRequestsOn?: boolean;
  makerspaceId: number;
  makerspaceSlug: string;
  waiver?: Waiver;
  presence?: Presence;
  activity?: MemberActivity;
  payments?: MemberPayment[];
  accepting: boolean;
  presenceBusy: boolean;
  canStartPresence: boolean;
  checkoutPaymentId?: number;
  onAccept: () => void;
  onTogglePresence: () => void;
  onCheckout: (paymentId: number) => void;
  onSignedOut: () => void;
  referrals: ComponentProps<typeof MemberReferrals> | null;
};

/**
 * Existing panels retain their mounted drafts. Private request history is mounted only
 * while selected, so leaving the tab resets consent to reveal browser capabilities.
 * The selected section is the `?tab=` URL (DS UX-9.5), and on phones the sections are
 * bottom tabs instead of the tab row (DS S16, UX-9.9).
 */
export function MemberAreaTabs(props: MemberAreaTabsProps) {
  const { membership, membershipOn, eventsOn, makerspaceId, makerspaceSlug, activity, payments, username } = props;
  const location = useLocation();
  const active = membership?.membership_status === "active";
  const showActivity = Boolean(membership) && ((membershipOn && Boolean(activity)) || (eventsOn && active));
  const showProfile = Boolean(membership) && membershipOn && active && makerspaceId >= 0;
  const showPayments = Boolean(membership && payments?.length);
  const tabs = [
    { value: "overview", label: "Overview", show: true },
    { value: "requests", label: "Requests", show: Boolean(username) && Boolean(props.hardwareRequestsOn || props.machineRequestsOn) },
    { value: "activity", label: "Activity", show: showActivity },
    { value: "profile", label: "Profile", show: showProfile },
    { value: "payments", label: "Payments", show: showPayments },
    { value: "account", label: "Account", show: Boolean(username) },
  ].filter((tab) => tab.show);
  const [params, setParams] = useSearchParams();
  const selected = params.get("tab") ?? "overview";
  const value = tabs.some((tab) => tab.value === selected) ? selected : "overview";
  const setSelected = (next: string) => setParams((current) => {
    const updated = new URLSearchParams(current);
    if (next === "overview") updated.delete("tab"); else updated.set("tab", next);
    return updated;
  });
  const phone = useMediaQuery("(max-width: 47.99rem)");
  const panel = "flex flex-col gap-5 data-[state=inactive]:hidden";

  return (
    <Tabs value={value} onValueChange={setSelected}>
      {/* On phones the bottom tabs replace this row; it stays mounted (hidden) to name the panels. */}
      <TabsList aria-label="Member area sections" className={phone ? "hidden" : undefined}>
        {tabs.map((tab) => <TabsTrigger key={tab.value} value={tab.value}>{tab.label}</TabsTrigger>)}
      </TabsList>
      <TabsContent value="overview" forceMount className={panel}>
        {props.standing}
        {membership && membershipOn ? (
          <MembershipCards
            membership={membership}
            waiver={props.waiver}
            presence={props.presence}
            accepting={props.accepting}
            presenceBusy={props.presenceBusy}
            canStartPresence={props.canStartPresence}
            onAccept={props.onAccept}
            onTogglePresence={props.onTogglePresence}
          />
        ) : null}
        {props.referrals ? <MemberReferrals {...props.referrals} /> : null}
        {membershipOn && membership && (membership.can_verify_members
          ?? (active && (membership.can_verify || membership.actions?.includes("manage_makerspace")))) && makerspaceId >= 0 ? <MemberVerifications makerspaceId={makerspaceId} /> : null}
      </TabsContent>
      {value === "requests" ? <TabsContent value="requests" className={panel}>
        <MyRequestsPanel slug={makerspaceSlug} hardwareOn={Boolean(props.hardwareRequestsOn)}
          machineOn={Boolean(props.machineRequestsOn)} memberAccountsOn
          basePath={location.pathname.startsWith("/m/") ? `/m/${encodeURIComponent(makerspaceSlug)}` : ""} />
      </TabsContent> : null}
      {showActivity ? (
        <TabsContent value="activity" forceMount className={panel}>
          {membershipOn && activity ? <MemberActivityPanel activity={activity} makerspaceId={makerspaceId} makerspaceSlug={makerspaceSlug} /> : null}
          {eventsOn && active ? <PartnerEvents makerspaceId={makerspaceId} slug={makerspaceSlug} /> : null}
        </TabsContent>
      ) : null}
      {showProfile ? (
        <TabsContent value="profile" forceMount className={panel}>
          <MemberProfilePanel makerspaceId={makerspaceId} />
          <MemberDirectory makerspaceId={makerspaceId} />
        </TabsContent>
      ) : null}
      {showPayments && payments ? (
        <TabsContent value="payments" forceMount className={panel}>
          <AccountCard title="Payments" description="Charges and receipts for this makerspace.">
            <MemberPaymentRows payments={payments} checkoutPaymentId={props.checkoutPaymentId} onCheckout={props.onCheckout} />
          </AccountCard>
        </TabsContent>
      ) : null}
      {username ? (
        <TabsContent value="account" forceMount className={panel}>
          <MemberAccountSection username={username} onSignedOut={props.onSignedOut} />
        </TabsContent>
      ) : null}
      {phone ? <MemberBottomTabs tabs={tabs} value={value} /> : null}
    </Tabs>
  );
}
