import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Ellipsis } from "lucide-react";

import { cn } from "../../lib/cn";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "../ui";

export type BottomTab = {
  key: string;
  label: string;
  icon: ReactNode;
  to: string;
  current: boolean;
  /** Accessible name when the label alone is not enough ("Inbox, 3 unread"). */
  accessibleName?: string;
  /** Visual counter; the accessible name must already carry the number. */
  badge?: number;
  onSelect?: () => void;
};

/** DS UX-9.9: five or fewer destinations; a sixth and later go under "More" as the fifth tab. */
export const BOTTOM_TAB_LIMIT = 5;

const itemClasses =
  "relative flex min-h-11 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-md px-1 text-xs focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus [&_svg]:size-5 [&_svg]:shrink-0";

function TabFace({ tab }: { tab: Pick<BottomTab, "icon" | "label" | "badge" | "current"> }) {
  return (
    <>
      {/* The current tab is marked by weight and a bar as well as colour (UX-1.6). */}
      {tab.current ? <span aria-hidden="true" className="absolute inset-x-3 top-0 h-0.5 rounded-full bg-accent" /> : null}
      <span aria-hidden="true" className="relative inline-flex">
        {tab.icon}
        {tab.badge && tab.badge > 0 ? (
          <span className="absolute -right-2.5 -top-1.5 rounded-full bg-emphasis-fill px-1 text-[11px] font-semibold leading-4 tabular-nums text-on-emphasis">
            {tab.badge > 99 ? "99+" : tab.badge}
          </span>
        ) : null}
      </span>
      <span className="max-w-full truncate">{tab.label}</span>
    </>
  );
}

/**
 * The phone navigation of a shell with five or fewer destinations (DS UX-9.9, ux-spec §2.5 and S16):
 * a 64px bar fixed to the bottom edge, icon plus label, 44px targets, clear of the home indicator
 * (UX-2.9). Past five, the first four stay and the rest sit under "More". The page using it must
 * pad its own bottom by `BOTTOM_TAB_BAR_SPACE` so the bar never covers the last row.
 */
export function BottomTabBar({ label, tabs }: { label: string; tabs: BottomTab[] }) {
  const overflow = tabs.length > BOTTOM_TAB_LIMIT;
  const shown = overflow ? tabs.slice(0, BOTTOM_TAB_LIMIT - 1) : tabs;
  const more = overflow ? tabs.slice(BOTTOM_TAB_LIMIT - 1) : [];
  const moreCurrent = more.some((tab) => tab.current);
  return (
    <nav
      aria-label={label}
      data-bottom-tabs=""
      className="fixed inset-x-0 bottom-0 z-40 border-t border-line bg-sidebar pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]"
    >
      <ul className="mx-auto flex h-16 max-w-[640px] items-stretch gap-2 px-2 py-1.5">
        {shown.map((tab) => (
          <li key={tab.key} className="flex min-w-0 flex-1">
            <Link
              to={tab.to}
              onClick={tab.onSelect}
              aria-current={tab.current ? "page" : undefined}
              aria-label={tab.accessibleName}
              className={cn(itemClasses, tab.current ? "font-semibold text-accent-ink" : "text-ink hover:bg-sidebar-hover")}
            >
              <TabFace tab={tab} />
            </Link>
          </li>
        ))}
        {more.length ? (
          <li className="flex min-w-0 flex-1">
            <Menu>
              <MenuTrigger
                aria-label={moreCurrent ? `More, current: ${more.find((tab) => tab.current)?.label}` : "More"}
                className={cn(itemClasses, moreCurrent ? "font-semibold text-accent-ink" : "text-ink hover:bg-sidebar-hover", "data-[state=open]:bg-sidebar-hover")}
              >
                <TabFace tab={{ icon: <Ellipsis />, label: "More", current: moreCurrent }} />
              </MenuTrigger>
              <MenuContent side="top" align="end">
                {more.map((tab) => (
                  <MenuItem key={tab.key} asChild icon={tab.icon} onSelect={tab.onSelect}>
                    <Link to={tab.to} aria-current={tab.current ? "page" : undefined} aria-label={tab.accessibleName}>
                      {tab.label}
                    </Link>
                  </MenuItem>
                ))}
              </MenuContent>
            </Menu>
          </li>
        ) : null}
      </ul>
    </nav>
  );
}

/** Bottom padding for content above the bar: its 64px plus the home-indicator inset. */
export const BOTTOM_TAB_BAR_SPACE = "pb-[calc(5rem+env(safe-area-inset-bottom))]";
