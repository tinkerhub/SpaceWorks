import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { PrinterPool } from "../../../../generated/api";
import type { MachineType } from "../../machinesApi";
import { MachineTypePage } from "./MachineTypePage";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn().mockResolvedValue({}) }));

vi.mock("../../../../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../../../lib/api")>(),
  staffRequest,
}));

const pressType: MachineType = {
  id: 5, slug: "press", name: "Presses", icon: "", is_builtin: false,
  managing_action: "manage_machines", makerspace: 1, can_create_machine: true,
  capability_config: { metering_unit: "count", requires_booking: false, uses_consumables: true },
};

const stock: PrinterPool = {
  id: 9, machine_id: null, machine_type_id: 5, material: "Blank tiles", color: "", brand: "",
  unit: "count", initial_grams: "100", remaining_grams: "80", is_active: true, created_at: "", updated_at: "",
};

function renderPage(typePools: PrinterPool[]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MachineTypePage
        makerspaceId={1} canManage machineServiceEnabled machineType={pressType}
        allMachines={[]} visibleMachines={[]} statusFilter="all" onStatusFilter={() => {}}
        typePools={typePools} existingPools={typePools}
        machinesLoading={false} machinesFailed={false} onSelectMachine={() => {}}
      />
    </QueryClientProvider>,
  );
}

describe("MachineTypePage consumables layout", () => {
  it("shows the stock list first and folds the add-pool form below it", () => {
    renderPage([stock]);
    const stockHeading = screen.getByRole("heading", { name: "Stock" });
    const addToggle = screen.getByRole("button", { name: "Add consumable pool" });
    expect(addToggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByLabelText("Material")).toBeNull();
    expect(stockHeading.compareDocumentPosition(addToggle) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    fireEvent.click(addToggle);
    expect(screen.getByLabelText("Material")).toBeVisible();
  });

  it("opens the add-pool form by default while there is no stock, and the empty state points to it", () => {
    renderPage([]);
    expect(screen.getByRole("button", { name: "Add consumable pool" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByLabelText("Material")).toBeVisible();
    expect(screen.getByText(/Add consumable pool below/)).toBeVisible();
  });
});
