import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it } from "vitest";
import { cleanUploadSession, http, json, mountStaff, resetUploadSession } from "../../../test/staffUploadHarness";
import { StockTransferPanel } from "./StockTransferPanel";
import type { Makerspace } from "./shared";

const home: Makerspace = {
  id: 7, slug: "forge", name: "Forge", public_code: "forge", enabled_modules: ["stock_transfers"],
  telegram_group_chat_id: "", frontend_domain: null, hidden_from_central_directory: false,
};
const disabled: Makerspace = {
  id: 8, slug: "studio", name: "Studio", public_code: "studio", enabled_modules: [],
  telegram_group_chat_id: "", frontend_domain: null, hidden_from_central_directory: false,
};
beforeEach(resetUploadSession);
afterEach(cleanUploadSession);

it("reuses a retry key and gives a second identical transfer its own key", async () => {
  const user = userEvent.setup();
  const sent: unknown[] = [];
  const net = http(({ path, method, body }) => {
    if (method === "POST") {
      sent.push(body.idempotency_key);
      return sent.length === 1 ? json({ detail: "Try again" }, 503) : json({ id: sent.length }, 201);
    }
    if (path.includes("/inventory?")) return json({ results: [
      { id: 1, name: "Clamps", tracking_mode: "quantity", available_quantity: 5 },
      { id: 2, name: "Drill", tracking_mode: "individual", available_quantity: 2 },
    ] });
    return json({ results: [] });
  });
  const hidden = { ...home, id: 9, slug: "hidden", name: "Hidden lab", superadmin_access_enabled: false };
  mountStaff(<StockTransferPanel makerspace={home} makerspaces={[home, disabled, hidden]} isSuperadmin />);

  const fill = async () => {
    await user.click(screen.getAllByRole("button", { name: "New transfer" })[0]);
    const view = within(await screen.findByRole("dialog", { name: "New transfer" }));
    await user.click(view.getByRole("combobox", { name: "Destination makerspace" }));
    expect(screen.queryByRole("option", { name: "Studio" })).toBeNull();
    expect(screen.queryByRole("option", { name: "Hidden lab" })).toBeNull();
    await user.click(screen.getByRole("option", { name: "Forge" }));
    const picker = view.getByRole("combobox", { name: "Product for transfer line 1" });
    await waitFor(() => expect(picker).toBeEnabled());
    await user.click(picker);
    expect(screen.queryByRole("option", { name: /Drill/ })).toBeNull();
    await user.click(await screen.findByRole("option", { name: /Clamps/ }));
    await user.type(view.getByRole("textbox", { name: "Reason" }), "Workshop");
    await user.click(view.getByRole("button", { name: "Create transfer" }));
  };
  await fill();
  await waitFor(() => expect(sent).toHaveLength(1));
  const retry = screen.getByRole("button", { name: "Create transfer" });
  await waitFor(() => expect(retry).toBeEnabled());
  await user.click(retry);
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await fill();
  await waitFor(() => expect(net.writes()).toHaveLength(3));
  expect(sent[0]).toMatch(/^[0-9a-f-]{36}$/);
  expect(sent[1]).toBe(sent[0]);
  expect(sent[2]).not.toBe(sent[0]);
});
