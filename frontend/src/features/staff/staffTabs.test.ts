import { describe, expect, it } from "vitest";
import { getStaffAccess, TAB_GROUPS, TAB_LABELS } from "./staffAccess";
import {
  filterTabsByEnabledModules,
  keptStaffSubPath,
  machineTypeSegment,
  parseMachineTypeSegment,
  staffPathState,
  staffTabPath,
  tabFromStaffPath,
} from "./staffTabs";

describe("staff printing route alias", () => {
  it("maps the legacy deep link to Machines", () => {
    expect(tabFromStaffPath("/admin/printing", false)).toBe("machines");
    expect(staffPathState("/m/forge/admin/printing", false)).toEqual({ makerspaceSlug: "forge", tab: "machines", subPath: "" });
  });

  it("uses a generic label for the multi-integration platform tab", () => {
    expect(TAB_LABELS.platform).toBe("Platform settings");
  });
});

describe("data export authority", () => {
  it("shows the export tab only to MANAGE_MAKERSPACE", () => {
    expect(getStaffAccess(["manage_makerspace"], false, false).allowedTabs).toContain("exports");
    expect(getStaffAccess(["edit_inventory"], false, false).allowedTabs).not.toContain("exports");
    expect(staffTabPath("exports", false)).toBe("/admin/data-export");
  });
});

describe("console scope", () => {
  // Organizations, organized events and organization analytics are not part of the staff
  // console. The backend keeps the data; nothing in the console routes to it.
  const ORG_TABS = ["organizations", "organized", "organization-analytics"];

  it("never offers an organization tab, to any actor", () => {
    for (const access of [
      getStaffAccess([], true, false),
      getStaffAccess(["view_inventory", "manage_events"], false, false),
      getStaffAccess(["manage_makerspace"], false, true),
      getStaffAccess([], false, false),
    ]) {
      for (const tab of ORG_TABS) expect(access.allowedTabs).not.toContain(tab);
    }
    for (const tab of ORG_TABS) {
      expect(TAB_LABELS[tab]).toBeUndefined();
      expect(TAB_GROUPS.flatMap((group) => group.tabs)).not.toContain(tab);
    }
    expect(TAB_GROUPS.find((group) => group.label === "Organizations")).toBeUndefined();
  });

  it("gives an actor with no makerspace actions an empty console rather than governance", () => {
    expect(getStaffAccess([], false, false).allowedTabs).toEqual([]);
  });
});

describe("tenant migration authority", () => {
  it("omits the tab for every non-superadmin and gives it a stable route", () => {
    expect(getStaffAccess(["manage_makerspace"], false, false).allowedTabs).not.toContain("migration");
    expect(getStaffAccess([], true, false).allowedTabs).toContain("migration");
    expect(staffTabPath("migration", false)).toBe("/admin/tenant-migration");
  });

  it("omits the tab for a superadmin on an origin-locked (single-tenant) site", () => {
    // The migration routes live under /admin/platform/, which that site refuses with a 403.
    expect(getStaffAccess([], true, true).allowedTabs).not.toContain("migration");
    expect(getStaffAccess([], true, false).allowedTabs).toContain("migration");
  });

  it("ties accountability to the reports module its endpoint requires", () => {
    const space = { id: 1, name: "Forge", enabled_modules: ["staff_admin"] };
    expect(filterTabsByEnabledModules(["audit", "accountability"], space)).toEqual(["audit"]);
    expect(filterTabsByEnabledModules(["audit", "accountability"], space, true)).toEqual(["audit", "accountability"]);
    const withReports = { ...space, enabled_modules: ["staff_admin", "reports"] };
    expect(filterTabsByEnabledModules(["audit", "accountability"], withReports)).toEqual(["audit", "accountability"]);
  });

  it("omits the tab when the tenant_migration app is tombstoned", () => {
    const space = { id: 1, name: "Forge", unavailable_apps: ["tenant_migration"] };
    expect(filterTabsByEnabledModules(["dashboard", "migration"], space)).toEqual(["dashboard"]);
  });
});

