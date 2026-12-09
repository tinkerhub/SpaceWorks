import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { expect, it, vi } from "vitest";

import { useCreateEvent } from "./eventsApi";
import { emptyEventForm, payloadFor } from "./EventFormFields";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({ ...await importOriginal<typeof import("../../lib/api")>(), staffRequest }));

it("reuses the Idempotency-Key after an uncertain draft create and renews it after success", async () => {
  staffRequest.mockRejectedValueOnce(new Error("Response lost")).mockResolvedValue({ id: 9 });
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  const { result } = renderHook(() => useCreateEvent(7), {
    wrapper: ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  });
  const body = payloadFor({ ...emptyEventForm, title: "Build night", starts_at: "2026-12-01T17:00", ends_at: "2026-12-01T20:00" });
  await act(async () => { await expect(result.current.mutateAsync(body)).rejects.toThrow("Response lost"); });
  await act(async () => { await result.current.mutateAsync(body); });
  await act(async () => { await result.current.mutateAsync(body); });
  const keys = staffRequest.mock.calls.map(([, options]) => options.headers["Idempotency-Key"]);
  expect(keys[0]).toEqual(expect.any(String));
  expect(keys[1]).toBe(keys[0]);
  expect(keys[2]).not.toBe(keys[0]);
});
