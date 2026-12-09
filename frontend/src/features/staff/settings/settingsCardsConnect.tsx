import { featureEnabled } from "../../../lib/features";
import { SectionHeading } from "../../../components/ui";
import { ApiClientsTelegramSettings } from "../ApiClientsTelegramSettings";
import { IntegrationHealthPanel } from "../IntegrationHealthPanel";
import { MakerspaceStaffNotificationSettings } from "../MakerspaceAccessSettings";
import { MakerspaceArchiveRequestPanel } from "../MakerspaceArchiveRequestPanel";
import { MakerspaceCustomDomainSettings } from "../MakerspaceCustomDomainSettings";
import { MakerspaceEmailSettings } from "../MakerspaceEmailSettings";
import { MakerspacePaymentSettings } from "../MakerspacePaymentSettings";
import { MakerspaceSubdomainSettings } from "../MakerspaceSubdomainSettings";
import { MakerspaceWebhookSettings } from "../MakerspaceWebhookSettings";
import { NotificationDestinations } from "../NotificationDestinations";
import { NotificationMuteMatrix } from "../NotificationMuteMatrix";
import { NotificationRecipientPicker } from "../NotificationRecipientPicker";
import type { SettingsCardEntry, SettingsContext } from "./settingsTypes";

const always = () => true;
const shared = (ctx: SettingsContext) => ({ makerspace: ctx.makerspace, settings: ctx.settings, loading: ctx.loading });
const notifying = (ctx: SettingsContext) => ctx.on("email") || ctx.chatOn;
const canDeliverNotifications = (ctx: SettingsContext) => notifying(ctx) ||
  (ctx.on("mobile") && featureEnabled(ctx.settings?.enabled_features ?? ctx.makerspace.enabled_features ?? [], "mobile.push"));

/** Cards about how the space talks to people and systems, and where it lives on the web. */
export const CONNECT_CARDS: SettingsCardEntry[] = [
  {
    kind: "card", id: "staff-email-notifications", group: "notifications", title: "Staff email notifications",
    description: "Email managers when a request's status changes.",
    keywords: ["email", "mail", "managers", "staff", "alerts", "status change", "notify"],
    gate: (ctx) => ctx.on("email"),
    render: (ctx) => <MakerspaceStaffNotificationSettings {...shared(ctx)} />,
  },
  {
    kind: "card", id: "email-server", group: "notifications", title: "Email server (SMTP)",
    description: "Your own mail server, sender and a test message.",
    keywords: ["smtp", "mail", "email", "sender", "from address", "host", "port", "password", "test email", "tls"],
    gate: (ctx) => ctx.on("email"),
    render: (ctx) => <MakerspaceEmailSettings makerspace={ctx.makerspace} />,
  },
  {
    kind: "card", id: "mute-matrix", group: "notifications", title: "Notification channels and mutes",
    description: "Which events reach which people, per channel.",
    keywords: ["mute", "channel", "notifications", "email", "chat", "events", "preferences", "alerts", "silence"],
    gate: canDeliverNotifications,
    render: (ctx) => (
      <section className="grid min-w-0 gap-4">
        <SectionHeading title="Notification channels" description="Which events reach which people, and where they are delivered." />
        <NotificationMuteMatrix makerspaceId={ctx.makerspace.id} />
      </section>
    ),
  },
  {
    kind: "card", id: "notification-recipients", group: "notifications", title: "Who gets notified",
    description: "The staff each notification event goes to.",
    keywords: ["recipients", "notify", "staff", "roles", "who", "alerts", "people"],
    gate: notifying,
    render: (ctx) => <NotificationRecipientPicker makerspaceId={ctx.makerspace.id} machinesOn={ctx.on("machines")} />,
  },
  {
    // Rooms are chat destinations, and every channel here is its own module.
    kind: "card", id: "chat-destinations", group: "notifications", title: "Chat rooms",
    description: "Chat destinations and which events each one receives.",
    keywords: ["rooms", "chat", "destinations", "telegram", "slack", "discord", "mattermost", "channel", "group"],
    gate: (ctx) => ctx.chatOn,
    render: (ctx) => <NotificationDestinations availableChannels={ctx.enabledModules} makerspaceId={ctx.makerspace.id} />,
  },
  {
    kind: "card", id: "payments", group: "integrations", title: "Stripe payments",
    description: "Stripe keys and the currency members pay in.",
    keywords: ["stripe", "payments", "currency", "card", "keys", "secret", "webhook secret", "money", "billing", "dues"],
    gate: (ctx) => ctx.on("payments"),
    render: (ctx) => <MakerspacePaymentSettings makerspace={ctx.settings ?? ctx.makerspace} />,
  },
  {
    kind: "card", id: "integration-health", group: "integrations", title: "Integration health",
    description: "Whether each connected service is configured and working.",
    keywords: ["health", "status", "integrations", "diagnostics", "errors", "connected", "check"],
    gate: always,
    render: (ctx) => <IntegrationHealthPanel makerspace={ctx.makerspace} singleTenantLocked={ctx.singleTenantLocked} />,
  },
  {
    kind: "card", id: "telegram", group: "notifications", title: "Telegram alerts",
    description: "Send request alerts to a Telegram group.",
    keywords: ["telegram", "bot", "chat", "group", "chat id", "alerts"],
    gate: (ctx) => ctx.on("telegram") && ctx.canManage,
    render: (ctx) => <ApiClientsTelegramSettings makerspace={ctx.makerspace} />,
  },
  {
    kind: "card", id: "webhooks", group: "notifications", title: "Chat webhooks",
    description: "Incoming webhook URLs for Slack, Mattermost or Discord.",
    keywords: ["webhook", "slack", "discord", "mattermost", "chat", "url", "incoming"],
    gate: (ctx) => ctx.on("slack") || ctx.on("mattermost") || ctx.on("discord"),
    render: (ctx) => <MakerspaceWebhookSettings makerspace={ctx.makerspace} />,
  },
  {
    kind: "card", id: "subdomain", group: "domain", title: "Request a subdomain",
    description: "Ask the platform team for a dedicated subdomain.",
    keywords: ["subdomain", "domain", "dns", "url", "address", "hosting", "web"],
    gate: (ctx) => ctx.settings?.platform_hosting === true,
    render: (ctx) => <MakerspaceSubdomainSettings makerspace={ctx.makerspace} settings={ctx.settings} />,
  },
  {
    kind: "card", id: "custom-domain", group: "domain", title: "Custom domain",
    description: "Serve the public pages from your own domain.",
    keywords: ["domain", "custom domain", "dns", "txt record", "verification", "url", "cname", "hostname", "web"],
    gate: always,
    render: (ctx) => <MakerspaceCustomDomainSettings {...shared(ctx)} isSuperadmin={ctx.isSuperadmin} singleTenantLocked={ctx.singleTenantLocked} />,
  },
  {
    // Destructive: the registry keeps it last on the page (it renders the danger zone).
    kind: "card", id: "archive-request", group: "domain", title: "Archive this makerspace",
    description: "Ask the platform to archive this makerspace. Danger zone.",
    keywords: ["archive", "delete", "close", "shut down", "danger", "remove", "deactivate"],
    gate: (ctx) => ctx.canManage,
    render: (ctx) => <MakerspaceArchiveRequestPanel makerspaceId={ctx.makerspace.id} canManageMakerspace={ctx.canManage} />,
  },
];
