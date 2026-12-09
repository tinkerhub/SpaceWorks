import { MakerspacePrintStatusSettings, MakerspaceSuperadminAccessSettings } from "../MakerspaceAccessSettings";
import { MakerspaceBookingRulesSettings } from "../MakerspaceBookingRulesSettings";
import { MakerspaceBookingSettings } from "../MakerspaceBookingSettings";
import { MakerspaceBrandingSettings } from "../MakerspaceBrandingSettings";
import { MakerspaceCheckinSettings } from "../MakerspaceCheckinSettings";
import { MakerspaceFeatureSettings } from "../MakerspaceFeatureSettings";
import { MakerspaceFilamentSettings } from "../MakerspaceFilamentSettings";
import { MakerspaceGeneralSettings } from "../MakerspaceGeneralSettings";
import { MakerspaceGeofenceSettings } from "../MakerspaceGeofenceSettings";
import { MakerspaceItemCodeSettings } from "../MakerspaceItemCodeSettings";
import { MakerspaceLocationSettings } from "../MakerspaceLocationSettings";
import { MakerspaceMembershipSettings } from "../MakerspaceMembershipSettings";
import { MakerspacePublicStatsSettings } from "../MakerspacePublicStatsSettings";
import { EvidenceRetentionPanel } from "../EvidenceRetentionPanel";
import type { SettingsCardEntry, SettingsContext } from "./settingsTypes";

const always = () => true;
const shared = (ctx: SettingsContext) => ({ makerspace: ctx.makerspace, settings: ctx.settings, loading: ctx.loading });

