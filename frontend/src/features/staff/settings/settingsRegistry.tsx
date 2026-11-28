import { CONNECT_CARDS } from "./settingsCardsConnect";
import { SPACE_CARDS } from "./settingsCardsSpace";
import { LINK_ENTRIES as L } from "./settingsLinks";
import type { SettingsCardEntry, SettingsContext, SettingsEntry, SettingsGroupId } from "./settingsTypes";

export type { SettingsCardEntry, SettingsContext, SettingsEntry, SettingsGroupId, SettingsLinkEntry } from "./settingsTypes";

/** Task-oriented groups, in tab order. A group with no visible entry gets no tab. */
export const SETTINGS_GROUPS: { id: SettingsGroupId; label: string }[] = [
  { id: "profile", label: "Profile & public page" },
  { id: "members", label: "Members & access" },
  { id: "bookings", label: "Bookings" },
  { id: "machines", label: "Machines & printing" },
  { id: "loans", label: "Loans & inventory" },
  { id: "notifications", label: "Notifications & email" },
  { id: "integrations", label: "Payments & integrations" },
  { id: "domain", label: "Platform, data & domain" },
];

export const GROUP_LABELS = Object.fromEntries(SETTINGS_GROUPS.map((group) => [group.id, group.label])) as Record<SettingsGroupId, string>;

const card = Object.fromEntries([...SPACE_CARDS, ...CONNECT_CARDS].map((entry) => [entry.id, entry])) as Record<string, SettingsCardEntry>;

/**
 * Every setting, in page order. Order within a group is render order, which is why this is
 * spelled out rather than derived: links sit after a group's cards, and the archive request
 * renders the danger zone so it must stay the very last thing on its tab.
 */
export const SETTINGS_ENTRIES: SettingsEntry[] = [
  card.branding, card.location, card["public-stats"],
  card.membership, card.geofence, card.checkin, L.users, L.eventCheckin,
  card["booking-emails"], card["booking-rules"],
  card["print-status"], card.filament, L.consumablePools, L.machineTypes, L.machineListing,
  card.general, card["item-codes"], card["evidence-retention"], L.claimCodes,
  // Set up delivery (SMTP, then each chat channel), then routing (who, mutes), then staff email.
  card["email-server"], card.telegram, card.webhooks, card["chat-destinations"], card["notification-recipients"], card["mute-matrix"],
  card["staff-email-notifications"], L.emailTemplates, L.emailLog,
  card.payments, card["integration-health"], L.api,
  // Features sits directly before the Modules link: both switch whole surfaces on and off.
  card.subdomain, card["custom-domain"], card["superadmin-access"], card.features,
  L.modules, L.exports, L.backups, L.migration, L.platform,
  card["archive-request"],
];

/** The entries this actor may see. Anything gated off is neither rendered nor searchable. */
export function visibleSettingsEntries(ctx: SettingsContext, entries: SettingsEntry[] = SETTINGS_ENTRIES) {
  return entries.filter((entry) => entry.gate(ctx));
}

export function visibleSettingsGroups(entries: SettingsEntry[]) {
  return SETTINGS_GROUPS.filter((group) => entries.some((entry) => entry.group === group.id));
}

/** Every query word must appear in the entry's title, description or keywords. */
export function searchSettingsEntries(entries: SettingsEntry[], query: string) {
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return [];
  const matches = entries.filter((entry) => {
    const haystack = [entry.title, entry.description, ...entry.keywords].join(" ").toLowerCase();
    return terms.every((term) => haystack.includes(term));
  });
  // Title hits first; otherwise page order, so results read like the page does.
  const titleHit = (entry: SettingsEntry) => terms.every((term) => entry.title.toLowerCase().includes(term));
  return [...matches.filter(titleHit), ...matches.filter((entry) => !titleHit(entry))];
}
