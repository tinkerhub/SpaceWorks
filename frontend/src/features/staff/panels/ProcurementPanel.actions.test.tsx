import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it } from "vitest";
import { cleanUploadSession, http, json, mountStaff, resetUploadSession } from "../../../test/staffUploadHarness";
import { ProcurementPanel } from "./ProcurementPanel";
import type { Makerspace } from "./shared";

const space = { id: 7, name: "Forge", slug: "forge", enabled_modules: ["procurement"] } as Makerspace;
beforeEach(resetUploadSession);
afterEach(cleanUploadSession);

it("blocks creation until machine-type authority loads and retries a failure", async () => {
  const user = userEvent.setup();
  let attempts = 0;
  const net = http(({ path }) => {
    if (path.includes("/machine-types")) return ++attempts === 1 ? json({ detail: "Unavailable" }, 503) : json({
      machine_type_required: true, results: [{ id: 5, name: "Printer type" }],
    });
    if (path === "/auth/me") return json({ makerspaces: [] });
    return json([]);
  });
  mountStaff(<ProcurementPanel makerspace={space} />);
  await user.click(screen.getAllByRole("button", { name: "Add item" })[0]);
  const form = within(await screen.findByRole("dialog", { name: "Add to To Buy" }));
  await user.type(form.getByRole("textbox", { name: "Item name" }), "Filament");
  const submit = form.getByRole("button", { name: "Add item" });
  expect(submit).toBeDisabled();
  await user.click(await form.findByRole("button", { name: "Retry machine types" }));
  await waitFor(() => expect(form.getByRole("combobox", { name: "Machine type" })).toBeEnabled());
  expect(submit).toBeDisabled();
  await user.click(form.getByRole("combobox", { name: "Machine type" }));
  await user.click(await screen.findByRole("option", { name: "Printer type" }));
  await user.click(submit);
  await waitFor(() => expect(net.writes()[0].body).toMatchObject({ name: "Filament", machine_type: 5 }));
});

it("opts into strict purchase lifecycle and hides printing moves while the module is disabled", async () => {
  const user = userEvent.setup();
  const net = http(({ path, method }) => {
    if (method === "PATCH") return json({ id: 3 });
    if (path.includes("/machine-types")) return json({ machine_type_required: false, results: [] });
    if (path === "/auth/me") return json({ makerspaces: [] });
    return json([
      { id: 3, name: "Clamp", kind: "hardware", status: "requested", inventory_received_quantity: 0, quantity: 1 },
      { id: 4, name: "Spool", kind: "printing", status: "received", inventory_received_quantity: 0, quantity: 1 },
    ]);
  });
  mountStaff(<ProcurementPanel makerspace={space} />);
  await screen.findByRole("button", { name: "Spool" });
  expect(screen.queryByRole("button", { name: /Move to printing/ })).toBeNull();
  await user.click(await screen.findByRole("button", { name: "Clamp" }));
  const form = within(await screen.findByRole("dialog", { name: "Clamp" }));
  await user.click(form.getByRole("combobox", { name: "Status" }));
  expect(screen.queryByRole("option", { name: "Received" })).toBeNull();
  await user.click(screen.getByRole("option", { name: "Approved" }));
  await user.click(form.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(net.writes()[0]).toMatchObject({
    path: "/procurement/to-buy/3?strict_lifecycle=true", method: "PATCH", body: { status: "approved" },
  }));
});
