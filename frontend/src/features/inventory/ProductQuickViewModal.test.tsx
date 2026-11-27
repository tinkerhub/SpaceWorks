import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Product } from "../../types/inventory";
import { ProductQuickViewModal } from "./ProductQuickViewModal";

const product = {
  id: 42, name: "Soldering iron", description: "Temperature-controlled station.", category_name: "Electronics",
  image_url: null, tracking_mode: "quantity", availability: { mode: "exact_count", label: "Available", count: 3 },
} as unknown as Product;

describe("ProductQuickViewModal", () => {
  it("edits the same borrow cart as the catalog card", () => {
    const cart = { quantity: 1, onDecrement: vi.fn(), onIncrement: vi.fn() };
    render(<ProductQuickViewModal product={product} open onClose={vi.fn()} cart={cart} />);
    const stepper = within(screen.getByRole("dialog")).getByRole("group", { name: "Quantity of Soldering iron" });
    expect(stepper).toHaveTextContent("1");
    fireEvent.click(within(stepper).getByRole("button", { name: "Add Soldering iron" }));
    fireEvent.click(within(stepper).getByRole("button", { name: "Remove Soldering iron" }));
    expect(cart.onIncrement).toHaveBeenCalledOnce();
    expect(cart.onDecrement).toHaveBeenCalledOnce();
    expect(screen.getByText("In your borrow request.")).toBeInTheDocument();
  });

  it("stays read-only without a cart (requests switched off)", () => {
    render(<ProductQuickViewModal product={product} open onClose={vi.fn()} />);
    expect(screen.queryByRole("group", { name: /quantity of/i })).not.toBeInTheDocument();
  });
});
