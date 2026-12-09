import { describe, expect, it } from "vitest";

import type { StaffAuthUser } from "../../lib/api";
import type { Makerspace } from "./panels/shared";
import { getStaffAccess, STAFF_TAB_KEYS, TAB_GROUPS } from "./staffAccess";
import { staffChoicePath } from "./staffSelection";
import { filterTabsByEnabledModules } from "./staffTabs";
import { staffNavGroups } from "./shell/staffNavItems";

// The role-placement matrix: for every built-in role and the custom shapes the console has
// to survive, the EXACT tab list (permissions only; modules are pinned separately below)
// and the in-panel capabilities. Each expectation follows the backend gate the surface's
// endpoints enforce, so a UI change that drops a feature or leaks a 403/404 control fails
// here. Actions are given expanded, the way /auth/me sends them.

const SPACE_MANAGER = ["accept_request", "assign_box", "collect_service_request", "edit_inventory", "issue_direct_loan", "issue_request", "manage_bookings", "manage_events", "manage_machines", "manage_makerspace", "manage_printing", "manage_qr", "reject_request", "return_request", "upload_evidence", "view_audit", "view_inventory"];
const INVENTORY_MANAGER = ["accept_request", "assign_box", "edit_inventory", "issue_direct_loan", "issue_request", "manage_qr", "reject_request", "return_request", "upload_evidence", "view_audit", "view_inventory"];
const MACHINE_MANAGER = ["collect_service_request", "manage_machines", "manage_printing"];
const HANDOVER = ["assign_box", "collect_service_request", "issue_direct_loan", "issue_request", "return_request", "upload_evidence", "view_inventory"];
// What an organization may grant (never manage_machines); reached with no local membership.
const ORG_GRANT = ["accept_request", "edit_inventory", "issue_request", "manage_printing", "reject_request", "return_request", "view_audit", "view_inventory"];

type Role = { actions: string[]; superadmin?: boolean; machineOnly?: boolean; organization?: boolean; seesMachines?: boolean };
const ROLES: Record<string, Role> = {
  "Super Admin": { actions: [], superadmin: true },
  "Space Manager": { actions: SPACE_MANAGER, seesMachines: true },
  "Inventory Manager": { actions: INVENTORY_MANAGER },
  "Machine Manager (unscoped)": { actions: MACHINE_MANAGER, seesMachines: true },
  "Machine Manager (type-scoped)": { actions: MACHINE_MANAGER, machineOnly: true, seesMachines: true },
  // Holds manage_machines but its role is linked to no type or machine: the server's
  // `can_see_machines` is false, so the list it would open is refused.
  "Machine Manager (scoped to nothing)": { actions: MACHINE_MANAGER, machineOnly: true, seesMachines: false },
  Member: { actions: [] },
  "Handover custom role": { actions: HANDOVER },
  "Handover staff assigned as a machine operator": { actions: HANDOVER, seesMachines: true },
  "Return-only custom role": { actions: ["return_request"] },
  "Reject-only reviewer": { actions: ["reject_request"] },
  "Accept-only reviewer": { actions: ["accept_request"] },
  "Organization-derived staff": { actions: ORG_GRANT, organization: true, seesMachines: false },
  // A superadmin whose operational override is off for this space carries no actions;
  // StaffWorkspace adds only the deployment-wide Platform tab for them.
  "Platform-only superadmin": { actions: [] },
  "Events-only custom role": { actions: ["manage_events"] },
  "Bookings-only custom role": { actions: ["manage_bookings"] },
  "Auditor custom role": { actions: ["view_audit"] },
  "Inventory viewer custom role": { actions: ["view_inventory"] },
  "Inventory editor custom role": { actions: ["edit_inventory", "view_inventory"] },
};

const accessFor = ({ actions, superadmin = false, machineOnly = false, organization = false, seesMachines = superadmin ? undefined : false }: Role) =>
  getStaffAccess(actions, superadmin, false, machineOnly, organization, seesMachines);

