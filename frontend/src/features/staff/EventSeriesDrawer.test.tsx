import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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

function serve(impact: Record<string, unknown>) {
  staffRequest.mockImplementation((path: string, init?: RequestInit) => {
    if (path === `${DETAIL}?preview=true`) return Promise.resolve(impact);
    if (path === DETAIL && init?.method === "PATCH") {
      return Promise.resolve({ series, created_occurrence_ids: [], removed_occurrence_ids: [], affected_count: 0 });
    }
    if (path === DETAIL) return Promise.resolve(series);
    return Promise.resolve({ count: 0, next: null, previous: null, results: [] });
  });
}

function saves() {
  return staffRequest.mock.calls.filter(([path, init]) => path === DETAIL && init?.method === "PATCH");
}

async function submit() {
  render(<EventSeriesDrawer seriesId={9} makerspaceId={3} onClose={vi.fn()} onSelectOccurrence={vi.fn()} />, { wrapper });
  const button = await screen.findByRole("button", { name: "Save future occurrences" });
  fireEvent.submit(button.closest("form") as HTMLFormElement);
}

beforeEach(() => {
  staffRequest.mockReset();
});

describe("EventSeriesDrawer schedule changes", () => {
  it("confirms how many dates and registrations a schedule change cancels before saving", async () => {
    serve({ recurrence_changed: true, cancelled_occurrence_count: 3, removed_draft_count: 0, affected_registration_count: 5 });
    await submit();

    expect(await screen.findByText(/3 upcoming dates will be cancelled, with 5 active registrations/)).toBeVisible();
    expect(saves()).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Change schedule" }));

    await waitFor(() => expect(saves()).toHaveLength(1));
    const body = JSON.parse(saves()[0][1].body as string);
    expect(body.effective_from).toEqual(expect.any(String));
  });

  it("saves straight away when the schedule itself is unchanged", async () => {
    serve({ recurrence_changed: false, cancelled_occurrence_count: 0, removed_draft_count: 0, affected_registration_count: 0 });
    await submit();

    await waitFor(() => expect(saves()).toHaveLength(1));
    expect(screen.queryByText("Change the schedule?")).toBeNull();
  });
});
