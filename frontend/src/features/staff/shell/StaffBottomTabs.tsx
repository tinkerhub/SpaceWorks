import { createElement } from "react";

import { BottomTabBar, BOTTOM_TAB_LIMIT, type BottomTab } from "../../../components/chrome/BottomTabBar";
import { staffTabPath } from "../staffTabs";
import { staffTabIcon, staffTabLabel } from "./staffNavItems";

/** DS ux-spec §2.5: the front desk's tabs in this order; anything else keeps its sidebar order after them. */
const DESK_ORDER = ["requests", "direct", "handover", "payments", "notifications"];

type StaffBottomTabsProps = {
  allowedTabs: readonly string[];
  activeTab: string;
  guestOnly: boolean;
  singleTenantLocked: boolean;
  activeMakerspaceSlug?: string;
  unreadCount: number;
  onNavigate: (tab: string) => void;
};

/** Whether a console's destinations fit the phone bottom bar (DS UX-9.9: five or fewer). */
export function fitsBottomTabs(allowedTabs: readonly string[]) {
  return allowedTabs.length > 0 && allowedTabs.length <= BOTTOM_TAB_LIMIT;
}

/**
 * The handout-only console's navigation below 1024px (DS ux-spec §2.5): one tap per destination at
 * the counter instead of opening a drawer. Built from the same allowed tabs as the sidebar, so a
 * gated tab is absent here too.
 */
export function StaffBottomTabs({ allowedTabs, activeTab, guestOnly, singleTenantLocked, activeMakerspaceSlug, unreadCount, onNavigate }: StaffBottomTabsProps) {
  const rank = (tab: string) => (DESK_ORDER.includes(tab) ? DESK_ORDER.indexOf(tab) : DESK_ORDER.length);
  const ordered = [...allowedTabs].sort((a, b) => rank(a) - rank(b));
  const tabs: BottomTab[] = ordered.map((tab) => {
    const label = staffTabLabel(tab);
    const unread = tab === "notifications" ? unreadCount : 0;
    return {
      key: tab,
      label,
      icon: createElement(staffTabIcon(tab)),
      to: staffTabPath(tab, guestOnly, activeMakerspaceSlug, singleTenantLocked),
      current: tab === activeTab,
      badge: unread,
      accessibleName: unread > 0 ? `${label}, ${unread} unread` : undefined,
      onSelect: () => onNavigate(tab),
    };
  });
  return <BottomTabBar label="Staff sections" tabs={tabs} />;
}
