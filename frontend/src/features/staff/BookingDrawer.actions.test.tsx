import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ToastProvider } from "../../components/ui";
import { BookingDrawer } from "./BookingDrawer";
import type { BookableSpace, Booking } from "./bookingsApi";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});

const HOUR = 60 * 60 * 1000;

function space(overrides: Partial<BookableSpace> = {}): BookableSpace {
  return {
    id: 5,
    public_token: "space-token",
    makerspace_id: 7,
    name: "Design studio",
    kind: "meeting",
    description: "",
    capacity: 4,
    location: "",
    image_url: "",
    is_public: true,
    show_public_availability: false,
    show_public_booker_names: false,
    approval_mode: "approve",
    payment_amount: "0.00",
    custom_form: null,
    requester_notifications_enabled: null,
    effective_requester_notifications_enabled: false,
    is_active: true,
    created_by_id: null,
    created_at: "2026-07-01T10:00:00Z",
    updated_at: "2026-07-01T10:00:00Z",
    ...overrides,
  };
}

function booking(id: number, overrides: Partial<Booking> = {}): Booking {
  return {
    id,
    public_token: `booking-${id}`,
    space_id: 5,
    name: `Booker ${id}`,
    email: `booker${id}@example.test`,
    phone: "",
    starts_at: new Date(Date.now() + 24 * HOUR).toISOString(),
    ends_at: new Date(Date.now() + 25 * HOUR).toISOString(),
    status: "pending",
    note: "",
    custom_answers: null,
    payment: null,
    created_at: "2026-07-01T10:00:00Z",
    ...overrides,
  };
}

function serve(detail: BookableSpace, rows: Booking[]) {
  staffRequest.mockImplementation(async (path: string) => {
    if (path === "/auth/me") return { makerspaces: [{ id: 7, currency: "inr" }] };
    if (path.startsWith("/admin/spaces/5/bookings/")) {
      return { count: rows.length, next: null, previous: null, results: rows };
    }
    if (path === "/admin/spaces/5/booking-rules/") return { approval_mode: detail.approval_mode };
    if (path === "/admin/spaces/5/") return detail;
    throw new Error(`Unexpected request ${path}`);
  });
}

function renderDrawer() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <BookingDrawer makerspaceId={7} spaceId={5} onClose={() => undefined} />
      </ToastProvider>
    </QueryClientProvider>,
  );
}

async function card(name: string) {
  const heading = await screen.findByRole("heading", { name });
  return heading.closest("article") as HTMLElement;
}

beforeEach(() => {
  staffRequest.mockReset();
});

describe("BookingDrawer booking actions", () => {
  it("offers only Reject for a pending request on an inactive space", async () => {
    serve(space({ is_active: false }), [booking(1)]);
    renderDrawer();

    const row = await card("Booker 1");
    expect(within(row).getByRole("button", { name: "Reject…" })).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Approve…" })).not.toBeInTheDocument();
  });

  it("offers Approve only while a pending request has not ended", async () => {
    const past = { starts_at: new Date(Date.now() - 3 * HOUR).toISOString(), ends_at: new Date(Date.now() - 2 * HOUR).toISOString() };
    serve(space(), [booking(1), booking(2, past)]);
    renderDrawer();

    const upcoming = await card("Booker 1");
    expect(within(upcoming).getByRole("button", { name: "Approve…" })).toBeInTheDocument();
    const ended = await card("Booker 2");
    expect(within(ended).queryByRole("button", { name: "Approve…" })).not.toBeInTheDocument();
    expect(within(ended).getByRole("button", { name: "Reject…" })).toBeInTheDocument();
  });

  it("warns that cancelling a paid booking does not refund it", async () => {
    serve(space(), [booking(1, { status: "confirmed", payment: { id: 9, status: "paid_online", amount: "12.00", currency: "inr" } })]);
    renderDrawer();

    fireEvent.click(within(await card("Booker 1")).getByRole("button", { name: "Cancel…" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/not refunded automatically/)).toBeInTheDocument();
  });

  it("does not warn about refunds for an unpaid booking", async () => {
    serve(space(), [booking(1, { status: "confirmed", payment: { id: 10, status: "pending", amount: "12.00", currency: "inr" } })]);
    renderDrawer();

    fireEvent.click(within(await card("Booker 1")).getByRole("button", { name: "Cancel…" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/Cancel booking for Booker 1\?/)).toBeInTheDocument();
    expect(within(dialog).queryByText(/not refunded automatically/)).not.toBeInTheDocument();
  });
});
