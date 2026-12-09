import { expandImpliedActions } from "./impliedActions";

const ALL_TABS = [
  "dashboard", "notifications", "requests", "direct", "handover", "inventory", "needsfix", "categories", "machines", "events", "bookings", "members", "tobuy", "transfers",
  "stocktake", "containers", "ledger", "reports", "accountability", "warranty", "bulk", "qr", "scanner", "api", "settings", "emailtemplates", "users", "platform", "audit",
  "email-logs", "payments", "modules", "exports", "backups", "migration",
] as const;

export const STAFF_TAB_KEYS: readonly string[] = ALL_TABS;

export const TAB_LABELS: Record<string, string> = {
  dashboard: "Dashboard",
  notifications: "Notifications",
  requests: "Requests",
  direct: "Direct handout",
  handover: "Job handover",
  ledger: "Ledger",
  inventory: "Inventory",
  categories: "Categories",
  needsfix: "Fix shelf",
  stocktake: "Stocktake",
  transfers: "Transfers",
  containers: "Containers",
  bulk: "Bulk import",
  qr: "QR Tools",
  scanner: "Scanner",
  machines: "Machines",
  events: "Events",
  bookings: "Bookings",
  members: "Members",
  tobuy: "To Buy",
  reports: "Reports",
  accountability: "Overdue & problems",
  warranty: "Warranties",
  audit: "Audit log",
  users: "Users",
  settings: "Settings",
  emailtemplates: "Email templates",
  "email-logs": "Email log",
  api: "API access",
  platform: "Platform settings",
  payments: "Payments",
  modules: "Modules",
  exports: "Data export",
  backups: "Backup & restore",
  migration: "Tenant migration",
};

// Grouped by desk task: what staff do at the counter (Operate), keeping stock right
// (Inventory), the occasional catalogue/label setup (Inventory setup), and read-only
// oversight (Insights). Group labels are also the keys `useNavGroupsOpen` remembers.
export const TAB_GROUPS: { label: string; tabs: string[] }[] = [
  { label: "Operate", tabs: ["dashboard", "notifications", "requests", "direct", "handover", "accountability", "payments"] },
  { label: "Inventory", tabs: ["inventory", "stocktake", "needsfix", "transfers", "tobuy", "ledger"] },
  { label: "Inventory setup", tabs: ["categories", "containers", "qr", "scanner", "bulk"] },
  { label: "Machines", tabs: ["machines"] },
  { label: "Events", tabs: ["events"] },
  { label: "Bookings", tabs: ["bookings"] },
  { label: "Members", tabs: ["members"] },
  { label: "Insights", tabs: ["reports", "warranty", "audit"] },
  { label: "Admin", tabs: ["users", "settings", "emailtemplates", "email-logs", "api", "exports", "backups", "migration", "modules", "platform"] },
];

// Permissions only. Module availability is decided in exactly one place --
// `filterTabsByEnabledModules` in staffTabs.ts -- because two maps naming the same tab
// is how a tab ends up gated in the sidebar but not on the route, or vice versa.
/**
 * `isMachineOnly` is SERVER-derived (`is_machine_only` on the membership) and must not be
 * re-derived from `actions`: a null-`assigned_role` legacy membership is scope-exempt and
 * cannot be expressed here, and holding `manage_machines` is a different question from
 * being narrowed by machine scope. The backend refuses the notification inbox for exactly
 * this actor, so a locally-guessed value would render a tab that 403s on every request.
 *
 * `organizationOnly` is the auth payload's `source === "organization"`: the actor reaches
 * this space through an organization grant and holds no local membership. Organization
 * grants confer actions, never identity, so the membership-scoped surfaces refuse them --
 * the dashboard and notification inbox (`rbac.scope_by_makerspace`) and every machine
 * surface (`machines.access.can_see_machines` reads the local role or operator row).
 *
 * `canSeeMachines` is the auth payload's `can_see_machines`, also server-derived: a machine
 * role whose scope reaches nothing is refused the machine list, so its tab would only 403.
 * It can also admit an assigned operator. Older auth payloads fall back to the machine grants.
 */
