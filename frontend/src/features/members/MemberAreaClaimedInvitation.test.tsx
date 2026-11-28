import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { memberRequest, staffRequest, bootstrapTenant, refreshAccessToken } = vi.hoisted(() => ({
  memberRequest: vi.fn(),
  staffRequest: vi.fn(),
  bootstrapTenant: vi.fn(),
  refreshAccessToken: vi.fn(),
}));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, memberRequest, staffRequest, bootstrapTenant, refreshAccessToken };
});

import { MemberArea } from "./MemberArea";

const MODULES = ["public_inventory", "request_workflow", "staff_admin", "member_accounts", "membership"];

// A claimed staff/community invitation stays `invited` until a manager approves it. It must
// read as pending -- not as a fresh Join call to action whose POST would only 400.
function routeMember(claimed: boolean, discoverable: { id: number; makerspace: { slug: string; name: string }; inviter: string | null; auto_activates: boolean; role: string | null }[] = []) {
  bootstrapTenant.mockResolvedValue({
    makerspace: { id: 1, name: "Forge", slug: "forge", membership_policy: "request", geofence_enabled: false },
    modules: MODULES,
  });
  memberRequest.mockImplementation((path: string) => {
    if (path === "/memberships/me") {
      return Promise.resolve({
        memberships: [],
        requests: [{ makerspace: { slug: "forge", name: "Forge" }, state: "invited", kind: "invite", claimed }],
      });
    }
    if (path === "/memberships/invitations") return Promise.resolve({ invitations: discoverable });
    if (path === "/auth/me") return Promise.resolve({ username: "ada", email_verified: true, must_change_password: false });
    if (path === "/member/archived-payments") return Promise.resolve([]);
    return Promise.resolve({});
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/m/forge/member"]}>
        <Routes><Route path="/m/:slug/member" element={<MemberArea />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  for (const mock of [memberRequest, staffRequest, bootstrapTenant, refreshAccessToken]) mock.mockReset();
  refreshAccessToken.mockResolvedValue(undefined);
  staffRequest.mockReturnValue(new Promise(() => {}));
});

describe("member area with a claimed invitation", () => {
  it("shows the invitation as waiting for approval instead of offering to join", async () => {
    routeMember(true);

    expect(await screen.findByText("Membership request sent")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Request to join" })).not.toBeInTheDocument();
  });

  it("still offers to join while the matching invitation is unclaimed", async () => {
    routeMember(false);

    expect(await screen.findByRole("button", { name: "Request to join" })).toBeInTheDocument();
    expect(screen.queryByText("Membership request sent")).not.toBeInTheDocument();
  });

  it("offers to accept a waiting invitation instead of joining around it", async () => {
    routeMember(false, [{ id: 40, makerspace: { slug: "forge", name: "Forge" }, inviter: "Grace", auto_activates: false, role: "Member" }]);

    expect(await screen.findByText("You're invited")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Request to join" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Accept invitation" }));
    await waitFor(() => expect(memberRequest).toHaveBeenCalledWith("/memberships/invitations/40/claim", { method: "POST" }));
  });

  it("ignores an invitation to a different makerspace", async () => {
    routeMember(false, [{ id: 41, makerspace: { slug: "elsewhere", name: "Elsewhere" }, inviter: null, auto_activates: false, role: null }]);

    expect(await screen.findByRole("button", { name: "Request to join" })).toBeInTheDocument();
    expect(screen.queryByText("You're invited")).not.toBeInTheDocument();
  });
});
