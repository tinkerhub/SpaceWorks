import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ToastProvider } from "../../components/ui";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { StaffAuthUser } from "../../lib/apiTypes";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});

import { organizationConsoleAvailable, StaffOrganizationPage } from "./StaffOrganizationPage";

const base: StaffAuthUser = { username: "olga", email_verified: true, role: "staff", is_superuser: false, must_change_password: false, makerspaces: [] };
const admin: StaffAuthUser = {
  ...base,
  organizations: [{ id: 7, name: "Robotics Club", slug: "robotics", governance_actions: ["manage_organization_members", "manage_organization_profile"], organizes_events: true }],
};
const detail = {
  id: 7, slug: "robotics", name: "Robotics Club", governance_actions: ["manage_organization_members", "manage_organization_profile"],
  granted_actions: ["manage_events"], description: "We build robots.", website: "", logo_url: null, public_profile_enabled: false,
  is_active: true, legal_name: "", registration_number: "", contact_email: "", billing_email: "",
};
const page = <T,>(results: T[]) => ({ count: results.length, next: null, previous: null, results });

function renderPage(user: StaffAuthUser = admin) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter><ToastProvider><StaffOrganizationPage user={user} onSignOut={vi.fn()} /></ToastProvider></MemoryRouter>
    </QueryClientProvider>,
  );
  return client;
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation((url: string, init?: RequestInit) => {
    if (url === "/admin/organizations/7/" && !init) return Promise.resolve(detail);
    if (url === "/admin/organizations/7/" && init?.method === "PATCH") return Promise.resolve({ ...detail, ...JSON.parse(String(init.body)) });
    if (url.startsWith("/admin/organizations/7/memberships/")) return Promise.resolve(page([
      { id: 1, user_id: 3, username: "olga", display_name: "Olga", email: "", status: "active", governance_actions: ["manage_organization_members"], granted_actions: [], created_at: "", updated_at: "" },
    ]));
    if (url === "/admin/organizations/7/invitations/" && init?.method === "POST") return Promise.resolve({
      id: 9, organization_id: 7, governance_actions: [], granted_actions: ["manage_events"], expires_at: "2026-12-01T00:00:00Z",
      redeemed_at: null, revoked_at: null, created_by_id: 3, redeemed_by_id: null, created_at: "2026-11-27T00:00:00Z", state: "active",
      token: "raw-token-once", redeem_path: "/api/v1/auth/organization-invitations/redeem/",
    });
    if (url.startsWith("/admin/organizations/7/invitations/")) return Promise.resolve(page([
      { id: 8, organization_id: 7, governance_actions: [], granted_actions: [], expires_at: "2026-12-01T00:00:00Z", redeemed_at: null, revoked_at: null, created_by_id: 3, redeemed_by_id: null, created_at: "2026-11-20T00:00:00Z", state: "active" },
    ]));
    if (url === "/admin/organization-invitations/8/") return Promise.resolve(undefined);
    if (url === "/admin/events/5/") {
      return Promise.resolve({
        id: 5, makerspace_id: 22, title: "Robot sumo", location: "Hall B", status: "published", capacity: 20,
        starts_at: "2026-12-05T10:00:00Z", ends_at: "2026-12-05T12:00:00Z", description: "",
        timezone_name: "UTC", payment_amount: "0.00", registration_requires_approval: false,
        registration_cutoff_at: null, registration_cutoff_lead_minutes: null, custom_form: null, is_public: true,
        ...(init?.body ? JSON.parse(String(init.body)) : {}),
      });
    }
    if (url.startsWith("/admin/organized-events/")) return Promise.resolve(page([
      { id: 5, title: "Robot sumo", location: "Hall B", starts_at: "2026-12-05T10:00:00Z", status: "published", capacity: 20, registration_counts: { registered: 4 } },
    ]));
    throw new Error(`Unexpected staff request ${url}`);
  });
});

describe("organization console availability", () => {
  it("is offered only to actors whose auth payload lists an organization role", () => {
    expect(organizationConsoleAvailable(base, false)).toBe(false);
    expect(organizationConsoleAvailable({ ...base, organizations: [] }, false)).toBe(false);
    expect(organizationConsoleAvailable(admin, false)).toBe(true);
  });

  it("is never offered on a makerspace-pinned site, whose session cannot reach org endpoints", () => {
    expect(organizationConsoleAvailable(admin, true)).toBe(false);
  });
});

