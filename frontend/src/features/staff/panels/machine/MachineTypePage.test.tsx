import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { PrinterPool } from "../../../../generated/api";
import type { Machine, MachineType } from "../../machinesApi";
import { MachineTypePage } from "./MachineTypePage";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn().mockResolvedValue({}) }));

vi.mock("../../../../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../../../lib/api")>(),
  staffRequest,
}));

const pressType: MachineType = {
  id: 5, slug: "press", name: "Presses", icon: "", is_builtin: false,
  managing_action: "manage_machines", makerspace: 1, can_create_machine: true, can_manage_type_pools: true,
  capability_config: { metering_unit: "count", requires_booking: false, uses_consumables: true },
};
// A role linked to one press, not the whole type: the server reports both flags false.
const singlePressType: MachineType = { ...pressType, can_create_machine: false, can_manage_type_pools: false };

function press(id: number, name: string, canEdit: boolean): Machine {
  return {
    id, makerspace: 1, machine_type: pressType, name, location: "", notes: "", status: "idle",
    usage_hours: "0", is_active: true, is_public: false, can_operate: canEdit, can_edit: canEdit,
    can_delegate: canEdit, can_retire: canEdit, can_unretire: canEdit,
  } as Machine;
}

const stock: PrinterPool = {
  id: 9, machine_id: null, machine_type_id: 5, material: "Blank tiles", color: "", brand: "", can_change: true,
  unit: "count", initial_grams: "100", remaining_grams: "80", is_active: true, created_at: "", updated_at: "",
};

function renderPage(typePools: PrinterPool[], machineType = pressType, machines: Machine[] = []) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MachineTypePage
        makerspaceId={1} canManage machineServiceEnabled machineType={machineType}
        allMachines={machines} visibleMachines={machines} statusFilter="all" onStatusFilter={() => {}}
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

describe("MachineTypePage type-wide stock authority", () => {
  const typeWide = { ...stock, can_change: false };
  const ownPool: PrinterPool = { ...stock, id: 10, machine_id: 1, machine_type_id: null, material: "Own tiles", can_change: true };

  it("hides type-wide pool controls from a role linked to single machines but keeps its own pools changeable", () => {
    renderPage([typeWide, ownPool], singlePressType, [press(1, "Press A", true), press(2, "Press B", false)]);
    expect(screen.getAllByRole("button", { name: "Adjust stock" })).toHaveLength(1);
    expect(screen.getAllByRole("switch", { name: /^Visible to requesters/ })).toHaveLength(1);
    expect(screen.getByText(/changing it needs the whole type/)).toBeVisible();
  });

  it("offers machine-specific stock only for the machines the role manages", async () => {
    staffRequest.mockClear();
    renderPage([], singlePressType, [press(1, "Press A", true), press(2, "Press B", false)]);
    expect(screen.getByText(/Machine-specific: only the machine you choose/)).toBeVisible();
    expect(screen.queryByText(/Type-wide: available to every/)).toBeNull();
    const picker = screen.getByRole("combobox", { name: "Machine" });
    expect(picker).toHaveTextContent("Press A");
    fireEvent.click(picker);
    const options = within(screen.getByRole("listbox"));
    expect(options.getByRole("option", { name: "Press A" })).toBeInTheDocument();
    expect(options.queryByRole("option", { name: "Press B" })).toBeNull();
    fireEvent.click(options.getByRole("option", { name: "Press A" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Material" }), { target: { value: "Tiles" } });
    fireEvent.change(screen.getByRole("spinbutton", { name: "Initial quantity" }), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: "Add pool" }));
    const isCreate = ([path, init]: unknown[]) =>
      String(path).endsWith("/consumable-pools") && (init as RequestInit | undefined)?.method === "POST";
    await vi.waitFor(() => expect(staffRequest.mock.calls.some(isCreate)).toBe(true));
    const body = JSON.parse(String(staffRequest.mock.calls.find(isCreate)?.[1]?.body));
    expect(body.machine_id).toBe(1);
    expect(body).not.toHaveProperty("machine_type_id");
  });

  it("shows no add-pool form when the role manages none of the type's machines", () => {
    renderPage([typeWide], singlePressType, [press(2, "Press B", false)]);
    expect(screen.queryByRole("button", { name: "Add consumable pool" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Adjust stock" })).toBeNull();
  });

  it("keeps type-wide controls and creation for whole-type authority", () => {
    renderPage([{ ...stock, can_change: true }], pressType, [press(1, "Press A", true)]);
    expect(screen.getByRole("button", { name: "Adjust stock" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Add consumable pool" }));
    expect(screen.getByText(/Type-wide: available to every Presses machine/)).toBeVisible();
    expect(screen.queryByRole("combobox", { name: "Machine" })).toBeNull();
  });
});
