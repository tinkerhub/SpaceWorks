import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { inventoryColumns } from "./InventoryColumns";
import type { AdminProduct } from "./inventoryForm";

const product: AdminProduct = {
  id: 9, name: "Meter", item_code: "TC-MTR-A", category: null, total_quantity: 10, available_quantity: 6, issued_quantity: 1,
  damaged_quantity: 2, lost_quantity: 1, description: "", tracking_mode: "quantity", is_public: true,
  public_self_checkout_enabled: false, is_archived: true, image_url: null, reserved_quantity: 0, needs_fix_quantity: 0,
  storage_location: "Shelf B3", show_public_count: false, public_availability_mode: "status_only",
};
const noop = () => undefined;
const columns = inventoryColumns({
  canEditInventory: true, showToBuy: false, unarchivePending: false,
  onOpen: noop, onFix: noop, onArchive: noop, onUnarchive: noop, onToBuy: noop,
});
const column = (key: string) => columns.find((entry) => entry.key === key)!;

describe("inventory table at narrow desktop widths", () => {
  it("marks tracking, damaged and lost as the columns a narrow table drops", () => {
    expect(columns.filter((entry) => entry.priority === "low").map((entry) => entry.key)).toEqual([
      "tracking_mode", "damaged_quantity", "lost_quantity",
    ]);
  });

  it("keeps the Archived mark in the always-visible name cell", () => {
    render(<>{column("name").render!(product)}</>);
    expect(screen.getByText("Archived")).toBeInTheDocument();
  });

  it("repeats damaged and lost under Available while their columns are dropped", () => {
    render(<>{column("available_quantity").render!(product)}</>);
    const counts = screen.getByText("2 damaged · 1 lost");
    expect(counts).toHaveClass("@4xl:hidden", "max-sm:hidden");
  });

  it("adds nothing under Available when nothing is damaged or lost", () => {
    const { container } = render(<>{column("available_quantity").render!({ ...product, damaged_quantity: 0, lost_quantity: 0 })}</>);
    expect(container).not.toHaveTextContent("damaged");
  });
});
