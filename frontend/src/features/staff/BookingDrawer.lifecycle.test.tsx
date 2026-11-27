import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ToastProvider } from "../../components/ui";
import { BookingDrawer } from "./BookingDrawer";
import type { BookableSpace } from "./bookingsApi";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});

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

function serve(detail: BookableSpace) {
  staffRequest.mockImplementation(async (path: string, init?: RequestInit) => {
    if (path === "/auth/me") return { makerspaces: [{ id: 7, currency: "inr" }] };
    if (path.startsWith("/admin/spaces/5/bookings/")) return { count: 0, next: null, previous: null, results: [] };
    if (path === "/admin/spaces/5/booking-rules/") return { approval_mode: detail.approval_mode };
    if (path === "/admin/spaces/5/reactivate/" && init?.method === "POST") return { ...detail, is_active: true };
    if (path === "/admin/spaces/5/") return detail;
    throw new Error(`Unexpected request ${path}`);
  });
}

function renderDrawer() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <BookingDrawer makerspaceId={7} spaceId={5} onClose={() => undefined} />
      </ToastProvider>
    </QueryClientProvider>,
  );
  return invalidate;
}

beforeEach(() => {
  staffRequest.mockReset();
});

describe("BookingDrawer space lifecycle and photo", () => {
  it("reactivates an inactive space and refreshes the space views", async () => {
    serve(space({ is_active: false }));
    const invalidate = renderDrawer();
    fireEvent.click(await screen.findByRole("button", { name: "Reactivate space" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/spaces/5/reactivate/", { method: "POST" }));
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ["bookings", 7, "spaces"] }));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["public-spaces"] });
  });

  it("offers deactivation, not reactivation, on an active space, plus the photo uploader", async () => {
    serve(space());
    renderDrawer();
    expect(await screen.findByRole("button", { name: "Deactivate space…" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reactivate space" })).not.toBeInTheDocument();
    expect(screen.getByText("Space photo (shown publicly)")).toBeInTheDocument();
  });
});
