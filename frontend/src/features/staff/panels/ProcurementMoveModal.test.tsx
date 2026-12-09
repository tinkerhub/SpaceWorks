import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";

import { maker } from "../../../test/hardwareOwnershipHarness";
import { cleanUploadSession, http, json, mountStaff, resetUploadSession } from "../../../test/staffUploadHarness";
import { ProcurementMoveModal } from "./ProcurementMoveModal";
import type { ToBuyItem } from "./ProcurementPanelRows";

beforeEach(resetUploadSession);
afterEach(cleanUploadSession);

const legacyItem: ToBuyItem = {
  id: 9, kind: "hardware", name: "Clamps", status: "received", quantity: 12,
  resulting_product: null, resulting_machine: null, resulting_pool: null, machine_type: null, machine_type_name: null,
  link: "", estimated_unit_cost: null, actual_unit_cost: null, vendor_name: "", purchaser_username: null,
  created_by_username: null, ordered_at: null, received_at: null, moved_to_inventory_at: null, source_pool: null, receipts: [],
};

it("posts a partial delivery to its original product and reuses the key on retry", async () => {
  const item = { ...legacyItem, inventory_received_quantity: 5, resulting_product: 35 };
  let writes = 0;
  const net = http((call) => call.method !== "POST" ? json({ results: [] })
    : ++writes === 1 ? json({ detail: "Response lost" }, 503) : json({ id: 35 }));
  const onMoved = vi.fn();
  mountStaff(<ProcurementMoveModal makerspace={maker} item={item} onClose={vi.fn()} onMoved={onMoved} />);
  expect(screen.getByText(/7 outstanding of 12 ordered/)).toBeVisible();
  expect(screen.getByText("Add to inventory item #35.")).toBeVisible();
  expect(screen.queryByText("Create item")).toBeNull();
  const quantity = screen.getByRole("spinbutton", { name: "Quantity" });
  expect(quantity).toHaveValue(7);
  fireEvent.change(quantity, { target: { value: "8" } });
  expect(screen.getByRole("button", { name: "Move" })).toBeDisabled();
  fireEvent.change(quantity, { target: { value: "3" } });
  fireEvent.click(screen.getByRole("button", { name: "Move" }));
  await screen.findAllByText("Response lost");
  fireEvent.click(screen.getByRole("button", { name: "Move" }));
  await waitFor(() => expect(onMoved).toHaveBeenCalledOnce());
  expect(net.writes()[0]).toMatchObject({
    path: "/procurement/to-buy/9/move-to-inventory",
    body: { mode: "topup", product_id: 35, quantity: 3, idempotency_key: expect.stringMatching(/^[a-f0-9-]{36}$/) },
  });
  expect(net.writes()[1].body).toEqual(net.writes()[0].body);
});

it("posts a one-shot receipt for a 1.0.0 purchase without an idempotency key", async () => {
  const before = http((call) => call.method === "POST" ? json({ id: 35 }) : json({ results: [] }));
  const onMoved = vi.fn();
  mountStaff(<ProcurementMoveModal makerspace={maker} item={legacyItem} onClose={vi.fn()} onMoved={onMoved} />);
  expect(screen.getByText("Clamps · 12 received")).toBeVisible();
  fireEvent.change(screen.getByRole("spinbutton", { name: "Quantity" }), { target: { value: "13" } });
  fireEvent.click(screen.getByRole("button", { name: "Move" }));
  await waitFor(() => expect(onMoved).toHaveBeenCalledOnce());
  expect(before.writes()).toHaveLength(1);
  expect(before.writes()[0].body).toMatchObject({ mode: "create", name: "Clamps", quantity: 13 });
  expect(before.writes()[0].body).not.toHaveProperty("idempotency_key");
});

it("requires a printer model and rejects remaining spool weight above the initial weight", async () => {
  const user = userEvent.setup();
  const item = { ...legacyItem, kind: "printing" as const, can_create_printer: true };
  const net = http(() => json({ results: [] }));
  mountStaff(<ProcurementMoveModal makerspace={maker} item={item} onClose={vi.fn()} onMoved={vi.fn()} />);
  const move = screen.getByRole("button", { name: "Move" });
  const remaining = screen.getByRole("spinbutton", { name: "Remaining weight (g)" });
  await user.clear(remaining);
  await user.type(remaining, "1001");
  expect(move).toBeDisabled();
  await user.click(screen.getByRole("radio", { name: "Printer" }));
  await user.type(screen.getByRole("textbox", { name: "Printer name" }), "Workshop printer");
  expect(move).toBeDisabled();
  await user.type(screen.getByRole("textbox", { name: "Model" }), "Model A");
  await user.click(move);
  await waitFor(() => expect(net.writes()[0].body).toMatchObject({ target: "printer", model: "Model A" }));
});

it("restricts a tagged spool to compatible printers and hides incompatible creation", async () => {
  const user = userEvent.setup();
  http(() => json({ results: [{ id: 1, name: "Other printer", machine_type: { id: 6 } }] }));
  const item = { ...legacyItem, kind: "printing" as const, machine_type: 5, can_create_printer: false };
  mountStaff(<ProcurementMoveModal makerspace={maker} item={item} onClose={vi.fn()} onMoved={vi.fn()} />);
  expect(screen.queryByRole("radio", { name: "Printer" })).toBeNull();
  await user.click(screen.getByRole("combobox", { name: "Printer" }));
  expect(await screen.findByRole("option", { name: "Unassigned printer" })).toBeVisible();
  expect(screen.queryByRole("option", { name: "Other printer" })).toBeNull();
});
