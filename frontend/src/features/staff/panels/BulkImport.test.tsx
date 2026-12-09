import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";
import { ToastProvider } from "../../../components/ui";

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
  render(<QueryClientProvider client={client}><ToastProvider><BulkImport makerspace={space} /></ToastProvider></QueryClientProvider>);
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
    expect(screen.getByText("Map the current pasted table before previewing.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Preview" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Map pasted table" }));
    fireEvent.click(within(screen.getByRole("dialog", { name: "Map columns" })).getByRole("button", { name: "Preview" }));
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
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(PREVIEW, expect.objectContaining({ method: "POST" })));
    fireEvent.change(screen.getByRole("textbox", { name: "Or paste a table" }), { target: { value: "name\nCable" } });
    await act(async () => { answer(previewResult); });

    // The late answer was for the old data, so Apply stays locked until a fresh preview.
    expect(staffRequest).toHaveBeenCalledTimes(1);
    expect(applyButton()).toBeDisabled();
    expect(screen.getByText("Map the current pasted table before previewing.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Preview" })).toBeDisabled();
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

it("blocks apply after an invalid preview and previews only the remapped pasted rows", async () => {
  const user = userEvent.setup();
  staffRequest.mockResolvedValueOnce({ ...previewResult, valid: false, summary: { errors: 1 } });
  renderImport();
  const table = screen.getByRole("textbox", { name: "Or paste a table" });
  await user.click(table);
  await user.paste("name\nOld Kit");
  await user.click(screen.getByRole("button", { name: "Map pasted table" }));
  await user.click(within(screen.getByRole("dialog", { name: "Map columns" })).getByRole("button", { name: "Preview" }));
  await waitFor(() => expect(staffRequest).toHaveBeenCalledTimes(1));
  expect(applyButton()).toBeDisabled();
  await user.clear(table);
  await user.paste("name\nNew Kit");
  expect(screen.getByRole("button", { name: "Preview" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Map pasted table" }));
  await user.click(within(screen.getByRole("dialog", { name: "Map columns" })).getByRole("button", { name: "Preview" }));
  await waitFor(() => expect(applyButton()).toBeEnabled());
  expect(JSON.parse(staffRequest.mock.lastCall?.[1].body)).toEqual({ rows: [{ name: "New Kit" }] });
});

it("clears completed file-job output when JSON runs and reports a refused apply", async () => {
  const user = userEvent.setup();
  const job = {
    id: 6, mode: "preview", status: "completed", total_rows: 12, processed_rows: 12,
    error_count: 0, warning_count: 0, created_count: 0, updated_count: 0,
    result: { ...previewResult, summary: { total: 12, create: 12 } },
  };
  staffRequest.mockImplementation(async (path: string) => {
    if (path.includes("/jobs")) return job;
    if (path === APPLY) return { ...previewResult, applied: false, valid: false };
    return previewResult;
  });
  renderImport();
  await user.upload(screen.getByLabelText("Upload CSV or XLSX"), new File(["name\nKit"], "kit.csv", { type: "text/csv" }));
  await user.click(within(await screen.findByRole("dialog", { name: "Map columns" })).getByRole("button", { name: "Preview" }));
  await waitFor(() => expect(applyButton()).toBeEnabled());
  expect(screen.getByText("Completed · 12 of 12 rows")).toBeVisible();
  await user.click(screen.getByText("Advanced JSON"));
  await user.click(screen.getByRole("button", { name: "Preview JSON" }));
  const applyJson = screen.getByRole("button", { name: "Apply JSON" });
  await waitFor(() => expect(applyJson).toBeEnabled());
  expect(screen.queryByText("Completed · 12 of 12 rows")).toBeNull();
  await user.click(applyJson);
  await waitFor(() => expect(applyJson).toBeDisabled());
  expect(await screen.findByText("No inventory items imported")).toBeVisible();
  expect(staffRequest).toHaveBeenCalledWith(APPLY, expect.objectContaining({ method: "POST" }));
});
