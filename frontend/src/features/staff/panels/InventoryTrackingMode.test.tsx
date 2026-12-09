import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { deferred } from "../../../test/uiRegressionHarness";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

import { TrackingModeChip, TrackingModeSection } from "./InventoryTrackingMode";
import { Inventory } from "./Inventory";
import type { Makerspace } from "./shared";
import { AssetUnitsSection } from "./InventoryAssets";
import type { AdminProduct, InventoryAssetRow } from "./inventoryForm";

const product = { id: 9, name: "Meter", tracking_mode: "quantity", total_quantity: 4 } as AdminProduct;

function wrap(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return { ...render(<QueryClientProvider client={client}>{node}</QueryClientProvider>), client };
}

function unit(id: number, status: string): InventoryAssetRow {
  return { id, asset_tag: `9-000${id}`, serial_number: "", status, box: null, box_label: null, qr_code_id: null, qr_payload: null, notes: "", public_self_checkout_enabled: false };
}

beforeEach(() => {
  staffRequest.mockReset();
});

describe("Tracking mode control", () => {
  it("converts after confirmation and refreshes inventory", async () => {
    staffRequest.mockResolvedValue({ ...product, tracking_mode: "individual" });
    const onConverted = vi.fn();
    const { client } = wrap(<TrackingModeSection product={product} makerspaceId={7} canEdit assetUnitsEnabled onConverted={onConverted} />);
    const auditKey = ["audit", "makerspace=7&page=1"];
    const otherAuditKey = ["audit", "makerspace=8&page=1"];
    client.setQueryData(auditKey, { results: [] });
    client.setQueryData(otherAuditKey, { results: [] });

    expect(screen.getByRole("heading", { name: "Tracking mode" })).toBeInTheDocument();
    expect(screen.getByText("Tracked by quantity.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Convert to individual units" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("QR Tools");
    expect(dialog).toHaveTextContent("reserved or issued");
    fireEvent.click(within(dialog).getByRole("button", { name: "Convert to individual units" }));

    await waitFor(() => expect(onConverted).toHaveBeenCalledTimes(1));
    expect(staffRequest).toHaveBeenCalledWith("/admin/inventory/9/convert-to-units", { method: "POST" });
    expect(client.getQueryState(auditKey)?.isInvalidated).toBe(true);
    expect(client.getQueryState(otherAuditKey)?.isInvalidated).toBe(false);
  });

  it("keeps the dialog open with the server's refusal", async () => {
    staffRequest.mockRejectedValue(new Error("2 unit(s) of Meter are on open requests or loans. Convert after they are returned."));
    const onConverted = vi.fn();
    wrap(<TrackingModeSection product={{ ...product, tracking_mode: "individual" }} makerspaceId={7} canEdit assetUnitsEnabled onConverted={onConverted} />);

    fireEvent.click(screen.getByRole("button", { name: "Convert to quantity tracking" }));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Convert to quantity tracking" }));

    expect(await within(dialog).findByText(/Convert after they are returned/)).toBeInTheDocument();
    expect(staffRequest).toHaveBeenCalledWith("/admin/inventory/9/convert-to-quantity", { method: "POST" });
    expect(onConverted).not.toHaveBeenCalled();
  });

  it("offers no conversion without the module or edit access", () => {
    const view = wrap(<TrackingModeSection product={product} makerspaceId={7} canEdit assetUnitsEnabled={false} onConverted={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /Convert/ })).not.toBeInTheDocument();
    expect(screen.getByText(/needs the Asset units module/)).toBeInTheDocument();
    view.unmount();

    wrap(<TrackingModeSection product={product} makerspaceId={7} canEdit={false} assetUnitsEnabled onConverted={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /Convert/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/Asset units module/)).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Tracking mode" })).not.toBeInTheDocument();
  });

  it("shows the current mode as a read-only chip", () => {
    const view = wrap(<TrackingModeChip product={product} />);
    expect(screen.getByText("Quantity")).toBeInTheDocument();
    view.unmount();
    wrap(<TrackingModeChip product={{ ...product, tracking_mode: "individual" }} />);
    expect(screen.getByText("Individual units")).toBeInTheDocument();
  });
});

describe("Unit list retire action", () => {
  const props = { productId: 9, makerspaceId: 7, canEdit: true, containersEnabled: false };

  it("retires a unit after confirmation and offers nothing for issued units", async () => {
    staffRequest.mockImplementation((path: string) => path.endsWith("/assets")
      ? Promise.resolve({ results: [unit(1, "available"), unit(2, "issued")] })
      : Promise.resolve({}));
    const refreshInventory = vi.fn();
    const { client } = wrap(<AssetUnitsSection assetUnitsEnabled refreshInventory={refreshInventory} {...props} />);
    const auditKey = ["audit", "makerspace=7&page=1"];
    client.setQueryData(auditKey, { results: [] });

    const buttons = await screen.findAllByRole("button", { name: "Retire unit" });
    expect(buttons).toHaveLength(1);
    fireEvent.click(buttons[0]);
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("total drops by one");
    fireEvent.click(within(dialog).getByRole("button", { name: "Retire unit" }));

    await waitFor(() => expect(refreshInventory).toHaveBeenCalled());
    expect(staffRequest).toHaveBeenCalledWith("/admin/assets/1/retire", { method: "POST" });
    expect(client.getQueryState(auditKey)?.isInvalidated).toBe(true);
  });

  it("explains the module instead of fetching units when asset_units is off", () => {
    wrap(<AssetUnitsSection assetUnitsEnabled={false} refreshInventory={vi.fn()} {...props} />);
    expect(screen.getByText(/need the Asset units module/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retire unit" })).not.toBeInTheDocument();
    expect(staffRequest).not.toHaveBeenCalled();
  });
});

it("opens the inventory editor and retires the unit through the nested confirmation", async () => {
  const user = userEvent.setup();
  let retired = false;
  const stocked = {
    ...product, tracking_mode: "individual", available_quantity: 1, total_quantity: 1, is_archived: false,
    description: "", storage_location: "", item_code: "METER", public_availability_mode: "status_only",
    reserved_quantity: 0, needs_fix_quantity: 0, issued_quantity: 0, lost_quantity: 0, damaged_quantity: 0,
  };
  const maker = { id: 7, name: "Forge", public_code: "FORGE", slug: "forge", enabled_modules: ["asset_units"] } as Makerspace;
  staffRequest.mockImplementation(async (path: string, init?: RequestInit) => {
    if (path === "/admin/assets/1/retire" && init?.method === "POST") { retired = true; return unit(1, "retired"); }
    if (path.endsWith("/assets")) return { results: [unit(1, retired ? "retired" : "available")] };
    if (path.includes("/inventory?")) return { results: [stocked] };
    if (path === "/admin/inventory/9") return stocked;
    return { results: [] };
  });
  wrap(<Inventory makerspace={maker} canEditInventory />);
  await user.click(await screen.findByRole("button", { name: "Edit" }));
  const editor = await screen.findByRole("dialog");
  await user.click(await within(editor).findByRole("button", { name: "Retire unit" }));
  const confirm = screen.getByRole("alertdialog");
  const button = within(confirm).getByRole("button", { name: "Retire unit" });
  expect(editor.closest("[inert]")).not.toBeNull();
  expect(button.closest("[inert]")).toBeNull();
  await user.click(button);
  expect(staffRequest).toHaveBeenCalledWith("/admin/assets/1/retire", { method: "POST" });
  await waitFor(() => expect(within(editor).queryByRole("button", { name: "Retire unit" })).toBeNull());
});

it.each([
  ["quantity", "individual", "Convert to individual units", "Convert to quantity tracking", "convert-to-units"],
  ["individual", "quantity", "Convert to quantity tracking", "Convert to individual units", "convert-to-quantity"],
])("converts %s tracking through the inventory editor", async (before, after, action, nextAction, endpoint) => {
  const user = userEvent.setup();
  const maker = { id: 7, name: "Forge", public_code: "FORGE", slug: "forge", enabled_modules: ["asset_units"] } as Makerspace;
  let live = { ...product, tracking_mode: before, available_quantity: 4, is_archived: false,
    description: "", storage_location: "", item_code: "METER", public_availability_mode: "status_only",
    reserved_quantity: 0, needs_fix_quantity: 0, issued_quantity: 0, lost_quantity: 0, damaged_quantity: 0 };
  const path = `/admin/inventory/9/${endpoint}`;
  const retiredAssets = deferred<{ results: InventoryAssetRow[] }>();
  staffRequest.mockImplementation(async (url: string, init?: RequestInit) => {
    if (url === path && init?.method === "POST") { live = { ...live, tracking_mode: after }; return live; }
    if (url === "/admin/inventory/9") return live;
    if (url.endsWith("/assets")) return live.tracking_mode === "quantity"
      ? retiredAssets.promise : { results: [unit(1, "available")] };
    if (url.includes("/inventory?")) return { results: [live] };
    return { results: [] };
  });
  wrap(<Inventory makerspace={maker} canEditInventory />);
  await user.click(await screen.findByRole("button", { name: "Edit" }));
  const editor = await screen.findByRole("dialog");
  if (before === "individual") expect(await within(editor).findByText("9-0001")).toBeVisible();
  await user.click(within(editor).getByRole("button", { name: action }));
  const confirm = within(screen.getByRole("alertdialog")).getByRole("button", { name: action });
  expect(confirm.closest("[inert]")).toBeNull();
  await user.click(confirm);
  expect(staffRequest).toHaveBeenCalledWith(path, { method: "POST" });
  expect(await within(editor).findByRole("button", { name: nextAction })).toBeVisible();
  if (after === "quantity") {
    await user.click(within(editor).getByRole("button", { name: "View unit history" }));
    expect(within(editor).queryByText("9-0001")).not.toBeInTheDocument();
    retiredAssets.resolve({ results: [unit(1, "retired")] });
    expect(await within(editor).findByText("Retired")).toBeVisible();
    expect(within(editor).getByText("9-0001")).toBeVisible();
    expect(within(editor).queryByRole("button", { name: "Retire unit" })).not.toBeInTheDocument();
  }
});
