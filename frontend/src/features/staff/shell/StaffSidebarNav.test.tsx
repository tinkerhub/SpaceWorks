import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";

import { machineKeys, type MachineType } from "../machinesApi";
import { STAFF_TAB_KEYS, TAB_GROUPS } from "../staffAccess";
import { StaffSidebarNav, type StaffNavProps } from "./StaffSidebarNav";
import { NAV_GROUPS_OPEN_KEY } from "./useNavGroupsOpen";

const baseProps: StaffNavProps = {
  activeMakerspaceSlug: "tinkerspace-kochi",
  activeTab: "dashboard",
  allowedTabs: ["dashboard", "requests", "inventory", "categories", "machines", "users", "settings"],
  collapsed: false,
  guestOnly: false,
  singleTenantLocked: false,
  unreadCount: 0,
  onNavigate: () => {},
};

const machineTypes = [
  { id: 12, slug: "laser", name: "Laser cutter" },
  { id: 3, slug: "3d_printer", name: "3D Printer" },
] as MachineType[];

function renderNav(props: Partial<StaffNavProps> = {}, { path = "/", types }: { path?: string; types?: MachineType[] } = {}) {
  // Seeded and never stale, so the sidebar reads the cache instead of the network.
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  if (types) client.setQueryData(machineKeys.types(7), types);
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <StaffSidebarNav {...baseProps} {...props} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function storedOpen() {
  return JSON.parse(window.localStorage.getItem(NAV_GROUPS_OPEN_KEY) ?? "[]") as string[];
}

beforeEach(() => window.localStorage.clear());

// Nine rows: past the short-console threshold, so groups start folded.
const longTabs = ["dashboard", "requests", "inventory", "stocktake", "categories", "containers", "machines", "users", "settings"];

describe("StaffSidebarNav groups", () => {
  it("starts a long console folded, unfolds one from its heading and remembers it", () => {
    const { unmount } = renderNav({ allowedTabs: longTabs });
    const heading = screen.getByRole("button", { name: "Inventory setup" });
    expect(heading).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("button", { name: "Admin" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: "Categories" })).toBeNull();

    fireEvent.click(heading);
    expect(heading).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: "Categories" })).toBeVisible();
    expect(storedOpen()).toContain("Inventory setup");

    unmount();
    renderNav({ allowedTabs: longTabs });
    expect(screen.getByRole("button", { name: "Inventory setup" })).toHaveAttribute("aria-expanded", "true");
  });

  it("opens the group holding the active tab", () => {
    renderNav({ allowedTabs: longTabs, activeTab: "settings" });
    expect(screen.getByRole("button", { name: "Admin" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: "Settings" })).toBeVisible();
  });

  it("starts a short console fully open without storing a choice", () => {
    renderNav();
    for (const name of ["Operate", "Inventory setup", "Admin"]) {
      expect(screen.getByRole("button", { name })).toHaveAttribute("aria-expanded", "true");
    }
    expect(screen.getByRole("link", { name: "Categories" })).toBeVisible();
    expect(window.localStorage.getItem(NAV_GROUPS_OPEN_KEY)).toBeNull();
  });

  it("keeps a short console's explicit fold across remounts", () => {
    const { unmount } = renderNav();
    fireEvent.click(screen.getByRole("button", { name: "Admin" }));
    expect(screen.getByRole("button", { name: "Admin" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("button", { name: "Inventory setup" })).toHaveAttribute("aria-expanded", "true");
    expect(storedOpen()).not.toContain("Admin");
    expect(storedOpen()).toContain("Inventory setup");

    unmount();
    renderNav();
    expect(screen.getByRole("button", { name: "Admin" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("button", { name: "Inventory setup" })).toHaveAttribute("aria-expanded", "true");
  });

  it("honours a stored all-folded choice on a short console, still opening the active group", () => {
    window.localStorage.setItem(NAV_GROUPS_OPEN_KEY, "[]");
    renderNav();
    expect(screen.getByRole("button", { name: "Operate" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Admin" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: "Categories" })).toBeNull();
  });

  it("places every staff tab in exactly one group", () => {
    expect(TAB_GROUPS.flatMap((group) => group.tabs).sort()).toEqual([...STAFF_TAB_KEYS].sort());
  });

  it("groups tabs by desk task", () => {
    renderNav({ allowedTabs: ["dashboard", "accountability", "inventory", "needsfix", "ledger", "bulk", "reports", "audit"] });
    const links = (name: string) => within(screen.getByRole("group", { name })).getAllByRole("link").map((link) => link.textContent);
    expect(links("Operate")).toEqual(["Dashboard", "Overdue & problems"]);
    expect(links("Inventory")).toEqual(["Inventory", "Fix shelf", "Ledger"]);
    expect(links("Inventory setup")).toEqual(["Bulk import"]);
    expect(links("Insights")).toEqual(["Reports", "Audit log"]);
  });

  it("keeps single-row groups and the icon rail without fold controls", () => {
    renderNav();
    expect(screen.queryByRole("button", { name: "Machines" })).toBeNull();
    expect(within(screen.getByRole("group", { name: "Machines" })).getByRole("link", { name: "Machines" })).toBeVisible();

    renderNav({ collapsed: true });
    expect(screen.getAllByRole("link", { name: "Categories" }).length).toBeGreaterThan(0);
  });
});

describe("StaffSidebarNav machine types", () => {
  it("unfolds Machines into one link per reachable type and marks the open one", () => {
    renderNav(
      { activeMakerspaceId: 7, activeTab: "machines" },
      { path: "/m/tinkerspace-kochi/admin/machines/12-laser", types: machineTypes },
    );
    expect(screen.getByRole("button", { name: "Machines" })).toHaveAttribute("aria-expanded", "true");
    const group = within(screen.getByRole("group", { name: "Machines" }));
    expect(group.getAllByRole("link").map((link) => link.textContent)).toEqual(["All machine types", "Laser cutter", "3D Printer"]);
    expect(group.getByRole("link", { name: "All machine types" })).toHaveAttribute("href", "/m/tinkerspace-kochi/admin/machines");
    expect(group.getByRole("link", { name: "3D Printer" })).toHaveAttribute("href", "/m/tinkerspace-kochi/admin/machines/3-3d_printer");
    expect(group.getByRole("link", { name: "Laser cutter" })).toHaveAttribute("aria-current", "page");
    expect(group.getByRole("link", { name: "All machine types" })).not.toHaveAttribute("aria-current");
  });

  it("marks the index when no type is open, and folds Machines like any group", () => {
    const { unmount } = renderNav(
      { activeMakerspaceId: 7, activeTab: "machines" },
      { path: "/m/tinkerspace-kochi/admin/machines", types: machineTypes },
    );
    expect(screen.getByRole("link", { name: "All machine types" })).toHaveAttribute("aria-current", "page");
    unmount();

    window.localStorage.clear();
    renderNav({ activeMakerspaceId: 7 }, { types: machineTypes });
    expect(screen.getByRole("button", { name: "Machines" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: "Laser cutter" })).toBeNull();
  });

  it("keeps a single Machines icon on the rail", () => {
    renderNav({ activeMakerspaceId: 7, collapsed: true }, { types: machineTypes });
    expect(screen.getByRole("link", { name: "Machines" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Laser cutter" })).toBeNull();
  });
});
