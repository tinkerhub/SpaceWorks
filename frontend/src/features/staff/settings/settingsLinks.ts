import { staffTabPath } from "../staffTabs";
import type { SettingsContext, SettingsGroupId, SettingsLinkEntry } from "./settingsTypes";

// Settings that live on their own console page. Each link is gated by the SAME list the
// sidebar renders (`allowedTabs`: getStaffAccess permissions narrowed by
// filterTabsByEnabledModules), so Settings never offers a page the sidebar would hide.
function link(
  id: string,
  group: SettingsGroupId,
  tab: string,
  title: string,
  description: string,
  keywords: string[],
  extraGate: (ctx: SettingsContext) => boolean = () => true,
): SettingsLinkEntry {
  return {
    kind: "link", id, group, title, description, keywords,
    gate: (ctx) => ctx.allowedTabs.includes(tab) && extraGate(ctx),
    // Platform settings are deployment-wide, never makerspace-scoped: the sidebar links
    // the bare path for the same reason.
    href: (ctx) => (tab === "platform" ? "/admin/platform" : staffTabPath(tab, false, ctx.makerspace.slug, ctx.singleTenantLocked)),
  };
}

export const LINK_ENTRIES: Record<string, SettingsLinkEntry> = {
  users: link("users", "members", "users", "Users & roles", "Staff accounts, roles, permissions and invitations.",
    ["users", "staff", "roles", "permissions", "invite", "invitations", "team", "managers", "accounts", "rbac"]),
  eventCheckin: link("event-checkin-station", "members", "events", "Event check-in stations", "PIN check-in station for each event, set on the event.",
    ["event", "check in", "station", "pin", "kiosk", "attendance", "scanner"]),
  // Per-type consumable stock lives on each machine type's page; the Filament card above it
  // only sets the makerspace-wide low-stock threshold. Same gate as that page's section.
  consumablePools: link("consumable-pools", "machines", "machines", "Consumable pools", "Filament and other stock per machine type, on each type's page under Machines.",
    ["consumables", "pools", "filament", "spool", "stock", "material", "add stock", "3d printer"],
    (ctx) => ctx.on("machine_service") && ctx.canManageMachines),
  machineTypes: link("machine-types", "machines", "machines", "Machine types & pricing", "Machine types, pricing and booking options, under Machines.",
    ["machine types", "pricing", "rates", "laser", "cnc", "3d printer", "categories", "hourly"]),
  machineListing: link("machine-public-listing", "machines", "machines", "Machine public listing", "What each machine shows publicly, set on the machine.",
    ["public listing", "machine", "visibility", "photo", "description", "public page"],
    (ctx) => ctx.canManageMachines),
  claimCodes: link("member-claim-codes", "loans", "direct", "Member claim codes", "Codes that let walk-in borrowers claim their member account.",
    ["claim code", "walk in", "member", "direct handout", "account", "redeem"],
    (ctx) => ctx.on("member_accounts")),
  emailTemplates: link("email-templates", "notifications", "emailtemplates", "Email templates", "Wording of the emails sent to requesters and staff.",
    ["templates", "email", "mail", "wording", "copy", "message", "subject"]),
  emailLog: link("email-log", "notifications", "email-logs", "Email log", "Every email sent, skipped or failed.",
    ["log", "email", "mail", "delivery", "sent", "failed", "bounced", "history"]),
  api: link("api-access", "integrations", "api", "API access", "API clients and keys for other systems.",
    ["api", "api key", "token", "client", "integration", "hmac", "developer", "scopes"]),
  exports: link("data-export", "domain", "exports", "Data export", "Download this makerspace's data.",
    ["export", "download", "csv", "data", "gdpr", "archive", "backup"]),
  backups: link("backup-restore", "domain", "backups", "Backup & restore", "Back up the makerspace and restore from a backup.",
    ["backup", "restore", "snapshot", "recovery", "disaster"]),
  migration: link("tenant-migration", "domain", "migration", "Tenant migration", "Move this makerspace between servers.",
    ["migration", "migrate", "move", "transfer", "tenant", "server", "import"]),
  modules: link("modules", "domain", "modules", "Modules", "Install and switch off whole modules.",
    ["modules", "install", "uninstall", "enable", "disable", "purge", "features", "apps"]),
  platform: link("platform-settings", "domain", "platform", "Platform settings", "Deployment-wide settings for every makerspace.",
    ["platform", "deployment", "global", "sign in", "oauth", "social login", "stripe connect", "server"]),
};