const MACHINE_TABS = ["dashboard", "notifications", "handover", "machines", "tobuy", "warranty", "api", "emailtemplates"];
const EXPECTED_TABS: Record<string, string[]> = {
  "Super Admin": [...STAFF_TAB_KEYS],
  "Space Manager": STAFF_TAB_KEYS.filter((tab) => !["platform", "modules", "migration"].includes(tab)),
  // docs/staff-roles.md: no Machines, Users, Settings, Members (nor any makerspace admin page).
  "Inventory Manager": ["dashboard", "notifications", "requests", "direct", "inventory", "needsfix", "categories", "tobuy", "transfers", "stocktake", "containers", "ledger", "reports", "accountability", "warranty", "bulk", "qr", "scanner", "api", "emailtemplates", "audit"],
  "Machine Manager (unscoped)": MACHINE_TABS,
  // The inbox cannot be machine-scoped, so the server refuses it to a per-type maintainer.
  "Machine Manager (type-scoped)": MACHINE_TABS.filter((tab) => tab !== "notifications"),
  "Machine Manager (scoped to nothing)": MACHINE_TABS.filter((tab) => !["notifications", "machines"].includes(tab)),
  Member: [],
  "Handover custom role": ["requests", "direct", "handover", "api"],
  "Handover staff assigned as a machine operator": ["requests", "direct", "handover", "machines", "api"],
  // Active loans and direct handouts it may take back; no new-handout form inside.
  "Return-only custom role": ["requests", "direct", "api"],
  "Reject-only reviewer": ["requests", "api"],
  "Accept-only reviewer": ["requests", "api"],
  // No dashboard, inbox or machines: those resolve the space through a LOCAL membership.
  "Organization-derived staff": ["requests", "direct", "inventory", "needsfix", "categories", "tobuy", "transfers", "stocktake", "containers", "ledger", "reports", "accountability", "warranty", "bulk", "scanner", "emailtemplates", "audit"],
  "Platform-only superadmin": [],
  "Events-only custom role": ["events", "api", "emailtemplates"],
  "Bookings-only custom role": ["bookings", "api", "emailtemplates"],
  "Auditor custom role": ["reports", "accountability", "api", "audit"],
  // The report catalog needs view_audit, edit_inventory or manage_makerspace -- not this.
  "Inventory viewer custom role": ["dashboard", "notifications", "inventory", "needsfix", "categories", "transfers", "stocktake", "containers", "ledger", "scanner", "api"],
  "Inventory editor custom role": ["dashboard", "notifications", "inventory", "needsfix", "categories", "tobuy", "transfers", "stocktake", "containers", "ledger", "reports", "accountability", "warranty", "bulk", "scanner", "api", "emailtemplates"],
};

describe("allowed tabs per role", () => {
  it.each(Object.keys(ROLES))("%s", (name) => {
    expect(accessFor(ROLES[name]).allowedTabs).toEqual(EXPECTED_TABS[name]);
  });

  it("lands every role on a tab it can open", () => {
    for (const role of Object.values(ROLES)) {
      const access = accessFor(role);
      if (access.allowedTabs.length) expect(access.allowedTabs).toContain(access.defaultTab);
    }
    expect(accessFor(ROLES["Handover custom role"]).defaultTab).toBe("requests");
    expect(accessFor(ROLES["Machine Manager (type-scoped)"]).defaultTab).toBe("dashboard");
  });

  it("drops only the membership-scoped surfaces for an organization grant", () => {
    const local = getStaffAccess(ORG_GRANT, false, false, false, false, true).allowedTabs;
    const viaOrganization = accessFor(ROLES["Organization-derived staff"]).allowedTabs;
    expect(local.filter((tab) => !viaOrganization.includes(tab))).toEqual(["dashboard", "notifications", "machines", "api"]);
  });
});

// [review, cancel/reject, issue, return, direct handout, collect job, edit inventory, QR,
//  To Buy, choose To Buy kind, machines, events, bookings, makerspace admin, audit]
const FLAGS = ["canReviewRequests", "canCancelRequests", "canIssueRequest", "canReturnRequest", "canIssueDirectLoan", "canCollectServiceRequests", "canEditInventory", "canManageQr", "canUseToBuy", "canChooseToBuyKind", "canManageMachines", "canManageEvents", "canManageBookings", "canManageMakerspace", "canViewAudit"] as const;
const EXPECTED_FLAGS: Record<string, string> = {
  "Super Admin": "111111111111111",
  "Space Manager": "111111111111111",
  "Inventory Manager": "111110111000001",
  "Machine Manager (unscoped)": "000001001010000",
  "Machine Manager (type-scoped)": "000001001010000",
  "Machine Manager (scoped to nothing)": "000001001010000",
  Member: "000000000000000",
  "Handover custom role": "001111000000000",
  "Handover staff assigned as a machine operator": "001111000000000",
  "Return-only custom role": "000100000000000",
  "Reject-only reviewer": "010000000000000",
  "Accept-only reviewer": "100000000000000",
  "Organization-derived staff": "111100101000001",
  "Platform-only superadmin": "000000000000000",
  "Events-only custom role": "000000000001000",
  "Bookings-only custom role": "000000000000100",
  "Auditor custom role": "000000000000001",
  "Inventory viewer custom role": "000000000000000",
  "Inventory editor custom role": "000000101000000",
};

