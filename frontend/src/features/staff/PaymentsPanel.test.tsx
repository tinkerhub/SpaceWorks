import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { StructuredApiError } from "../../lib/api";
import { PaymentsPanel } from "./PaymentsPanel";
import type { PaymentRow } from "./paymentsApi";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});

const payment: PaymentRow = {
  id: 41,
  subject_type: "booking",
  subject_id: 9,
  subject_label: "Laser cutter booking",
  status: "pending",
  amount: "125.00",
  currency: "usd",
  refund_due_at: null,
  refunded_at: null,
  created_at: "2026-07-20T10:00:00Z",
  updated_at: "2026-07-20T10:00:00Z",
};

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (_path: string, options?: RequestInit) =>
    options?.method === "POST" ? payment : page([payment]));
});

function page(results: PaymentRow[]) {
  return { count: results.length, next: null, previous: null, results };
}

function renderPanel() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <PaymentsPanel makerspaceId={7} />
      </QueryClientProvider>,
    ),
  };
}

async function waitForPayment() {
  await screen.findByText("Laser cutter booking");
}

/** Waiving asks first; confirm inside the dialog. */
async function confirmWaive() {
  const dialog = await screen.findByRole("alertdialog");
  fireEvent.click(within(dialog).getByRole("button", { name: /^Waive payment/ }));
}

describe("PaymentsPanel", () => {
  it("uses server subject authority for row and bulk actions, including refunds", async () => {
    const allowedPending = { ...payment, can_reconcile: true };
    const deniedPending = { ...payment, id: 42, subject_label: "Unmanaged booking", can_reconcile: false };
    const due = { ...payment, status: "paid_online" as const, refund_due_at: "2026-07-21T10:00:00Z" };
    const deniedRefund = { ...due, id: 43, subject_label: "Unmanaged refund", can_reconcile: false };
    const allowedRefund = { ...due, id: 44, subject_label: "Managed refund", can_reconcile: true };
    staffRequest.mockImplementation(async (_path: string, options?: RequestInit) => options?.method === "POST"
      ? allowedPending : page([allowedPending, deniedPending, deniedRefund, allowedRefund]));
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText("Unmanaged booking");

    const row = (name: string) => within(screen.getByRole("row", { name: new RegExp(name) }));
    expect(row("Unmanaged booking").getByRole("checkbox")).toBeDisabled();
    expect(row("Unmanaged booking").queryByRole("button", { name: /mark offline|waive/i })).toBeNull();
    expect(row("Unmanaged refund").queryByRole("button", { name: "Mark refunded" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Select all eligible payments" }));
    expect(screen.getByText("1 selected")).toBeVisible();
    await user.click(within(screen.getByText("1 selected").parentElement!).getByRole("button", { name: "Waive…" }));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Waive payment" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/makerspace/7/payments/bulk/waive", {
      method: "POST", body: JSON.stringify({ ids: [41] }),
    }));
    await user.click(row("Laser cutter booking").getByRole("button", { name: "Mark offline" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/makerspace/7/payments/41/mark-offline", { method: "POST" }));
    await user.click(row("Managed refund").getByRole("button", { name: "Mark refunded" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/makerspace/7/payments/44/mark-refunded", { method: "POST" }));
  });

  it("renders all four subject filter choices", async () => {
    renderPanel();
    await waitForPayment();

    fireEvent.click(screen.getByRole("combobox", { name: "Subject" }));
    const listbox = await screen.findByRole("listbox");
    for (const label of ["Machine service", "Booking", "Event registration", "Membership dues"]) {
      expect(within(listbox).getByRole("option", { name: label })).toBeInTheDocument();
    }
  });

  it("runs a single action and invalidates every payment view after success", async () => {
    const { queryClient } = renderPanel();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    await waitForPayment();

    fireEvent.click(screen.getByRole("button", { name: "Mark offline" }));

    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
      "/admin/makerspace/7/payments/41/mark-offline",
      { method: "POST" },
    ));
    await waitFor(() => {
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["payments", 7] });
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["operations-report", "payment-reconciliation"] });
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["dashboard", 7] });
    });
  });

  it("runs a bulk action with the selected payment ids", async () => {
    renderPanel();
    await waitForPayment();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select row 41" }));
    expect(screen.getByText("1 selected")).toBeVisible();
    fireEvent.click(screen.getAllByRole("button", { name: "Waive…" })[0]);
    await confirmWaive();

    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
      "/admin/makerspace/7/payments/bulk/waive",
      { method: "POST", body: JSON.stringify({ ids: [41] }) },
    ));
  });

  it("keeps the visible list, reports a 409 conflict, and refetches", async () => {
    let listRequests = 0;
    let finishRefetch: ((rows: PaymentRow[]) => void) | undefined;
    staffRequest.mockImplementation((_path: string, options?: RequestInit) => {
      if (options?.method === "POST") {
        return Promise.reject(new StructuredApiError(409, { detail: "Payment status changed" }));
      }
      listRequests += 1;
      if (listRequests === 1) return Promise.resolve(page([payment]));
      return new Promise((resolve) => { finishRefetch = (rows) => resolve(page(rows)); });
    });
    renderPanel();
    await waitForPayment();

    fireEvent.click(screen.getByRole("button", { name: "Waive…" }));
    await confirmWaive();

    expect(await screen.findByRole("alert")).toHaveTextContent("Payment status changed");
    await waitFor(() => expect(listRequests).toBe(2));
    expect(screen.getByText("Laser cutter booking")).toBeVisible();
    expect(staffRequest).toHaveBeenCalledWith(
      "/admin/makerspace/7/payments/41/waive",
      { method: "POST" },
    );

    finishRefetch?.([payment]);
  });
});

