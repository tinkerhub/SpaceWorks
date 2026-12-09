import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it } from "vitest";
import { cleanUploadSession, http, json, mountStaff, resetUploadSession } from "../../../test/staffUploadHarness";
import { ContainerDetail } from "./ContainersPanelDetail";

beforeEach(resetUploadSession);
afterEach(cleanUploadSession);

it("gates asset QR and warranty independently and refreshes inventory after minting", async () => {
  const user = userEvent.setup();
  const net = http(({ path, method }) => {
    if (path.endsWith("/contents")) return json({
      products: [], children: [], assets: [{ id: 19, asset_tag: "A-19", product: "Clamp", status: "available" }],
    });
    if (method === "POST") return json({ id: 88 });
    return json({ svg: '<svg xmlns="http://www.w3.org/2000/svg"/>' });
  });
  const container = { id: 3, label: "Bin" };
  const view = mountStaff(<ContainerDetail container={container} canEditInventory={false} warrantyAvailable makerspaceId={7} />);
  await screen.findByText("A-19");
  expect(screen.queryByRole("button", { name: "Show QR" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Warranty" })).toBeNull();
  view.rerender(<ContainerDetail container={container} canEditInventory assetUnitsEnabled warrantyAvailable={false} makerspaceId={7} />);
  expect(screen.queryByRole("button", { name: "Warranty" })).toBeNull();
  const inventoryAssetsKey = ["inventory-assets", 1, "page", 1];
  view.client.setQueryDefaults(inventoryAssetsKey, { gcTime: Infinity });
  view.client.setQueryData(inventoryAssetsKey, { results: [] });
  await user.click(screen.getByRole("button", { name: "Show QR" }));
  await screen.findByRole("button", { name: "QR shown" });
  await waitFor(() => expect(view.client.getQueryState(inventoryAssetsKey)?.isInvalidated).toBe(true));
  expect(net.writes()[0]).toMatchObject({ path: "/admin/assets/19/qr", method: "POST" });
});
