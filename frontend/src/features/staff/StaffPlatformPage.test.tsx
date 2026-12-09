import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

import type { StaffAuthUser } from "../../lib/api";
import { StaffPlatformPage } from "./StaffPlatformPage";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({ ...await importOriginal<typeof import("../../lib/api")>(), staffRequest }));
vi.mock("./PlatformSettingsPanels", () => ({ PlatformSettingsPanels: () => null }));

const pairing = "22222222-2222-2222-2222-222222222222";
const cutoverReceipt = { payload: { operation: "source_cutover" }, signer_fingerprint: "source", signature: "cutover-signature" };
const abortReceipt = { payload: { operation: "target_abort" }, signer_fingerprint: "target", signature: "abort-signature" };
const base = `/admin/makerspace/7/tenant-migration/pairings/${pairing}`;
const digest = "a".repeat(64);

function renderPlatform(path = "/admin/platform") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<MemoryRouter initialEntries={[path]}><QueryClientProvider client={client}>
    <StaffPlatformPage user={{ username: "operator" } as StaffAuthUser} onSignOut={vi.fn()} makerspaces={[]} loading={false} onSelect={vi.fn()} />
  </QueryClientProvider></MemoryRouter>);
}

beforeEach(() => { staffRequest.mockReset(); });

it("opens the target and pairing steps without a servable makerspace", async () => {
  staffRequest.mockImplementation(async (path: string, options?: RequestInit) => {
    if (path.endsWith("/deployment-identity")) return { deployment_id: "target", fingerprint: "b".repeat(64), algorithm: "ed25519", public_key: "key", age_recipient: "age1target" };
    if (path.endsWith("/pairings") && options?.method === "POST") return { id: pairing };
    return [];
  });
  const user = userEvent.setup();
  renderPlatform();
  await user.click(screen.getByRole("link", { name: "Tenant migration target" }));
  expect(await screen.findByRole("tab", { name: "Target import" })).toHaveAttribute("aria-selected", "true");
  await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/platform/tenant-migrations/imports"));
  expect(screen.queryByRole("tab", { name: "Source export" })).toBeNull();
  const archive = new File(["encrypted bytes"], "forge.age");
  await user.upload(screen.getByLabelText("Encrypted archive"), archive);
  await user.type(screen.getByLabelText("Source archive digest"), digest);
  await user.click(screen.getByRole("button", { name: "Create target import" }));
  await waitFor(() => {
    const upload = staffRequest.mock.calls.find(([path, options]) => path.endsWith("/imports") && options?.method === "POST");
    expect(upload?.[1].body.get("source_archive_digest")).toBe(digest);
    expect(upload?.[1].body.get("archive")).toEqual(archive);
  });
  await user.click(screen.getByRole("tab", { name: "Deployment pairing" }));
  await user.type(screen.getByLabelText("Migration/import job ID"), pairing);
  await user.type(screen.getByLabelText("Source tenant ID"), "7");
  await user.type(screen.getByLabelText("Archive digest"), digest);
  await user.click(screen.getByLabelText("Source deployment identity JSON"));
  await user.paste(JSON.stringify({ deployment_id: "source" }));
  await user.click(screen.getByRole("button", { name: "Pin this deployment pairing" }));

  await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/platform/tenant-migrations/pairings", {
    method: "POST", body: expect.stringContaining(`"source_tenant_id":"7"`),
  }));
  expect(staffRequest.mock.calls.some(([path]) => String(path).includes("/disclosure-closure"))).toBe(false);
});

it("archives and recovers via the pinned source URL, and can retrieve the same receipt after a remount", async () => {
  staffRequest.mockImplementation(async (path: string) => path.endsWith("/recover") ? { message: "Recovered" } : { receipt: cutoverReceipt });
  const user = userEvent.setup();
  const path = `/admin/platform?migration=source&source=7&pairing=${pairing}`;
  const archive = async () => {
    await user.click(screen.getByRole("button", { name: "Archive source or retrieve receipt…" }));
    const confirm = within(screen.getByRole("alertdialog"));
    const button = confirm.getByRole("button", { name: "Archive makerspace #7" });
    expect(button).toBeDisabled();
    await user.type(confirm.getByRole("textbox"), "makerspace #7");
    await user.click(button);
    expect(await screen.findByLabelText("Source cutover receipt")).toHaveValue(JSON.stringify(cutoverReceipt, null, 2));
  };

  const firstPage = renderPlatform("/admin/platform?migration=source");
  await user.type(screen.getByLabelText("Source makerspace ID"), "7");
  await user.type(screen.getByLabelText("Pinned pairing ID"), pairing);
  await user.click(screen.getByRole("button", { name: "Open cutover" }));
  await archive();
  firstPage.unmount();
  renderPlatform(path);
  await archive();
  expect(staffRequest.mock.calls.filter(([url]) => url === `${base}/archive-source`)).toHaveLength(2);

  await user.click(screen.getByLabelText("Target aborted receipt"));
  await user.paste(JSON.stringify(abortReceipt));
  await user.click(screen.getByRole("button", { name: "Recover source…" }));
  await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Recover makerspace #7" }));
  expect(await screen.findByText("Source makerspace recovered.")).toBeVisible();
  expect(staffRequest).toHaveBeenCalledWith(`${base}/recover`, { method: "POST", body: JSON.stringify({ receipt: abortReceipt }) });
});
