import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});
// The photo uploader has its own suite; it only has to be placed here.
vi.mock("../ImageUploader", () => ({ ImageUploader: () => null }));

import { ToastProvider } from "../../../components/ui";
import { queryClient as appQueryClient } from "../../../lib/queryClient";
import { DashboardPanel } from "./DashboardPanel";
import { Inventory } from "./Inventory";
import type { AdminProduct } from "./inventoryForm";
import { NeedsFixShelf } from "./NeedsFixShelf";
import type { Makerspace } from "./shared";

// The user report: "after changing to broken / archive ... can't see the change in
// available". Every screen showing the number is mounted at once over a fake server, with
// the app's real 30s staleTime, so only cache invalidation can make them catch up.
const space: Makerspace = {
  id: 7, name: "Forge", public_code: "forge", slug: "forge", telegram_group_chat_id: "",
  frontend_domain: null, hidden_from_central_directory: false,
  enabled_modules: ["public_inventory", "request_workflow", "staff_admin", "scanner", "qr_management"],
};

function product(id: number, name: string, total: number, available: number): AdminProduct {
  return {
    id, name, item_code: "", category: null, total_quantity: total, available_quantity: available, issued_quantity: 0,
    damaged_quantity: total - available, lost_quantity: 0, description: "", tracking_mode: "quantity", is_public: true,
    public_self_checkout_enabled: false, is_archived: false, image_url: null, reserved_quantity: 0, needs_fix_quantity: 0,
    storage_location: "", show_public_count: false, public_availability_mode: "status_only",
  } as AdminProduct;
}

let server: AdminProduct[];
const writes: string[] = [];

function respond(path: string, init?: RequestInit) {
  const method = init?.method ?? "GET";
  const url = new URL(path, "http://staff.test");
  const body = init?.body ? JSON.parse(String(init.body)) : {};
  const find = (id: string) => server.find((row) => row.id === Number(id))!;
  if (method === "GET") {
    if (url.pathname === `/admin/makerspace/${space.id}/inventory`) {
      const archived = url.searchParams.get("archived") === "true";
      const low = url.searchParams.get("low_stock") === "true";
      return { results: server.filter((row) => row.is_archived === archived && (!low || row.available_quantity * 5 <= row.total_quantity)).map((row) => ({ ...row })) };
    }
    const detail = url.pathname.match(/^\/admin\/inventory\/(\d+)$/);
    if (detail) return { ...find(detail[1]) };
    if (url.pathname === "/admin/inventory/needs-fix") {
      return { results: server.filter((row) => row.needs_fix_quantity > 0).map(({ id, name, tracking_mode, needs_fix_quantity, available_quantity, total_quantity }) => ({ id, name, tracking_mode, needs_fix_quantity, available_quantity, total_quantity })) };
    }
    if (url.pathname === `/admin/makerspace/${space.id}/dashboard`) {
      return { scope_mode: "full", low_stock: server.filter((row) => !row.is_archived && row.available_quantity === 0).length };
    }
    if (url.pathname === `/admin/makerspace/${space.id}/categories`) return [];
  }
  writes.push(`${method} ${url.pathname}`);
  const action = url.pathname.match(/^\/admin\/inventory\/(\d+)(?:\/([a-z-]+))?$/);
  if (action && method === "PATCH" && !action[2]) return Object.assign(find(action[1]), body);
  if (action && method === "POST" && action[2] === "adjust-quantity") {
    const row = find(action[1]);
    row.available_quantity += body.delta_available ?? 0;
    row.damaged_quantity += body.delta_damaged ?? 0;
    row.lost_quantity += body.delta_lost ?? 0;
    row.total_quantity += (body.delta_available ?? 0) + (body.delta_damaged ?? 0) + (body.delta_lost ?? 0);
    return { ...row };
  }
  if (action && method === "POST" && action[2] === "needs-fix" && body.action === "shelve") {
    const row = find(action[1]);
    row.available_quantity -= body.quantity;
    row.needs_fix_quantity += body.quantity;
    return { ...row };
  }
  throw new Error(`Unexpected staff request: ${method} ${path}`);
}

