import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});
// The photo uploader has its own upload-ownership suite; here it only has to be placed.
vi.mock("../ImageUploader", () => ({ ImageUploader: ({ label }: { label: string }) => <p>{label} uploader</p> }));

import { StructuredApiError } from "../../../lib/apiErrors";

import { InventoryEditModal } from "./InventoryEditModal";
import { Inventory } from "./Inventory";
import { formFromProduct, payloadFromForm, type AdminProduct, type InventoryAssetRow } from "./inventoryForm";
import type { Makerspace } from "./shared";

const quantityItem: AdminProduct = {
  id: 9, name: "Meter", item_code: "TC-MTR-A", category: null, total_quantity: 10, available_quantity: 7, issued_quantity: 3,
  damaged_quantity: 0, lost_quantity: 0, description: "", tracking_mode: "quantity", is_public: true,
  public_self_checkout_enabled: false, is_archived: false, image_url: null, reserved_quantity: 0, needs_fix_quantity: 0,
  storage_location: "Shelf B3", show_public_count: false, public_availability_mode: "status_only",
};
const convertibleItem: AdminProduct = { ...quantityItem, total_quantity: 2, available_quantity: 2, issued_quantity: 0 };
const unitItem: AdminProduct = { ...convertibleItem, tracking_mode: "individual" };
const space = { id: 7, name: "Forge", public_code: "forge", slug: "forge", enabled_modules: ["asset_units"] } as Makerspace;

function unit(id: number, status: string): InventoryAssetRow {
  return { id, asset_tag: `9-000${id}`, serial_number: "", status, box: null, box_label: null, qr_code_id: null, qr_payload: null, notes: "", public_self_checkout_enabled: false };
}

type Options = { product?: AdminProduct; canEditInventory?: boolean; canViewAudit?: boolean };

function renderModal({ product = quantityItem, canEditInventory = true, canViewAudit = true }: Options = {}) {
  const saved: ReturnType<typeof payloadFromForm>[] = [];
  const refresh = vi.fn();
  // Mirrors Inventory.tsx: the parent owns the details form and builds the PATCH from it.
  function Harness() {
    const [form, setForm] = useState(formFromProduct(product));
    return (
      <InventoryEditModal makerspace={space} product={product} onClose={vi.fn()} form={form} setForm={setForm} categories={[]}
        canEditInventory={canEditInventory} canViewAudit={canViewAudit} pending={false} onSubmit={() => saved.push(payloadFromForm(form, false))} refresh={refresh} />
    );
  }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><Harness /></QueryClientProvider>);
  return { saved, refresh, dialog: screen.getByRole("dialog") };
}

function writes() {
  return staffRequest.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === "POST");
}

