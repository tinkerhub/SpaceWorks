import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DataTable, type DataTableColumn } from "./DataTable";

type Row = { id: number; name: string; total: number; status: string };

const rows: Row[] = [
  { id: 1, name: "Soldering iron", total: 4, status: "Active" },
  { id: 2, name: "Arduino Uno", total: 12, status: "Archived" },
];

const columns: DataTableColumn<Row>[] = [
  { key: "name", header: "Name", sortable: true },
  { key: "status", header: "Status", phone: "status", render: (row) => <span>{row.status}</span> },
  { key: "total", header: "Total", sortable: true },
  { key: "actions", header: <span className="sr-only">Actions</span>, render: (row) => <button type="button">Edit {row.name}</button> },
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

describe("DataTable", () => {
  it("renders a table on wider screens", () => {
    stubPhone(false);
    render(<DataTable columns={columns} data={rows} caption="Inventory" />);

    const table = screen.getByRole("table");
    expect(within(table).getByRole("columnheader", { name: /Total/ })).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Edit Arduino Uno" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Inventory" })).toBeInTheDocument();
  });

  it("names the table, marks selected rows and labels row checkboxes by object", () => {
    stubPhone(false);
    render(
      <DataTable columns={columns} data={rows} caption="Inventory" selectedIds={[2]} onSelectionChange={() => undefined}
        rowLabel={(row) => `Select ${row.name}`} />,
    );

    expect(screen.getByRole("table", { name: "Inventory" })).toBeInTheDocument();
    const selected = screen.getByRole("checkbox", { name: "Select Arduino Uno" });
    expect(selected).toBeChecked();
    expect(selected.closest("tr")).toHaveClass("bg-accent-soft");
    expect(screen.getByRole("checkbox", { name: "Select Soldering iron" }).closest("tr")).not.toHaveClass("bg-accent-soft");
  });

  it("shows placeholder rows with one loading status instead of a spinner", () => {
    stubPhone(false);
    const { container } = render(<DataTable columns={columns} data={[]} loading caption="Inventory" />);

    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    expect(screen.getByRole("region", { name: "Inventory" })).toHaveAttribute("aria-busy", "true");
    expect(container.querySelectorAll('tbody tr[aria-hidden="true"]')).toHaveLength(6);
  });

  it("says why it is empty in one sentence (DS P17)", () => {
    stubPhone(false);
    render(<DataTable columns={columns} data={[]} emptyTitle="No categories yet" emptyDescription="Add one above." />);

    expect(screen.getByRole("status")).toHaveTextContent("No categories yet. Add one above.");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("renders one labelled card per row on phones, keeping every column and action", () => {
    stubPhone(true);
    render(<DataTable columns={columns} data={rows} caption="Inventory" />);

    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    const cards = within(screen.getByRole("list", { name: "Inventory" })).getAllByRole("listitem");
    expect(cards).toHaveLength(2);
    const first = cards[0];
    expect(within(first).getByText("Soldering iron")).toBeInTheDocument();
    expect(within(first).getByText("Active")).toBeInTheDocument();
    expect(within(first).getByText("Total")).toBeInTheDocument();
    expect(within(first).getByText("4")).toBeInTheDocument();
    expect(within(first).getByRole("button", { name: "Edit Soldering iron" })).toBeInTheDocument();
  });

  it("keeps sorting on phones through a select", () => {
    stubPhone(true);
    render(<DataTable columns={columns} data={rows} />);

    fireEvent.change(screen.getByLabelText("Sort by"), { target: { value: "total:desc" } });
    const cards = screen.getAllByRole("listitem");
    expect(within(cards[0]).getByText("Arduino Uno")).toBeInTheDocument();
  });

  it("keeps row and select-all selection on phones", () => {
    stubPhone(true);
    const onSelectionChange = vi.fn();
    render(<DataTable columns={columns} data={rows} selectedIds={[]} onSelectionChange={onSelectionChange} />);

    fireEvent.click(screen.getByRole("checkbox", { name: "Select row 2" }));
    expect(onSelectionChange).toHaveBeenLastCalledWith([2]);
    fireEvent.click(screen.getByRole("checkbox", { name: "Select all" }));
    expect(onSelectionChange).toHaveBeenLastCalledWith([1, 2]);
  });
});
