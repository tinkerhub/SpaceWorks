import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});

// Every card is a stub carrying its own name: these tests pin where the registry puts each
// card and who may find it, not what the cards do.
function stub(name: string) {
  return () => <div>{`card:${name}`}</div>;
}
vi.mock("./MakerspaceAccessSettings", () => ({
  MakerspacePrintStatusSettings: stub("print-status"),
  MakerspaceStaffNotificationSettings: stub("staff-email"),
  MakerspaceSuperadminAccessSettings: stub("superadmin-access"),
}));
vi.mock("./MakerspaceBrandingSettings", () => ({ MakerspaceBrandingSettings: stub("branding") }));
vi.mock("./MakerspaceGeneralSettings", () => ({ MakerspaceGeneralSettings: stub("general") }));
vi.mock("./MakerspaceItemCodeSettings", () => ({ MakerspaceItemCodeSettings: stub("item-codes") }));
vi.mock("./MakerspaceFeatureSettings", () => ({ MakerspaceFeatureSettings: stub("features") }));
vi.mock("./MakerspaceCheckinSettings", () => ({ MakerspaceCheckinSettings: stub("checkin") }));
vi.mock("./MakerspaceLocationSettings", () => ({ MakerspaceLocationSettings: stub("location") }));
vi.mock("./MakerspaceGeofenceSettings", () => ({ MakerspaceGeofenceSettings: stub("geofence") }));
vi.mock("./MakerspacePublicStatsSettings", () => ({ MakerspacePublicStatsSettings: stub("public-stats") }));
vi.mock("./MakerspaceSubdomainSettings", () => ({ MakerspaceSubdomainSettings: stub("subdomain") }));
vi.mock("./MakerspaceCustomDomainSettings", () => ({ MakerspaceCustomDomainSettings: stub("custom-domain") }));
vi.mock("./MakerspaceArchiveRequestPanel", () => ({ MakerspaceArchiveRequestPanel: stub("archive") }));
vi.mock("./IntegrationHealthPanel", () => ({ IntegrationHealthPanel: stub("integration-health") }));
vi.mock("./NotificationMuteMatrix", () => ({ NotificationMuteMatrix: stub("mute-matrix") }));
vi.mock("./NotificationRecipientPicker", () => ({ NotificationRecipientPicker: stub("recipient-picker") }));
vi.mock("./NotificationDestinations", () => ({ NotificationDestinations: stub("destinations") }));
vi.mock("./MakerspaceMembershipSettings", () => ({ MakerspaceMembershipSettings: stub("membership") }));
vi.mock("./MakerspacePaymentSettings", () => ({ MakerspacePaymentSettings: stub("payments") }));
vi.mock("./MakerspaceBookingSettings", () => ({ MakerspaceBookingSettings: stub("booking-emails") }));
vi.mock("./MakerspaceBookingRulesSettings", () => ({ MakerspaceBookingRulesSettings: stub("booking-rules") }));
vi.mock("./MakerspaceFilamentSettings", () => ({ MakerspaceFilamentSettings: stub("filament") }));
vi.mock("./MakerspaceEmailSettings", () => ({ MakerspaceEmailSettings: stub("email") }));
vi.mock("./MakerspaceWebhookSettings", () => ({ MakerspaceWebhookSettings: stub("webhooks") }));
vi.mock("./ApiClientsTelegramSettings", () => ({ ApiClientsTelegramSettings: stub("telegram") }));
vi.mock("./EvidenceRetentionPanel", () => ({ EvidenceRetentionPanel: stub("evidence-retention") }));

import { MakerspaceSettingsPanel } from "./MakerspaceSettingsPanel";
import type { Makerspace } from "./panels/shared";
import { SETTINGS_ENTRIES } from "./settings/settingsRegistry";

const CORE = ["public_inventory", "request_workflow", "staff_admin", "scanner", "qr_management", "evidence_uploads"];
const ALL_MODULES = [
  ...CORE, "membership", "member_accounts", "bookings", "printing", "machines", "machine_service",
  "email", "telegram", "slack", "mattermost", "discord", "payments", "events",
];
const ALL_LINK_TABS = ["users", "events", "machines", "direct", "emailtemplates", "email-logs", "api", "exports", "backups", "migration", "modules", "platform"];

// Every setting the console has, in page order. Losing one from the registry -- or gating
// it off with every module on and full rights -- fails here.
const EVERY_ENTRY = [
  "branding", "location", "public-stats",
  "membership", "geofence", "checkin", "users", "event-checkin-station",
  "booking-emails", "booking-rules",
  "print-status", "filament", "consumable-pools", "machine-types", "machine-public-listing",
  "general", "item-codes", "evidence-retention", "member-claim-codes",
  "email-server", "telegram", "webhooks", "chat-destinations", "notification-recipients", "mute-matrix",
  "staff-email-notifications", "email-templates", "email-log",
  "payments", "integration-health", "api-access",
  "subdomain", "custom-domain", "superadmin-access", "features",
  "modules", "data-export", "backup-restore", "tenant-migration", "platform-settings",
  "archive-request",
];

