import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { HardwareRequest } from "./Queues";
import { AssignIssueModal } from "./QueuesAssignIssueModal";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

const row: HardwareRequest = {
  id: 4, status: "accepted", requester_username: "asha", requested_for: "Debugging", return_due_at: null,
  return_reminder_sent_at: null, assigned_box_id: null, assigned_box_label: null,
  items: [{
    id: 21, product_id: 5, product_name: "Oscilloscope", storage_location: "", tracking_mode: "individual",
    requires_asset_qr: true, requested_quantity: 2, accepted_quantity: 2, issued_quantity: 0,
    returned_quantity: 0, damaged_quantity: 0, missing_quantity: 0, needs_fix_quantity: 0,
  }],
};

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (path: string, init?: { body?: string }) => {
    if (path.includes("/uploads/evidence-url")) return { evidence_id: 9, upload_url: "http://storage.test/evidence", fields: { key: "k" }, object_key: "k" };
    if (path === "/admin/qr/resolve") {
      const payload = JSON.parse(init?.body ?? "{}").payload as string;
      return { target: { type: "asset", asset_tag: payload === "unit-a" ? "OSC-A" : "OSC-B" } };
    }
    return {};
  });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function setUp(onSubmit = vi.fn()) {
  render(<AssignIssueModal row={row} open pending={false} error="" onClose={() => {}} onSubmit={onSubmit} makerspaceId={7} />);
  const file = new File([new Uint8Array([0xff, 0xd8, 0xff])], "handover.jpg", { type: "image/jpeg" });
  fireEvent.change(screen.getByLabelText("Issue photo"), { target: { files: [file] } });
  expect(await screen.findByText("Photo uploaded")).toBeVisible();
  for (const code of ["unit-a", "unit-b"]) {
    fireEvent.change(screen.getByLabelText(/^Asset QR code/), { target: { value: code } });
    fireEvent.click(screen.getByRole("button", { name: "Add code" }));
  }
  expect(await screen.findByText("Asset QR codes (2/2)")).toBeVisible();
  return onSubmit;
}

async function markBroken(tag: string, option: string) {
  fireEvent.click(await screen.findByRole("combobox", { name: `Condition of ${tag}` }));
  fireEvent.click(await screen.findByRole("option", { name: option }));
}

describe("AssignIssueModal per-unit broken reject", () => {
  it("sends a broken unit as a reject by its QR and issues the rest", async () => {
    const onSubmit = await setUp();
    await markBroken("OSC-B", "Broken: fix shelf");

    fireEvent.click(screen.getByRole("button", { name: /^Issue \d+ units?$/ }));

    expect(onSubmit).toHaveBeenCalledExactlyOnceWith({
      boxCode: "", evidenceId: 9, remark: "Issued from staff app.",
      rejects: [{ asset_qr_payload: "unit-b", disposition: "needs_fix" }],
      assetQrPayloads: ["unit-a"],
    });
  });

  it("refuses to issue when every scanned unit is marked broken", async () => {
    const onSubmit = await setUp();
    await markBroken("OSC-A", "Broken: remove from inventory");
    await markBroken("OSC-B", "Broken: remove from inventory");

    fireEvent.click(screen.getByRole("button", { name: /^Issue \d+ units?$/ }));

    expect(screen.getByText("Every unit is marked broken, so nothing would be issued.")).toBeVisible();
    expect(onSubmit).not.toHaveBeenCalled();
  });
});
