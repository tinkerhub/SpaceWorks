import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});
vi.mock("../ImageUploader", () => ({ ImageUploader: ({ label }: { label: string }) => <p>{label} uploader</p> }));

import { InventoryEditModal } from "./InventoryEditModal";
import { formFromProduct, type AdminProduct, type InventoryAssetRow } from "./inventoryForm";
import type { Makerspace } from "./shared";

const unitItem: AdminProduct = {
  id: 9, name: "Meter", item_code: "TC-MTR-A", category: null, total_quantity: 3, available_quantity: 3, issued_quantity: 0,
  damaged_quantity: 0, lost_quantity: 0, description: "", tracking_mode: "individual", is_public: true,
  public_self_checkout_enabled: false, is_archived: false, image_url: null, reserved_quantity: 0, needs_fix_quantity: 0,
  storage_location: "", show_public_count: false, public_availability_mode: "status_only",
};

function unit(id: number, status: string, qr: number | null): InventoryAssetRow {
  return { id, asset_tag: `9-000${id}`, serial_number: "", status, box: null, box_label: null, qr_code_id: qr, qr_payload: null, notes: "", public_self_checkout_enabled: false };
}

function renderModal({ canManageQr = true, canEditInventory = true, modules = ["asset_units"], product = unitItem }: { canManageQr?: boolean; canEditInventory?: boolean; modules?: string[]; product?: AdminProduct } = {}) {
  const refresh = vi.fn();
  const space = { id: 7, name: "Forge", public_code: "forge", slug: "forge", enabled_modules: modules } as Makerspace;
  function Harness() {
    const [form, setForm] = useState(formFromProduct(product));
    return (
      <InventoryEditModal makerspace={space} product={product} onClose={vi.fn()} form={form} setForm={setForm} categories={[]}
        canEditInventory={canEditInventory} canManageQr={canManageQr} canViewAudit={false} pending={false} onSubmit={vi.fn()} refresh={refresh} />
    );
  }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const { unmount } = render(<QueryClientProvider client={client}><Harness /></QueryClientProvider>);
  return { refresh, unmount, view: within(screen.getByRole("dialog")) };
}

function unitStock(view: ReturnType<typeof within>) {
  return within(view.getByRole("heading", { name: "Unit stock" }).closest("section") as HTMLElement);
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation((path: string) => {
    // Two units converted from quantity tracking (no QR yet), one labelled, one retired.
    if (path.endsWith("/assets")) {
      return Promise.resolve({ results: [unit(1, "available", null), unit(2, "available", null), unit(3, "available", 31), unit(4, "retired", null)], next: null });
    }
    return Promise.resolve({ assets: [], print_batch_id: null });
  });
});

describe("Add units in the Unit stock section", () => {
  it("adds exactly the requested number of new units and refreshes the item", async () => {
    const { view, refresh } = renderModal();
    const section = unitStock(view);
    expect(await section.findByText(/2 existing units have no QR label yet and will be labelled too/)).toBeInTheDocument();
    expect(section.getByText(/Print labels in QR Tools/)).toBeInTheDocument();

    fireEvent.change(section.getByRole("spinbutton", { name: "Units to add" }), { target: { value: "2" } });
    fireEvent.click(section.getByRole("button", { name: "Add units" }));

    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    expect(staffRequest).toHaveBeenCalledWith("/admin/products/9/assets/generate", {
      method: "POST", body: JSON.stringify({ count: 2, add_units: true }),
    });
  });

  it("collects the new labels into a print batch when print batches are on", async () => {
    const { view, refresh } = renderModal({ modules: ["asset_units", "qr_print_batches"] });
    fireEvent.click(unitStock(view).getByRole("button", { name: "Add units" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    expect(staffRequest).toHaveBeenCalledWith("/admin/products/9/assets/generate", {
      method: "POST", body: JSON.stringify({ count: 1, add_units: true, create_print_batch: true }),
    });
  });

  it("refuses an out-of-range count before sending anything", () => {
    const { view } = renderModal();
    const section = unitStock(view);
    for (const value of ["0", "201", "1.5", ""]) {
      fireEvent.change(section.getByRole("spinbutton", { name: "Units to add" }), { target: { value } });
      expect(section.getByRole("button", { name: "Add units" })).toBeDisabled();
    }
  });

  it("shows the server's refusal and does not refresh", async () => {
    staffRequest.mockImplementation((path: string) => {
      if (path.endsWith("/assets")) return Promise.resolve({ results: [], next: null });
      return Promise.reject(new Error("Asset quota reached for this makerspace."));
    });
    const { view, refresh } = renderModal();
    fireEvent.click(unitStock(view).getByRole("button", { name: "Add units" }));
    expect(await view.findByText("Asset quota reached for this makerspace.")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("is offered only to QR managers with the Asset units module on an individual item", () => {
    const cases: { canManageQr?: boolean; modules?: string[]; product?: AdminProduct }[] = [
      { canManageQr: false },
      { modules: [] },
      { product: { ...unitItem, tracking_mode: "quantity" } },
    ];
    for (const options of cases) {
      const { unmount } = renderModal(options);
      expect(screen.queryByRole("button", { name: "Add units" })).not.toBeInTheDocument();
      unmount();
    }
  });

  it("reaches a QR manager without inventory edit access, who gets no quantity adjustment", () => {
    // The generate endpoint needs only MANAGE_QR + asset_units, so a read-only editor still adds units.
    const { view } = renderModal({ canEditInventory: false });
    expect(unitStock(view).getByRole("button", { name: "Add units" })).toBeInTheDocument();
    expect(view.queryByRole("heading", { name: "Adjust quantities" })).not.toBeInTheDocument();
  });
});
