/**
 * Self-checkout is offered only where the backend can serve it: on the `checked_in`
 * policy (roster identity, no account), or with the `membership` module on (member,
 * waiver, presence). Anywhere else the feature flag alone would render a form whose
 * every submit is refused, so the page says it is unavailable instead.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { useMakerspacePublic, useModules, getAccessToken, refreshAccessToken, tenantPublicRequest } = vi.hoisted(() => ({
  useMakerspacePublic: vi.fn(),
  useModules: vi.fn(),
  getAccessToken: vi.fn(),
  refreshAccessToken: vi.fn(),
  tenantPublicRequest: vi.fn(),
}));

vi.mock("./useMakerspacePublic", () => ({ useMakerspacePublic }));
vi.mock("../../lib/modules", () => ({ useModules }));
vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, publicV1Request: vi.fn(async () => ({ access_status: "active" })),  getAccessToken, refreshAccessToken, tenantPublicRequest };
});

import { getSessionGeneration } from "../../lib/apiSession";
import { StructuredApiError } from "../../lib/apiErrors";
import { accessToken } from "../../test/accessTokens";
import { PublicSelfCheckoutPage } from "./PublicSelfCheckoutPage";

function renderPage({ modules, requestAccess, selfCheckout = true, signedIn = false }: {
  modules: string[]; requestAccess?: "anyone" | "checked_in"; selfCheckout?: boolean; signedIn?: boolean;
}) {
  const set = new Set(modules);
  useModules.mockReturnValue({ loading: false, modules: set, moduleEnabled: (key: string) => set.has(key) });
  useMakerspacePublic.mockReturnValue({
    tenant: { mode: "central" },
    makerspaceSlug: "forge",
    tenantPath: () => "/m/forge",
    bootstrapQuery: { isLoading: false, isError: false },
    bootstrap: {
      makerspace: { id: 1, name: "Forge", slug: "forge", ...(requestAccess ? { request_access: requestAccess } : {}) },
      modules,
      features: selfCheckout ? ["inventory.self_checkout"] : [],
    },
    displayName: "Forge",
    header: { homePath: "/m/forge", name: "Forge" },
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  if (signedIn) {
    getAccessToken.mockReturnValue(accessToken("outstanding-borrower"));
    client.setQueryData(["public-request-session", "forge", getSessionGeneration()], true);
  }
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <PublicSelfCheckoutPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const CORE = ["public_inventory", "request_workflow", "staff_admin", "scanner", "qr_management", "evidence_uploads"];

describe("public self-checkout availability", () => {
  beforeEach(() => {
    useMakerspacePublic.mockReset();
    useModules.mockReset();
    getAccessToken.mockReturnValue("");
    refreshAccessToken.mockReset();
    tenantPublicRequest.mockReset();
    refreshAccessToken.mockImplementation(async () => {
      getAccessToken.mockReturnValue(accessToken("checkout-restored-member"));
      return true;
    });
  });

  it("serves the roster form on a checked-in space with membership off", () => {
    renderPage({ modules: CORE, requestAccess: "checked_in" });

    expect(screen.getByLabelText(/your name, as it appears/i)).toBeInTheDocument();
    expect(screen.queryByText(/not enabled/i)).not.toBeInTheDocument();
  });

  it("is unavailable with membership off and no check-in policy", () => {
    renderPage({ modules: CORE, requestAccess: "anyone" });

    expect(screen.getByText("Self-checkout is not enabled for this makerspace.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /scan qr/i })).not.toBeInTheDocument();
  });

  it("serves members when the membership module is on", () => {
    renderPage({ modules: [...CORE, "membership"] });

    expect(screen.queryByText(/not enabled/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/as it appears/i)).not.toBeInTheDocument();
  });

  it("restores a reloaded member's session before showing the form", async () => {
    renderPage({ modules: [...CORE, "membership", "member_accounts"] });

    await waitFor(() => expect(refreshAccessToken).toHaveBeenCalled());
    expect(await screen.findByRole("button", { name: /scan another|scan qr/i })).toBeInTheDocument();
    expect(screen.queryByText(/sign in to continue/i)).not.toBeInTheDocument();
  });

  it("offers only return if the signed-in member owns an outstanding loan after checkout is disabled", async () => {
    tenantPublicRequest.mockResolvedValue({ active: true, session: null, can_return_tools: true });
    renderPage({ modules: [...CORE, "membership", "member_accounts"], selfCheckout: false, signedIn: true });
    expect(await screen.findByLabelText("Return photo")).toBeEnabled();
    expect(screen.queryByLabelText("Issue photo")).not.toBeInTheDocument();
    expect(tenantPublicRequest).toHaveBeenCalledTimes(1);
    expect(tenantPublicRequest).toHaveBeenCalledWith("forge", "/public/forge/tools/return-access", expect.anything());
  });

  it("checks the legacy presence route after a rollback to an older API", async () => {
    tenantPublicRequest.mockRejectedValueOnce(new StructuredApiError(404, {}))
      .mockResolvedValueOnce({ active: true, can_return_tools: true });
    renderPage({ modules: [...CORE, "membership"], selfCheckout: false, signedIn: true });
    expect(await screen.findByLabelText("Return photo")).toBeEnabled();
    expect(tenantPublicRequest).toHaveBeenNthCalledWith(
      2, "forge", "/public/forge/presence-sessions/current", expect.anything(),
    );
  });

  it("keeps the original API's capability-less response usable when checkout is disabled", async () => {
    tenantPublicRequest.mockResolvedValue({ active: true, session: null });
    renderPage({ modules: [...CORE, "membership"], selfCheckout: false, signedIn: true });
    expect(await screen.findByText("Self-checkout is not enabled for this makerspace.")).toBeVisible();
    expect(screen.queryByLabelText("Return photo")).not.toBeInTheDocument();
  });

  it("asks a signed-out visitor to sign in before the form", async () => {
    refreshAccessToken.mockResolvedValue(false);
    renderPage({ modules: [...CORE, "membership", "member_accounts"] });

    expect(await screen.findByText(/sign in to continue/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/m/forge/member");
    expect(screen.queryByRole("button", { name: /scan another|scan qr/i })).not.toBeInTheDocument();
  });
});
