import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { ArrowLeftRight, Menu as MenuIcon, X } from "lucide-react";

import { SkipLink } from "../../../components/SkipLink";
import { SpaceWorksLogo } from "../../../components/SpaceWorksLogo";
import { Button, IconButton } from "../../../components/ui";
import { cn } from "../../../lib/cn";
import { useMediaQuery } from "../../../lib/useMediaQuery";
import type { StaffAuthUser } from "../../../lib/api";
import { AccountDialog } from "../AccountDialog";
import { useUnreadNotifications } from "../useUnreadNotifications";
import { BOTTOM_TAB_BAR_SPACE } from "../../../components/chrome/BottomTabBar";
import { StaffAccountMenu } from "./StaffAccountMenu";
import { StaffBottomTabs, fitsBottomTabs } from "./StaffBottomTabs";
import { StaffSidebar, type StaffSidebarProps } from "./StaffSidebar";
import { useSidebarCollapsed } from "./useSidebarCollapsed";

export type StaffShellProps = {
  nav: Omit<StaffSidebarProps["nav"], "activeMakerspaceId" | "unreadCount" | "onNavigate">;
  account: Omit<StaffSidebarProps["account"], "onOpenAccount">;
  activeMakerspaceId?: number;
  publicPath: string | null;
  /** Shown in the mobile top bar, where the sidebar is folded away. */
  workspaceName: string;
  user: StaffAuthUser;
  onPasswordChanged: () => void;
  onSelectTab: (tab: string) => void;
  /**
   * DS L1 `compactNav`: "bottom-tabs" for the handout-only console (ux-spec §2.5), which then trades the
   * drawer for a bottom tab bar below 1024px while its five or fewer destinations fit.
   */
  compactNav?: "drawer" | "bottom-tabs";
  children: ReactNode;
};

/**
 * Staff console chrome (DS L1 AppShell): a 256px sidebar that folds to a 72px icon rail from 1024px,
 * and below it a top bar whose menu button opens the same sidebar as a drawer (UX-5.3). The
 * front desk gets bottom tabs and a top-bar account menu there instead (UX-9.9).
 */
