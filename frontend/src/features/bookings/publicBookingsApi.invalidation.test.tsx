import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useSubmitPublicBooking } from "./publicBookingsApi";

const { tenantPublicRequest } = vi.hoisted(() => ({ tenantPublicRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, tenantPublicRequest };
});

function setup() {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  return { invalidate, wrapper };
}

beforeEach(() => {
  tenantPublicRequest.mockReset();
});

describe("public booking submission", () => {
  it("refreshes the member's bookings and payments for a pending request", async () => {
    tenantPublicRequest.mockResolvedValue({ status: "pending" });
    const { invalidate, wrapper } = setup();
    const { result } = renderHook(() => useSubmitPublicBooking("makerspace", "token-1"), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({ starts_at: "2026-12-01T10:00:00Z", ends_at: "2026-12-01T11:00:00Z" });
    });

    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["member", "makerspace", "activity"] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["member", "makerspace", "payments"] });
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ["public-space-availability", "makerspace", "token-1"] });
  });

  it("also refreshes the availability calendar for a confirmed booking", async () => {
    tenantPublicRequest.mockResolvedValue({ status: "confirmed" });
    const { invalidate, wrapper } = setup();
    const { result } = renderHook(() => useSubmitPublicBooking("makerspace", "token-1"), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({ starts_at: "2026-12-01T10:00:00Z", ends_at: "2026-12-01T11:00:00Z" });
    });

    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["public-space-availability", "makerspace", "token-1"] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["member", "makerspace", "activity"] });
  });
});
