import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { HardwareRequest } from "./Queues";
import { RequestList } from "./QueuesList";

const row: HardwareRequest = {
  id: 7,
  status: "pending_approval",
  requester_username: "walkin_test_visitor",
  requester_display: "Test Visitor",
  requested_for: "Line-following robot",
  return_due_at: null,
  return_reminder_sent_at: null,
  items: [{
    id: 1, product_id: 3, product_name: "Arduino Uno R4", storage_location: "Electronics Bay", tracking_mode: "quantity",
    requires_asset_qr: false, requested_quantity: 2, accepted_quantity: 0, issued_quantity: 0, returned_quantity: 0,
    damaged_quantity: 0, missing_quantity: 0, needs_fix_quantity: 0,
  }],
};

function stubPhone(matches: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches, media: query, onchange: null,
    addEventListener: () => undefined, removeEventListener: () => undefined,
    addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
  }));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("RequestList", () => {
  it("shows a table with the row's actions on wider screens", () => {
    stubPhone(false);
    render(<RequestList rows={[row]} label="Pending review" actions={() => <button type="button">Accept</button>} />);

    const table = screen.getByRole("table");
    expect(within(table).getByText("Arduino Uno R4")).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Accept" })).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Details for request #7" })).toBeInTheDocument();
  });

  it("shows one card per request on phones, with its actions under it and no table", () => {
    stubPhone(true);
    render(<RequestList rows={[row]} label="Pending review" actions={() => <button type="button">Accept</button>} />);

    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    const list = screen.getByRole("list", { name: "Pending review" });
    const card = within(list).getAllByRole("listitem")[0];
    expect(within(card).getByText("Test Visitor")).toBeInTheDocument();
    expect(within(card).getByText("Shelf: Electronics Bay")).toBeInTheDocument();
    expect(within(card).getByText("Not set")).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Accept" })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Details for request #7" })).toBeInTheDocument();
  });

  it("shows what was issued alongside the original approval in request details", async () => {
    stubPhone(false);
    const short = { ...row, status: "issued", items: [{ ...row.items[0], accepted_quantity: 2, issued_quantity: 1 }] };
    render(<RequestList rows={[short]} label="Requests" actions={() => null} />);
    fireEvent.click(screen.getByRole("button", { name: "Details for request #7" }));
    expect(await screen.findByText("Issued 1 of 2 accepted")).toBeVisible();
  });

  it("shows the count that matters at each stage instead of always the requested quantity", () => {
    stubPhone(false);
    const item = row.items[0];
    const rows: HardwareRequest[] = [
      row,
      { ...row, id: 8, status: "accepted", items: [{ ...item, requested_quantity: 3, accepted_quantity: 2 }] },
      { ...row, id: 9, status: "accepted", items: [{ ...item, requested_quantity: 2, accepted_quantity: 2 }] },
      { ...row, id: 10, status: "partially_returned", items: [{ ...item, accepted_quantity: 3, issued_quantity: 3, returned_quantity: 1, damaged_quantity: 1 }] },
      { ...row, id: 11, status: "issued", items: [{ ...item, accepted_quantity: 2, issued_quantity: 2 }] },
    ];
    render(<RequestList rows={rows} label="Requests" actions={() => null} />);

    const cells = screen.getAllByRole("row").slice(1).map((tableRow) => within(tableRow).getAllByRole("cell")[1]);
    expect(cells[0]).toHaveTextContent("Arduino Uno R4 ×2");
    expect(cells[1]).toHaveTextContent("×2 of 3 requested");
    expect(cells[2]).toHaveTextContent("×2");
    expect(cells[2]).not.toHaveTextContent("requested");
    expect(cells[3]).toHaveTextContent("×1 of 3 still out");
    expect(cells[4]).toHaveTextContent("×2 out");
    expect(screen.getAllByText("Accepted")).toHaveLength(2);
    expect(screen.queryByText("Approved")).toBeNull();
  });
});