export function StaffShell({
  nav,
  account,
  activeMakerspaceId,
  publicPath,
  workspaceName,
  user,
  onPasswordChanged,
  onSelectTab,
  compactNav = "drawer",
  children,
}: StaffShellProps) {
  const { collapsed, toggle } = useSidebarCollapsed();
  const [sheetOpen, setSheetOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  // DS house breakpoint: the sidebar becomes a drawer below 1024px (UX-5.3).
  const desktop = useMediaQuery("(min-width: 64rem)");
  // Only a positive narrow match swaps in the bottom tabs; with no media support the drawer stays.
  const narrow = useMediaQuery("(max-width: 63.99rem)");
  const bottomTabs = compactNav === "bottom-tabs" && narrow && fitsBottomTabs(nav.allowedTabs);
  const desktopRef = useRef(desktop);
  desktopRef.current = desktop;
  const mainRef = useRef<HTMLElement>(null);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  // Set when "Account" is chosen inside the sheet: the dialog waits until the sheet has
  // closed, because a modal sheet keeps focus and pointer events to itself while it is open.
  const accountAfterSheet = useRef(false);
  // Set when a section is chosen inside the sheet: focus belongs on the new page, not back on the
  // menu button (DS UX-9.11; the route gate has already moved it to the main region).
  const navigatedFromSheet = useRef(false);
  const handoffFrame = useRef<number | null>(null);
  const mounted = useRef(false);
  function cancelAccountHandoff() {
    accountAfterSheet.current = false;
    if (handoffFrame.current !== null) cancelAnimationFrame(handoffFrame.current);
    handoffFrame.current = null;
  }
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; cancelAccountHandoff(); };
  }, []);
  useEffect(() => {
    if (desktop) {
      cancelAccountHandoff();
      setSheetOpen(false);
    }
  }, [desktop]);
  // One request for the whole shell, shared by the rail and the sheet.
  const unreadCount = useUnreadNotifications(
    activeMakerspaceId,
    Boolean(activeMakerspaceId) && nav.allowedTabs.includes("notifications"),
  );

  const sidebar = (inSheet: boolean) => (
    <StaffSidebar
      nav={{
        ...nav,
        activeMakerspaceId,
        unreadCount,
        onNavigate: (tab) => {
          cancelAccountHandoff();
          onSelectTab(tab);
          if (inSheet) { navigatedFromSheet.current = true; setSheetOpen(false); }
        },
      }}
      account={{
        ...account,
        onSignOut: () => { cancelAccountHandoff(); account.onSignOut(); },
        onOpenAccount: () => {
          cancelAccountHandoff();
          if (!inSheet) {
            setAccountOpen(true);
            return;
          }
          accountAfterSheet.current = true;
          setSheetOpen(false);
        },
        onPickMakerspace: () => {
          cancelAccountHandoff();
          if (inSheet) setSheetOpen(false);
          account.onPickMakerspace();
        },
        onSelectMakerspace: (id) => {
          cancelAccountHandoff();
          if (inSheet) setSheetOpen(false);
          account.onSelectMakerspace(id);
        },
      }}
      publicPath={publicPath}
      collapsed={inSheet ? false : collapsed}
      onToggleCollapsed={inSheet ? undefined : toggle}
    />
  );

  return (
    <div className="flex min-h-dvh min-w-0 flex-col bg-subtle text-ink min-[64rem]:flex-row">
      <SkipLink />
      <aside
        aria-label="Staff console"
        className={cn(
          "sticky top-0 hidden h-dvh shrink-0 overflow-y-auto overflow-x-hidden border-r border-line bg-sidebar min-[64rem]:block",
          // DS sidebar: 256px desktop width (CR-SIDEBAR-01); the rail fits the 48px symbol (brand spec F.3).
          // No width transition: the DS animates transform and opacity only, never layout.
          collapsed ? "w-[72px]" : "w-64",
        )}
      >
        {sidebar(false)}
      </aside>

      <div className="sticky top-0 z-40 -mt-[env(safe-area-inset-top)] flex h-[calc(72px+env(safe-area-inset-top))] items-center gap-2 border-b border-line bg-subtle px-4 pt-[env(safe-area-inset-top)] sm:gap-3 min-[64rem]:hidden">
        {/* DS mobile top bar: the 48px symbol with 12px clear space, so the bar is 72px (brand spec F.3). */}
        <SpaceWorksLogo className="shrink-0" />
        <p className="min-w-0 flex-1 truncate font-semibold text-ink">{workspaceName}</p>
        {account.canPickMakerspace ? (
          // Below sm the label is visually hidden (still the accessible name) so the space name keeps room.
          <Button variant="secondary" size="sm" className="shrink-0" startIcon={<ArrowLeftRight />} onClick={() => { cancelAccountHandoff(); account.onPickMakerspace(); }}>
            <span className="sr-only sm:not-sr-only">Switch makerspace</span>
          </Button>
        ) : null}
        {bottomTabs ? (
          // The user chip moves into the top bar when bottom tabs replace the drawer (ux-spec §2.5).
          <div className="shrink-0">
            <StaffAccountMenu {...account} collapsed menuSide="bottom" onOpenAccount={() => setAccountOpen(true)} />
          </div>
        ) : <DialogPrimitive.Root open={!desktop && sheetOpen} onOpenChange={(open) => { cancelAccountHandoff(); setSheetOpen(open); }}>
          <DialogPrimitive.Trigger asChild>
            <IconButton ref={menuButtonRef} label="Open navigation menu" variant="quiet">
              <MenuIcon />
            </IconButton>
          </DialogPrimitive.Trigger>
          {!desktop ? <DialogPrimitive.Portal>
            <DialogPrimitive.Overlay className="sw-overlay-in fixed inset-0 z-50 bg-overlay min-[64rem]:hidden" />
            <DialogPrimitive.Content
              className="sw-drawer-in fixed inset-y-0 left-0 z-50 w-[min(280px,86vw)] overflow-y-auto overscroll-contain border-r border-line bg-sidebar pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pt-[env(safe-area-inset-top)] shadow-float min-[64rem]:hidden"
              onCloseAutoFocus={(event) => {
                if (!mounted.current) { event.preventDefault(); return; }
                if (desktopRef.current) {
                  cancelAccountHandoff();
                  event.preventDefault();
                  requestAnimationFrame(() => mainRef.current?.focus());
                  return;
                }
                if (navigatedFromSheet.current) {
                  navigatedFromSheet.current = false;
                  event.preventDefault();
                  mainRef.current?.focus({ preventScroll: true });
                  return;
                }
                if (!accountAfterSheet.current) return;
                accountAfterSheet.current = false;
                event.preventDefault();
                // Radix's closing focus scopes must finish before the custom modal captures focus.
                handoffFrame.current = requestAnimationFrame(() => {
                  handoffFrame.current = null;
                  if (mounted.current && !desktopRef.current) {
                    menuButtonRef.current?.focus();
                    setAccountOpen(true);
                  }
                });
              }}
            >
              <DialogPrimitive.Title className="sr-only">Navigation</DialogPrimitive.Title>
              <DialogPrimitive.Description className="sr-only">Staff console sections and your account</DialogPrimitive.Description>
              <DialogPrimitive.Close asChild>
                <IconButton label="Close navigation menu" size="sm" variant="quiet" className="absolute right-3 top-3 z-10">
                  <X />
                </IconButton>
              </DialogPrimitive.Close>
              {sidebar(true)}
            </DialogPrimitive.Content>
          </DialogPrimitive.Portal> : null}
        </DialogPrimitive.Root>}
      </div>

      {/* DS L1/ux-spec §3: gutters 16 / 24 / 36 at the 375 / 768 / 1280 breakpoints, content 1120 wide. */}
      <main ref={mainRef} id="main-content" data-sw-main="" tabIndex={-1} className={cn("min-w-0 flex-1 px-4 py-6 min-[48rem]:px-6 min-[64rem]:py-8 min-[80rem]:px-9", bottomTabs && BOTTOM_TAB_BAR_SPACE)}>
        <div className="mx-auto w-full max-w-[1120px]">{children}</div>
      </main>

      {bottomTabs ? (
        <StaffBottomTabs
          allowedTabs={nav.allowedTabs}
          activeTab={nav.activeTab}
          guestOnly={nav.guestOnly}
          singleTenantLocked={nav.singleTenantLocked}
          activeMakerspaceSlug={nav.activeMakerspaceSlug}
          unreadCount={unreadCount}
          onNavigate={(tab) => { cancelAccountHandoff(); onSelectTab(tab); }}
        />
      ) : null}

      <AccountDialog
        open={accountOpen}
        onClose={() => { cancelAccountHandoff(); setAccountOpen(false); }}
        onPasswordChanged={onPasswordChanged}
        onSignOut={() => { cancelAccountHandoff(); account.onSignOut(); }}
        user={user}
      />
    </div>
  );
}
