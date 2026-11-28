import { useEffect, useId, useRef, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { ChevronDown } from "lucide-react";

import { Tooltip } from "../../../components/ui";
import { cn } from "../../../lib/cn";
import { staffSubPathFromPath, staffTabPath } from "../staffTabs";
import { machineTypeRoute } from "../machineTypeRoutes";
import { staffNavGroups, type StaffNavGroup, type StaffNavRow } from "./staffNavItems";
import { useMachineTypeNavLinks } from "./useMachineTypeNavLinks";
import { useNavGroupsOpen } from "./useNavGroupsOpen";
// The DS sidebar motion template's hook (motion/sidebar): one indicator box slides to the current row.
import { useSlideIndicator } from "../../../../vendor/spaceworks-design-system/motion/sidebar/react/useSlideIndicator";
// The DS route-transition link (motion/route-transition): a plain click changes section inside a View Transition.
import { TransitionLink } from "../../../../vendor/spaceworks-design-system/motion/route-transition/react/TransitionLink";

export type StaffNavProps = {
  activeMakerspaceId?: number;
  activeMakerspaceSlug?: string;
  canManageMachines?: boolean;
  machineServiceEnabled?: boolean;
  printingEnabled?: boolean;
  activeTab: string;
  allowedTabs: readonly string[];
  collapsed: boolean;
  guestOnly: boolean;
  singleTenantLocked: boolean;
  unreadCount: number;
  onNavigate: (tab: string) => void;
};

/** Shows the label as a tooltip only on the icon rail, where the text is hidden. */
export function RailTip({ collapsed, label, children }: { collapsed: boolean; label: string; children: ReactNode }) {
  return collapsed ? <Tooltip content={label} side="right">{children}</Tooltip> : <>{children}</>;
}

function UnreadBadge({ count, collapsed }: { count: number; collapsed: boolean }) {
  if (count <= 0) return null;
  // The link's accessible name already carries the count, so the badge is visual only.
  return collapsed ? (
    <span aria-hidden="true" className="absolute right-2 top-2 size-2 rounded-full bg-emphasis-fill" />
  ) : (
    // DS attention counter (brand spec B/D10): Workshop Orange with its Deep Ink label.
    <span aria-hidden="true" className="shrink-0 rounded-full bg-emphasis-fill px-[7px] text-xs font-semibold leading-5 tabular-nums text-on-emphasis">
      {count > 99 ? "99+" : count}
    </span>
  );
}

type NavGroupProps = {
  group: StaffNavGroup;
  props: StaffNavProps;
  activeTypeId: number | null;
  open: boolean;
  onToggle: () => void;
};

function rowActive(row: StaffNavRow, activeTab: string, activeTypeId: number | null) {
  // Each type row owns both equipment and requests by ID. "" parses to null, so
  // "All machine types" is current only at the index; the collapsed row owns the whole tab.
  if (row.tab !== activeTab) return false;
  if (row.tab !== "machines") return true;
  if (row.subPath === undefined) return true;
  return machineTypeRoute(row.subPath).typeId === activeTypeId;
}

function NavGroup({ group, props, activeTypeId, open, onToggle }: NavGroupProps) {
  const headingId = useId();
  const listId = useId();
  const { activeMakerspaceSlug, activeTab, collapsed, guestOnly, singleTenantLocked, unreadCount, onNavigate } = props;
  // The icon rail has no headings, so every group stays open there.
  const heading = group.showHeading && !collapsed;
  const expanded = !heading || open;
  return (
    <div role="group" aria-labelledby={heading ? headingId : undefined} aria-label={heading ? undefined : group.label}>
      {heading ? (
        <button
          id={headingId}
          type="button"
          aria-expanded={expanded}
          aria-controls={listId}
          onClick={onToggle}
          className="flex w-full min-h-11 items-center justify-between gap-2 rounded-md px-2.5 text-left text-overline text-muted hover:bg-sidebar-hover hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          {group.label}
          {/* DS disclosure chevron (motion/collapse): turns over the base token. */}
          <ChevronDown aria-hidden="true" className={cn("size-3.5 shrink-0 transition-transform duration-base ease-standard", !expanded && "-rotate-90")} />
        </button>
      ) : null}
      {/* DS collapse: a group that opens unfolds (styles/motion.css). Closing stays instant: the DS closed state
          keeps the group's footprint, which would leave a blank gap in the navigation. */}
      <ul id={listId} hidden={!expanded} data-state="open" className="sw-collapse-inner flex flex-col gap-1">
        {group.rows.map((row) => {
          const { tab, label, icon: Icon } = row;
          const active = rowActive(row, activeTab, activeTypeId);
          const unread = tab === "notifications" ? unreadCount : 0;
          // The visible label leads the accessible name; the unread count is folded in after it.
          const accessibleName = unread > 0 ? `${label}, ${unread} unread` : collapsed ? label : undefined;
          return (
            <li key={`${tab}/${row.subPath ?? ""}`}>
              <RailTip collapsed={collapsed} label={label}>
                <TransitionLink
                  to={tab === "platform" ? "/admin/platform" : staffTabPath(tab, guestOnly, activeMakerspaceSlug, singleTenantLocked, row.subPath)}
                  onClick={() => onNavigate(tab)}
                  aria-current={active ? "page" : undefined}
                  aria-label={accessibleName}
                  className={cn(
                    // DS sidebar row (brand spec B, CR-SIDEBAR-01): 44px, ink on the sidebar ground, sidebar-hover;
                    // the current row is the filled sidebar-active pill with an on-accent label and a
                    // state-indicator edge. Once the sliding indicator is placed it carries that fill instead.
                    "sw-slide-item relative z-[1] flex min-h-11 items-center gap-2.5 rounded-md border text-[15px] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus [&_svg]:size-[18px] [&_svg]:shrink-0",
                    collapsed ? "justify-center px-0" : "px-2.5",
                    active ? "border-state-indicator bg-sidebar-active font-semibold text-on-accent" : "border-transparent text-ink hover:bg-sidebar-hover",
                  )}
                >
                  <Icon aria-hidden="true" />
                  {collapsed ? null : <span className="min-w-0 flex-1 truncate">{label}</span>}
                  <UnreadBadge count={unread} collapsed={collapsed} />
                </TransitionLink>
              </RailTip>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** At or under this many sidebar rows, every group starts open (no stored choice yet). */
const OPEN_BY_DEFAULT_MAX_ROWS = 8;

/** The staff console's section list: every tab this actor's role and modules allow, grouped. */
export function StaffSidebarNav(props: StaffNavProps) {
  const location = useLocation();
  const machineTypeLinks = useMachineTypeNavLinks(
    props.activeMakerspaceId, props.allowedTabs.includes("machines"),
  );
  const groups = staffNavGroups(props.allowedTabs, machineTypeLinks, props.collapsed);
  const activeRoute = machineTypeRoute(staffSubPathFromPath(location.pathname, props.guestOnly));
  const activeTypeId = props.activeTab === "machines" ? activeRoute.typeId : null;
  const { open: openGroups, stored, setGroupOpen, setOpenGroups } = useNavGroupsOpen();
  const navRef = useRef<HTMLElement>(null);
  const indicatorRef = useRef<HTMLSpanElement>(null);
  const activeGroup = groups.find((group) => group.tabs.includes(props.activeTab))?.label;
  // A short console (a desk role with a handful of tabs) gains nothing from folding, so it
  // starts fully open -- until the operator folds something, after which their stored
  // choice wins. A longer console starts folded and opens the active tab's group instead.
  const allOpen = !stored && groups.reduce((total, group) => total + group.rows.length, 0) <= OPEN_BY_DEFAULT_MAX_ROWS;
  const isOpen = (label: string) => allOpen || openGroups.has(label);
  const toggle = (label: string) => {
    if (allOpen) setOpenGroups(groups.map((group) => group.label).filter((other) => other !== label));
    else setGroupOpen(label, !openGroups.has(label));
  };
  useSlideIndicator(navRef, indicatorRef, '[aria-current="page"].sw-slide-item', `${props.activeTab}/${activeTypeId}/${props.collapsed}`);
  // Landing on a tab inside a folded group (a link, a refresh) opens it.
  useEffect(() => {
    if (activeGroup && !allOpen) setGroupOpen(activeGroup, true);
  }, [activeGroup, allOpen, setGroupOpen]);
  return (
    <nav ref={navRef} aria-label="Staff sections" className={cn("relative flex flex-col", props.collapsed ? "gap-2" : "gap-4")}>
      <span ref={indicatorRef} aria-hidden="true" className="sw-indicator rounded-md border border-state-indicator bg-sidebar-active" />
      {groups.map((group, index) => (
        <div key={group.label} className={cn(props.collapsed && index > 0 && "border-t border-line pt-2")}>
          <NavGroup
            group={group}
            props={props}
            activeTypeId={activeTypeId}
            open={isOpen(group.label)}
            onToggle={() => toggle(group.label)}
          />
        </div>
      ))}
    </nav>
  );
}