describe("PaymentsPanel pagination and refunds", () => {
  it("requests 24-row pages and pages forward", async () => {
    staffRequest.mockImplementation(async (path: string) => ({
      count: 30, next: "next", previous: null,
      results: [{ ...payment, subject_label: path.includes("page=2") ? "Second page row" : payment.subject_label }],
    }));
    renderPanel();
    await waitForPayment();
    expect(staffRequest).toHaveBeenCalledWith("/admin/makerspace/7/payments?status=pending&page=1&page_size=24");
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Second page row")).toBeVisible();
  });

  it("filters to refunds owed and records a refund", async () => {
    const owed = { ...payment, status: "paid_offline" as const, refund_due_at: "2026-07-21T10:00:00Z" };
    staffRequest.mockImplementation(async (_path: string, options?: RequestInit) =>
      options?.method === "POST" ? { ...owed, refunded_at: "2026-07-22T10:00:00Z" } : page([owed]));
    const { queryClient } = renderPanel();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    await waitForPayment();
    expect(screen.getAllByText("Refund owed").length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Mark offline" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Mark refunded" }));

    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
      "/admin/makerspace/7/payments/41/mark-refunded", { method: "POST" },
    ));
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ["payments", 7] }));
  });

  it("closes a late online receipt even after the regular refund is closed", async () => {
    const owed = { ...payment, status: "paid_offline" as const,
      refund_due_at: "2026-07-21T10:00:00Z", refunded_at: "2026-07-22T10:00:00Z",
      late_refund_due_at: "2026-07-23T10:00:00Z", late_refunded_at: null };
    staffRequest.mockResolvedValue(page([owed]));
    renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: "Mark online receipt refunded" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
      "/admin/makerspace/7/payments/41/mark-late-refunded", { method: "POST" },
    ));
  });

  it("keeps late refund retries off the regular receipt after the API rolls back", async () => {
    const owed = { ...payment, status: "paid_offline" as const, refund_due_at: "2026-07-21T10:00:00Z",
      late_refund_due_at: "2026-07-23T10:00:00Z", late_refunded_at: null };
    staffRequest.mockImplementation(async (_path: string, options?: RequestInit) => {
      if (options?.method === "POST") throw new StructuredApiError(404, { detail: "Route not found" });
      return page([owed]);
    });
    const { queryClient } = renderPanel();
    const late = await screen.findByRole("button", { name: "Mark online receipt refunded" });
    expect(screen.getByRole("button", { name: "Mark refunded" })).toBeEnabled();
    fireEvent.click(late);
    await waitFor(() => expect(queryClient.getMutationCache().getAll().slice(-1)[0]?.state.status).toBe("error"));
    await waitFor(() => expect(late).toBeEnabled());
    fireEvent.click(late);
    await waitFor(() => expect(staffRequest.mock.calls.filter(([, init]) => init?.method === "POST")).toEqual([
      ["/admin/makerspace/7/payments/41/mark-late-refunded", { method: "POST" }],
      ["/admin/makerspace/7/payments/41/mark-late-refunded", { method: "POST" }],
    ]));
  });
});
