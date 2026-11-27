import { render, screen } from "@testing-library/react";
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
