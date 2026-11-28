import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ToastProvider } from "../../components/ui";
import { BookingsPanel } from "./BookingsPanel";
import { EventsPanel } from "./EventsPanel";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});

const page = (results: unknown[]) => ({ count: results.length, next: null, previous: null, results });

const event = {
  id: 1,
  title: "Laser cutting 101",
  starts_at: "2026-12-02T12:00:00Z",
  ends_at: "2026-12-02T15:00:00Z",
  location: "Main hall",
  status: "published",
  capacity: 40,
  registration_counts: { registered: 1, attended: 0, pending_approval: 0, waitlisted: 0 },
};

const space = {
  id: 3,
  name: "Dev room 1",
  location: "First floor",
  kind: "dev_room",
  approval_mode: "approve",
  is_public: false,
  is_active: true,
};

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (path: string) => {
    if (path.includes("/events")) return page([event]);
    if (path.includes("/event-series")) return page([]);
    if (path.includes("/bookable-spaces") || path.includes("/spaces")) return page([space]);
    if (path === "/auth/me") return { makerspaces: [{ id: 7, currency: "inr" }] };
    return [];
  });
});

function renderWithProviders(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={client}>
        <ToastProvider>{ui}</ToastProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

describe("staff tables on a phone", () => {
  it("keeps a minimum width on the event title column so the table scrolls instead of crushing it", async () => {
    renderWithProviders(<EventsPanel makerspaceId={7} />);
    const title = await screen.findByRole("button", { name: "Laser cutting 101" });
    expect(title.closest("td")).toHaveClass("min-w-48");
    expect(screen.getByText(/1 confirmed · 0 pending/).closest("td")).toHaveClass("whitespace-nowrap");
  });

  it("gives the bookable space name a 44px tap target", async () => {
    renderWithProviders(<BookingsPanel makerspaceId={7} />);
    const open = await screen.findByRole("button", { name: /Dev room 1/ });
    expect(open).toHaveClass("min-h-11");
  });
});
