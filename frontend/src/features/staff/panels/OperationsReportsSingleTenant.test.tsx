import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

import { OperationsReports } from "./OperationsReports";
import { reportDefinitions, savedViewsStorageKey, type SavedReportView } from "./operationsReportsConfig";
import type { Makerspace } from "./shared";

const makerspace: Makerspace = {
  id: 7, name: "Forge", public_code: "forge", slug: "forge", telegram_group_chat_id: "",
  frontend_domain: null, hidden_from_central_directory: false, enabled_modules: ["reports"],
};

function renderReports(singleTenantLocked: boolean) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <OperationsReports
        makerspace={makerspace}
        makerspaces={[makerspace]}
        isSuperadmin
        singleTenantLocked={singleTenantLocked}
        canViewAudit
        canManageMachines={false}
        canManageMakerspace={false}
      />
    </QueryClientProvider>,
  );
}

const requestedPaths = () => staffRequest.mock.calls.map(([path]) => String(path));

beforeEach(() => {
  window.localStorage.clear();
  staffRequest.mockReset();
  staffRequest.mockImplementation((path: string) => {
    if (path.endsWith("/reports/catalog")) return Promise.resolve({ results: reportDefinitions.slice(0, 3) });
    return Promise.resolve({ rows: [], typed_rows: [] });
  });
});

describe("Reports on an origin-locked (single-tenant) site", () => {
  it("hides the all-makerspaces switch and only calls per-makerspace routes", async () => {
    renderReports(true);
    await waitFor(() => expect(requestedPaths()).toContain("/admin/makerspace/7/reports/catalog"));
    expect(screen.queryByRole("switch", { name: /All makerspaces/ })).not.toBeInTheDocument();
    expect(requestedPaths().some((path) => path.startsWith("/admin/reports") || path.startsWith("/admin/analytics"))).toBe(false);
  });

  it("hides views saved for other makerspaces or the deployment", async () => {
    const view: SavedReportView = {
      id: "v1", name: "Everything", startDate: "", endDate: "", scope: "all", scopeLabel: "all makerspaces", selectedReport: "summary",
    };
    const other = { ...view, id: "v2", name: "Other shop", scope: "makerspace:9" };
    window.localStorage.setItem(savedViewsStorageKey, JSON.stringify([view, other]));
    renderReports(true);
    await waitFor(() => expect(requestedPaths()).toContain("/admin/makerspace/7/reports/catalog"));
    expect(screen.queryByRole("button", { name: /^Everything/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Other shop/ })).not.toBeInTheDocument();
    expect(requestedPaths().some((path) => path.startsWith("/admin/reports") || path.startsWith("/admin/analytics"))).toBe(false);
  });

  it("saves and reapplies month grain, and applies older views with day grain", async () => {
    const pointer = userEvent.setup();
    const legacy: SavedReportView = {
      id: "v1", name: "Legacy view", startDate: "", endDate: "", scope: "makerspace:7", scopeLabel: "Forge", selectedReport: "summary",
    };
    window.localStorage.setItem(savedViewsStorageKey, JSON.stringify([legacy]));
    renderReports(true);
    const day = await screen.findByRole("radio", { name: "Day" });
    const month = screen.getByRole("radio", { name: "Month" });
    await pointer.click(month);
    await pointer.type(screen.getByRole("textbox", { name: /view name/i }), "Monthly view");
    await pointer.click(screen.getByRole("button", { name: "Save view" }));
    expect(JSON.parse(window.localStorage.getItem(savedViewsStorageKey)!)[0]).toMatchObject({ grain: "month" });
    await pointer.click(screen.getByRole("button", { name: /^Legacy view/ }));
    expect(day).toBeChecked();
    await pointer.click(screen.getByRole("button", { name: /^Monthly view/ }));
    expect(month).toBeChecked();
  });

  it("offers the all-makerspaces switch to a superadmin on a multi-tenant site", async () => {
    renderReports(false);
    const toggle = await screen.findByRole("switch", { name: /All makerspaces/ });
    fireEvent.click(toggle);
    await waitFor(() => expect(requestedPaths()).toContain("/admin/reports/catalog"));
  });
});

it("renders the deployment summary as makerspace-specific stock and loan values", async () => {
  const request = staffRequest.getMockImplementation()!;
  staffRequest.mockImplementation((path: string) => path.startsWith("/admin/analytics/summary")
    ? Promise.resolve({ results: [{ makerspace_id: 7, products: 23, assets: 8, active_loans: 2,
      available_quantity: 21, issued_quantity: 2, damaged_quantity: 0, missing_quantity: 0 }] })
    : request(path));
  renderReports(false);
  fireEvent.click(screen.getByRole("switch", { name: /All makerspaces/ }));
  expect(await screen.findByRole("heading", { name: "Forge" }, { timeout: 10000 })).toBeVisible();
  expect(screen.getAllByText("23").length).toBeGreaterThan(0);
});

it("renders the aggregate inventory counters from a 1.0.0 deployment summary", async () => {
  const request = staffRequest.getMockImplementation()!;
  staffRequest.mockImplementation((path: string) => path.startsWith("/admin/analytics/summary")
    ? Promise.resolve({ products: 23, assets: 8, active_loans: 2, available_quantity: 21,
      issued_quantity: 2, damaged_quantity: 0, missing_quantity: 0 })
    : request(path));
  renderReports(false);
  fireEvent.click(screen.getByRole("switch", { name: /All makerspaces/ }));
  expect(await screen.findByText("available_quantity")).toBeVisible();
  expect(screen.getAllByText("23").length).toBeGreaterThan(0);
});
