import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { EventSeriesDrawer } from "./EventSeriesDrawer";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../lib/api")>()),
  staffRequest,
}));
vi.mock("./ImageUploader", () => ({ ImageUploader: () => null }));
vi.mock("./EventSeriesCollaborators", () => ({ EventSeriesCollaborators: () => null }));

const DETAIL = "/admin/event-series/9/";
const series = {
  id: 9, public_token: "t", makerspace_id: 3, status: "published", revision: 1,
  title: "Open studio", description: "", location: "", location_kind: "other", custom_form: null,
  capacity: 0, payment_amount: "0.00", registration_requires_approval: false,
  registration_cutoff_lead_minutes: null, is_public: true, recurrence_timezone: "UTC",
  dtstart_local_date: "2030-01-01", dtstart_local_time: "10:00:00", recurrence_rule: "FREQ=WEEKLY;INTERVAL=1",
  duration_minutes: 60, next_occurrence_at: null, future_occurrence_count: 4, last_materialized_at: null,
  last_generation_error_code: "", created_by_id: null, created_at: "", updated_at: "u1", image_url: null,
};

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  staffRequest.mockReset();
});

function showWith(canComplete: boolean | undefined) {
  staffRequest.mockImplementation((path: string) => path === DETAIL
    ? Promise.resolve({ ...series, can_complete: canComplete })
    : Promise.resolve({ count: 0, next: null, previous: null, results: [] }));
  render(<EventSeriesDrawer seriesId={9} makerspaceId={3} onClose={vi.fn()} onSelectOccurrence={vi.fn()} />, { wrapper });
}

describe("EventSeriesDrawer complete action", () => {
  it.each([false, undefined])("hides Complete series while dates are open or unknown (%s)", async (value) => {
    showWith(value);
    expect(await screen.findByRole("button", { name: "Extend now…" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Complete series…" })).toBeNull();
  });

  it("offers Complete series once the server says every date is finished", async () => {
    showWith(true);
    expect(await screen.findByRole("button", { name: "Complete series…" })).toBeVisible();
  });
});
