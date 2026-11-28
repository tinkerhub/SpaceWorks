import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { memberRequest, bootstrapTenant, refreshAccessToken } = vi.hoisted(() => ({
  memberRequest: vi.fn(), bootstrapTenant: vi.fn(), refreshAccessToken: vi.fn(),
}));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, memberRequest, bootstrapTenant, refreshAccessToken };
});

import { ToastProvider } from "../../components/ui";
import { MemberArea } from "./MemberArea";

beforeEach(() => {
  memberRequest.mockReset();
  bootstrapTenant.mockReset();
  refreshAccessToken.mockReset();
  bootstrapTenant.mockRejectedValue(new Error("No tenant"));
  memberRequest.mockImplementation((path: string) =>
    Promise.resolve(path === "/memberships/me" ? { memberships: [], requests: [] } : []));
});

describe("MemberArea session restore", () => {
  it("reads the member's account only after the refresh cookie has been exchanged", async () => {
    let restored!: (value: boolean) => void;
    refreshAccessToken.mockReturnValue(new Promise<boolean>((resolve) => { restored = resolve; }));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><ToastProvider><MemoryRouter><MemberArea /></MemoryRouter></ToastProvider></QueryClientProvider>);

    await waitFor(() => expect(refreshAccessToken).toHaveBeenCalled());
    // Fired now, these would carry no token and 401 for a member who is signed in.
    expect(memberRequest).not.toHaveBeenCalledWith("/memberships/me");
    expect(memberRequest).not.toHaveBeenCalledWith("/member/archived-payments");

    await act(async () => { restored(true); });
    await waitFor(() => expect(memberRequest).toHaveBeenCalledWith("/memberships/me"));
    expect(memberRequest).toHaveBeenCalledWith("/member/archived-payments");
  });
});
