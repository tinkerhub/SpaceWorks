import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { DetailDrawer, Dialog } from "../../components/ui";
import { cleanUploadSession, http, json, mountStaff, resetUploadSession } from "../../test/staffUploadHarness";
import { WarrantyDocuments } from "./WarrantyDocuments";

beforeEach(resetUploadSession);
afterEach(cleanUploadSession);

it.each([Dialog, DetailDrawer])("opens and removes a signed warranty document in an overlay %#", async (Overlay) => {
  const user = userEvent.setup();
  const popup = vi.spyOn(window, "open").mockReturnValue(null);
  const net = http(({ method }) => method === "DELETE"
    ? new Response(null, { status: 204 }) : json({ url: "https://private.test/warranty" }));
  const changed = vi.fn();
  mountStaff(<Overlay open title="Manage warranty" onClose={() => undefined}>
    <WarrantyDocuments warrantyId={1} disabled={false} documents={[{
      id: 81, original_filename: "proof.pdf", content_type: "application/pdf",
      size_bytes: 125, created_at: "2026-10-30T00:00:00Z",
    }]} onChanged={changed} />
  </Overlay>);
  await user.click(screen.getByRole("button", { name: "View" }));
  const link = await screen.findByRole("link", { name: "Open document" });
  expect(link).toHaveAttribute("href", "https://private.test/warranty");
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(popup).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Remove…" }));
  const button = within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove document" });
  expect(button.closest("[inert]")).toBeNull();
  await user.click(button);
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(net.writes()).toMatchObject([{ path: "/admin/warranty/documents/81", method: "DELETE" }]);
});
