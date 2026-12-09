/**
 * A RESTRICTED member signs in to a return-only session. The member area must not render
 * its tabs (every read behind them answers 403 `account_restricted`); it shows what the
 * member holds and the return flow, and nothing else.
 */
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { memberRequest, bootstrapTenant, refreshAccessToken, tenantPublicRequest, logout } = vi.hoisted(() => ({
  memberRequest: vi.fn(), bootstrapTenant: vi.fn(), refreshAccessToken: vi.fn(),
  tenantPublicRequest: vi.fn(), logout: vi.fn(),
}));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, memberRequest, bootstrapTenant, refreshAccessToken, tenantPublicRequest, logout };
});

vi.mock("../../components/ui/QrScanner", () => ({
  default: ({ onScan }: { onScan: (payload: string) => void }) => (
    <button type="button" onClick={() => onScan("tool-b")}>Scan fixture tool</button>
  ),
}));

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

afterEach(() => vi.unstubAllGlobals());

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
    tenantPublicRequest.mockImplementation(async (_slug: string, path: string) => path.endsWith("/tools/return-access")
      ? { active: true, can_return_tools: true } : { count: 2, next: null, previous: null, results: [
      { status: "issued", created_at: "2026-11-01T10:00:00Z", public_token: "t-1", items: [{ product_name: "Logic Analyser", requested_quantity: 3, accepted_quantity: 3, issued_quantity: 2, returned_quantity: 1 }] },
      { status: "returned", created_at: "2026-10-01T10:00:00Z", public_token: "t-2", items: [{ product_name: "Old Drill", requested_quantity: 1, accepted_quantity: 1, issued_quantity: 1, returned_quantity: 1 }] },
    ] });

    wrap(<RestrictedMemberArea slug="forge" hardwareOn geofence={false} onSignedOut={() => undefined} />);

    expect(await screen.findByText("Logic Analyser")).toBeInTheDocument();
    expect(screen.getByText("×1")).toBeVisible();
    expect(screen.queryByText("Old Drill")).not.toBeInTheDocument();
    expect(tenantPublicRequest).toHaveBeenCalledWith("forge", "/public/forge/requests/mine?page=1", expect.anything());
    expect(tenantPublicRequest).toHaveBeenCalledWith("forge", "/public/forge/tools/return-access", expect.anything());
    expect(memberRequest).not.toHaveBeenCalledWith("/public/forge/presence-sessions/current");
    expect(screen.queryByText("Use (check out)")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /scan qr/i })).toBeInTheDocument();
  });

  it("records a return problem through the restricted member's return-only flow", async () => {
    tenantPublicRequest.mockImplementation(async (_slug: string, path: string) => {
      if (path.endsWith("/tools/return-access")) return { active: true, can_return_tools: true };
      if (path.endsWith("/evidence-url")) return { evidence_id: 91, upload_url: "https://storage.test/return", fields: { key: "k" } };
      if (path.endsWith("/tools/return")) return { public_token: "tool-return", status: "returned", items: [] };
      return { count: 0, next: null, previous: null, results: [] };
    });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));
    wrap(<RestrictedMemberArea slug="forge" hardwareOn geofence={false} onSignedOut={() => undefined} />);
    const photo = new File([new Uint8Array([0xff, 0xd8, 0xff])], "return.jpg", { type: "image/jpeg" });
    fireEvent.change(await screen.findByLabelText("Return photo"), { target: { files: [photo] } });
    expect(await screen.findByText("Photo uploaded")).toBeVisible();
    fireEvent.change(screen.getByLabelText("Return condition notes"), { target: { value: "Returned at bench" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Report a problem with this tool" }));
    const scan = screen.getByRole("button", { name: "Scan QR" });
    expect(scan).toBeDisabled();
    fireEvent.change(screen.getByLabelText("What's wrong?"), { target: { value: "Loose handle" } });
    fireEvent.click(scan);
    fireEvent.click(screen.getByRole("button", { name: "Scan fixture tool" }));
    await waitFor(() => expect(tenantPublicRequest).toHaveBeenCalledWith(
      "forge", "/public/forge/tools/return", expect.objectContaining({ body: JSON.stringify({
        payload: "tool-b", evidence_id: 91, remark: "Returned at bench", report_problem: true, problem_note: "Loose handle",
      }) }),
    ));
  });

  it("starts presence and offers return evidence for an outstanding loan when checkout is off", async () => {
    const user = userEvent.setup();
    let active = false;
    tenantPublicRequest.mockImplementation(async (_slug: string, path: string) => path.endsWith("/tools/return-access")
      ? { active, can_return_tools: true } : { count: 0, results: [] });
    memberRequest.mockImplementation(async () => { active = true; });
    wrap(<RestrictedMemberArea slug="forge" hardwareOn geofence={false} onSignedOut={() => undefined} />);

    const start = await screen.findByRole("button", { name: "Start 2-hour presence" });
    expect(screen.queryByLabelText("Return photo")).toBeNull();
    await user.click(start);
    await waitFor(() => expect(memberRequest).toHaveBeenCalledWith("/public/forge/presence-sessions", {
      method: "POST", body: JSON.stringify({ duration_minutes: 120 }),
    }));
    expect(await screen.findByLabelText("Return photo")).toBeVisible();
    expect(screen.queryByText("Use (check out)")).toBeNull();
  });

  it("sends the member to the desk when self-checkout is off, and signs out", async () => {
    tenantPublicRequest.mockImplementation(async (_slug: string, path: string) => path.endsWith("/tools/return-access")
      ? { active: false, can_return_tools: false } : { count: 0, next: null, previous: null, results: [] });
    const onSignedOut = vi.fn();

    wrap(<RestrictedMemberArea slug="forge" hardwareOn geofence={false} onSignedOut={onSignedOut} />);

    expect(await screen.findByText("Nothing to return")).toBeInTheDocument();
    expect(screen.getByText(/hand items back at the makerspace desk/i)).toBeInTheDocument();
    expect(tenantPublicRequest).toHaveBeenCalledWith("forge", "/public/forge/tools/return-access", expect.anything());
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(onSignedOut).toHaveBeenCalled());
    expect(logout).toHaveBeenCalled();
  });
});
