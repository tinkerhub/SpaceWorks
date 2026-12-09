import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

import { Inventory } from "./Inventory";
import { ToastProvider } from "../../../components/ui";
import { Queues } from "./Queues";
import type { Makerspace } from "./shared";

const CORE = ["public_inventory", "request_workflow", "staff_admin", "scanner", "qr_management", "evidence_uploads"];

const product = {
  id: 3, name: "Soldering iron", category: null, total_quantity: 4, available_quantity: 2,
  issued_quantity: 2, damaged_quantity: 0, lost_quantity: 0, description: "", tracking_mode: "quantity",
  is_public: true, public_self_checkout_enabled: false, is_archived: false, image_url: null,
  reserved_quantity: 0, needs_fix_quantity: 0, storage_location: "Shelf B3", show_public_count: false,
  public_availability_mode: "status_only",
};

const loan = {
  id: 41, status: "issued", requester_name: "Ada", items: [], created_at: "2026-10-01T10:00:00Z",
  issued_quantity: 1, return_due_at: null,
};

function space(modules: string[]): Makerspace {
  return {
    id: 7, name: "Forge", public_code: "forge", slug: "forge", telegram_group_chat_id: "",
    frontend_domain: null, hidden_from_central_directory: false, enabled_modules: modules,
  };
}

// Secondary row actions sit behind the row's "More actions" menu.
function openRowMenu(row: HTMLElement) {
  fireEvent.keyDown(within(row).getByRole("button", { name: "More actions for Soldering iron" }), { key: "Enter" });
  return screen.getByRole("menu");
}

function wrap(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><ToastProvider>{node}</ToastProvider></QueryClientProvider>);
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation((path: string) => {
    if (path.includes("/inventory?")) return Promise.resolve({ results: [product] });
    if (path.includes("/active-loans")) return Promise.resolve({ count: 1, results: [loan] });
    return Promise.resolve({ count: 0, results: [] });
  });
});

