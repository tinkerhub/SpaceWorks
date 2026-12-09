import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useBookingAction, useCreateBookableSpace, useDeactivateBookableSpace, useReactivateBookableSpace } from "./bookingsApi";
import { EMPTY_SPACE_FORM } from "./BookableSpaceForm";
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
  it("invalidates the makerspace's booking-rules list after create, deactivate, and reactivate", async () => {
    const { client, wrapper } = setup();
    const rulesKey = ["booking-rule-spaces", 7];
    const otherRulesKey = ["booking-rule-spaces", 99];
    client.setQueryData(otherRulesKey, []);
    const { result } = renderHook(() => ({
      create: useCreateBookableSpace(7),
      deactivate: useDeactivateBookableSpace(7, 5),
      reactivate: useReactivateBookableSpace(7, 5),
    }), { wrapper });

    for (const mutate of [
      () => result.current.create.mutateAsync({ ...EMPTY_SPACE_FORM, name: "New space" }),
      () => result.current.deactivate.mutateAsync({ closeFutureBookings: true }),
      () => result.current.reactivate.mutateAsync(),
    ]) {
      client.setQueryData(rulesKey, []);
      await act(async () => { await mutate(); });
      expect(client.getQueryState(rulesKey)?.isInvalidated).toBe(true);
      expect(client.getQueryState(otherRulesKey)?.isInvalidated).toBe(false);
    }
  });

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
