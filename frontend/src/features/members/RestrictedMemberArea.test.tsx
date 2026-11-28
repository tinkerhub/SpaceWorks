/**
 * A RESTRICTED member signs in to a return-only session. The member area must not render
 * its tabs (every read behind them answers 403 `account_restricted`); it shows what the
 * member holds and the return flow, and nothing else.
 */
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { memberRequest, bootstrapTenant, refreshAccessToken, tenantPublicRequest, logout } = vi.hoisted(() => ({
  memberRequest: vi.fn(), bootstrapTenant: vi.fn(), refreshAccessToken: vi.fn(),
  tenantPublicRequest: vi.fn(), logout: vi.fn(),
}));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, memberRequest, bootstrapTenant, refreshAccessToken, tenantPublicRequest, logout };
});

import { ToastProvider } from "../../components/ui";
import { StructuredApiError } from "../../lib/api";
import { MemberArea } from "./MemberArea";
import { RestrictedMemberArea } from "./RestrictedMemberArea";

const restricted = () => new StructuredApiError(403, { detail: "Account access is restricted.", code: "account_restricted" });

function wrap(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><ToastProvider><MemoryRouter>{node}</MemoryRouter></ToastProvider></QueryClientProvider>);
}

beforeEach(() => {
  for (const mock of [memberRequest, bootstrapTenant, refreshAccessToken, tenantPublicRequest, logout]) mock.mockReset();
  refreshAccessToken.mockResolvedValue(true);
  bootstrapTenant.mockRejectedValue(new Error("No tenant"));
  logout.mockResolvedValue(undefined);
});

describe("restricted member landing", () => {
  it("replaces the member area when the session is return-only", async () => {
    memberRequest.mockImplementation((path: string) =>
      path === "/memberships/me" ? Promise.reject(restricted()) : Promise.resolve([]));

    wrap(<MemberArea />);

    expect(await screen.findByText("Your access is restricted")).toBeInTheDocument();
    expect(screen.getByText(/you can only return items you have/i)).toBeInTheDocument();
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
  });

  it("lists only the items still out and offers a return-only scan", async () => {
    tenantPublicRequest.mockResolvedValue({ count: 2, next: null, previous: null, results: [
      { status: "issued", created_at: "2026-11-01T10:00:00Z", public_token: "t-1", items: [{ product_name: "Logic Analyzer", requested_quantity: 1 }] },
      { status: "returned", created_at: "2026-10-01T10:00:00Z", public_token: "t-2", items: [{ product_name: "Old Drill", requested_quantity: 1 }] },
    ] });
    memberRequest.mockResolvedValue({ active: false, session: null });

    wrap(<RestrictedMemberArea slug="forge" selfCheckoutOn geofence={false} onSignedOut={() => undefined} />);

    expect(await screen.findByText("Logic Analyzer")).toBeInTheDocument();
    expect(screen.queryByText("Old Drill")).not.toBeInTheDocument();
    expect(tenantPublicRequest).toHaveBeenCalledWith("forge", "/public/forge/requests/mine?page=1", expect.anything());
    expect(screen.queryByText("Use (check out)")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /scan qr/i })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /start 2-hour presence/i })).toBeInTheDocument();
  });

  it("sends the member to the desk when self-checkout is off, and signs out", async () => {
    tenantPublicRequest.mockResolvedValue({ count: 0, next: null, previous: null, results: [] });
    const onSignedOut = vi.fn();

    wrap(<RestrictedMemberArea slug="forge" selfCheckoutOn={false} geofence={false} onSignedOut={onSignedOut} />);

    expect(await screen.findByText("Nothing to return")).toBeInTheDocument();
    expect(screen.getByText(/hand items back at the makerspace desk/i)).toBeInTheDocument();
    expect(memberRequest).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(onSignedOut).toHaveBeenCalled());
    expect(logout).toHaveBeenCalled();
  });
});
