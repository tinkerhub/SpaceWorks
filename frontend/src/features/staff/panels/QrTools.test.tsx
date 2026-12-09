import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it } from "vitest";
import { cleanUploadSession, http, json, mountStaff, resetUploadSession } from "../../../test/staffUploadHarness";
import { QrTools } from "./QrTools";
import type { Makerspace } from "./shared";

const space = { id: 7, name: "Forge", enabled_modules: ["asset_units"] } as Makerspace;
beforeEach(resetUploadSession);
afterEach(cleanUploadSession);

it("reprints a live unit on the second page and excludes retired units", async () => {
  const user = userEvent.setup();
  const net = http(({ path }) => {
    if (path.endsWith("/qr-print-batches")) return json({ results: [{ id: 1, title: "Print" }] });
    if (path.endsWith("/qr-print-batches/1")) return json({ id: 1, items: [] });
    if (path.includes("/inventory?")) return json({ results: [{ id: 13, name: "Meter", tracking_mode: "individual" }] });
    if (path.endsWith("/assets")) return json({ count: 25, results: [{ id: 90, status: "retired", asset_tag: "Retired tag" }] });
    if (path.endsWith("/assets?page=2")) return json({ count: 25, results: [{ id: 91, status: "available", asset_tag: "Live tag" }] });
    return json({ id: 5 });
  });
  mountStaff(<QrTools makerspace={space} />);
  const product = screen.getByRole("combobox", { name: "Inventory item" });
  await waitFor(() => expect(product).toBeEnabled());
  await user.click(product);
  await user.click(await screen.findByRole("option", { name: /Meter/ }));
  const unit = screen.getByRole("combobox", { name: "Existing unit to reprint" });
  await waitFor(() => expect(unit).toBeEnabled());
  await user.click(unit);
  expect(screen.queryByRole("option", { name: /Retired tag/ })).toBeNull();
  await user.click(screen.getByRole("option", { name: "Choose a unit" }));
  await user.click(screen.getByRole("button", { name: "Next" }));
  await waitFor(() => expect(unit).toBeEnabled());
  await user.click(unit);
  await user.click(await screen.findByRole("option", { name: /Live tag/ }));
  await user.click(screen.getByRole("button", { name: "Reprint unit QR" }));
  await waitFor(() => expect(net.writes().map(({ path }) => path)).toEqual([
    "/admin/assets/91/qr", "/admin/qr-print-batches/1/items",
  ]));
});
