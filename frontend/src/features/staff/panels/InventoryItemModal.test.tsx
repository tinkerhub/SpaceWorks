import { useState } from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ItemModal, QuantityAdjust } from "./InventoryItemModal";
import { emptyForm, payloadFromForm, type AdminProduct } from "./inventoryForm";
import { emptyAdjust, type AdjustmentForm } from "./inventoryAdjust";

const stocked = {
  id: 9, name: "Meter", tracking_mode: "quantity", total_quantity: 10, available_quantity: 7,
  damaged_quantity: 0, lost_quantity: 0, reserved_quantity: 0, issued_quantity: 3, needs_fix_quantity: 0,
} as AdminProduct;

function Adjuster({ initial = emptyAdjust, onSubmit = vi.fn() }: { initial?: AdjustmentForm; onSubmit?: () => void }) {
  const [form, setForm] = useState(initial);
  return <QuantityAdjust product={stocked} form={form} setForm={setForm} pending={false} onSubmit={onSubmit} />;
}

describe("Inventory quantities follow tracking mode", () => {
  it("asks for one starting quantity, hides it for individual creation and keeps the typed value", () => {
    function Form() {
      const [form, setForm] = useState({ ...emptyForm, name: "Meter", quantity: "8" });
      return <ItemModal title="New item" open onClose={vi.fn()} form={form} setForm={setForm}
        categories={[]} includeQuantities pending={false} onSubmit={vi.fn()} />;
    }
    render(<Form />);
    expect(screen.getByRole("spinbutton", { name: "Quantity" })).toHaveValue(8);
    expect(screen.queryByRole("spinbutton", { name: /Total|Available/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("combobox", { name: "Tracking mode" }));
    fireEvent.click(within(screen.getByRole("listbox")).getByRole("option", { name: "Individual" }));
    expect(screen.queryByRole("spinbutton", { name: "Quantity" })).not.toBeInTheDocument();
    expect(screen.getByText(/Individual items start with zero stock/)).toHaveTextContent("QR Tools");
    fireEvent.click(screen.getByRole("combobox", { name: "Tracking mode" }));
    fireEvent.click(within(screen.getByRole("listbox")).getByRole("option", { name: "Quantity" }));
    expect(screen.getByRole("spinbutton", { name: "Quantity" })).toHaveValue(8);
  });

  it.each(["quantity", "individual"])("sends one quantity as both counts on %s create and no counts or mode on edit", (mode) => {
    const form = { ...emptyForm, name: "Meter", tracking_mode: mode, quantity: "8" };
    const created = payloadFromForm(form, true);
    const count = mode === "individual" ? 0 : 8;
    expect(created).toMatchObject({ tracking_mode: mode, total_quantity: count, available_quantity: count });
    const edited = payloadFromForm(form, false);
    expect(edited).not.toHaveProperty("total_quantity");
    expect(edited).not.toHaveProperty("available_quantity");
    expect(edited).not.toHaveProperty("tracking_mode");
  });

  it("shows unit workflow guidance without any manual adjustment controls", () => {
    const submit = vi.fn();
    render(<QuantityAdjust product={{ tracking_mode: "individual" } as AdminProduct}
      form={emptyAdjust} setForm={vi.fn()} pending={false} onSubmit={submit} />);
    expect(screen.getByText(/Individual counts come from unit assets/)).toHaveTextContent("QR Tools");
    expect(screen.queryByRole("spinbutton")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Apply adjustment" })).not.toBeInTheDocument();
    expect(submit).not.toHaveBeenCalled();
  });

  it("does not offer initial quantity fields while editing an existing item", () => {
    render(<ItemModal title="Edit item" open onClose={vi.fn()} form={{ ...emptyForm, name: "Meter" }}
      setForm={vi.fn()} categories={[]} pending={false} onSubmit={vi.fn()} />);
    expect(screen.queryByRole("spinbutton", { name: /quantity/i })).not.toBeInTheDocument();
  });

  it("labels the footer Save details when editing and keeps Save for a new item", () => {
    const view = render(<ItemModal title="Edit item" open onClose={vi.fn()} form={{ ...emptyForm, name: "Meter" }}
      setForm={vi.fn()} categories={[]} pending={false} onSubmit={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Save details" })).toBeEnabled();
    view.unmount();
    render(<ItemModal title="New item" open onClose={vi.fn()} form={{ ...emptyForm, name: "Meter" }}
      setForm={vi.fn()} categories={[]} includeQuantities pending={false} onSubmit={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("replaces the mode dropdown with the read-only control when editing", () => {
    render(<ItemModal title="Edit item" open onClose={vi.fn()} form={{ ...emptyForm, name: "Meter" }}
      setForm={vi.fn()} categories={[]} pending={false} onSubmit={vi.fn()} trackingControl={<span>Quantity chip</span>} />);
    expect(screen.queryByRole("combobox", { name: "Tracking mode" })).not.toBeInTheDocument();
    expect(screen.getByText("Tracking mode")).toBeInTheDocument();
    expect(screen.getByText("Quantity chip")).toBeInTheDocument();
  });
});

describe("Adjust quantities modes", () => {
  it("previews an add/remove and keeps Apply off until a reason is given", () => {
    render(<Adjuster />);
    fireEvent.change(screen.getByRole("spinbutton", { name: "Change available" }), { target: { value: "2" } });
    expect(screen.getByRole("status")).toHaveTextContent("Total: 10 → 12 · Available 7 → 9");
    expect(screen.getByRole("button", { name: "Apply adjustment" })).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox", { name: "Adjustment reason" }), { target: { value: "Delivery" } });
    expect(screen.getByRole("button", { name: "Apply adjustment" })).toBeEnabled();
  });

  it("sets the available count from a shelf count", () => {
    render(<Adjuster initial={{ ...emptyAdjust, mode: "set", reason: "Recount" }} />);
    fireEvent.change(screen.getByRole("spinbutton", { name: "Available count" }), { target: { value: "5" } });
    expect(screen.getByRole("status")).toHaveTextContent("Total: 10 → 8 · Available 7 → 5");
  });

  it("moves units between buckets without changing the total", () => {
    const submit = vi.fn();
    render(<Adjuster initial={{ ...emptyAdjust, mode: "move", move_kind: "damage", reason: "Cracked case" }} onSubmit={submit} />);
    expect(screen.getByRole("status")).toHaveTextContent("Total: 10 → 10 · Available 7 → 6 · Damaged 0 → 1");
    fireEvent.click(screen.getByRole("button", { name: "Apply adjustment" }));
    expect(submit).toHaveBeenCalledTimes(1);
  });

  it("refuses a move that would leave a bucket below zero", () => {
    render(<Adjuster initial={{ ...emptyAdjust, mode: "move", move_kind: "repair", move_count: "1", reason: "Fixed" }} />);
    expect(screen.getByText("That would leave damaged below zero.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Apply adjustment" })).toBeDisabled();
  });
});