function expectInOrder(nodes: HTMLElement[]) {
  for (let index = 1; index < nodes.length; index += 1) {
    expect(nodes[index - 1].compareDocumentPosition(nodes[index]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  }
}

function pick(name: string) {
  fireEvent.click(screen.getByRole("combobox", { name: "Public visibility" }));
  fireEvent.click(within(screen.getByRole("listbox")).getByRole("option", { name }));
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation((path: string) => {
    if (path.endsWith("/categories")) return Promise.resolve({ count: 0, next: null, previous: null, results: [] });
    if (path.endsWith("/assets")) return Promise.resolve({ results: [unit(1, "available"), unit(2, "issued")] });
    if (path.endsWith("/lending-history")) return Promise.resolve({ product_id: 9, last_borrower: null, recent: [] });
    return Promise.resolve({});
  });
});

describe("Item edit modal keeps every feature", () => {
  it("renders every section for an editor, details first, immediate actions next, history last", async () => {
    const { dialog } = renderModal();
    const view = within(dialog);
    for (const name of ["Name", /Storage location/, /Description/]) expect(view.getByRole("textbox", { name })).toBeEnabled();
    expect(view.getByRole("combobox", { name: "Category" })).toBeInTheDocument();
    expect(view.getByRole("combobox", { name: "Public visibility" })).toBeInTheDocument();
    for (const name of ["Public", "Self checkout"]) expect(view.getByRole("checkbox", { name })).toBeInTheDocument();
    expect(view.getByText("Quantity")).toBeInTheDocument();
    for (const name of ["Save details", "Cancel", "Apply adjustment", "Convert to individual units", "History", "Open"]) {
      expect(view.getByRole("button", { name })).toBeInTheDocument();
    }
    expect(await view.findByText("No lending history yet.")).toBeInTheDocument();
    expectInOrder([
      view.getByRole("heading", { name: "Public page" }),
      view.getByText("Changes below apply immediately."),
      view.getByText("Item photo uploader"),
      view.getByRole("heading", { name: "Adjust quantities" }),
      view.getByRole("heading", { name: "Tracking mode" }),
      view.getByRole("heading", { name: "Product QR history" }),
      view.getByRole("heading", { name: "Lending history" }),
      view.getByRole("heading", { name: "Chain of custody" }),
    ]);
  });

  it("puts the unit list right under the Unit stock note and before Tracking mode", async () => {
    const { dialog } = renderModal({ product: unitItem });
    const view = within(dialog);
    expect(await view.findByText("9-0001")).toBeInTheDocument();
    for (const name of ["Edit", "Move to fix shelf", "Retire unit", "Convert to quantity tracking"]) {
      expect(view.getAllByRole("button", { name }).length).toBeGreaterThan(0);
    }
    expect(view.getByText("Individual units")).toBeInTheDocument();
    expectInOrder([
      view.getByText("Changes below apply immediately."),
      view.getByText("Item photo uploader"),
      view.getByRole("heading", { name: "Unit stock" }),
      view.getByRole("heading", { name: "Individual assets" }),
      view.getByRole("heading", { name: "Tracking mode" }),
      view.getByRole("heading", { name: "Product QR history" }),
    ]);
  });

  it("gives a view-only role the details, mode chip and history but no save or immediate actions", async () => {
    const { dialog } = renderModal({ canEditInventory: false });
    const view = within(dialog);
    expect(view.getByRole("textbox", { name: "Name" })).toBeDisabled();
    expect(view.getByText("Quantity")).toBeInTheDocument();
    expect(view.getByRole("heading", { name: "Product QR history" })).toBeInTheDocument();
    expect(await view.findByRole("heading", { name: "Lending history" })).toBeInTheDocument();
    expect(view.queryByText("Changes below apply immediately.")).not.toBeInTheDocument();
    expect(view.queryByRole("button", { name: /^Save/ })).not.toBeInTheDocument();
    expect(view.queryByRole("heading", { name: "Tracking mode" })).not.toBeInTheDocument();
    expect(view.queryByText("Adjust quantities")).not.toBeInTheDocument();
  });
});

describe("Item edit modal flows", () => {
  it("saves details only through Save details, with no request on its own", () => {
    const { dialog, saved } = renderModal();
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Name" }), { target: { value: "Multimeter" } });
    expect(saved).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Save details" }));
    expect(saved).toEqual([expect.objectContaining({ name: "Multimeter", storage_location: "Shelf B3" })]);
    expect(saved[0]).not.toHaveProperty("tracking_mode");
    expect(writes()).toHaveLength(0);
  });

  it("refuses a stock delta outside the API bounds", () => {
    const { dialog } = renderModal();
    fireEvent.change(within(dialog).getByRole("spinbutton", { name: "Change available" }), { target: { value: "1000001" } });
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Adjustment reason" }), { target: { value: "Delivery" } });
    expect(within(dialog).getByText("Adjust each count by at most 1,000,000 units.")).toBeVisible();
    const apply = within(dialog).getByRole("button", { name: "Apply adjustment" });
    expect(apply).toBeDisabled();
    fireEvent.click(apply);
    expect(writes()).toHaveLength(0);
  });

  it("applies a quantity adjustment at once without saving the details", async () => {
    const { dialog, saved, refresh } = renderModal();
    fireEvent.change(within(dialog).getByRole("spinbutton", { name: "Change available" }), { target: { value: "2" } });
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Adjustment reason" }), { target: { value: "Delivery" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Apply adjustment" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    expect(staffRequest).toHaveBeenCalledWith("/admin/inventory/9/adjust-quantity", {
      method: "POST",
      body: JSON.stringify({
        delta_available: 2, delta_damaged: 0, delta_lost: 0, reason: "Delivery",
        expected_available: 7, expected_damaged: 0, expected_lost: 0,
      }),
    });
    expect(saved).toHaveLength(0);
  });

  it.each([
    [convertibleItem, "Convert to individual units", "/admin/inventory/9/convert-to-units", unitItem, "Convert to quantity tracking"],
    [unitItem, "Convert to quantity tracking", "/admin/inventory/9/convert-to-quantity", convertibleItem, "Convert to individual units"],
  ])("opens the editor and refreshes tracking after confirmation (%#)", async (product, action, path, updated, nextAction) => {
    const user = userEvent.setup();
    let live = product;
    const original = staffRequest.getMockImplementation()!;
    staffRequest.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === path && init?.method === "POST") { live = updated; return live; }
      if (url.endsWith("/assets")) return { results: [unit(1, "available"), unit(2, "available")] };
      if (url.includes("/inventory?")) return { count: 1, next: null, previous: null, results: [live] };
      if (url === "/admin/inventory/9") return live;
      return original(url, init);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    render(<QueryClientProvider client={client}><Inventory makerspace={space} canEditInventory /></QueryClientProvider>);
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const editor = await screen.findByRole("dialog");
    await user.click(within(editor).getByRole("button", { name: action }));
    const confirm = await screen.findByRole("alertdialog");
    expect(writes()).toHaveLength(0);
    const confirmButton = within(confirm).getByRole("button", { name: action });
    expect(confirmButton.closest("[inert]")).toBeNull();
    await user.click(confirmButton);
    expect(await within(editor).findByRole("button", { name: nextAction })).toBeVisible();
    expect(staffRequest).toHaveBeenCalledWith(path, { method: "POST" });
  });

  it("retires an available unit after confirmation", async () => {
    const user = userEvent.setup();
    const { dialog, refresh } = renderModal({ product: unitItem });
    const [retire] = await within(dialog).findAllByRole("button", { name: "Retire unit" });
    await user.click(retire);
    const confirm = await screen.findByRole("alertdialog", { name: "Retire 9-0001?" });
    const button = within(confirm).getByRole("button", { name: "Retire unit" });
    expect(button.closest("[inert]")).toBeNull();
    await user.click(button);
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(staffRequest).toHaveBeenCalledWith("/admin/assets/1/retire", { method: "POST" });
  });

  it("shows Show count only for exact count and keeps its value while hidden", () => {
    const { dialog, saved } = renderModal();
    const view = within(dialog);
    expect(view.queryByRole("checkbox", { name: /Show count/ })).not.toBeInTheDocument();
    pick("Exact count");
    fireEvent.click(view.getByRole("checkbox", { name: /Show count/ }));
    expect(view.getByRole("checkbox", { name: /Show count/ })).toBeChecked();
    pick("Hidden");
    expect(view.queryByRole("checkbox", { name: /Show count/ })).not.toBeInTheDocument();
    fireEvent.click(view.getByRole("button", { name: "Save details" }));
    expect(saved[0]).toMatchObject({ public_availability_mode: "hidden", show_public_count: true });
  });

  it("files Self checkout under Lending, not the public page", () => {
    const { dialog, saved } = renderModal();
    const lending = within(dialog).getByRole("heading", { name: "Lending" }).closest("div.rounded-lg") as HTMLElement;
    const publicPage = within(dialog).getByRole("heading", { name: "Public page" }).closest("div.rounded-lg") as HTMLElement;
    expect(within(publicPage).queryByRole("checkbox", { name: "Self checkout" })).not.toBeInTheDocument();
    fireEvent.click(within(lending).getByRole("checkbox", { name: "Self checkout" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save details" }));
    expect(saved[0]).toMatchObject({ public_self_checkout_enabled: true });
  });
});

it("refreshes stale adjustment counts and clears the rejected adjustment", async () => {
  const request = staffRequest.getMockImplementation()!;
  staffRequest.mockImplementation(async (path, options) => {
    if (path.endsWith("/adjust-quantity")) {
      throw new StructuredApiError(409, { code: "stale_count", detail: "Stock changed." });
    }
    return request(path, options);
  });
  const { dialog, refresh } = renderModal();
  const view = within(dialog);
  fireEvent.change(view.getByRole("spinbutton", { name: "Change available" }), { target: { value: "2" } });
  fireEvent.change(view.getByRole("textbox", { name: "Adjustment reason" }), { target: { value: "Delivery" } });
  fireEvent.click(view.getByRole("button", { name: "Apply adjustment" }));
  await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
  expect(view.getByRole("button", { name: "Apply adjustment" })).toBeDisabled();
  expect(writes()).toHaveLength(1);
});
