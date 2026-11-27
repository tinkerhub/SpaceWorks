import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { tenantPublicRequest, memberRequest, bootstrapTenant } = vi.hoisted(() => ({
  tenantPublicRequest: vi.fn(), memberRequest: vi.fn(), bootstrapTenant: vi.fn(),
}));
vi.mock("../../lib/api", async () => ({
  ...await vi.importActual<typeof import("../../lib/api")>("../../lib/api"), tenantPublicRequest, memberRequest, bootstrapTenant,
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

    fireEvent.change(screen.getByLabelText("Request purpose"), { target: { value: "Robot build" } });
    fireEvent.click(screen.getByRole("button", { name: "Submit request" }));

    expect(await screen.findByText("Start your presence to borrow")).toBeInTheDocument();
    expect(screen.queryByText("An active presence session is required.")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Start 2-hour presence" }));

    await waitFor(() => expect(memberRequest).toHaveBeenCalledWith("/public/a/presence-sessions", {
      method: "POST", body: JSON.stringify({ duration_minutes: 120 }),
    }));
    await waitFor(() => expect(screen.queryByText("Start your presence to borrow")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Submit request" })).toBeEnabled();
  });
});
