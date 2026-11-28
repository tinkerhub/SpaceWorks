import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DataTable, type DataTableColumn } from "./DataTable";

type Row = { id: number; name: string; category: string; total: number };

const rows: Row[] = [{ id: 1, name: "Soldering iron", category: "Electronics", total: 4 }];
const columns: DataTableColumn<Row>[] = [
  { key: "name", header: "Name" },
  { key: "category", header: "Category", priority: "low" },
  { key: "total", header: "Total" },
];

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

describe("DataTable low-priority columns", () => {
  it("drops a low-priority column only below the table's 56rem container width", () => {
    stubPhone(false);
    render(<DataTable columns={columns} data={rows} caption="Inventory" />);

    // The scroll region is the size container the column's breakpoint is measured against.
    expect(screen.getByRole("region", { name: "Inventory" })).toHaveClass("@container");
    const table = screen.getByRole("table");
    for (const cell of [within(table).getByRole("columnheader", { name: "Category" }), within(table).getByRole("cell", { name: "Electronics" })]) {
      expect(cell).toHaveClass("hidden", "@4xl:table-cell");
    }
    for (const cell of [within(table).getByRole("columnheader", { name: "Total" }), within(table).getByRole("cell", { name: "4" })]) {
      expect(cell).not.toHaveClass("hidden");
    }
  });

  it("keeps a low-priority column in the phone card", () => {
    stubPhone(true);
    render(<DataTable columns={columns} data={rows} caption="Inventory" />);

    const card = within(screen.getByRole("list", { name: "Inventory" })).getByRole("listitem");
    expect(within(card).getByText("Electronics")).toBeVisible();
  });
});
