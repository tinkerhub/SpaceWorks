import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

import { TrackingModeChip, TrackingModeSection } from "./InventoryTrackingMode";
import { AssetUnitsSection } from "./InventoryAssets";
import type { AdminProduct, InventoryAssetRow } from "./inventoryForm";

const product = { id: 9, name: "Meter", tracking_mode: "quantity", total_quantity: 4 } as AdminProduct;

function wrap(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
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
    wrap(<TrackingModeSection product={product} canEdit assetUnitsEnabled onConverted={onConverted} />);

    expect(screen.getByRole("heading", { name: "Tracking mode" })).toBeInTheDocument();
    expect(screen.getByText("Tracked by quantity.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Convert to individual units" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("QR Tools");
    expect(dialog).toHaveTextContent("reserved or issued");
    fireEvent.click(within(dialog).getByRole("button", { name: "Convert to individual units" }));

    await waitFor(() => expect(onConverted).toHaveBeenCalledTimes(1));
    expect(staffRequest).toHaveBeenCalledWith("/admin/inventory/9/convert-to-units", { method: "POST" });
  });

  it("keeps the dialog open with the server's refusal", async () => {
    staffRequest.mockRejectedValue(new Error("2 unit(s) of Meter are on open requests or loans. Convert after they are returned."));
    const onConverted = vi.fn();
    wrap(<TrackingModeSection product={{ ...product, tracking_mode: "individual" }} canEdit assetUnitsEnabled onConverted={onConverted} />);

    fireEvent.click(screen.getByRole("button", { name: "Convert to quantity tracking" }));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Convert to quantity tracking" }));

    expect(await within(dialog).findByText(/Convert after they are returned/)).toBeInTheDocument();
    expect(staffRequest).toHaveBeenCalledWith("/admin/inventory/9/convert-to-quantity", { method: "POST" });
    expect(onConverted).not.toHaveBeenCalled();
  });

  it("offers no conversion without the module or edit access", () => {
    const view = wrap(<TrackingModeSection product={product} canEdit assetUnitsEnabled={false} onConverted={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /Convert/ })).not.toBeInTheDocument();
    expect(screen.getByText(/needs the Asset units module/)).toBeInTheDocument();
    view.unmount();

    wrap(<TrackingModeSection product={product} canEdit={false} assetUnitsEnabled onConverted={vi.fn()} />);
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
    wrap(<AssetUnitsSection assetUnitsEnabled refreshInventory={refreshInventory} {...props} />);

    const buttons = await screen.findAllByRole("button", { name: "Retire unit" });
    expect(buttons).toHaveLength(1);
    fireEvent.click(buttons[0]);
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("total drops by one");
    fireEvent.click(within(dialog).getByRole("button", { name: "Retire unit" }));

    await waitFor(() => expect(refreshInventory).toHaveBeenCalled());
    expect(staffRequest).toHaveBeenCalledWith("/admin/assets/1/retire", { method: "POST" });
  });

  it("explains the module instead of fetching units when asset_units is off", () => {
    wrap(<AssetUnitsSection assetUnitsEnabled={false} refreshInventory={vi.fn()} {...props} />);
    expect(screen.getByText(/need the Asset units module/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retire unit" })).not.toBeInTheDocument();
    expect(staffRequest).not.toHaveBeenCalled();
  });
});
