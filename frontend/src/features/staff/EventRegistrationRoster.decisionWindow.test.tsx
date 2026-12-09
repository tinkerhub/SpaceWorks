import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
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
  { id: 2, event_id: 5, name: "Waiting Wes", email: "w@example.com", phone: "", status: "waitlisted", payment: null, created_at: "" },
];

function renderRoster(event: StaffEvent) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <EventRegistrationRoster event={event} makerspaceId={7} offlineCheckInEnabled={false} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockResolvedValue({ count: 2, next: null, previous: null, results: ROWS });
});

describe("EventRegistrationRoster decision window", () => {
  it("offers approve and promote while the published event has not ended", async () => {
    renderRoster(makeEvent({}));

    expect(await screen.findByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Promote" })).toBeInTheDocument();
  });

  it.each(["registered", "attended"] as const)("withholds promotion when a %s attendee fills the last seat", async (status) => {
    const event = makeEvent({});
    event.registration_counts[status] = 1;
    renderRoster(event);
    expect(await screen.findByText("Waiting Wes")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Promote" })).toBeNull();
  });

  it("allows promotion at an unlimited-capacity event", async () => {
    renderRoster(makeEvent({ capacity: 0 }));
    expect(await screen.findByRole("button", { name: "Promote" })).toBeEnabled();
  });

  it.each([
    ["cancelled", makeEvent({ status: "cancelled" })],
    ["completed", makeEvent({ status: "completed" })],
    ["ended", makeEvent({ ends_at: new Date(Date.now() - HOUR).toISOString() })],
  ])("withholds approve and promote on a %s event, but still allows reject", async (_label, event) => {
    renderRoster(event);

    expect(await screen.findByText("Pending Pat")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Promote" })).not.toBeInTheDocument();
    // The backend's reject has no decision-window check, so it stays available.
    expect(screen.getAllByRole("button", { name: "Reject…" })).toHaveLength(2);
  });
});
