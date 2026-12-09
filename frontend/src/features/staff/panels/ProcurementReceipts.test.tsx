import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Dialog } from "../../../components/ui";
import { cleanUploadSession, http, json, mountStaff, resetUploadSession } from "../../../test/staffUploadHarness";
import { ProcurementReceipts } from "./ProcurementReceipts";

beforeEach(resetUploadSession);
afterEach(cleanUploadSession);

it("offers a signed link and confirms receipt deletion above the edit dialog", async () => {
  const user = userEvent.setup();
  vi.spyOn(window, "open").mockReturnValue(null);
  const net = http(({ method }) => method === "DELETE"
    ? new Response(null, { status: 204 }) : json({ url: "https://private.test/receipt" }));
  const changed = vi.fn();
  mountStaff(<Dialog open title="Edit purchase" onClose={() => undefined}>
    <ProcurementReceipts itemId={1} receipts={[{
      id: 81, created_at: "2026-10-30T00:00:00Z", uploaded_by: null, uploaded_by_username: null,
    }]} onChanged={changed} />
  </Dialog>);
  await user.click(screen.getByRole("button", { name: "View" }));
  expect(await screen.findByRole("link", { name: "Open receipt" })).toHaveAttribute("href", "https://private.test/receipt");
  await user.click(screen.getByRole("button", { name: "Delete…" }));
  const confirmation = await screen.findByRole("alertdialog");
  const button = within(confirmation).getByRole("button", { name: "Delete receipt" });
  expect(button.closest("[inert]")).toBeNull();
  await user.click(button);
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(net.calls[net.calls.length - 1]).toMatchObject({ path: "/procurement/to-buy/receipts/81", method: "DELETE" });
});
