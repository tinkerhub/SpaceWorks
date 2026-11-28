import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { StaffEvent } from "./eventsApi";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});
vi.mock("./EventCheckInOperator", () => ({ EventCheckInOperator: () => null }));
vi.mock("./EventBadgeActions", () => ({ EventBadgeActions: () => null }));
vi.mock("./EventRegisterMember", () => ({ EventRegisterMember: () => null }));
vi.mock("./PaymentReconcileActions", () => ({ PaymentReconcileActions: () => null }));

import { EventRegistrationRoster } from "./EventRegistrationRoster";

const HOUR = 60 * 60 * 1000;

function makeEvent(overrides: Partial<StaffEvent>): StaffEvent {
  return {
    id: 5,
    makerspace_id: 7,
    title: "Soldering night",
    description: "",
    starts_at: new Date(Date.now() + HOUR).toISOString(),
    ends_at: new Date(Date.now() + 2 * HOUR).toISOString(),
    timezone_name: "UTC",
    location: "",
    capacity: 1,
    payment_amount: "0.00",
    registration_requires_approval: true,
    registration_cutoff_at: null,
    registration_cutoff_lead_minutes: null,
    effective_registration_cutoff_at: null,
    registration_open: true,
    offline_checkin_enabled: false,
    is_public: true,
    image_url: null,
    status: "published",
    custom_form: null,
    created_by_id: null,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    registration_counts: {
      pending_approval: 1, registered: 0, waitlisted: 1, rejected: 0, cancelled: 0, attended: 0,
    },
    organizers: [],
    series_summary: null,
    series_revision: null,
    series_override_fields: [],
    ...overrides,
  };
}

const ROWS = [
  { id: 1, event_id: 5, name: "Pending Pat", email: "p@example.com", phone: "", status: "pending_approval", payment: null, created_at: "" },
  { id: 2, event_id: 5, name: "Registered Rae", email: "r@example.com", phone: "", status: "registered", payment: null, created_at: "" },
  { id: 3, event_id: 5, name: "Waiting Wes", email: "w@example.com", phone: "", status: "waitlisted", payment: null, created_at: "" },
  { id: 4, event_id: 5, name: "Attended Ann", email: "a@example.com", phone: "", status: "attended", payment: null, created_at: "" },
  { id: 5, event_id: 5, name: "Rejected Rob", email: "x@example.com", phone: "", status: "rejected", payment: null, created_at: "" },
  { id: 6, event_id: 5, name: "Cancelled Cy", email: "c@example.com", phone: "", status: "cancelled", payment: null, created_at: "" },
];

function renderRoster(event: StaffEvent) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  render(
    <QueryClientProvider client={client}>
      <EventRegistrationRoster event={event} makerspaceId={7} offlineCheckInEnabled={false} />
    </QueryClientProvider>,
  );
  return invalidate;
}

function rowFor(name: string) {
  return screen.getAllByRole("row").find((row) => within(row).queryByText(name))!;
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (_path: string, options?: RequestInit) => (
    options?.method === "POST"
      ? { ...ROWS[1], status: "cancelled" }
      : { count: ROWS.length, next: null, previous: null, results: ROWS }
  ));
});

describe("EventRegistrationRoster cancellation", () => {
  it("offers cancellation only on live registrations", async () => {
    renderRoster(makeEvent({}));
    await screen.findByText("Registered Rae");
    expect(screen.getAllByRole("button", { name: "Cancel registration…" })).toHaveLength(3);
    for (const name of ["Attended Ann", "Rejected Rob", "Cancelled Cy"]) {
      expect(within(rowFor(name)).queryByRole("button", { name: "Cancel registration…" })).toBeNull();
    }
  });

  it("confirms, posts the cancel route and refreshes roster, event lists and payments", async () => {
    const invalidate = renderRoster(makeEvent({}));
    await screen.findByText("Registered Rae");
    fireEvent.click(within(rowFor("Registered Rae")).getByRole("button", { name: "Cancel registration…" }));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel registration" }));

    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
      "/admin/event-registrations/2/cancel/", { method: "POST", body: "{}" },
    ));
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ["payments", 7] }));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["event", 5] });
  });
});