function space(modules: string[]): Makerspace {
  return {
    id: 7, name: "Forge", public_code: "forge", slug: "forge", telegram_group_chat_id: "",
    frontend_domain: null, hidden_from_central_directory: false, enabled_modules: modules, enabled_features: [],
    platform_hosting: true,
  };
}

function LocationProbe() {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <output data-testid="location">{location.pathname + location.search}</output>
      <button type="button" onClick={() => navigate(-1)}>history back</button>
    </>
  );
}

type Options = { modules?: string[]; manage?: boolean; tabs?: string[]; url?: string; locked?: boolean };
function renderSettings({ modules = ALL_MODULES, manage = true, tabs = ALL_LINK_TABS, url = "/m/forge/admin/settings", locked = false }: Options = {}) {
  const makerspace = space(modules);
  staffRequest.mockResolvedValue(makerspace);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter initialEntries={[url]}>
      <QueryClientProvider client={client}>
        <MakerspaceSettingsPanel
          makerspace={makerspace} isSuperadmin={manage} canManageMakerspace={manage} canManageMachines={manage}
          allowedTabs={tabs} singleTenantLocked={locked}
        />
        <LocationProbe />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

const search = (value: string) => fireEvent.change(screen.getByRole("searchbox", { name: "Search settings" }), { target: { value } });
const selectedTab = () => screen.getAllByRole("tab").find((tab) => tab.getAttribute("aria-selected") === "true")?.textContent;
const location = () => screen.getByTestId("location").textContent;

beforeEach(() => {
  staffRequest.mockReset();
});

describe("settings registry", () => {
  it("keeps every setting, in page order", () => {
    expect(SETTINGS_ENTRIES.map((entry) => entry.id)).toEqual(EVERY_ENTRY);
  });

  it("renders every entry under some group with all modules on", async () => {
    renderSettings();
    // Subdomain waits on the fetched `platform_hosting`, so wait for the full data first.
    await screen.findByText("card:branding");
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Platform, data & domain" }));
    await screen.findByText("card:subdomain");
    const rendered: string[] = [];
    for (const tab of screen.getAllByRole("tab")) {
      fireEvent.mouseDown(tab);
      await screen.findByRole("tabpanel");
      for (const node of screen.getByRole("tabpanel").querySelectorAll("[id^='settings-']")) rendered.push(node.id.replace("settings-", ""));
    }
    expect(rendered).toEqual(EVERY_ENTRY);
  });

  it("keeps the archive request last on its tab, after the links", async () => {
    renderSettings();
    await screen.findByText("card:branding");
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Platform, data & domain" }));
    expect(screen.getByRole("tabpanel").lastElementChild).toHaveTextContent("card:archive");
  });
});

describe("settings gates", () => {
  it("hides manager-only entries from a non-manager, in the tabs and in search", async () => {
    renderSettings({ modules: [...CORE, "telegram"], manage: false, tabs: [] });
    await screen.findByText("card:branding");
    // General and Item codes keep Loans & inventory open to everyone; retention stays managers-only.
    expect(screen.getByRole("tab", { name: "Loans & inventory" })).toBeInTheDocument();
    search("retention");
    expect(await screen.findByText("No settings match")).toBeInTheDocument();
    search("telegram");
    expect(await screen.findByRole("button", { name: /^Chat rooms/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Telegram alerts/ })).not.toBeInTheDocument();
    search("archive");
    expect(await screen.findByText("No settings match")).toBeInTheDocument();
  });

  it("never indexes a link the sidebar would hide", async () => {
    renderSettings({ tabs: ["exports"] });
    await screen.findByText("card:branding");
    search("roles");
    expect(screen.queryByRole("link", { name: /^Users & roles/ })).not.toBeInTheDocument();
    search("export");
    expect(await screen.findByRole("link", { name: /^Data export/ })).toBeInTheDocument();
  });
});

describe("settings search", () => {
  it("finds a card by keyword and opens its group on select", async () => {
    renderSettings({ modules: [...CORE, "email"] });
    await screen.findByText("card:branding");
    search("smtp");
    fireEvent.click(await screen.findByRole("button", { name: /^Email server \(SMTP\)/ }));
    expect(screen.getByRole("searchbox", { name: "Search settings" })).toHaveValue("");
    expect(selectedTab()).toBe("Notifications & email");
    expect(screen.getByText("card:email")).toBeInTheDocument();
    expect(location()).toBe("/m/forge/admin/settings?group=notifications&section=email-server");
    // The stub has no heading, so focus lands on the card's own anchor.
    expect(document.activeElement).toBe(document.getElementById("settings-email-server"));
  });

  it("selects the first result on Enter", async () => {
    renderSettings();
    await screen.findByText("card:branding");
    search("geofence");
    const input = screen.getByRole("searchbox", { name: "Search settings" });
    await screen.findByRole("button", { name: /^Presence geofence/ });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(selectedTab()).toBe("Members & access");
    expect(location()).toContain("section=geofence");
  });

  it("navigates to a link result's page", async () => {
    renderSettings();
    await screen.findByText("card:branding");
    search("invite");
    fireEvent.click(await screen.findByRole("link", { name: /^Users & roles/ }));
    expect(location()).toBe("/m/forge/admin/users");
  });

  it("links other settings pages from their group, honouring the origin lock", async () => {
    renderSettings({ locked: true, url: "/admin/settings?group=domain" });
    await screen.findByText("card:custom-domain");
    const related = screen.getByRole("navigation", { name: "Settings on other pages" });
    expect(within(related).getByRole("link", { name: /^Backup & restore/ })).toHaveAttribute("href", "/admin/backup-restore");
    expect(within(related).getByRole("link", { name: /^Platform settings/ })).toHaveAttribute("href", "/admin/platform");
  });
});

describe("settings URL state", () => {
  it("opens the group named in the URL", async () => {
    renderSettings({ url: "/m/forge/admin/settings?group=integrations" });
    expect(await screen.findByText("card:integration-health")).toBeInTheDocument();
    expect(selectedTab()).toBe("Payments & integrations");
  });

  it("opens a card's group from the section alone and focuses it", async () => {
    renderSettings({ url: "/m/forge/admin/settings?section=telegram" });
    await screen.findByText("card:telegram");
    expect(selectedTab()).toBe("Notifications & email");
    expect(document.activeElement).toBe(document.getElementById("settings-telegram"));
  });

  it("falls back to the first group for an unknown one", async () => {
    renderSettings({ url: "/m/forge/admin/settings?group=nope" });
    await screen.findByText("card:branding");
    expect(selectedTab()).toBe("Profile & public page");
  });

  it("records group changes in history so back returns to the previous group", async () => {
    renderSettings({ url: "/m/forge/admin/settings?group=integrations" });
    await screen.findByText("card:integration-health");
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Platform, data & domain" }));
    expect(location()).toBe("/m/forge/admin/settings?group=domain");
    fireEvent.click(screen.getByRole("button", { name: "history back" }));
    expect(selectedTab()).toBe("Payments & integrations");
  });
});

describe("settings regrouping", () => {
  it("keeps notification delivery together, in setup order", async () => {
    renderSettings({ url: "/m/forge/admin/settings?group=notifications" });
    await screen.findByText("card:telegram");
    const ids = Array.from(screen.getByRole("tabpanel").querySelectorAll("[id^='settings-']"), (node) => node.id.replace("settings-", ""));
    expect(ids).toEqual([
      "email-server", "telegram", "webhooks", "chat-destinations", "notification-recipients", "mute-matrix",
      "staff-email-notifications", "email-templates", "email-log",
    ]);
  });

  it("finds Features by the Direct handout tab it controls, under the platform group beside Modules", async () => {
    renderSettings();
    await screen.findByText("card:branding");
    search("direct handout");
    fireEvent.click(await screen.findByRole("button", { name: /^Features/ }));
    expect(selectedTab()).toBe("Platform, data & domain");
    const ids = Array.from(screen.getByRole("tabpanel").querySelectorAll("[id^='settings-']"), (node) => node.id.replace("settings-", ""));
    expect(ids.indexOf("modules")).toBe(ids.indexOf("features") + 1);
    expect(ids).toContain("superadmin-access");
  });

  it("links Filament settings to the per-type consumable pools under Machines", async () => {
    renderSettings({ url: "/m/forge/admin/settings?group=machines" });
    await screen.findByText("card:filament");
    const related = screen.getByRole("navigation", { name: "Settings on other pages" });
    expect(within(related).getByRole("link", { name: /^Consumable pools/ })).toHaveAttribute("href", "/m/forge/admin/machines");
  });

  it("moves General and Item codes under Loans & inventory, still searchable", async () => {
    renderSettings();
    await screen.findByText("card:branding");
    search("loan days");
    fireEvent.click(await screen.findByRole("button", { name: /^General/ }));
    expect(selectedTab()).toBe("Loans & inventory");
    expect(screen.getByText("card:item-codes")).toBeInTheDocument();
  });
});
