import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { tenantPublicRequest, memberRequest, bootstrapTenant } = vi.hoisted(() => ({
  tenantPublicRequest: vi.fn(), memberRequest: vi.fn(), bootstrapTenant: vi.fn(),
}));
vi.mock("../../lib/api", async () => ({
  ...await vi.importActual<typeof import("../../lib/api")>("../../lib/api"), publicV1Request: vi.fn(async (path: string) => path === "/memberships/me"
      ? { memberships: [{ makerspace: { slug: "a" }, membership_status: "active", waiver_acceptance_required: false }] }
      : { access_status: "active" }), tenantPublicRequest, memberRequest, bootstrapTenant,
}));

import { StructuredApiError } from "../../lib/apiErrors";
import { clearAccessToken, getSessionGeneration, setAccessToken } from "../../lib/apiSession";
import { accessToken } from "../../test/accessTokens";
import { RegressionProviders, regressionClient } from "../../test/uiRegressionHarness";
import { PublicRequestPanel } from "./PublicRequestPanel";

const items = [{ productId: 7, name: "Logic analyzer", quantity: 1 }];

beforeEach(() => {
  tenantPublicRequest.mockReset();
  memberRequest.mockReset();
  bootstrapTenant.mockReset();
  setAccessToken(accessToken("signed-in-member"));
});

afterEach(() => { clearAccessToken(); });

describe("member borrow without presence", () => {
  it("offers presence before sending when the current session is known to be inactive", async () => {
    let active = false;
    tenantPublicRequest.mockImplementation((_slug: string, path: string) =>
      Promise.resolve(path.endsWith("/tools/return-access")
        ? { active, can_return_tools: false }
        : { public_token: "request-token", status: "pending_approval" }));
    bootstrapTenant.mockResolvedValue({ makerspace: { geofence_enabled: false } });
    memberRequest.mockImplementation(async () => { active = true; });
    const client = regressionClient();
    client.setQueryData(["public-request-session", "a", getSessionGeneration()], true);
    render(<RegressionProviders client={client}>
      <PublicRequestPanel items={items} makerspaceSlug="a" membershipOn onClear={vi.fn()} />
    </RegressionProviders>);

    const start = await screen.findByRole("button", { name: "Start 2-hour presence" });
    expect(screen.getByRole("button", { name: "Send request" })).toBeDisabled();
    expect(tenantPublicRequest.mock.calls.map(([, path]) => path)).toEqual(["/public/a/tools/return-access"]);
    fireEvent.click(start);
    await waitFor(() => expect(screen.getByRole("button", { name: "Send request" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Send request" }));
    expect(await screen.findByText("request-token")).toBeVisible();
  });

  it("offers to start presence instead of a dead-end error, then lets the member resubmit", async () => {
    tenantPublicRequest.mockRejectedValue(new StructuredApiError(403, {
      detail: "An active presence session is required.", code: "presence_required",
    }));
    bootstrapTenant.mockResolvedValue({ makerspace: { geofence_enabled: false } });
    memberRequest.mockResolvedValue({ active: true });
    const client = regressionClient();
    client.setQueryData(["public-request-session", "a", getSessionGeneration()], true);
    render(<RegressionProviders client={client}>
      <PublicRequestPanel items={items} makerspaceSlug="a" membershipOn onClear={vi.fn()} />
    </RegressionProviders>);

    fireEvent.change(await screen.findByLabelText("Request purpose"), { target: { value: "Robot build" } });
    await waitFor(() => expect(screen.getByRole("button", { name: "Send request" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Send request" }));

    expect(await screen.findByText("Start your presence to borrow")).toBeInTheDocument();
    expect(screen.queryByText("An active presence session is required.")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Start 2-hour presence" }));

    await waitFor(() => expect(memberRequest).toHaveBeenCalledWith("/public/a/presence-sessions", {
      method: "POST", body: JSON.stringify({ duration_minutes: 120 }),
    }));
    await waitFor(() => expect(screen.queryByText("Start your presence to borrow")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Send request" })).toBeEnabled();
  });
});
