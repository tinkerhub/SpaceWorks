import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";

import { CountSection } from "./StocktakeCountSection";
import type { Makerspace } from "./shared";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

// Keep the actual queries, controls, count component and scanner (typed-code path).
vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

it("locks the container scope and submits only an eligible unit and an explicit 0 or 1", async () => {
  const user = userEvent.setup();
  const original = staffRequest.getMockImplementation()!;
  staffRequest.mockImplementation(async (path: string, options?: RequestInit) => {
    if (path === "/admin/stocktakes/9") return { id: 9, status: "counting", container: 4, lines: [] };
    if (path.includes("/containers")) return { results: [{ id: 4, label: "Shelf A" }, { id: 5, label: "Shelf B" }] };
    if (path.includes("/assets?")) return { results: [
      { ...asset, box: 4 },
      { ...asset, id: 32, asset_tag: "OTHER", box: 5 },
      { ...asset, id: 33, asset_tag: "BUSY", box: 4, status: "issued" },
    ] };
    return original(path, options);
  });
  await renderCount();
  expect(await screen.findByRole("combobox", { name: "Line container" })).toBeDisabled();
  await user.click(screen.getByRole("radio", { name: "Asset" }));
  await user.click(screen.getByRole("combobox", { name: "Product for asset" }));
  await user.click(await screen.findByRole("option", { name: "Unit meter" }));
  const picker = screen.getByRole("combobox", { name: "Asset" });
  await waitFor(() => expect(picker).toBeEnabled());
  await user.click(picker);
  expect(screen.queryByRole("option", { name: /OTHER|BUSY/ })).toBeNull();
  await user.click(await screen.findByRole("option", { name: "UNIT-31 (available)" }));
  const count = screen.getByRole("spinbutton", { name: "Counted" });
  const record = screen.getByRole("button", { name: "Record count" });
  await user.clear(count);
  expect(record).toBeDisabled();
  await user.type(count, "2");
  expect(record).toBeDisabled();
  await user.clear(count);
  await user.type(count, "1");
  await user.click(record);
  await waitFor(() => expect(countSubmissions()).toEqual([
    { asset_id: 31, container_id: 4, counted_quantity: 1, condition: "available", notes: "" },
  ]));
  expect(screen.getByRole("combobox", { name: "Line container" })).toHaveTextContent("Shelf A");
});

const makerspace = { id: 7, name: "Lab", public_code: "lab", slug: "lab" } as Makerspace;
const quantity = { id: 11, name: "Quantity meter", tracking_mode: "quantity" };
const individual = { id: 12, name: "Unit meter", tracking_mode: "individual" };
const asset = { id: 31, asset_tag: "UNIT-31", serial_number: "", status: "available" };

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (path: string, init?: RequestInit) => {
    if (path === "/admin/stocktakes/9/resolve-scan") {
      const { payload } = JSON.parse(String(init?.body));
      const product = payload === "unit-product-qr" ? individual : quantity;
      return { type: "product", product_id: product.id, name: product.name };
    }
    if (path === "/admin/stocktakes/9/count-lines") return { id: 1 };
    if (path === "/admin/stocktakes/9") return { id: 9, status: "counting", lines: [] };
    if (path === "/admin/makerspace/7/inventory?page_size=1000") return { results: [quantity, individual] };
    if (path === "/admin/makerspace/7/containers?page_size=1000") return { results: [] };
    if (path === "/admin/inventory/12/assets?page_size=1000") return { results: [asset] };
    if (path === "/admin/inventory/11/assets?page_size=1000") return { results: [] };
    if (path === "/admin/inventory/12") return individual;
    if (path === "/admin/inventory/11") return quantity;
    throw new Error(`Unexpected API request: ${path}`);
  });
});

async function renderCount() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })}>
      <CountSection makerspace={makerspace} stocktakeId={9} />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(screen.getByRole("combobox", { name: "Product" })).toBeEnabled());
}

async function selectOption(label: string, option: string) {
  const control = screen.getByRole("combobox", { name: label });
  await waitFor(() => expect(control).toBeEnabled());
  fireEvent.click(control);
  fireEvent.click(await screen.findByRole("option", { name: option }));
}

async function scanProduct(code: string) {
  fireEvent.click(screen.getByRole("button", { name: "Scan QR" }));
  const scanner = await screen.findByRole("dialog", { name: "QR scanner" });
  fireEvent.change(await within(scanner).findByLabelText("Type the code"), { target: { value: code } });
  fireEvent.click(within(scanner).getByRole("button", { name: "Use code" }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "QR scanner" })).not.toBeInTheDocument());
}

function countSubmissions() {
  return staffRequest.mock.calls
    .filter(([path]) => path === "/admin/stocktakes/9/count-lines")
    .map(([, init]) => JSON.parse(init.body));
}

