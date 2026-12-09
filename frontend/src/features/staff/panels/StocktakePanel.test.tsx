import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";

import { ToastProvider } from "../../../components/ui";
import { StocktakePanel } from "./StocktakePanel";
import type { Makerspace } from "./shared";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

const makerspace = { id: 7, name: "Lab", public_code: "lab", slug: "lab" } as Makerspace;

const rows = [
  { id: 1, status: "completed", notes: "No authority", container: null, can_approve: false, can_apply: false },
  { id: 2, status: "completed", notes: "Reviewable", container: null, can_approve: true, can_apply: false },
  { id: 3, status: "approved", notes: "Ready", container: null, can_approve: false, can_apply: true },
  { id: 4, status: "approved", notes: "Legacy", container: null, can_approve: false, can_apply: false },
];

const line = (id: number, extra: Record<string, unknown>) => ({
  id, product: 11, asset: null, expected_quantity: 5, counted_quantity: 5, variance_quantity: 0, condition: "available", container: null, notes: "", ...extra,
});
// Two quantity lines move 3 units, one tagged unit is recounted, one unknown line is skipped,
// and an unchanged line is not counted at all.
const detailLines = [
  line(1, { counted_quantity: 7, variance_quantity: 2 }),
  line(2, { counted_quantity: 4, variance_quantity: -1, condition: "damaged" }),
  line(3, { asset: 50, product: null, expected_quantity: 1, counted_quantity: 1 }),
  line(4, { variance_quantity: 4, condition: "unknown" }),
  line(5, {}),
];

async function confirmApply() {
  fireEvent.click(await screen.findByRole("button", { name: "Apply" }));
  const dialog = await screen.findByRole("alertdialog", { name: "Apply stocktake #3?" });
  fireEvent.click(within(dialog).getByRole("button", { name: "Apply adjustments" }));
  return dialog;
}

function renderPanel(applyResult: Record<string, unknown> = {}) {
  staffRequest.mockImplementation(async (path: string) => {
    if (path.startsWith("/admin/makerspace/7/stocktakes")) {
      return { count: rows.length, next: null, previous: null, results: rows };
    }
    if (path.includes("/containers")) return { results: [] };
    if (path.endsWith("/apply-adjustments?result_version=2")) return applyResult;
    if (path === "/admin/stocktakes/3") return { ...rows[2], lines: detailLines };
    return {};
  });
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider><StocktakePanel makerspace={makerspace} /></ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  staffRequest.mockReset();
});

describe("StocktakePanel review buttons", () => {
  it("shows Approve and Apply only where the server says the user may act", async () => {
    renderPanel();

    expect(await screen.findByText("#2")).toBeVisible();
    expect(screen.getAllByRole("button", { name: "Approve" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Apply" })).toHaveLength(1);
  });

  it("posts approve and apply for the rows that allow them", async () => {
    renderPanel();

    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(staffRequest).toHaveBeenCalledWith("/admin/stocktakes/2/approve", expect.objectContaining({ method: "POST" })),
    );
    await confirmApply();
    await waitFor(() =>
      expect(staffRequest).toHaveBeenCalledWith(
        "/admin/stocktakes/3/apply-adjustments?result_version=2",
        expect.objectContaining({ method: "POST" }),
      ),
    );
  });
});

describe("StocktakePanel start dialog", () => {
  it("starts a stocktake with the notes from the dialog", async () => {
    renderPanel();

    fireEvent.click(await screen.findByRole("button", { name: "Start stocktake" }));
    const dialog = await screen.findByRole("dialog", { name: "Start stocktake" });
    fireEvent.change(within(dialog).getByLabelText("Session notes"), { target: { value: "Shelf B audit" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Start stocktake" }));

    await waitFor(() =>
      expect(staffRequest).toHaveBeenCalledWith(
        "/admin/makerspace/7/stocktakes",
        expect.objectContaining({ method: "POST", body: JSON.stringify({ notes: "Shelf B audit", container_id: null }) }),
      ),
    );
  });
});

describe("StocktakePanel review hints and skipped lines", () => {
  it("explains why Approve or Apply is missing", async () => {
    renderPanel();

    expect(await screen.findByText("#1")).toBeVisible();
    // Row 1 (completed, cannot approve) and row 4 (approved, cannot apply) carry the hint.
    // Self-approval is allowed, so the hint names only the role, never "someone else".
    expect(screen.getAllByText("Approval needs a Space Manager")).toHaveLength(2);
  });

  it("lists the lines apply skipped because they changed since the count", async () => {
    renderPanel({
      id: 3,
      status: "applied",
      skipped_lines: [{ line_id: 9, product_id: null, asset_id: 5, label: "SCOPE-1", reason: "Only available, damaged, or lost assets can be stocktaken." }],
    });

    await confirmApply();

    expect(await screen.findByText("Stocktake #3: 1 counted line was not applied")).toBeVisible();
    expect(screen.getByText(/SCOPE-1: Only available, damaged, or lost assets/)).toBeVisible();
    fireEvent.click(within(screen.getByText(/counted line was not applied/).closest('[role="status"]') as HTMLElement)
      .getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(screen.queryByText(/counted line was not applied/)).toBeNull());
  });

  it("reports zero adjustments when the server keeps the session approved", async () => {
    const user = userEvent.setup();
    renderPanel({
      id: 3, status: "approved",
      skipped_lines: [{ line_id: 9, product_id: 11, asset_id: null, label: "Meter", reason: "Count is stale." }],
    });
    await user.click(await screen.findByRole("button", { name: "Apply" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Apply stocktake #3?" });
    await user.click(within(dialog).getByRole("button", { name: "Apply adjustments" }));
    expect(await screen.findByText("No adjustments applied; 1 line was skipped")).toBeVisible();
    expect(screen.getByText(/Meter: Count is stale/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Apply" })).toBeEnabled();
  });
});

describe("StocktakePanel apply confirmation", () => {
  it("asks first, says how much inventory moves, and posts nothing on cancel", async () => {
    renderPanel();

    fireEvent.click(await screen.findByRole("button", { name: "Apply" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Apply stocktake #3?" });
    expect(await within(dialog).findByRole("status")).toHaveTextContent(
      "2 counted items change by 3 units in total. 1 tagged unit takes the counted status. 1 line has an unknown condition and will be skipped.",
    );
    expect(dialog).toHaveTextContent("Inventory changes as soon as you apply.");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(staffRequest).not.toHaveBeenCalledWith("/admin/stocktakes/3/apply-adjustments?result_version=2", expect.anything());
  });

  it("closes the dialog once the adjustments are applied", async () => {
    renderPanel();

    await confirmApply();

    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(staffRequest).toHaveBeenCalledWith("/admin/stocktakes/3/apply-adjustments?result_version=2", expect.objectContaining({ method: "POST" }));
  });
});
