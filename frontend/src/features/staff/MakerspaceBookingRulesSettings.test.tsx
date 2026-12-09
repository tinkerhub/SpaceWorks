import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { MakerspaceBookingRulesSettings } from "./MakerspaceBookingRulesSettings";
import type { Makerspace } from "./panels/shared";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({ ...await importOriginal<typeof import("../../lib/api")>(), staffRequest }));

it("loads the settings-only list and saves rules for the returned space", async () => {
  const list = "/admin/makerspaces/7/spaces/?purpose=booking-rules&page_size=200";
  const space = { id: 20, name: "Forge", is_active: true, approval_mode: "instant", min_booking_duration_minutes: 15,
    max_booking_duration_minutes: 60, booking_lead_time_minutes: 5, max_booking_advance_days: 14 };
  staffRequest.mockImplementation(async (path: string) => {
    if (path === list) return { count: 1, results: [space] };
    if (path === "/admin/spaces/20/booking-rules/") return space;
    throw new Error("This operator only manages makerspace settings");
  });
  const user = userEvent.setup();
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MakerspaceBookingRulesSettings makerspace={{ id: 7 } as Makerspace} />
  </QueryClientProvider>);

  const leadTime = await screen.findByRole("spinbutton", { name: "Booking lead time (minutes) for Forge" });
  await user.clear(leadTime);
  await user.type(leadTime, "10");
  await user.click(screen.getByRole("button", { name: "Save rules" }));
  expect(staffRequest).toHaveBeenCalledWith(list);
  await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/spaces/20/booking-rules/", {
    method: "PATCH", body: JSON.stringify({ min_booking_duration_minutes: 15, max_booking_duration_minutes: 60,
      booking_lead_time_minutes: 10, max_booking_advance_days: 14, approval_mode: "instant" }),
  }));
});
