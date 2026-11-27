import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PaymentsPanel } from "./PaymentsPanel";
import type { PaymentRow } from "./paymentsApi";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});

function row(id: number, status: PaymentRow["status"], label: string): PaymentRow {
  return {
    id,
    subject_type: "booking",
    subject_id: id,
    subject_label: label,
    status,
    amount: "10.00",
    currency: "usd",
    refund_due_at: null,
    refunded_at: null,
    created_at: "2026-07-20T10:00:00Z",
    updated_at: "2026-07-20T10:00:00Z",
  };
}

const rows = [row(1, "pending", "Open charge"), row(2, "paid_online", "Settled charge"), row(3, "canceled", "Canceled charge")];

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (_path: string, options?: RequestInit) => (options?.method === "POST" ? [] : { count: rows.length, next: null, previous: null, results: rows }));
});

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <PaymentsPanel makerspaceId={7} />
    </QueryClientProvider>,
  );
}

describe("PaymentsPanel terminal rows", () => {
  it("offers reconcile buttons only on the pending row", async () => {
    renderPanel();
    await screen.findByText("Settled charge");

    // The server answers 409 for any non-pending charge, so only one row may offer them.
    expect(screen.getAllByRole("button", { name: "Mark offline" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Waive…" })).toHaveLength(1);
  });

  it("never puts a terminal row into a bulk action", async () => {
    renderPanel();
    await screen.findByText("Settled charge");

    fireEvent.click(screen.getByRole("checkbox", { name: "Select row 2" }));
    expect(screen.queryByText("1 selected")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select row 1" }));
    expect(screen.getByText("1 selected")).toBeVisible();
    fireEvent.click(screen.getAllByRole("button", { name: "Mark offline" })[0]);

    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
      "/admin/makerspace/7/payments/bulk/mark-offline",
      { method: "POST", body: JSON.stringify({ ids: [1] }) },
    ));
  });
});