function renderConsole() {
  const client = new QueryClient({ defaultOptions: {
    queries: { staleTime: appQueryClient.getDefaultOptions().queries?.staleTime, retry: false, refetchOnWindowFocus: false },
    mutations: { retry: false },
  } });
  expect(client.getDefaultOptions().queries?.staleTime).toBe(30_000);
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <section aria-label="Inventory screen"><Inventory makerspace={space} canEditInventory /></section>
        <section aria-label="Dashboard screen"><DashboardPanel makerspace={space} canManageMakerspace /></section>
        <section aria-label="Fix shelf screen"><NeedsFixShelf makerspace={space} /></section>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

const region = (name: string) => screen.getByRole("region", { name, hidden: true });
const outOfStock = () => within(region("Dashboard screen")).getByText("Out of stock").nextElementSibling?.textContent;
async function row(name: string) {
  const cell = await within(region("Inventory screen")).findByRole("button", { name, hidden: true });
  return cell.closest("tr") as HTMLElement;
}
// Read the cell under the "Available" header from the row as rendered now.
function available(name: string) {
  const cell = within(region("Inventory screen")).getByRole("button", { name, hidden: true });
  const tr = cell.closest("tr") as HTMLElement;
  const headers = Array.from(tr.closest("table")!.querySelectorAll("thead th"));
  const index = headers.findIndex((th) => th.textContent?.trim().startsWith("Available"));
  return tr.querySelectorAll("td")[index]?.textContent ?? "";
}
// Table rows only: the item modal renders inside the panel and carries the name too.
const listed = (name: string) => Array.from(region("Inventory screen").querySelectorAll("tbody tr")).some((tr) => tr.textContent?.includes(name));
const metric = (dialog: HTMLElement, label: string) => within(dialog).getByText(label, { selector: "p" }).nextElementSibling?.textContent;
function openRowMenu(tr: HTMLElement, name: string) {
  fireEvent.keyDown(within(tr).getByRole("button", { name: `More actions for ${name}` }), { key: "Enter" });
  return screen.getByRole("menu");
}

beforeEach(() => {
  server = [product(3, "Soldering iron", 2, 2), product(5, "Bench drill", 1, 0)];
  writes.length = 0;
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (path: string, init?: RequestInit) => respond(path, init));
});

describe("stock changes refresh every screen that shows the numbers", () => {
  it("marking units broken in the item modal updates the modal, the row and the dashboard", async () => {
    renderConsole();
    const iron = await row("Soldering iron");
    await waitFor(() => expect(outOfStock()).toBe("1"));
    expect(available("Soldering iron")).toMatch(/^2/);

    fireEvent.click(within(iron).getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Change available"), { target: { value: "-2" } });
    fireEvent.change(within(dialog).getByLabelText("Change damaged"), { target: { value: "2" } });
    fireEvent.change(within(dialog).getByLabelText("Adjustment reason"), { target: { value: "Both tips cracked" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Apply adjustment" }));

    await waitFor(() => expect(metric(dialog, "Available")).toBe("0"));
    expect(metric(dialog, "Damaged")).toBe("2");
    await waitFor(() => expect(available("Soldering iron")).toMatch(/^0/));
    await waitFor(() => expect(outOfStock()).toBe("2"));
    expect(writes).toEqual(["POST /admin/inventory/3/adjust-quantity"]);
  });

  it("moving units to the fix shelf updates the row, the shelf and the dashboard", async () => {
    renderConsole();
    const iron = await row("Soldering iron");
    await waitFor(() => expect(outOfStock()).toBe("1"));
    expect(within(region("Fix shelf screen")).queryByText("Soldering iron")).not.toBeInTheDocument();

    fireEvent.click(within(openRowMenu(iron, "Soldering iron")).getByRole("menuitem", { name: "Move to fix shelf" }));
    const dialog = await screen.findByRole("dialog", { name: "Move to fix shelf" });
    fireEvent.change(within(dialog).getByLabelText("Quantity"), { target: { value: "2" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Move to fix shelf" }));

    await waitFor(() => expect(available("Soldering iron")).toMatch(/^0/));
    expect(await within(region("Fix shelf screen")).findByText("Soldering iron")).toBeInTheDocument();
    await waitFor(() => expect(outOfStock()).toBe("2"));
  });

  it("archiving takes the item out of the active list and the out-of-stock count", async () => {
    renderConsole();
    const drill = await row("Bench drill");
    await waitFor(() => expect(outOfStock()).toBe("1"));

    fireEvent.click(within(openRowMenu(drill, "Bench drill")).getByRole("menuitem", { name: "Archive…" }));
    const confirm = await screen.findByRole("alertdialog", { name: "Archive Bench drill?" });
    fireEvent.click(within(confirm).getByRole("button", { name: "Archive" }));

    await waitFor(() => expect(listed("Bench drill")).toBe(false));
    await waitFor(() => expect(outOfStock()).toBe("0"));
    expect(writes).toEqual(["PATCH /admin/inventory/5"]);
  });

  it("keeps the open item live after its row leaves the filtered list", async () => {
    server = [product(3, "Soldering iron", 5, 1)];
    renderConsole();
    fireEvent.click(within(region("Inventory screen")).getByRole("button", { name: "Low stock" }));
    const iron = await row("Soldering iron");
    fireEvent.click(within(iron).getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("radio", { name: "Set available" }));
    fireEvent.change(within(dialog).getByLabelText("Available count"), { target: { value: "5" } });
    fireEvent.change(within(dialog).getByLabelText("Adjustment reason"), { target: { value: "Repaired" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Apply adjustment" }));

    // No longer low stock, so the row is gone from the list, but the modal still follows the item.
    await waitFor(() => expect(listed("Soldering iron")).toBe(false));
    await waitFor(() => expect(metric(dialog, "Available")).toBe("5"));
    expect(server[0].available_quantity).toBe(5);
  });
});