describe("Inventory honours canEditInventory", () => {
  it("gives a view-only role a read-only panel", async () => {
    wrap(<Inventory makerspace={space(CORE)} canEditInventory={false} />);
    const row = (await screen.findByText("Soldering iron")).closest("tr") as HTMLElement;
    expect(within(row).getByRole("button", { name: "View" })).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    // No secondary action is allowed, so there is no menu to open at all.
    expect(within(row).queryByRole("button", { name: /more actions/i })).not.toBeInTheDocument();
    for (const name of ["Add item", "Enable QR", "Disable QR", "Export", "Export CSV", "Export XLSX"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }

    fireEvent.click(within(row).getByRole("button", { name: "View" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText("Name")).toBeDisabled();
    expect(within(dialog).queryByRole("button", { name: /^Save/ })).not.toBeInTheDocument();
    expect(within(dialog).queryByText("Adjust quantities")).not.toBeInTheDocument();
  });

  it("keeps every control for an inventory editor", async () => {
    wrap(<Inventory makerspace={space(CORE)} canEditInventory />);
    const row = (await screen.findByText("Soldering iron")).closest("tr") as HTMLElement;
    expect(within(row).getByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add item" })).toBeInTheDocument();
    // DS P2: both export formats sit behind the one outline "Export" menu.
    expect(screen.getByRole("button", { name: "Export" })).toHaveAttribute("aria-haspopup", "menu");
    // Last: an open menu hides the rest of the page from the accessibility tree.
    const menu = openRowMenu(row);
    for (const name of ["Move to fix shelf", "Archive…"]) {
      expect(within(menu).getByRole("menuitem", { name })).toBeInTheDocument();
    }
    expect(within(menu).queryByRole("menuitem", { name: "Add to To Buy" })).not.toBeInTheDocument();
  });

  it("shows To Buy only when procurement is on", async () => {
    const view = wrap(<Inventory makerspace={space(CORE)} canEditInventory canUseToBuy />);
    const row = (await screen.findByText("Soldering iron")).closest("tr") as HTMLElement;
    expect(within(openRowMenu(row)).queryByRole("menuitem", { name: "Add to To Buy" })).not.toBeInTheDocument();
    view.unmount();

    wrap(<Inventory makerspace={space([...CORE, "procurement"])} canEditInventory canUseToBuy />);
    const enabledRow = (await screen.findByText("Soldering iron")).closest("tr") as HTMLElement;
    expect(within(openRowMenu(enabledRow)).getByRole("menuitem", { name: "Add to To Buy" })).toBeInTheDocument();
  });

  it("hides the hardware shortcut for printing-only buyers and unit tracking when the module is off", async () => {
    const user = userEvent.setup();
    const view = wrap(<Inventory makerspace={space([...CORE, "procurement"])} canUseToBuy />);
    const row = (await screen.findByText("Soldering iron")).closest("tr")!;
    expect(within(row).queryByRole("button", { name: /More actions/ })).toBeNull();
    view.unmount();

    wrap(<Inventory makerspace={space(CORE)} canEditInventory />);
    await user.click(screen.getByRole("button", { name: "Add item" }));
    await user.click(screen.getByRole("combobox", { name: "Tracking mode" }));
    expect(screen.getByRole("option", { name: "Quantity" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "Individual" })).toBeNull();
  });

  it("shows rejected eligibility rows and reports browser storage failures", async () => {
    const user = userEvent.setup();
    const original = staffRequest.getMockImplementation()!;
    staffRequest.mockImplementation((path: string, options?: RequestInit) =>
      options?.method === "PATCH" ? Promise.reject(new Error("Item was archived.")) : original(path, options));
    wrap(<Inventory makerspace={space(CORE)} canEditInventory />);
    const storage = vi.spyOn(Storage.prototype, "setItem").mockImplementationOnce(() => { throw new Error("Quota exceeded"); });
    await user.click(screen.getByRole("button", { name: "Save default search" }));
    expect(await screen.findByText("Couldn't save the default search. Browser storage is unavailable.")).toBeVisible();
    storage.mockRestore();
    await user.click(await screen.findByRole("checkbox", { name: "Select row 3" }));
    await user.click(screen.getByRole("button", { name: "Enable self-checkout eligibility" }));
    const confirm = await screen.findByRole("alertdialog");
    await user.click(within(confirm).getByRole("button", { name: "Enable" }));
    expect(await screen.findByText(/Soldering iron: Item was archived/)).toBeVisible();
  });

  it("retires a unit from the choose-an-asset-to-fix dialog", async () => {
    const user = userEvent.setup();
    staffRequest.mockImplementation(async (path: string) => {
      if (path.includes("/inventory?")) return { results: [{ ...product, tracking_mode: "individual" }] };
      if (path === "/admin/inventory/3/assets") return { results: [{ id: 321, asset_tag: "IRON-321", status: "available" }] };
      return { results: [] };
    });
    wrap(<Inventory makerspace={space([...CORE, "asset_units"])} canEditInventory />);
    const row = (await screen.findByText("Soldering iron")).closest("tr")!;
    await user.click(within(openRowMenu(row)).getByRole("menuitem", { name: "Move to fix shelf" }));
    const picker = within(await screen.findByRole("dialog", { name: "Choose an asset to fix" }));
    await user.click(await picker.findByRole("button", { name: "Retire unit" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Retire IRON-321?" })).getByRole("button", { name: "Retire unit" });
    expect(confirm.closest("[inert]")).toBeNull();
    await user.click(confirm);
    expect(await screen.findByText("IRON-321 retired")).toBeVisible();
    expect(staffRequest).toHaveBeenCalledWith("/admin/assets/321/retire", { method: "POST" });
  });

  it("opens the archive confirmation from the row menu and returns focus to the menu button", async () => {
    wrap(<Inventory makerspace={space(CORE)} canEditInventory />);
    const row = (await screen.findByText("Soldering iron")).closest("tr") as HTMLElement;
    fireEvent.click(within(openRowMenu(row)).getByRole("menuitem", { name: "Archive…" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Archive Soldering iron?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(within(row).getByRole("button", { name: "More actions for Soldering iron" })).toHaveFocus();
  });
});

describe("request queues on the handover surface", () => {
  it("gives a handover role Active loans with Return and no Set due", async () => {
    wrap(<Queues makerspace={space(CORE)} guestOnly canIssueRequest canReturnRequest canReviewRequests={false} />);
    expect(await screen.findByRole("heading", { name: "Active loans" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Return" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Set due" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Pending review" })).not.toBeInTheDocument();
  });

  it("gives a return-only role Active loans to take back, without lists it cannot load", async () => {
    wrap(<Queues makerspace={space(CORE)} guestOnly canReturnRequest canReviewRequests={false} />);
    expect(await screen.findByRole("heading", { name: "Active loans" })).toBeInTheDocument();
    // The subtitle promises only what this role can do: no handover.
    expect(screen.getByText("Take hardware back from active loans.")).toBeInTheDocument();
    expect(screen.queryByText(/Hand over accepted requests/)).not.toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Return" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Ready for handover" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "History" })).not.toBeInTheDocument();
    expect(staffRequest).not.toHaveBeenCalledWith(expect.stringContaining("/accepted-requests"));
  });
});
