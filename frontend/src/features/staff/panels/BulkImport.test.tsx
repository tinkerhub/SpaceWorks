import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

import { BulkImport } from "./BulkImport";
import type { Makerspace } from "./shared";

const space = { id: 7, name: "Forge", public_code: "forge", slug: "forge" } as Makerspace;
const PREVIEW = "/admin/makerspace/7/inventory/import/preview";
const APPLY = "/admin/makerspace/7/inventory/import/apply";
const previewResult = { valid: true, summary: { create: 1, update: 0, errors: 0, warnings: 0, total: 1 }, rows: [] };

function renderImport() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><BulkImport makerspace={space} /></QueryClientProvider>);
}

const applyButton = () => screen.getByRole("button", { name: "Apply import" });

function mapTable(text = "name,notes\nKit,Spare") {
  fireEvent.change(screen.getByRole("textbox", { name: "Or paste a table" }), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Map pasted table" }));
  return screen.getByRole("dialog", { name: "Map columns" });
}

function pickMapping(dialog: HTMLElement, field: string, header: string) {
  fireEvent.click(within(dialog).getByRole("combobox", { name: field }));
  fireEvent.click(within(screen.getByRole("listbox")).getByRole("option", { name: header }));
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockResolvedValue(previewResult);
});

describe("Bulk import applies only what was previewed", () => {
  it("orders Map, Preview, Apply and keeps Apply off until a preview of the current data", async () => {
    renderImport();
    const row = screen.getByRole("button", { name: "Map pasted table" }).parentElement as HTMLElement;
    expect(within(row).getAllByRole("button").map((button) => button.textContent)).toEqual(["Map pasted table", "Edit mapping", "Preview", "Apply import"]);
    expect(applyButton()).toBeDisabled();

    const dialog = mapTable();
    fireEvent.click(within(dialog).getByRole("button", { name: "Preview" }));
    await waitFor(() => expect(applyButton()).toBeEnabled());
    expect(staffRequest).toHaveBeenCalledWith(PREVIEW, expect.objectContaining({ method: "POST" }));

    fireEvent.click(applyButton());
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(APPLY, expect.objectContaining({ method: "POST" })));
    // Inventory changed, so a second apply needs a fresh preview.
    await waitFor(() => expect(applyButton()).toBeDisabled());
  });

  it("locks Apply again when the pasted data or the mapping changes", async () => {
    renderImport();
    fireEvent.click(within(mapTable()).getByRole("button", { name: "Preview" }));
    await waitFor(() => expect(applyButton()).toBeEnabled());

    fireEvent.change(screen.getByRole("textbox", { name: "Or paste a table" }), { target: { value: "name,notes\nKit,Spare\nCable,New" } });
    expect(applyButton()).toBeDisabled();
    expect(screen.getByText("Preview the current data and mapping to enable Apply import.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    await waitFor(() => expect(applyButton()).toBeEnabled());

    fireEvent.click(screen.getByRole("button", { name: "Edit mapping" }));
    const dialog = screen.getByRole("dialog", { name: "Map columns" });
    pickMapping(dialog, "Storage location", "notes");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(applyButton()).toBeDisabled();
  });

  it("ignores a preview that answers for data changed while it was running", async () => {
    let answer: (value: unknown) => void = () => {};
    staffRequest.mockImplementationOnce(() => new Promise((resolve) => { answer = resolve; }));
    renderImport();
    fireEvent.click(within(mapTable()).getByRole("button", { name: "Preview" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Or paste a table" }), { target: { value: "name\nCable" } });
    await act(async () => { answer(previewResult); });

    // The late answer was for the old data, so Apply stays locked until a fresh preview.
    expect(staffRequest).toHaveBeenCalledTimes(1);
    expect(applyButton()).toBeDisabled();
    expect(screen.getByText("Preview the current data and mapping to enable Apply import.")).toBeInTheDocument();
  });

  it("gates Apply JSON on a preview of the current JSON", async () => {
    renderImport();
    const apply = () => screen.getByRole("button", { name: "Apply JSON", hidden: true });
    expect(apply()).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Preview JSON", hidden: true }));
    await waitFor(() => expect(apply()).toBeEnabled());

    fireEvent.change(screen.getByRole("textbox", { name: "JSON rows", hidden: true }), { target: { value: '[{"name":"Other"}]' } });
    expect(apply()).toBeDisabled();
  });
});
