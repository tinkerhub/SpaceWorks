import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { getAccessToken, refreshAccessToken, tenantPublicRequest } = vi.hoisted(() => ({
  getAccessToken: vi.fn(), refreshAccessToken: vi.fn(), tenantPublicRequest: vi.fn(),
}));
vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, getAccessToken, refreshAccessToken, tenantPublicRequest };
});
const products = [1, 2, 3].map((id) => ({ id, name: `Tool ${id}` }));
const spaces = ["forge", "lab"].map((slug) => ({ slug, name: slug.toUpperCase(), public_code: slug, logo_url: null, cover_image_url: null }));
vi.mock("../../features/inventory/usePublicInventory", () => ({
  usePublicCategories: () => ({ data: [] }),
  usePublicInventory: () => ({ data: { results: products, count: products.length }, isLoading: false, isError: false, isFetching: false }),
  usePublicMakerspaces: () => ({ data: spaces, isLoading: false }),
}));
vi.mock("../../features/inventory/useMakerspacePublic", () => ({
  useMakerspacePublic: () => ({ makerspaceSlug: "forge", displayName: "Forge", bootstrap: undefined, tenantPath: (path: string) => `/m/forge/${path}`, header: { homePath: "/m/forge" } }),
}));
vi.mock("../../lib/modules", async () => ({
  ...(await vi.importActual<typeof import("../../lib/modules")>("../../lib/modules")),
  useModules: () => ({ moduleEnabled: () => false }),
}));
// Page chrome and the request desk are not what these tests are about.
vi.mock("../../components/chrome/PublicHeaders", () => ({ MakerspaceSiteHeader: () => null, PlatformSiteHeader: () => null }));
vi.mock("../../features/inventory/ProductCard", () => ({ ProductCard: ({ product }: { product: { name: string } }) => <article>{product.name}</article> }));
vi.mock("../../features/inventory/PublicRequestPanel", () => ({ PublicRequestPanel: () => null }));
vi.mock("../../features/inventory/RequestCartBar", () => ({ RequestCartBar: () => null }));
vi.mock("../../features/inventory/ProductQuickViewModal", () => ({ ProductQuickViewModal: () => null }));

import { LandingPage } from "../../features/LandingPage";
import { EventRegistrationForm } from "../../features/inventory/EventRegistrationForm";
import { PublicEventFeedbackPage } from "../../features/inventory/PublicEventFeedbackPage";
import { PublicInventoryPage } from "../../features/inventory/PublicInventoryPage";
import { preferReducedMotion } from "./delightTestUtils";

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><MemoryRouter>{children}</MemoryRouter></QueryClientProvider>);
}

beforeEach(() => {
  getAccessToken.mockReturnValue("member-token");
  refreshAccessToken.mockResolvedValue(true);
  tenantPublicRequest.mockImplementation(async (_slug: string, path: string, init?: RequestInit) => {
    if (path.includes("/feedback/")) {
      return init?.method === "POST" ? { thank_you_text: "", certificate: null } : {
        event: { title: "Soldering night", starts_at: "2026-12-01T18:00:00Z", ends_at: "2026-12-01T20:00:00Z" },
        survey: { title: "How was it?", thank_you_text: "", questions: [] }, mode: "anonymous", requires_auth: false, certificate: null,
      };
    }
    return { status: "registered" };
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  tenantPublicRequest.mockReset();
});

describe("list stagger (DS page-enter) on first-load public lists", () => {
  it("assembles the catalogue grid and the makerspace directory in order", () => {
    wrap(<><PublicInventoryPage /><LandingPage /></>);
    expect(screen.getByText("Tool 1").parentElement).toHaveClass("sw-stagger");
    expect(screen.getByRole("link", { name: "Open FORGE catalogue" }).closest("ul")).toHaveClass("sw-stagger");
  });

  it("is silent under reduced motion", () => {
    preferReducedMotion();
    wrap(<><PublicInventoryPage /><LandingPage /></>);
    expect(screen.getByText("Tool 1").parentElement).not.toHaveClass("sw-stagger");
    expect(screen.getByRole("link", { name: "Open FORGE catalogue" }).closest("ul")).not.toHaveClass("sw-stagger");
  });
});

async function register() {
  wrap(<EventRegistrationForm makerspaceSlug="forge" signInHref="/m/forge/member" publicToken="evt-1" waitlist={false} approvalRequired={false} customForm={[]} />);
  fireEvent.click(await screen.findByRole("button", { name: "Register" }));
  // The focusable status wrapper holds the result Callout as its only child.
  return (await screen.findByText("Registration received")).closest("[role=status]")?.firstElementChild;
}
async function sendFeedback() {
  wrap(<PublicEventFeedbackPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Send feedback" }));
  return (await screen.findByRole("heading", { name: "Thank you" })).parentElement;
}

describe("result arrive (DS feedback sw-delight-result) on event results", () => {
  it("lands a confirmed registration and the feedback thank-you with the small scale-in", async () => {
    expect(await register()).toHaveClass("sw-delight-result");
    expect(await sendFeedback()).toHaveClass("sw-delight-result");
  });

  it("is silent under reduced motion", async () => {
    preferReducedMotion();
    expect(await register()).not.toHaveClass("sw-delight-result");
    expect(await sendFeedback()).not.toHaveClass("sw-delight-result");
  });
});
