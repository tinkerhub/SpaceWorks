import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

import { StructuredApiError } from "../../lib/api";
import { MemberArea } from "./MemberArea";

// `member_accounts` is on throughout: without it the member area is a 404 (see
// MemberAreaAccountsOff.test.tsx), and these pin what survives the OTHER modules.
const CORE = ["public_inventory", "request_workflow", "staff_admin", "scanner", "qr_management", "evidence_uploads", "member_accounts"];

const membership = {
  makerspace: { slug: "forge", name: "Forge" }, membership_status: "active", role: "member",
  waiver_acceptance_required: false, can_refer: true, can_verify: false, verified_at: null, referrals_enabled: true,
};

function routeMember(modules: string[], currentMembership: typeof membership & { can_verify_members?: boolean } = membership, nativeRail = false) {
  bootstrapTenant.mockResolvedValue({
    makerspace: { id: 1, name: "Forge", slug: "forge", membership_policy: "request", geofence_enabled: false },
    modules,
  });
  memberRequest.mockImplementation((path: string) => {
    if (path === "/memberships/me") return Promise.resolve({ memberships: [currentMembership], requests: [] });
    if (path === "/memberships/invitations") return Promise.resolve({ invitations: [] });
    if (path === "/auth/me") return Promise.resolve({ email_verified: true });
    if (path.endsWith("/checkout")) {
      return Promise.reject(new StructuredApiError(409, {
        detail: "The payment already uses the native payment rail.", code: "payment_rail_conflict",
      }));
    }
    if (path.endsWith("/payments")) return Promise.resolve([{ id: 9, subject_label: "Laser time", status: nativeRail ? "pending" : "paid", checkout_url: null }]);
    if (path === "/member/archived-payments") return Promise.resolve([]);
    if (path.endsWith("/activity")) return Promise.resolve({ currently_checked_in: false, accountability: { waiver_acceptance_required: false }, active_hardware_loans: [], recent_presence_sessions: [] });
    if (path.endsWith("/waiver")) return Promise.resolve({ has_waiver: false });
    if (path.endsWith("/presence-sessions/current")) return Promise.resolve({ active: false, session: null });
    if (path.endsWith("/verifications")) return Promise.resolve({ count: 0, next: null, previous: null, results: [] });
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
  staffRequest.mockImplementation(async (path: string) => {
    if (path.endsWith("/profile")) return {
      membership_id: 1, display_name: "Ada", is_visible: false, show_attended_events: false,
      headline: "", institution: "", bio: "", avatar_url: null, interests: [], languages: [],
      education: [], github_username: "", github_contributions: null, projects: [], activity: {},
    };
    if (path.endsWith("/directory")) return { members: [], hidden_count: 0 };
    return [];
  });
});

describe("member area with only the core modules", () => {
  it("keeps payments and invitations but drops the membership card, presence and events sections", async () => {
    routeMember(CORE);

    expect(await screen.findByText("Laser time")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Pending invitations" })).toBeInTheDocument();
    // The card, waiver and presence belong to `membership`; a staff row must not read as a member.
    expect(screen.queryByRole("heading", { name: "Membership" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Presence" })).not.toBeInTheDocument();
    expect(screen.queryByText("Active member")).not.toBeInTheDocument();
    expect(memberRequest).not.toHaveBeenCalledWith("/member/makerspaces/1/waiver");
    expect(memberRequest).not.toHaveBeenCalledWith("/public/forge/presence-sessions/current");
    expect(screen.queryByRole("heading", { name: "Refer someone" })).not.toBeInTheDocument();
    expect(memberRequest).not.toHaveBeenCalledWith("/member/makerspaces/1/activity");
    // Profile, directory and partner events fetch through staffRequest; none may mount.
    expect(staffRequest).not.toHaveBeenCalled();
  });

  it("mounts the membership and events sections when those modules are on", async () => {
    // Never settles: this test only asserts which sections mount and fetch.
    staffRequest.mockReturnValue(new Promise(() => {}));
    routeMember([...CORE, "membership", "events"]);

    expect(await screen.findByRole("heading", { name: "Refer someone" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Membership" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Presence" })).toBeInTheDocument();
    await waitFor(() => expect(memberRequest).toHaveBeenCalledWith("/member/makerspaces/1/activity"));
    expect(staffRequest).toHaveBeenCalledWith("/member/makerspaces/1/collaborative-events/");
    expect(staffRequest).toHaveBeenCalledWith("/member/makerspaces/1/profile");
  });
});

it("preserves revoked membership standing and withholds the presence action", async () => {
  routeMember([...CORE, "membership"], { ...membership, membership_status: "revoked" });
  expect(await screen.findByRole("heading", { name: "Membership" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Start 2-hour presence" })).toBeNull();
  expect(memberRequest).not.toHaveBeenCalledWith("/public/forge/presence-sessions/current");
});

it("loads verification for a manager whose personal delegate flag is off", async () => {
  routeMember([...CORE, "membership"], { ...membership, can_verify_members: true });
  expect(await screen.findByRole("heading", { name: "Verify members" })).toBeInTheDocument();
  await waitFor(() => expect(memberRequest).toHaveBeenCalledWith("/member/makerspaces/1/verifications"));
});

it("removes the unsupported web action after a legacy API reports a native rail conflict", async () => {
  const user = userEvent.setup();
  routeMember(CORE, membership, true);
  await user.click(await screen.findByRole("tab", { name: "Payments" }));
  await user.click(await screen.findByRole("button", { name: "Generate payment link" }));
  expect(await screen.findByText(/Open this charge in the app/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Generate payment link" })).toBeNull();
});