describe("CountSection full-audit B unit counting", () => {
  it.each([false, true])("records an exact scanned asset beyond the product and asset pages (legacy: %s)", async (legacy) => {
    const original = staffRequest.getMockImplementation()!;
    staffRequest.mockImplementation(async (path: string, options?: RequestInit) => {
      if (path === "/admin/stocktakes/9") return { id: 9, status: "counting", container: 4, lines: [] };
      if (path.endsWith("/resolve-scan")) return { type: "asset", asset_id: 1001, product_id: 1002,
        asset_tag: "UNIT-1001", product: "Far shelf tool", status: "available", ...(legacy ? {} : { container_id: 4 }) };
      if (path.startsWith("/admin/inventory/1002/assets?")) return { results: [], next: "?page=2" };
      return original(path, options);
    });
    await renderCount();
    await scanProduct("far-unit");
    expect(screen.getByRole("combobox", { name: "Product for asset" })).toHaveTextContent("Far shelf tool");
    expect(screen.getByRole("combobox", { name: "Asset" })).toHaveTextContent("UNIT-1001");
    fireEvent.change(screen.getByLabelText("Counted"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "Record count" }));
    await waitFor(() => expect(countSubmissions()).toEqual([
      { asset_id: 1001, container_id: 4, counted_quantity: 1, condition: "available", notes: "" },
    ]));
  });

  it("keeps an exact scanned quantity item and container outside the picker pages", async () => {
    const original = staffRequest.getMockImplementation()!;
    staffRequest.mockImplementation(async (path: string, options?: RequestInit) => {
      if (!path.endsWith("/resolve-scan")) return original(path, options);
      const { payload } = JSON.parse(String(options?.body));
      return payload === "box" ? { type: "box", container_id: 1004, label: "Far shelf" }
        : { type: "product", product_id: 1005, name: "Far meter", tracking_mode: "quantity", container_id: 1004 };
    });
    await renderCount();
    await scanProduct("box");
    await scanProduct("meter");
    expect(screen.getByRole("combobox", { name: "Line container" })).toHaveTextContent("Far shelf");
    expect(screen.getByRole("combobox", { name: "Product" })).toHaveTextContent("Far meter");
    fireEvent.click(screen.getByRole("button", { name: "Record count" }));
    await waitFor(() => expect(countSubmissions()).toEqual([
      { product_id: 1005, container_id: 1004, counted_quantity: 0, condition: "available", notes: "" },
    ]));
  });

  it("hides individual products from the Product dropdown", async () => {
    await renderCount();

    fireEvent.click(screen.getByRole("combobox", { name: "Product" }));

    expect(screen.getByRole("option", { name: "Quantity meter" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "Unit meter" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("option", { name: "Quantity meter" }));
    expect(screen.getByRole("button", { name: "Record count" })).toBeEnabled();
  });

  it("offers individual products in Asset mode and submits the selected physical unit", async () => {
    await renderCount();
    fireEvent.click(screen.getByRole("radio", { name: "Asset" }));
    await selectOption("Product for asset", "Unit meter");
    expect(screen.getByRole("button", { name: "Record count" })).toBeDisabled();
    await selectOption("Asset", "UNIT-31 (available)");
    fireEvent.change(screen.getByLabelText("Counted"), { target: { value: "1" } });

    fireEvent.click(screen.getByRole("button", { name: "Record count" }));

    await waitFor(() => expect(countSubmissions()).toEqual([
      { asset_id: 31, counted_quantity: 1, condition: "available", notes: "" },
    ]));
  });

  it("routes an individual product QR to Asset mode with guidance and blocks aggregate submission", async () => {
    await renderCount();
    await selectOption("Product", "Quantity meter");

    await scanProduct("unit-product-qr");

    expect(screen.getByRole("radio", { name: "Asset" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("combobox", { name: "Product for asset" })).toHaveTextContent("Unit meter");
    expect(screen.getByRole("status")).toHaveTextContent(/scan or select.*asset/i);
    expect(screen.getByRole("button", { name: "Record count" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Record count" }));
    expect(countSubmissions()).toEqual([]);

    await selectOption("Asset", "UNIT-31 (available)");
    fireEvent.change(screen.getByLabelText("Counted"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "Record count" }));
    await waitFor(() => expect(countSubmissions()).toEqual([
      { asset_id: 31, counted_quantity: 1, condition: "available", notes: "" },
    ]));
  });

  it("keeps a quantity product QR countable after switching from Asset mode", async () => {
    await renderCount();
    fireEvent.click(screen.getByRole("radio", { name: "Asset" }));
    await selectOption("Product for asset", "Unit meter");
    await selectOption("Asset", "UNIT-31 (available)");

    await scanProduct("quantity-product-qr");

    expect(screen.getByRole("radio", { name: "Product" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("combobox", { name: "Product" })).toHaveTextContent("Quantity meter");
    expect(screen.queryByRole("combobox", { name: "Asset" })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Counted"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Record count" }));

    await waitFor(() => expect(countSubmissions()).toEqual([
      { product_id: 11, counted_quantity: 3, condition: "available", notes: "" },
    ]));
  });

  it("clears incompatible product and asset selections when toggling count mode", async () => {
    await renderCount();
    await selectOption("Product", "Quantity meter");

    fireEvent.click(screen.getByRole("radio", { name: "Asset" }));

    expect(screen.getByRole("combobox", { name: "Product for asset" })).toHaveTextContent("Select product");
    expect(screen.getByRole("combobox", { name: "Asset" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Record count" })).toBeDisabled();
    await selectOption("Product for asset", "Unit meter");
    await selectOption("Asset", "UNIT-31 (available)");
    expect(screen.getByRole("button", { name: "Record count" })).toBeEnabled();

    fireEvent.click(screen.getByRole("radio", { name: "Product" }));

    expect(screen.getByRole("combobox", { name: "Product" })).toHaveTextContent("Select product");
    expect(screen.getByRole("button", { name: "Record count" })).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: "Asset" }));
    expect(screen.getByRole("combobox", { name: "Product for asset" })).toHaveTextContent("Select product");
    expect(screen.getByRole("combobox", { name: "Asset" })).toHaveTextContent("Select asset");
    expect(screen.getByRole("button", { name: "Record count" })).toBeDisabled();
    expect(countSubmissions()).toEqual([]);
  });
});