export function getStaffAccess(
  actions: readonly string[],
  isSuperadmin: boolean,
  singleTenantLocked: boolean,
  isMachineOnly = false,
  organizationOnly = false,
  canSeeMachines?: boolean,
) {
  // Expanded through the backend's implications so a tab never depends on whether the list
  // came pre-expanded: edit_inventory, manage_qr and issue_direct_loan each carry
  // view_inventory, which every one of their tabs loads first.
  const effective = expandImpliedActions(actions);
  const has = (action: string) => isSuperadmin || effective.has(action);
  const canEditInventory = has("edit_inventory");
  const canViewInventory = has("view_inventory");
  const localMembership = isSuperadmin || !organizationOnly;
  const canSeePrinting = localMembership && (has("manage_printing") || has("manage_machines"));
  const canManageMachines = has("manage_machines");
  const canManageEvents = has("manage_events");
  const canManageBookings = has("manage_bookings");
  const canViewAudit = has("view_audit");
  const canManageQr = has("manage_qr");
  const canManageMakerspace = has("manage_makerspace");
  const canIssueDirectLoan = has("issue_direct_loan");
  const canAssignBox = has("assign_box");
  const canIssueRequest = has("issue_request");
  const canReturnRequest = has("return_request");
  // Opening a stored issue/return photo needs UPLOAD_EVIDENCE (the evidence endpoint's gate,
  // a Hard Rule), so a reviewer without it gets no "View photo" buttons that only fail.
  const canViewEvidence = has("upload_evidence");
  const canReviewRequests = has("accept_request");
  const canCancelRequests = has("reject_request");
  const canSeeHardware = canReviewRequests || canCancelRequests || canAssignBox || canIssueRequest || canReturnRequest;
  const canUseToBuy = has("edit_inventory") || has("manage_printing") || has("manage_machines") || has("manage_makerspace");
  const canChooseToBuyKind = has("manage_makerspace");
  const canSeeDashboard = has("view_inventory") || has("manage_printing") || has("manage_machines") || has("manage_makerspace");
  // Mirrors rbac.HANDOUT_ACTIONS / _HANDOUT_MUTATIONS. `collect_service_request` belongs
  // here so a front-desk role that also hands over finished machine jobs still reads as
  // handover-only and keeps the narrow tab set, rather than being shown the whole console.
  const HANDOUT = ["view_inventory", "assign_box", "issue_request", "issue_direct_loan", "return_request", "upload_evidence", "collect_service_request"];
  const HANDOUT_MUTATIONS = ["assign_box", "issue_request", "issue_direct_loan", "return_request", "upload_evidence", "collect_service_request"];
  const handoutOnly = !isSuperadmin && actions.length > 0 && actions.every((action) => HANDOUT.includes(action)) && actions.some((action) => HANDOUT_MUTATIONS.includes(action));
  // Mirrors the backend IMPLIED_ACTIONS edge: managing machines includes handing their
  // finished work over, so a manager needs no separate grant.
  const canCollectServiceRequests = has("collect_service_request") || canManageMachines;
  const printingOnly = canSeePrinting && !canEditInventory && !canManageMakerspace;
  const machinesVisible = localMembership && (canSeeMachines ?? canSeePrinting);
  const baseTabs = handoutOnly
    ? ["requests", "direct", "handover", "machines", "api"]
    : ALL_TABS;
  const allowedTabs: readonly string[] = baseTabs.filter((tabName) => {
    // Dashboard and inbox resolve the space through `rbac.scope_by_makerspace`, which only
    // a local membership widens -- an organization grant alone is a 404 there.
    if (tabName === "dashboard") return !handoutOnly && localMembership && (isSuperadmin || canSeeDashboard);
    // The inbox has no machine provenance and its read state is makerspace-wide, so the
    // backend withholds it from a per-type maintainer entirely. Omit the tab rather than
    // render one that 403s — the same reason a tombstoned app's sidebar entry is dropped.
    // Past those two refusals the inbox still needs VIEW_INVENTORY, MANAGE_PRINTING (which
    // MANAGE_MACHINES implies) or MANAGE_MAKERSPACE -- `_makerspace_for_manager` on the server.
    if (tabName === "notifications") {
      return !handoutOnly && !isMachineOnly && localMembership && (canViewInventory || canSeePrinting || canManageMakerspace);
    }
    if (tabName === "tobuy") return canUseToBuy;
    if (tabName === "needsfix") return canViewInventory;
    if (tabName === "categories") return canViewInventory;
    if (tabName === "bulk") return canEditInventory;
    if (tabName === "stocktake") return canViewInventory;
    // A return-only role lists the handouts it may take back (no new-handout form).
    if (tabName === "direct") return canIssueDirectLoan || canReturnRequest;
    if (tabName === "handover") return canCollectServiceRequests;
    if (tabName === "inventory") return canViewInventory;
    if (tabName === "ledger") return canViewInventory;
    if (tabName === "transfers") return canViewInventory;
    if (tabName === "containers") return canViewInventory;
    if (tabName === "qr") return canManageQr;
    if (tabName === "scanner") return canViewInventory;
    if (tabName === "audit") return canViewAudit;
    if (tabName === "accountability") return canViewAudit || canEditInventory;
    // `_makerspace_for_catalog` resolves the space through the union of the reports'
    // `required_action`s -- VIEW_AUDIT (the default), EDIT_INVENTORY (coverage reports) and
    // MANAGE_MAKERSPACE. VIEW_INVENTORY alone is in none of them, so an inventory viewer
    // (and a printing/machine-only role) would land on a catalog that 404s.
    if (tabName === "reports") return canViewAudit || canEditInventory || canManageMakerspace;
    if (tabName === "warranty") return canEditInventory || canSeePrinting;
    if (tabName === "users") return canManageMakerspace;
    if (tabName === "settings") return canManageMakerspace;
    // `STREAM_ACTIONS` in views_email_templates_common: hardware, printing, maintenance,
    // events, bookings and membership streams, each reachable by its own action (or
    // MANAGE_MAKERSPACE). An events- or bookings-only role edits its own stream's wording.
    if (tabName === "emailtemplates") {
      return canEditInventory || has("manage_printing") || canManageEvents || canManageBookings || canManageMakerspace;
    }
    if (tabName === "email-logs") return canManageMakerspace;
    if (tabName === "api") return canManageMakerspace || (localMembership && actions.length > 0);
    if (tabName === "platform") return isSuperadmin && !singleTenantLocked;
    // Superadmin-only, matching the backend: `enabled_modules` is superadmin-owned and a
    // staff PATCH carrying it is a hard 403. Unlike `platform` this IS available in a
    // single-tenant deployment -- that operator is exactly who needs to install modules.
    if (tabName === "modules") return isSuperadmin;
    // `machines.access.can_see_machines` also admits a role that holds a machine type's
    // `managing_action` (manage_printing for the built-in 3D printer type) outright.
    if (tabName === "machines") return machinesVisible;
    if (tabName === "events") return canManageEvents;
    if (tabName === "bookings") return canManageBookings;
    if (tabName === "members") return canManageMakerspace;
    if (tabName === "payments") return canManageMakerspace;
    if (tabName === "exports") return canManageMakerspace;
    if (tabName === "backups") return canManageMakerspace;
    // Tenant migration lives under /admin/platform/ like `platform`, and the backend refuses
    // that surface on an origin-locked (single-tenant) site, so the tab would only 403.
    if (tabName === "migration") return isSuperadmin && !singleTenantLocked;
    if (tabName === "requests") return canSeeHardware;
    return true;
  });
  return {
    handoutOnly,
    printingOnly,
    canSeeHardware,
    canSeePrinting,
    canUseToBuy,
    canEditInventory,
    canViewInventory,
    canIssueDirectLoan,
    canIssueRequest,
    canAssignBox,
    canReturnRequest,
    canViewEvidence,
    canReviewRequests,
    canCancelRequests,
    canViewAudit,
    canManageQr,
    canManageMakerspace,
    canManageMachines,
    canManageEvents,
    canManageBookings,
    canCollectServiceRequests,
    canChooseToBuyKind,
    allowedTabs,
    // A handover-only staffer lands on Requests when they have it -- but a collect-only
    // role does not, and defaulting to a tab they cannot open would open the console on an
    // error. Fall through to whatever they actually have.
    defaultTab: handoutOnly
      ? (allowedTabs.includes("requests") ? "requests" : (allowedTabs[0] ?? "handover"))
      : (allowedTabs.includes("dashboard") ? "dashboard" : (allowedTabs[0] ?? "dashboard")),
  };
}
