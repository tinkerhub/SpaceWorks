import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DashboardPanel } from "./DashboardPanel";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", () => ({ staffRequest }));

const makerspace = {
  id: 7,
  name: "Forge",
  public_code: "forge",
  slug: "forge",
  telegram_group_chat_id: "",
  frontend_domain: null,
  hidden_from_central_directory: false,
  enabled_modules: [
    "public_inventory", "request_workflow", "staff_admin", "scanner", "qr_management", "evidence_uploads",
    "machine_service", "printing", "maintenance", "payments", "stocktake", "reports",
  ],
};

function renderPanel(canManageMakerspace = false) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <DashboardPanel
        makerspace={makerspace}
        canManageMakerspace={canManageMakerspace}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  staffRequest.mockReset();
});

describe("DashboardPanel scope mode", () => {
  it("renders only server-declared machine tiles in restricted mode", async () => {
    staffRequest.mockResolvedValue({
      scope_mode: "machine",
      pending_prints: 1,
      active_prints: 2,
      prints_awaiting_collection: 3,
      warranty_expiring: 4,
      maintenance_overdue: 5,
    });

    renderPanel();

    await waitFor(() => {
      expect(screen.queryByText("Overdue loans")).not.toBeInTheDocument();
    });
    expect(screen.getByText("Maintenance overdue")).toBeVisible();
    expect(screen.getByText("Pending prints")).toBeVisible();
    expect(screen.getByText("Warranties expiring")).toBeVisible();
    expect(screen.queryByText("Pending requests")).not.toBeInTheDocument();
    expect(screen.queryByText("Out of stock")).not.toBeInTheDocument();
  });

  it("keeps the full dashboard tiles in full mode", async () => {
    staffRequest.mockResolvedValue({ scope_mode: "full", overdue_loans: 2 });

    renderPanel(true);

    expect(await screen.findByText("Overdue loans")).toBeVisible();
    expect(screen.getByText("Pending payments")).toBeVisible();
    expect(screen.getByText("Maintenance overdue")).toBeVisible();
    expect(screen.queryByText("Problem reports")).not.toBeInTheDocument();
  });
});

describe("DashboardPanel module gating", () => {
  it("links to problem triage when Reports is off and the staffer can triage", async () => {
    staffRequest.mockResolvedValue({ scope_mode: "full", open_problem_reports: 3 });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <DashboardPanel
            makerspace={{ ...makerspace, enabled_modules: makerspace.enabled_modules.filter((module) => module !== "reports") }}
            canManageMakerspace={false}
            allowedTabs={["accountability"]}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByRole("link", { name: /Problem reports/ }))
      .toHaveAttribute("href", "/m/forge/admin/accountability");
  });

  it("omits tiles whose module is switched off, even when the count is non-zero", async () => {
    staffRequest.mockResolvedValue({ scope_mode: "full", pending_prints: 3, maintenance_overdue: 2, pending_payments: 1 });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <DashboardPanel makerspace={{ ...makerspace, enabled_modules: makerspace.enabled_modules.slice(0, 6) }} canManageMakerspace />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Overdue loans")).toBeVisible();
    for (const label of ["Pending prints", "Active prints", "Ready to collect", "Stocktakes awaiting approval", "Maintenance overdue", "Pending payments", "Problem reports"]) {
      expect(screen.queryByText(label)).not.toBeInTheDocument();
    }
  });
});

describe("DashboardPanel tile links and order", () => {
  function renderLinked(allowedTabs: string[]) {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <DashboardPanel makerspace={makerspace} canManageMakerspace allowedTabs={allowedTabs} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it("links each tile to its tab only when the actor can open that tab", async () => {
    staffRequest.mockResolvedValue({ scope_mode: "full", pending_requests: 1, overdue_loans: 2, low_stock: 3 });
    renderLinked(["requests", "inventory", "stocktake"]);

    expect(await screen.findByRole("link", { name: /Pending requests/ })).toHaveAttribute("href", "/m/forge/admin/requests");
    expect(screen.getByRole("link", { name: /Awaiting issue/ })).toHaveAttribute("href", "/m/forge/admin/requests");
    expect(screen.getByRole("link", { name: /Out of stock/ })).toHaveAttribute("href", "/m/forge/admin/inventory");
    expect(screen.getByRole("link", { name: /Stocktakes awaiting approval/ })).toHaveAttribute("href", "/m/forge/admin/stocktake");
    // Accountability is not in this actor's tabs, so its tiles stay plain.
    expect(screen.queryByRole("link", { name: /Overdue loans/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Problem reports/ })).not.toBeInTheDocument();
    expect(screen.getByText("Overdue loans")).toBeVisible();
  });

  it("puts tiles that need someone first, keeping the declared order otherwise", async () => {
    staffRequest.mockResolvedValue({ scope_mode: "full", pending_payments: 1, low_stock: 4, pending_prints: 9 });
    renderLinked([]);

    await screen.findByText("4");
    const grid = screen.getByText("Overdue loans").closest("div")?.parentElement;
    const labels = Array.from(grid?.children ?? [], (tile) => tile.firstElementChild?.textContent);
    expect(labels.slice(0, 2)).toEqual(["Out of stock", "Pending payments"]);
    // Pending prints is informational (not an action tile), so its count does not promote it.
    expect(labels.slice(2, 4)).toEqual(["Overdue loans", "Pending requests"]);
  });
});
