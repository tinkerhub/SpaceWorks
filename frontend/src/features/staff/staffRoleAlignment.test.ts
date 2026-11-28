import { describe, expect, it } from "vitest";

import { getStaffAccess } from "./staffAccess";

// Each tab must appear for exactly the actors its backend endpoints serve; a tab that renders
// and then 403s/404s on every request is the bug these pin. Actions are given EXPANDED, the
// way /auth/me sends them (MANAGE_MACHINES implies MANAGE_PRINTING and COLLECT_SERVICE_REQUEST).
const tabsFor = (actions: string[], isSuperadmin = false, isMachineOnly = false) =>
  getStaffAccess(actions, isSuperadmin, false, isMachineOnly).allowedTabs;

const MACHINE_MANAGER = ["manage_machines", "manage_printing", "collect_service_request"];
const FRONT_DESK = ["view_inventory", "assign_box", "issue_request", "issue_direct_loan", "return_request", "upload_evidence"];

describe("Notifications tab follows notifications.views._makerspace_for_manager", () => {
  it("is offered to view_inventory, manage_printing and manage_makerspace holders", () => {
    expect(tabsFor(["view_inventory"])).toContain("notifications");
    expect(tabsFor(["manage_printing"])).toContain("notifications");
    expect(tabsFor(["manage_makerspace"])).toContain("notifications");
    expect(tabsFor([], true)).toContain("notifications");
  });

  it("is withheld from roles the inbox refuses", () => {
    expect(tabsFor(["manage_events"])).not.toContain("notifications");
    expect(tabsFor(["manage_bookings"])).not.toContain("notifications");
    expect(tabsFor(FRONT_DESK)).not.toContain("notifications");
    expect(tabsFor(MACHINE_MANAGER, false, true)).not.toContain("notifications");
  });
});

describe("Reports tab follows the report catalog's required-action union", () => {
  // `_makerspace_for_catalog` unions the reports' required actions: VIEW_AUDIT,
  // EDIT_INVENTORY and MANAGE_MAKERSPACE. VIEW_INVENTORY alone resolves to a 404.
  it("is offered to view_audit, edit_inventory or manage_makerspace holders and superadmins", () => {
    expect(tabsFor(["view_audit"])).toContain("reports");
    expect(tabsFor(["edit_inventory"])).toContain("reports");
    expect(tabsFor(["manage_makerspace"])).toContain("reports");
    expect(tabsFor([], true)).toContain("reports");
  });

  it("is withheld from a view_inventory-only role, whose catalog request 404s", () => {
    expect(tabsFor(["view_inventory"])).not.toContain("reports");
  });

  it("is withheld from machine and printing roles, which would land on a 404", () => {
    expect(tabsFor(MACHINE_MANAGER)).not.toContain("reports");
    expect(tabsFor(["manage_printing"])).not.toContain("reports");
    expect(tabsFor(["manage_events"])).not.toContain("reports");
  });
});

describe("Machines tab follows machines.access.can_see_machines", () => {
  it("is offered to a manage_printing-only role (the 3D printer type's managing action)", () => {
    expect(tabsFor(["manage_printing"])).toContain("machines");
    expect(tabsFor(MACHINE_MANAGER)).toContain("machines");
  });

  it("is withheld from roles holding neither action", () => {
    expect(tabsFor(["view_inventory", "edit_inventory"])).not.toContain("machines");
  });
});

describe("request queue capabilities", () => {
  it("lets a handover role return loans without re-dating them", () => {
    const access = getStaffAccess(FRONT_DESK, false, false);
    expect(access.handoutOnly).toBe(true);
    expect(access.canReturnRequest).toBe(true);
    expect(access.canReviewRequests).toBe(false);
  });

  it("gives a reviewer every queue action", () => {
    const access = getStaffAccess(["view_inventory", "accept_request", "reject_request", "issue_request", "return_request"], false, false);
    expect(access.canReturnRequest).toBe(true);
    expect(access.canReviewRequests).toBe(true);
  });
});

describe("inventory-backed tabs follow the implied view_inventory", () => {
  // edit_inventory, manage_qr and issue_direct_loan each imply view_inventory on the server,
  // because every tab they unlock loads a VIEW_INVENTORY endpoint first. Given UNexpanded
  // here, so the console agrees with the server even for a list that was not expanded.
  it.each([
    ["edit_inventory", ["needsfix", "categories", "stocktake", "transfers"]],
    ["manage_qr", ["qr", "scanner", "containers"]],
  ])("%s alone opens its tabs together with Inventory", (action, tabs) => {
    const access = getStaffAccess([action], false, false);
    expect(access.canViewInventory).toBe(true);
    expect(access.allowedTabs).toEqual(expect.arrayContaining([...tabs, "inventory", "ledger"]));
  });

  it("keeps a direct-loan-only role on the narrow handover console", () => {
    const access = getStaffAccess(["issue_direct_loan"], false, false);
    expect(access.canViewInventory).toBe(true);
    expect(access.handoutOnly).toBe(true);
    expect(access.allowedTabs).toContain("direct");
    expect(access.allowedTabs).not.toContain("inventory");
  });
});

describe("inventory edit capability", () => {
  it("separates viewing inventory from editing it", () => {
    expect(getStaffAccess(FRONT_DESK, false, false).canEditInventory).toBe(false);
    expect(getStaffAccess(["view_inventory", "edit_inventory"], false, false).canEditInventory).toBe(true);
  });
});