describe("in-panel capabilities per role", () => {
  it.each(Object.keys(ROLES))("%s", (name) => {
    const access = accessFor(ROLES[name]);
    expect(FLAGS.map((flag) => (access[flag] ? "1" : "0")).join("")).toBe(EXPECTED_FLAGS[name]);
  });

  it("offers evidence photos only to roles holding upload_evidence", () => {
    const viewers = Object.keys(ROLES).filter((name) => accessFor(ROLES[name]).canViewEvidence);
    expect(viewers).toEqual(["Super Admin", "Space Manager", "Inventory Manager", "Handover custom role", "Handover staff assigned as a machine operator"]);
  });

  it("limits the server's machine visibility flag to the Machines tab", () => {
    for (const [name, role] of Object.entries(ROLES)) {
      const visibleTabs = accessFor({ ...role, seesMachines: true }).allowedTabs;
      const hiddenTabs = accessFor({ ...role, seesMachines: false }).allowedTabs;
      expect(hiddenTabs, name).toEqual(visibleTabs.filter((tab) => tab !== "machines"));
    }
  });

  it("falls back to machine grants when visibility is absent", () => {
    for (const actions of [MACHINE_MANAGER, HANDOVER]) {
      const tabs = getStaffAccess(actions, false, false).allowedTabs;
      expect(tabs).toEqual(accessFor({ actions, seesMachines: actions === MACHINE_MANAGER }).allowedTabs);
    }
  });

  it("keeps the narrow handover console for front-desk roles only", () => {
    const narrow = Object.keys(ROLES).filter((name) => accessFor(ROLES[name]).handoutOnly);
    expect(narrow).toEqual(["Handover custom role", "Handover staff assigned as a machine operator", "Return-only custom role"]);
  });
});

describe("job handover", () => {
  const access = (actions: string[]) => getStaffAccess(actions, false, false);

  it("gives a collect-only local role handover and API key requests", () => {
    const { allowedTabs, handoutOnly, defaultTab } = access(["collect_service_request"]);

    expect(allowedTabs).toEqual(["handover", "api"]);
    // Still handover-only, so the console stays narrow rather than opening up.
    expect(handoutOnly).toBe(true);
    // Not "requests": a collect-only role cannot open it, and defaulting there would
    // land them on a tab that is not in their own allowed list.
    expect(defaultTab).toBe("handover");
  });

  it("keeps a hardware handover role on requests while adding handover", () => {
    const { allowedTabs, defaultTab } = access([
      "view_inventory", "issue_request", "issue_direct_loan", "return_request",
      "upload_evidence", "collect_service_request",
    ]);

    expect(allowedTabs).toContain("handover");
    expect(allowedTabs).toContain("requests");
    expect(defaultTab).toBe("requests");
  });

  it("gives a machine manager the tab without granting the action explicitly", () => {
    // Mirrors the backend IMPLIED_ACTIONS edge; a manager who lost the tab would be a
    // regression, since collecting is what they do today.
    expect(access(["manage_machines"]).allowedTabs).toContain("handover");
  });

  it("omits the Notifications tab for a server-flagged machine-only role", () => {
    // The badge lives inside that link, so omitting the tab also stops its polling.
    // Read from the server: the flag is the fourth argument, never derived from actions.
    const flagged = getStaffAccess(["manage_machines"], false, false, true);
    const notFlagged = getStaffAccess(["manage_machines"], false, false, false);

    expect(flagged.allowedTabs).not.toContain("notifications");
    expect(notFlagged.allowedTabs).toContain("notifications");
    // Default is permissive, so a caller that has not loaded the flag yet keeps the tab
    // rather than flickering it away.
    expect(getStaffAccess(["manage_machines"], false, false).allowedTabs)
      .toContain("notifications");
  });

  it("does not show the hardware Requests tab to a machine-only role", () => {
    const machineOnly = access(["manage_machines"]);

    expect(machineOnly.canSeeHardware).toBe(false);
    expect(machineOnly.allowedTabs).not.toContain("requests");
    expect(machineOnly.defaultTab).toBe("dashboard");
  });

  it("hides the tab when the deployment does not run machine service", () => {
    // Module availability is filterTabsByEnabledModules' job, not getStaffAccess'.
    const { allowedTabs } = access(["collect_service_request"]);
    const space = { enabled_modules: ["staff_admin"] };

    expect(filterTabsByEnabledModules(allowedTabs, space)).not.toContain("handover");
  });
});

