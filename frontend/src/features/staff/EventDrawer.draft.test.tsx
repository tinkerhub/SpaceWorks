import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { StaffEvent } from "./eventsApi";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../lib/api")>()),
  staffRequest,
}));
vi.mock("./ImageUploader", () => ({ ImageUploader: () => null }));
vi.mock("./EventRegistrationRoster", () => ({ EventRegistrationRoster: () => null }));
vi.mock("./EventFeedbackPanel", () => ({ EventFeedbackPanel: () => null }));
vi.mock("./EventOrganizers", () => ({ EventOrganizers: () => null }));
vi.mock("./EventCollaborators", () => ({ EventCollaborators: () => null }));

import { EventDrawer } from "./EventDrawer";

const draft = {
  id: 5, makerspace_id: 7, title: "Draft night", description: "",
  starts_at: "2030-01-01T10:00:00Z", ends_at: "2030-01-01T12:00:00Z", timezone_name: "UTC",
  location: "", capacity: 0, payment_amount: "0.00", registration_requires_approval: false,
  registration_cutoff_at: null, registration_cutoff_lead_minutes: null,
  effective_registration_cutoff_at: null, registration_open: false, offline_checkin_enabled: false,
  is_public: false, image_url: null, status: "draft", custom_form: null, created_by_id: null,
  created_at: "", updated_at: "u1",
  registration_counts: { pending_approval: 0, registered: 0, waitlisted: 0, rejected: 0, cancelled: 0, attended: 0 },
  organizers: [], series_summary: null, series_revision: null, series_override_fields: [],
} as unknown as StaffEvent;

function show(event: StaffEvent) {
  staffRequest.mockImplementation((path: string, init?: RequestInit) => {
    if (path === "/admin/events/5/" && !init) return Promise.resolve(event);
    if (init?.method === "DELETE") return Promise.resolve(undefined);
    if (path === "/admin/events/5/cancel/") return Promise.resolve({ ...event, status: "cancelled" });
    return Promise.resolve({});
  });
  const onClose = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><EventDrawer eventId={5} makerspaceId={7} onClose={onClose} /></QueryClientProvider>);
  return onClose;
}

async function confirmIn(label: string) {
  const dialog = await screen.findByRole("alertdialog");
  fireEvent.click(within(dialog).getByRole("button", { name: label }));
}

beforeEach(() => { staffRequest.mockReset(); });

describe("EventDrawer draft actions", () => {
  it("cancels a draft through the cancel route", async () => {
    show(draft);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel draft…" }));
    await confirmIn("Cancel event");
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
      "/admin/events/5/cancel/", { method: "POST", body: "{}" },
    ));
  });

  it("deletes a standalone draft and closes the drawer", async () => {
    const onClose = show(draft);
    fireEvent.click(await screen.findByRole("button", { name: "Delete draft…" }));
    await confirmIn("Delete draft");
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/events/5/", { method: "DELETE" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("offers no delete for a series date", async () => {
    show({ ...draft, series_summary: { id: 1, title: "Weekly" } } as unknown as StaffEvent);
    expect(await screen.findByRole("button", { name: "Cancel draft…" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Delete draft…" })).toBeNull();
  });
});