describe("machine-type subpaths", () => {
  it("reads the subpath from both the scoped and unscoped route shapes", () => {
    expect(staffPathState("/admin/machines/12-laser", false).subPath).toBe("12-laser");
    expect(staffPathState("/m/forge/admin/machines/12-laser", false)).toEqual({
      makerspaceSlug: "forge", tab: "machines", subPath: "12-laser",
    });
  });

  it("builds a subpath only for tabs that carry one", () => {
    expect(staffTabPath("machines", false, null, false, "12-laser")).toBe("/admin/machines/12-laser");
    expect(staffTabPath("machines", false, "forge", false, "12-laser")).toBe("/m/forge/admin/machines/12-laser");
    // Every other tab still NORMALISES trailing segments away, so a stale deep link lands
    // on the tab rather than 404ing. Relaxing that globally would change how existing
    // bookmarks resolve, so the exception is opt-in.
    expect(staffTabPath("inventory", false, null, false, "12-laser")).toBe("/admin/inventory");
  });

  it("keeps the id authoritative and treats the slug as decoration", () => {
    // Slug uniqueness is only SCOPED, so a makerspace-local type may legally carry a global
    // built-in's slug. Resolving by slug has already served one type's jobs under another.
    expect(parseMachineTypeSegment("12-laser")).toBe(12);
    expect(parseMachineTypeSegment("12-3d_printer")).toBe(12);
    expect(parseMachineTypeSegment("12")).toBe(12);
    expect(machineTypeSegment({ id: 12, slug: "laser" })).toBe("12-laser");
    expect(machineTypeSegment({ id: 12, slug: "" })).toBe("12");
  });

  // THE REGRESSION THIS EXISTS FOR: StaffWorkspace canonicalizes the URL to the active
  // tab's path, so before the subpath was threaded through, `/admin/machines/12-laser` was
  // rewritten to `/admin/machines` on first render and no per-type link could ever survive.
  // The panel's own tests mount a MemoryRouter directly at the deep link and so would stay
  // green with this reverted.
  it("keeps a subpath through canonicalization only for the tab that resolved it", () => {
    expect(keptStaffSubPath("machines", "machines", "12-laser")).toBe("12-laser");
    expect(staffTabPath("machines", false, null, false, keptStaffSubPath("machines", "machines", "12-laser")))
      .toBe("/admin/machines/12-laser");

    // Requested tab was denied or unavailable and the actor is being sent elsewhere: the
    // machine-type segment must not ride along onto a different tab.
    expect(keptStaffSubPath("machines", "dashboard", "12-laser")).toBe("");
    // No route tab at all (a stored tab, or the bare console root).
    expect(keptStaffSubPath("", "machines", "12-laser")).toBe("");
  });

  it("reads a malformed segment as no selection rather than a default type", () => {
    expect(parseMachineTypeSegment("laser")).toBeNull();
    expect(parseMachineTypeSegment("")).toBeNull();
    expect(parseMachineTypeSegment("0-laser")).toBeNull();
    expect(parseMachineTypeSegment("-3")).toBeNull();
  });
});

describe("tombstoned apps", () => {
  const space = { id: 1, name: "Forge", enabled_modules: ["staff_admin", "reports"] };

  it("keeps the warranty tab when the deployment ships the app", () => {
    expect(filterTabsByEnabledModules(["warranty", "reports"], space)).toEqual(["warranty", "reports"]);
  });

  it("hides the warranty tab when the app is tombstoned", () => {
    // warranty is gated by core staff_admin, so no module key can express this --
    // without unavailable_apps the tab would render and 404 on every request.
    const tombstoned = { ...space, unavailable_apps: ["warranty"] };
    expect(filterTabsByEnabledModules(["warranty", "reports"], tombstoned)).toEqual(["reports"]);
  });

  it("hides it even before the makerspace's modules have loaded", () => {
    // Fail closed: without a module list both module-gated tabs are withheld too.
    const partial = { id: 1, name: "Forge", unavailable_apps: ["warranty"] };
    expect(filterTabsByEnabledModules(["warranty", "reports", "users"], partial)).toEqual(["users"]);
  });
});

