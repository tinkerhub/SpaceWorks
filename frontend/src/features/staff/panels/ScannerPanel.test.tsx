import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

import { StructuredApiError } from "../../../lib/api";
import { ScannerPanel } from "./ScannerPanel";
import type { Makerspace } from "./shared";

const makerspace = { id: 7, name: "Lab", public_code: "lab", slug: "lab" } as Makerspace;

function renderPanel(isSuperadmin = false, spaces = [makerspace]) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <ScannerPanel makerspace={makerspace} isSuperadmin={isSuperadmin} makerspaces={spaces} />
    </QueryClientProvider>,
  );
}

async function resolveWith(status: number) {
  staffRequest.mockImplementation(async (path: string) => {
    if (path === "/admin/qr/resolve") throw new StructuredApiError(status, { detail: "You do not have permission to perform this action." });
    if (path === "/auth/me") return { makerspaces: [] };
    return { results: [] };
  });
  renderPanel();
  fireEvent.change(screen.getByLabelText("QR payload"), { target: { value: "SW:abc123" } });
  fireEvent.click(screen.getByRole("button", { name: "Resolve" }));
}

beforeEach(() => {
  staffRequest.mockReset();
});

describe("ScannerPanel QR resolve errors", () => {
  it("shows a tenant-origin 403 as an unrecognised code, not a permission error", async () => {
    await resolveWith(403);

    expect(await screen.findByText("QR code not recognised on this site.")).toBeVisible();
    expect(screen.queryByText(/permission/i)).not.toBeInTheDocument();
  });

  it("says the same for a 404", async () => {
    await resolveWith(404);

    expect(await screen.findByText("QR code not recognised on this site.")).toBeVisible();
  });
});