/** Cards about the space itself: its public face, who belongs, bookings, machines, loans and platform switches. */
export const SPACE_CARDS: SettingsCardEntry[] = [
  {
    kind: "card", id: "branding", group: "profile", title: "Branding",
    description: "Logo and cover image on the public pages.",
    keywords: ["logo", "cover", "image", "theme", "wordmark", "brand", "picture", "banner"],
    gate: always,
    render: (ctx) => <MakerspaceBrandingSettings {...shared(ctx)} />,
  },
  {
    kind: "card", id: "general", group: "loans", title: "General",
    description: "Default loan days and whether the public can browse inventory.",
    keywords: ["loan", "days", "return window", "due date", "public inventory", "catalog", "browse"],
    gate: always,
    render: (ctx) => <MakerspaceGeneralSettings {...shared(ctx)} />,
  },
  {
    kind: "card", id: "item-codes", group: "loans", title: "Item codes",
    description: "The prefix every item code starts with.",
    keywords: ["prefix", "label", "sku", "code", "category code", "naming"],
    gate: always,
    render: (ctx) => <MakerspaceItemCodeSettings {...shared(ctx)} />,
  },
  {
    kind: "card", id: "location", group: "profile", title: "Location",
    description: "Public location label and map link.",
    keywords: ["address", "map", "google maps", "where", "directions", "place"],
    gate: always,
    render: (ctx) => <MakerspaceLocationSettings {...shared(ctx)} />,
  },
  {
    kind: "card", id: "public-stats", group: "profile", title: "Public stats",
    description: "A public activity page with popular hardware and current loans.",
    keywords: ["statistics", "activity", "dashboard", "holder names", "leaderboard", "public page"],
    gate: always,
    render: (ctx) => <MakerspacePublicStatsSettings {...shared(ctx)} />,
  },
  {
    // Self checkout here also decides whether the staff console shows the Direct handout tab
    // (`filterTabsByEnabledModules`), which is why it sits beside the Modules link.
    kind: "card", id: "features", group: "domain", title: "Features",
    description: "Turn on the sub-features this makerspace uses. Self checkout also shows or hides the staff Direct handout tab.",
    keywords: ["feature", "toggle", "switch", "self checkout", "enable", "disable", "modules", "options", "direct handout", "handout tab", "walk in"],
    gate: always,
    render: (ctx) => <MakerspaceFeatureSettings {...shared(ctx)} />,
  },
  {
    kind: "card", id: "membership", group: "members", title: "Membership",
    description: "How people join, referrals and what joining costs.",
    keywords: ["members", "join", "dues", "fee", "referral", "invite only", "open", "policy", "subscription"],
    gate: (ctx) => ctx.on("membership"),
    render: (ctx) => <MakerspaceMembershipSettings {...shared(ctx)} />,
  },
  {
    // Presence sessions are started by members, so the geofence only means something
    // while the membership module is on.
    kind: "card", id: "geofence", group: "members", title: "Presence geofence",
    description: "Require member location when a presence session starts.",
    keywords: ["geofence", "location", "gps", "radius", "presence", "latitude", "longitude", "attendance"],
    gate: (ctx) => ctx.on("membership"),
    render: (ctx) => <MakerspaceGeofenceSettings {...shared(ctx)} />,
  },
  {
    // The card itself shows non-managers only a space on the `checked_in` policy; the gate
    // repeats that so a card that would render nothing is never offered in search.
    kind: "card", id: "checkin", group: "members", title: "Check-in",
    description: "Let people borrow by checking in, verified against a live roster.",
    // This card also holds the account-less ("anyone") and account-required switches, so
    // it must be findable by those words, not only by "check-in".
    keywords: ["check in", "checkin", "roster", "presence", "request access", "who can borrow", "requests", "attendance", "api",
      "anyone", "no account", "account-less", "anonymous", "public requests", "borrow requests", "account required"],
    gate: (ctx) => ctx.canManage || ctx.checkinMode === "checked_in",
    render: (ctx) => <MakerspaceCheckinSettings makerspace={ctx.makerspace} canManageMakerspace={ctx.canManage} />,
  },
  {
    kind: "card", id: "superadmin-access", group: "domain", title: "Superadmin access",
    description: "Who outside this makerspace can see it.",
    keywords: ["superadmin", "platform", "support", "access", "visibility", "privacy", "directory"],
    gate: always,
    render: (ctx) => <MakerspaceSuperadminAccessSettings {...shared(ctx)} isSuperadmin={ctx.isGlobalSuperadmin ?? ctx.isSuperadmin} />,
  },
  {
    kind: "card", id: "booking-emails", group: "bookings", title: "Booking emails",
    description: "What people who book a space hear from you.",
    keywords: ["booking", "reservation", "email", "requester", "confirmation", "room"],
    gate: (ctx) => ctx.on("bookings"),
    render: (ctx) => <MakerspaceBookingSettings {...shared(ctx)} />,
  },
  {
    kind: "card", id: "booking-rules", group: "bookings", title: "Booking rules per space",
    description: "How long, how far ahead and with whose approval each space can be booked.",
    keywords: ["booking", "reservation", "approval", "duration", "lead time", "room", "space", "calendar"],
    gate: (ctx) => ctx.on("bookings"),
    render: (ctx) => <MakerspaceBookingRulesSettings makerspace={ctx.makerspace} />,
  },
  {
    kind: "card", id: "print-status", group: "machines", title: "Public print status recovery",
    description: "Whether a lost print status link can be recovered by email.",
    keywords: ["print", "3d printer", "status", "lookup", "token", "recover", "email"],
    gate: (ctx) => ctx.on("printing"),
    render: (ctx) => <MakerspacePrintStatusSettings {...shared(ctx)} />,
  },
  {
    kind: "card", id: "filament", group: "machines", title: "Filament",
    description: "Keep spools stocked without counting by hand.",
    keywords: ["filament", "spool", "low stock", "threshold", "grams", "consumables", "3d printer"],
    gate: (ctx) => ctx.on("machine_service"),
    render: (ctx) => <MakerspaceFilamentSettings {...shared(ctx)} />,
  },
  {
    // Retention governs hardware issue/return evidence, so it lives with the makerspace's
    // own settings rather than under any optional module.
    kind: "card", id: "evidence-retention", group: "loans", title: "Evidence photo retention",
    description: "How long issue and return photos are kept.",
    keywords: ["retention", "photos", "evidence", "delete", "expire", "storage", "privacy", "images"],
    gate: (ctx) => ctx.on("evidence_uploads") && ctx.canManage,
    render: (ctx) => <EvidenceRetentionPanel makerspaceId={ctx.makerspace.id} />,
  },
];
