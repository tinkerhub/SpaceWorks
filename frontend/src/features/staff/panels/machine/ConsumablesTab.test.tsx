import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { MachineConsumable } from "../../machinesApi";
import { ConsumablesTab } from "./ConsumablesTab";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../../../lib/api", () => ({ staffRequest }));

const base = { low_threshold: null, note: "", created_at: "" };
const coolant: MachineConsumable = { ...base, id: 5, measurement: "count", product: 77, product_name: "Coolant", available: 8, remaining: null, label: "" };
const ledger: MachineConsumable = { ...base, id: 6, measurement: "grams", product: null, product_name: null, available: null, remaining: "40.00", label: "Wax" };

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (path: string) => {
    if (path.endsWith("/log")) return path.includes("/5/") ? coolant : ledger;
    if (path.endsWith("/consumables")) return [coolant, ledger];
    return [];
  });
});

function renderTab() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  render(<QueryClientProvider client={client}>
    <ConsumablesTab machineId={41} makerspaceId={3} canEdit={false} canOperate />
  </QueryClientProvider>);
  return invalidate;
}

async function logUse(name: string) {
  const row = (await screen.findByText(name, { selector: "strong" })).closest("li")!;
  fireEvent.change(row.querySelector("input")!, { target: { value: "2" } });
  fireEvent.click(row.querySelector("button[type=submit]")!);
}

describe("ConsumablesTab", () => {
  it("refreshes inventory views after a count consumption draws down an inventory product", async () => {
    const invalidate = renderTab();
    await logUse("Coolant");
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ["inventory", 3] }));
  });

  it("leaves inventory alone after a local grams ledger entry", async () => {
    const invalidate = renderTab();
    await logUse("Wax");
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/machines/41/consumables/6/log", expect.anything()));
    await waitFor(() => expect(invalidate).toHaveBeenCalled());
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ["inventory", 3] });
  });

  it("shows a link that can no longer debit inventory and hides its logging control", async () => {
    staffRequest.mockResolvedValue([{ ...coolant, available: null }]);
    renderTab();
    const row = (await screen.findByText("Coolant", { selector: "strong" })).closest("li")!;
    expect(within(row).getByText("Unavailable")).toBeVisible();
    expect(within(row).getByText(/active quantity-tracked item/)).toBeVisible();
    expect(within(row).queryByRole("button", { name: "Log consumption" })).not.toBeInTheDocument();
  });
});