describe("StaffOrganizationPage", () => {
  it("shows a valid (table-free) placeholder while the organisation loads", () => {
    staffRequest.mockImplementation(() => new Promise(() => {}));
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    renderPage();
    expect(document.querySelector("[data-skeleton]")).not.toBeNull();
    expect([...document.querySelectorAll("tr")].filter((row) => !row.closest("table"))).toHaveLength(0);
    expect(errors.mock.calls.flat().join(" ")).not.toMatch(/cannot be a child of|cannot contain a nested/);
    errors.mockRestore();
  });

  it("shows the profile, members, invitations and organized events for an org admin", async () => {
    renderPage();
    expect(await screen.findByDisplayValue("We build robots.")).toBeInTheDocument();
    expect(await screen.findByText("Olga")).toBeInTheDocument();
    expect(await screen.findByText("Robot sumo")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revoke" })).toBeInTheDocument();
  });

  it("saves the profile and refreshes it", async () => {
    const user = userEvent.setup();
    const client = renderPage();
    client.setQueryData(["public-organization", "robotics"], {});
    const name = await screen.findByLabelText("Name");
    await user.clear(name);
    await user.type(name, "Robotics Society");
    await user.click(screen.getByRole("button", { name: "Save profile" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/organizations/7/", expect.objectContaining({ method: "PATCH" })));
    const [, init] = staffRequest.mock.calls.find(([url, options]) => url === "/admin/organizations/7/" && options?.method === "PATCH")!;
    expect(JSON.parse(String(init.body))).toMatchObject({ name: "Robotics Society" });
    await waitFor(() => expect(client.getQueryState(["public-organization", "robotics"])?.isInvalidated).toBe(true));
  });

  it("creates an invitation and shows its link exactly once, then revokes an open one", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("checkbox", { name: "Manage events" }));
    fireEvent.click(screen.getByRole("button", { name: "Create invitation link" }));
    const link = await screen.findByLabelText("Invitation link");
    expect((link as HTMLInputElement).value).toContain("/organization-invitations/redeem/raw-token-once");
    const [, createInit] = staffRequest.mock.calls.find(([url, options]) => url === "/admin/organizations/7/invitations/" && options?.method === "POST")!;
    expect(JSON.parse(String(createInit.body))).toMatchObject({ granted_actions: ["manage_events"], expires_in_days: 7 });

    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByLabelText("Invitation link")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/organization-invitations/8/", { method: "DELETE" }));
  });

  it("shows an org-only event manager just the organized events", async () => {
    renderPage({ ...base, organizations: [{ id: 7, name: "Robotics Club", slug: "robotics", governance_actions: [], organizes_events: true }] });
    expect(await screen.findByText("Robot sumo")).toBeInTheDocument();
    expect(screen.queryByText("Profile")).not.toBeInTheDocument();
    expect(staffRequest.mock.calls.some(([url]) => String(url).startsWith("/admin/organizations/"))).toBe(false);
  });
});

it("lets an organisation-only event manager open and edit the event at its host", async () => {
  const user = userEvent.setup();
  renderPage({ ...base, organizations: [{ id: 7, name: "Robotics Club", slug: "robotics", governance_actions: [], organizes_events: true }] });
  await user.click(await screen.findByRole("button", { name: "Robot sumo" }));
  const title = await screen.findByLabelText("Title");
  await user.clear(title);
  await user.type(title, "Robot finals");
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/events/5/", {
    method: "PATCH", body: JSON.stringify({ title: "Robot finals" }),
  }));
  expect(staffRequest.mock.calls.some(([path]) => String(path).includes("/makerspace/22/"))).toBe(false);
});

it("keeps the invitation link selectable when clipboard access fails", async () => {
  const user = userEvent.setup();
  vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("Blocked"));
  renderPage();
  await user.click(await screen.findByRole("button", { name: "Create invitation link" }));
  const link = await screen.findByLabelText("Invitation link");
  await user.click(screen.getByRole("button", { name: "Copy link" }));
  expect(await screen.findByText(/Couldn't copy the link/)).toBeVisible();
  expect((link as HTMLInputElement).value).toContain("raw-token-once");
  expect(screen.queryByText("Link copied")).toBeNull();
});
