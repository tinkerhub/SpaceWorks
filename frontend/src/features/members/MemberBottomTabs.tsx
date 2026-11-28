import type { ReactNode } from "react";
import { Activity, ClipboardList, CreditCard, House, KeyRound, UserRound } from "lucide-react";

import { BottomTabBar } from "../../components/chrome/BottomTabBar";

const ICONS: Record<string, ReactNode> = {
  overview: <House />,
  requests: <ClipboardList />,
  activity: <Activity />,
  profile: <UserRound />,
  payments: <CreditCard />,
  account: <KeyRound />,
};

/**
 * The member area's phone navigation (DS S16, UX-9.9): the same gated sections as the tab list,
 * as bottom tabs; past five, the rest sit under "More". Each one is the `?tab=` URL of its section.
 */
export function MemberBottomTabs({ tabs, value }: { tabs: { value: string; label: string }[]; value: string }) {
  return (
    <BottomTabBar
      label="Member area sections"
      tabs={tabs.map((tab) => ({
        key: tab.value,
        label: tab.label,
        icon: ICONS[tab.value],
        to: tab.value === "overview" ? "?" : `?tab=${tab.value}`,
        current: tab.value === value,
      }))}
    />
  );
}
