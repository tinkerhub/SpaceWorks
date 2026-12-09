import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { StaffAuthUser } from "../../lib/api";
import { StaffTabContent } from "./StaffTabContent";
import { getStaffAccess } from "./staffAccess";
import type { Makerspace } from "./panels/shared";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async () => ({
  ...await vi.importActual<typeof import("../../lib/api")>("../../lib/api"), staffRequest,
}));

const makerspace = { id: 7, name: "Forge", slug: "forge", enabled_modules: ["stocktake", "stock_transfers", "containers", "scanner"] } as Makerspace;
const reader = { username: "viewer", role: "member", makerspaces: [] } as unknown as StaffAuthUser;
const access = getStaffAccess(["view_inventory"], false, false);

function renderTab(tab: string, flags: Partial<typeof access> = {}) {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (path: string, init?: RequestInit) => {
    if (path.includes("/direct-loans?")) return { count: 1, results: [{
      id: 9, status: "checked_out", target_label: "Back from loan", due_at: null, issued_by: null, items: [],
    }] };
    if (path.endsWith("/categories")) return [{ id: 1, name: "Electronics", code: "ELE" }];
    if (path.includes("/inventory/needs-fix")) return { count: 1, results: [{ id: 2, name: "Drill", needs_fix_quantity: 2 }] };
    if (path.includes("/stock-transfers")) return { count: 0, results: [] };
    if (path.includes("/stocktakes?")) return { count: 1, results: [{ id: 4, status: "counting", notes: "May count" }] };
    if (path.endsWith("/stocktakes/4")) return { id: 4, lines: [{ id: 1, product: 2, expected_quantity: 3, counted_quantity: 2 }] };
    if (path.includes("/containers?")) return { count: 1, results: [{ id: 5, label: "Bin A", qr_code_id: 9 }] };
    if (path.endsWith("/contents")) return { products: [{ id: 2, name: "Drill", available_quantity: 3 }], assets: [] };
    if (path.endsWith("/history")) return { scans: [{ id: "1", context: "inventory_check", created_at: "2026-06-01T12:00:00Z" }] };
    if (path === "/admin/qr/resolve" && init?.method === "POST") return {
      qr: { id: 9, status: "active", makerspace: 7 }, target: { id: 5, label: "Bin A", type: "box" }, allowed_actions: ["contents"],
    };
    throw new Error(`Unexpected request ${path}`);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <StaffTabContent activeMakerspace={makerspace} activeTab={tab} makerspaces={[makerspace]} currentUser={reader}
        isSuperadmin={false} guestOnly={false} onAuthRefresh={() => {}} isMachineOnly={false} canConfigureMachineTypes={false} {...access} {...flags} />
    </QueryClientProvider>,
  );
}

describe("inventory read-only routes", () => {
  it.each([
    ["categories", "Electronics", /add category/i],
    ["needsfix", /awaiting repair/, /repair|scrap/i],
    ["transfers", /View only/, /new transfer/i],
  ])("reads %s without write controls", async (tab, record, write) => {
    renderTab(tab);
    expect(await screen.findByText(record)).toBeVisible();
    expect(screen.queryByRole("button", { name: write })).toBeNull();
  });

  it("opens stocktake counts without offering to edit an active count", async () => {
    const user = userEvent.setup();
    renderTab("stocktake");
    await user.click(await screen.findByRole("button", { name: "View stocktake #4" }));
    expect(await screen.findByText(/Expected 3 · Counted 2/)).toBeVisible();
    expect(screen.queryByRole("button", { name: /start stocktake|count items|complete/i })).toBeNull();
  });

  it("opens container contents and history without making a QR management request", async () => {
    const user = userEvent.setup();
    renderTab("containers");
    await user.click(await screen.findByRole("button", { name: "View Bin A" }));
    const drawer = within(screen.getByRole("dialog"));
    expect(await drawer.findByText("Drill")).toBeVisible();
    await user.click(drawer.getByRole("radio", { name: "History" }));
    expect(await drawer.findByText(/Inventory Check/i)).toBeVisible();
    expect(staffRequest.mock.calls.map(([path]) => path)).not.toContain("/admin/qr/9/print");
    expect(screen.queryByRole("button", { name: /new container|edit/i })).toBeNull();
  });

  it("resolves a QR and reads contents through the scanner", async () => {
    const user = userEvent.setup();
    renderTab("scanner");
    await user.type(await screen.findByRole("textbox", { name: "QR payload" }), "BOX-1");
    await user.click(screen.getByRole("button", { name: "Resolve" }));
    await user.click(await screen.findByRole("button", { name: "View contents" }));
    expect(await screen.findByText("Drill")).toBeVisible();
    expect(screen.queryByRole("button", { name: /revoke|rebind|move/i })).toBeNull();
  });
});


it("opens returns with checkout disabled while skipping all issue-only requests", async () => {
  const user = userEvent.setup();
  renderTab("direct", { canIssueDirectLoan: true, canReturnRequest: true, canViewEvidence: true });
  await user.click(await screen.findByRole("button", { name: "Return" }));
  expect(screen.getByRole("dialog", { name: "Return Back from loan" })).toBeVisible();
  expect(screen.queryByRole("heading", { name: "New handout" })).toBeNull();
  expect(staffRequest.mock.calls.map(([path]) => path)).toEqual([expect.stringContaining("/direct-loans?")]);
});