describe("ScannerPanel revoke", () => {
  it("shows the revoked QR from the revoke response instead of re-resolving", async () => {
    const qr = { id: 5, makerspace: 7, payload: "SW:abc123", status: "active" };
    staffRequest.mockImplementation(async (path: string) => {
      if (path === "/admin/qr/resolve") return { qr, target: { type: "box", id: 3, label: "Bin", code: "BX-1" }, allowed_actions: ["revoke"] };
      if (path === "/admin/qr/5/revoke") return { ...qr, status: "revoked" };
      if (path === "/auth/me") return { makerspaces: [] };
      return { results: [] };
    });
    renderPanel();
    fireEvent.change(screen.getByLabelText("QR payload"), { target: { value: "SW:abc123" } });
    fireEvent.click(screen.getByRole("button", { name: "Resolve" }));
    fireEvent.click(await screen.findByRole("button", { name: "Revoke QR…" }));
    fireEvent.click(await screen.findByRole("button", { name: "Revoke QR" }));

    expect(await screen.findByText("Revoked")).toBeVisible();
    expect(screen.queryByText("Active")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Revoke QR…" })).not.toBeInTheDocument();
    expect(staffRequest.mock.calls.filter(([path]) => path === "/admin/qr/resolve")).toHaveLength(1);
  });
});

it("hides container contents when the resolved QR's makerspace has the module off", async () => {
  const user = userEvent.setup();
  staffRequest.mockImplementation(async (path: string) => path === "/admin/qr/resolve" ? {
    qr: { id: 5, makerspace: 7, status: "active" },
    target: { type: "box", id: 3, label: "Bin", code: "BX-1" }, allowed_actions: ["contents"],
  } : { makerspaces: [] });
  renderPanel();
  await user.type(screen.getByLabelText("QR payload"), "SW:abc123");
  await user.click(screen.getByRole("button", { name: "Resolve" }));
  expect(await screen.findByText("Container: Bin")).toBeVisible();
  expect(screen.queryByRole("button", { name: "View contents" })).toBeNull();
});

it("only offers quantity products without a conflicting active QR for rebind", async () => {
  const user = userEvent.setup();
  let name = "Old label";
  staffRequest.mockImplementation(async (path: string) => {
    if (path === "/auth/me") return { makerspaces: [{ id: 7, actions: ["manage_qr", "edit_inventory"] }] };
    if (path === "/admin/qr/5/rebind-target") {
      name = "New label";
      return { qr: { id: 5, makerspace: 7, payload: "SW:abc123", status: "active" }, target: { type: "product", id: 3, name } };
    }
    if (path === "/admin/qr/resolve") return {
      qr: { id: 5, makerspace: 7, status: "active" },
      target: { type: "product", id: 3, name }, allowed_actions: [],
    };
    return { results: [
      { id: 3, name: "Current tool", tracking_mode: "quantity", active_qr_id: 5 },
      { id: 4, name: "Unit tool", tracking_mode: "individual" },
      { id: 6, name: "Already labelled", tracking_mode: "quantity", active_qr_id: 8 },
    ] };
  });
  renderPanel();
  await user.type(screen.getByLabelText("QR payload"), "SW:abc123");
  await user.click(screen.getByRole("button", { name: "Resolve" }));
  await user.click(await screen.findByRole("button", { name: "Rename & rebind" }));
  const target = screen.getByRole("combobox", { name: "Target product" });
  await waitFor(() => expect(target).toBeEnabled());
  await user.click(target);
  expect(screen.getByRole("option", { name: "Current tool" })).toBeVisible();
  expect(screen.queryByRole("option", { name: /Unit tool|Already labelled/ })).toBeNull();
  await user.click(screen.getByRole("option", { name: "Current tool" }));
  await user.type(screen.getByRole("textbox", { name: "Rename target" }), "New label");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Product: New label")).toBeVisible();
  expect(staffRequest).toHaveBeenCalledWith("/admin/qr/5/rebind-target", {
    method: "POST", body: JSON.stringify({ target_type: "product", target_id: 3, new_name: "New label" }),
  });
});

it.each([
  ["makerspace", "available", false],
  ["platform", "issued", false],
  ["platform", "available", true],
] as const)("offers a move only from a platform session for an available unit (%s, %s)", async (scopeKind, status, allowed) => {
  const user = userEvent.setup();
  let spaceId = 7;
  let tag = "UNIT-3";
  staffRequest.mockImplementation(async (path: string) => {
    if (path === "/auth/me") return { makerspaces: [], staff_context: { scope_kind: scopeKind } };
    if (path.includes("/inventory")) return { results: [{ id: 21, name: "Destination meter", tracking_mode: "individual" }] };
    if (path === "/admin/qr/5/rebind-target") { spaceId = 8; tag = "NEW-3"; }
    return {
      qr: { id: 5, makerspace: spaceId, payload: "SW:abc123", status: "active" },
      target: { type: "asset", id: 3, product: "Meter", asset_tag: tag, status }, allowed_actions: [],
    };
  });
  renderPanel(true, [
    makerspace, { ...makerspace, id: 8, name: "Enabled", enabled_modules: ["qr_management"] },
    { ...makerspace, id: 9, name: "Disabled", enabled_modules: [] },
  ]);
  await user.type(screen.getByLabelText("QR payload"), "SW:abc123");
  await user.click(screen.getByRole("button", { name: "Resolve" }));
  await screen.findByText("Asset: UNIT-3 · Meter");
  if (!allowed) {
    expect(screen.queryByRole("button", { name: "Move to makerspace" })).toBeNull();
    return;
  }
  await user.click(await screen.findByRole("button", { name: "Move to makerspace" }));
  await user.click(screen.getByRole("combobox", { name: "Destination makerspace" }));
  expect(screen.getByRole("option", { name: "Enabled" })).toBeVisible();
  expect(screen.queryByRole("option", { name: "Disabled" })).toBeNull();
  await user.click(screen.getByRole("option", { name: "Enabled" }));
  const destination = screen.getByRole("combobox", { name: "Destination product" });
  await waitFor(() => expect(destination).toBeEnabled());
  await user.click(destination);
  await user.click(await screen.findByRole("option", { name: "Destination meter" }));
  await user.type(screen.getByRole("textbox", { name: "New asset tag" }), "NEW-3");
  await user.click(screen.getByRole("button", { name: "Move" }));
  expect(await screen.findByText("Asset: NEW-3 · Meter")).toBeVisible();
  expect(staffRequest).toHaveBeenCalledWith("/admin/qr/5/rebind-target", {
    method: "POST", body: JSON.stringify({ target_type: "asset", target_id: 3, destination_makerspace_id: 8, destination_product_id: 21, new_name: "NEW-3" }),
  });
});

it.each(["product", "asset"] as const)("does not use the selected space's override for a hidden space's %s QR", async (type) => {
  staffRequest.mockImplementation(async (path: string) => {
    if (path === "/auth/me") return { makerspaces: [{ id: 8, actions: ["view_inventory"] }], staff_context: { scope_kind: "platform" } };
    if (path === "/admin/qr/resolve") return {
      qr: { id: 5, makerspace: 8, status: "active" }, allowed_actions: ["view"],
      target: { type, id: 3, name: "Meter", product: "Meter", asset_tag: "UNIT-3", status: "available" },
    };
    return { results: [] };
  });
  renderPanel(true, [
    { ...makerspace, enabled_modules: ["qr_management"] },
    { ...makerspace, id: 8, superadmin_access_enabled: false },
  ]);
  fireEvent.change(screen.getByLabelText("QR payload"), { target: { value: "SW:abc123" } });
  fireEvent.click(screen.getByRole("button", { name: "Resolve" }));

  expect(await screen.findByText(type === "product" ? "Product: Meter" : "Asset: UNIT-3 · Meter")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Rename & rebind" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Move to makerspace" })).toBeNull();
});
