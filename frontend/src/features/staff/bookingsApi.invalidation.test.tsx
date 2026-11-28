import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useBookingAction } from "./bookingsApi";
import { invalidatePaymentViews } from "./paymentsApi";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});

function setup() {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  return { client, invalidate, wrapper };
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockResolvedValue({});
});

describe("booking and payment cache invalidation", () => {
  it("refreshes the Payments list and dashboard after a booking action", async () => {
    const { invalidate, wrapper } = setup();
    const { result } = renderHook(() => useBookingAction(7, 5), { wrapper });

    await act(async () => { await result.current.mutateAsync({ bookingId: 11, action: "approve" }); });

    await waitFor(() => {
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["payments", 7] });
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["dashboard", 7] });
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["booking-space", 5, "bookings"] });
    });
  });

  it("refreshes open booking drawers after a payment is reconciled elsewhere", () => {
    const { client, invalidate } = setup();

    invalidatePaymentViews(client, 7);

    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["booking-space"] });
  });
});
