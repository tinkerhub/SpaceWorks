import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { MemberPaymentRows, type MemberPayment } from "./MemberPayments";

function payment(id: number, extra: Record<string, unknown>) {
  return {
    id, subject_type: "booking", subject_label: `Room ${id}`, status: "paid_offline",
    checkout_url: "", created_at: "2026-11-01T10:00:00Z", ...extra,
  } as unknown as MemberPayment;
}

describe("member payment refund markers", () => {
  it("shows refund owed and refunded, and nothing for an ordinary receipt", () => {
    render(<MemberPaymentRows onCheckout={vi.fn()} payments={[
      payment(1, { refund_due_at: "2026-11-02T10:00:00Z", refunded_at: null }),
      payment(2, { refund_due_at: "2026-11-02T10:00:00Z", refunded_at: "2026-11-03T10:00:00Z" }),
      payment(3, { refund_due_at: null, refunded_at: null }),
    ]} />);
    expect(screen.getByText("Refund due from the space")).toBeVisible();
    expect(screen.getByText("Refunded")).toBeVisible();
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
    expect(screen.queryAllByText(/Refund/)).toHaveLength(2);
  });
});

it("offers web checkout only for eligible and legacy pending charges", async () => {
  const user = userEvent.setup();
  const checkout = vi.fn();
  render(<MemberPaymentRows onCheckout={checkout} payments={[
    payment(1, { status: "pending", checkout_eligible: false, checkout_url: "https://example.test/stale" }),
    payment(2, { status: "pending" }),
    payment(3, { status: "pending", checkout_url: "https://example.test/live" }),
  ]} />);
  expect(screen.getByText(/Open this charge in the app/)).toBeVisible();
  expect(screen.getByRole("link", { name: "Pay now" })).toHaveAttribute("href", "https://example.test/live");
  await user.click(screen.getByRole("button", { name: "Generate payment link" }));
  expect(checkout).toHaveBeenCalledExactlyOnceWith(2);
});