describe("module gates", () => {
  const space = (modules: string[], features: string[] = []) => ({ enabled_modules: modules, enabled_features: features, unavailable_apps: [] });
  const MODULE_TABS: Record<string, string> = {
    notifications: "notifications", machines: "machines", handover: "machine_service", events: "events", bookings: "bookings",
    tobuy: "procurement", transfers: "stock_transfers", stocktake: "stocktake", containers: "containers", bulk: "bulk_import",
    qr: "qr_print_batches", scanner: "scanner", reports: "reports", accountability: "reports", payments: "payments",
    members: "membership", warranty: "staff_admin",
  };
  const everything = [...new Set(Object.values(MODULE_TABS))];
  const all = getStaffAccess([], true, false).allowedTabs;

  it("hides each module's tab when only that module is off", () => {
    for (const [tab, module] of Object.entries(MODULE_TABS)) {
      const tabs = filterTabsByEnabledModules(all, space(everything.filter((key) => key !== module), ["inventory.self_checkout"]));
      expect(tabs, `${tab} with ${module} off`).not.toContain(tab);
    }
    expect(filterTabsByEnabledModules(all, space(everything, ["inventory.self_checkout"]))).toEqual(all);
  });

  it("gates Direct handout on the self-checkout feature, not a module", () => {
    expect(filterTabsByEnabledModules(["direct"], space(everything))).toEqual([]);
    expect(filterTabsByEnabledModules(["direct"], space([], ["inventory.self_checkout"]))).toEqual(["direct"]);
  });

  it("keeps Accountability for inventory triage with Reports off", () => {
    const editor = accessFor(ROLES["Inventory editor custom role"]);
    const tabs = filterTabsByEnabledModules(editor.allowedTabs, space([]), editor.canEditInventory);
    expect(tabs).toContain("accountability");
    expect(tabs).not.toContain("reports");
  });

  it("hides Accountability for an audit-only role with Reports off", () => {
    const auditor = accessFor(ROLES["Auditor custom role"]);
    expect(filterTabsByEnabledModules(auditor.allowedTabs, space([]), auditor.canEditInventory)).toEqual(["api", "audit"]);
  });

  it("withholds every module-gated tab until the module list is known", () => {
    expect(filterTabsByEnabledModules(all, undefined).filter((tab) => tab in MODULE_TABS)).toEqual([]);
  });
});

describe("makerspace chooser", () => {
  it("keeps Direct handout for a role that can return loans with self-checkout off", () => {
    const space: Makerspace = {
      id: 7, slug: "lab", name: "Lab", public_code: "LAB", telegram_group_chat_id: "",
      frontend_domain: null, hidden_from_central_directory: false, enabled_modules: [], enabled_features: [],
    };
    const user: StaffAuthUser = {
      username: "counter", role: "member", email_verified: true, is_superuser: false, must_change_password: false,
      makerspaces: [{
        id: space.id, slug: space.slug, role: null, role_id: 1, role_name: "Returns", role_slug: "returns",
        source: "membership", actions: ROLES["Return-only custom role"].actions, can_configure_machine_types: false,
        is_machine_only: false, can_see_machines: false, can_refer: false, can_verify: false, verified_at: null,
        referrals_enabled: false, currency: "inr",
      }],
    };
    expect(staffChoicePath(space, user, false, "/m/other/admin/direct-handout")).toBe("/m/lab/admin/direct-handout");
  });
});

describe("sidebar placement", () => {
  it("places every tab in exactly one group", () => {
    const grouped = TAB_GROUPS.flatMap((group) => group.tabs);
    expect([...grouped].sort()).toEqual([...STAFF_TAB_KEYS].sort());
    expect(new Set(grouped).size).toBe(grouped.length);
  });

  it.each(Object.keys(ROLES))("%s gets every allowed tab once and no empty group", (name) => {
    const tabs = accessFor(ROLES[name]).allowedTabs;
    const groups = staffNavGroups(tabs);
    expect(groups.every((group) => group.rows.length > 0)).toBe(true);
    expect(groups.flatMap((group) => group.rows.map((row) => row.tab)).sort()).toEqual([...tabs].sort());
  });
});