describe("every tab is gated on the module that backs it", () => {
  // A saved makerspace always carries the six core keys, because `_canonical_modules`
  // adds them back on every write -- so "module off" is a non-empty list that omits it.
  const CORE = ["public_inventory", "request_workflow", "staff_admin", "scanner", "qr_management", "evidence_uploads"];
  const tabsFor = (modules: string[]) =>
    filterTabsByEnabledModules(getStaffAccess([], true, false).allowedTabs, { enabled_modules: modules });

  it.each([
    ["tobuy", "procurement"],
    ["transfers", "stock_transfers"],
    ["stocktake", "stocktake"],
    ["containers", "containers"],
    ["bulk", "bulk_import"],
    ["notifications", "notifications"],
    ["machines", "machines"],
    ["handover", "machine_service"],
    ["events", "events"],
    ["bookings", "bookings"],
    ["reports", "reports"],
    ["payments", "payments"],
  ])("hides %s when %s is uninstalled", (tab, module) => {
    expect(tabsFor([...CORE, module])).toContain(tab);
    expect(tabsFor(CORE)).not.toContain(tab);
  });

  it("gates QR tools on print batches, not on the core key it cannot switch off", () => {
    // Every action in the panel requires a selected batch, so `qr_management` -- which is
    // core and always on -- gated nothing at all.
    expect(tabsFor(CORE)).not.toContain("qr");
    expect(tabsFor([...CORE, "qr_print_batches"])).toContain("qr");
  });

  it("keeps core-backed tabs when every optional module is off", () => {
    const tabs = tabsFor(CORE);

    for (const tab of ["dashboard", "requests", "inventory", "ledger", "scanner", "settings", "users", "audit"]) {
      expect(tabs).toContain(tab);
    }
  });

  it("shows Members only with the membership module, and keeps Users without it", () => {
    // Members is the community surface; staff accounts, roles and revoke live on Users,
    // which no module removes, so a space can never lock itself out of its own staff.
    expect(tabsFor(CORE)).not.toContain("members");
    expect(tabsFor(CORE)).toContain("users");
    expect(tabsFor([...CORE, "membership"])).toContain("members");
  });

  it("keeps the email log ungated", () => {
    const tabs = tabsFor(CORE);

    // A module-blocked message becomes a terminal SKIPPED row so the operator can see what
    // the toggle suppressed; gating the log would hide exactly that evidence.
    expect(tabs).toContain("email-logs");
  });

  it("fails closed for an unloaded makerspace: core tabs only, no module-gated tab", () => {
    const tabs = filterTabsByEnabledModules(getStaffAccess([], true, false).allowedTabs, undefined);
    expect(tabs).toContain("inventory");
    for (const tab of ["tobuy", "machines", "events", "reports", "payments", "qr", "direct"]) {
      expect(tabs).not.toContain(tab);
    }
  });
});


describe("modules console tab", () => {
  it("is superadmin-only, mirroring who owns enabled_modules on the backend", () => {
    // A staff PATCH carrying enabled_modules is a hard 403; the console must not become
    // the way around that.
    expect(getStaffAccess([], true, false).allowedTabs).toContain("modules");
    expect(getStaffAccess(["manage_makerspace"], false, false).allowedTabs).not.toContain("modules");
  });

  it("stays available in a single-tenant deployment", () => {
    // Unlike `platform`: a single-tenant operator is exactly who needs to install modules,
    // and /control/ is not proxied on the public frontend port for them to fall back to.
    expect(getStaffAccess([], true, true).allowedTabs).toContain("modules");
    expect(getStaffAccess([], true, true).allowedTabs).not.toContain("platform");
  });

  it("is never removed by a module gate", () => {
    // The registry is core. A console that vanished with the modules it administers
    // would be unusable exactly when an operator needed it.
    const core = ["public_inventory", "request_workflow", "staff_admin", "scanner", "qr_management", "evidence_uploads"];
    expect(filterTabsByEnabledModules(getStaffAccess([], true, false).allowedTabs, { enabled_modules: core }))
      .toContain("modules");
  });
});

describe("read and return access", () => {
  it("opens inventory read routes while keeping write-only routes hidden", () => {
    const access = getStaffAccess(["view_inventory"], false, false);
    expect(access.allowedTabs).toEqual(expect.arrayContaining(["inventory", "categories", "needsfix", "transfers", "stocktake", "containers", "scanner"]));
    expect(access.allowedTabs).not.toContain("qr");
    expect(access.allowedTabs).not.toContain("bulk");
    expect(access.canEditInventory).toBe(false);
    expect(access.canManageQr).toBe(false);
  });

  it("trusts machine visibility for operators while preserving legacy fallback", () => {
    expect(getStaffAccess([], false, false, false, false, true).allowedTabs).toContain("machines");
    expect(getStaffAccess(["collect_service_request"], false, false, false, false, true).allowedTabs).toContain("machines");
    expect(getStaffAccess(["manage_machines"], false, false, false, false, false).allowedTabs).not.toContain("machines");
    expect(getStaffAccess(["manage_machines"], false, false).allowedTabs).toContain("machines");
    expect(getStaffAccess(["manage_machines"], false, false, false, true, true).allowedTabs).not.toContain("machines");
  });

  it("keeps direct handout available to returners when self-checkout is off", () => {
    const space = { enabled_modules: ["public_inventory"], enabled_features: [] };
    expect(filterTabsByEnabledModules(["direct"], space, false, true)).toContain("direct");
    expect(filterTabsByEnabledModules(["direct"], space, false, false)).not.toContain("direct");
    expect(tabFromStaffPath("/m/forge/admin/direct-handout", false)).toBe("direct");
  });
});
