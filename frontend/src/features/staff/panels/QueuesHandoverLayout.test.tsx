import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { DirectLoan } from "../DirectLoanList";
import { DirectLoanReturnModal } from "../DirectLoanReturnModal";
import type { HardwareRequest } from "./Queues";
import { AssignIssueModal } from "./QueuesAssignIssueModal";
import { ReturnRequestModal } from "./QueuesReturnRequestModal";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

const item = {
  id: 21, product_id: 5, product_name: "Oscilloscope", storage_location: "", tracking_mode: "quantity",
  requires_asset_qr: false, requested_quantity: 3, accepted_quantity: 3, issued_quantity: 0,
  returned_quantity: 0, damaged_quantity: 0, missing_quantity: 0, needs_fix_quantity: 0,
};
const accepted: HardwareRequest = {
  id: 4, status: "accepted", requester_username: "asha", requested_for: "Debugging", return_due_at: null,
  return_reminder_sent_at: null, assigned_box_id: null, assigned_box_label: null, items: [item],
};
const issued: HardwareRequest = {
  ...accepted, status: "issued", assigned_box_id: 1, assigned_box_label: "Kit bin", items: [{ ...item, issued_quantity: 3 }],
};

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (path: string) => {
    if (path.includes("/containers")) return { results: [{ id: 1, code: "bin-code", label: "Kit bin" }] };
    if (path.includes("/uploads/evidence-url")) return { evidence_id: 9, upload_url: "http://storage.test/evidence", fields: { key: "k" }, object_key: "k" };
    return {};
  });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const before = (first: Element, second: Element) =>
  expect(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

async function uploadPhoto(label: string) {
  const file = new File([new Uint8Array([0xff, 0xd8, 0xff])], "handover.jpg", { type: "image/jpeg" });
  fireEvent.change(screen.getByLabelText(label), { target: { files: [file] } });
  expect(await screen.findByText("Photo uploaded")).toBeVisible();
}

describe("AssignIssueModal layout", () => {
  it("orders items, asset scans, container, photo, then remark", () => {
    const row = { ...accepted, items: [item, { ...item, id: 22, product_name: "Probe", tracking_mode: "individual", requires_asset_qr: true, accepted_quantity: 1 }] };
    render(<AssignIssueModal row={row} open pending={false} error="" onClose={() => {}} onSubmit={() => {}} makerspaceId={7} />);

    const items = screen.getByRole("heading", { name: "Items" });
    const scans = screen.getByRole("heading", { name: "Asset QR codes (0/1)" });
    const container = screen.getByRole("checkbox", { name: /^Use a container/ });
    const photo = screen.getByLabelText("Issue photo");
    const remark = screen.getByLabelText(/^Remark/);
    before(items, scans);
    before(scans, container);
    before(container, photo);
    before(photo, remark);
  });

  it("lists what is still missing and names how many units go out", async () => {
    const row = { ...accepted, items: [item, { ...item, id: 22, product_name: "Probe", tracking_mode: "individual", requires_asset_qr: true, accepted_quantity: 2 }] };
    render(<AssignIssueModal row={row} open pending={false} error="" onClose={() => {}} onSubmit={() => {}} makerspaceId={7} />);

    expect(screen.getByText("Before issuing: upload an issue photo, scan 2 more asset QR codes.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Issue 5 units" })).toBeEnabled();
    fireEvent.change(screen.getByLabelText("Reject as broken"), { target: { value: "1" } });
    expect(screen.getByRole("button", { name: "Issue 4 units" })).toBeVisible();
    fireEvent.click(screen.getByRole("combobox", { name: "Send broken units to" }));
    expect(await screen.findByRole("option", { name: "Remove from inventory" })).toBeVisible();
  });

  it("reads ready once the photo is in", async () => {
    render(<AssignIssueModal row={accepted} open pending={false} error="" onClose={() => {}} onSubmit={() => {}} makerspaceId={7} />);

    expect(screen.getByText("Before issuing: upload an issue photo.")).toBeVisible();
    await uploadPhoto("Issue photo");
    expect(screen.getByText("Ready to issue.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Issue 3 units" })).toBeEnabled();
  });
});

describe("Return flows share one order and wording", () => {
  it("request return: container, outcomes, photo, remark, with the accountability caption", () => {
    render(<ReturnRequestModal row={issued} open pending={false} error="" onClose={() => {}} onSubmit={() => {}} makerspaceId={7} />);

    const container = screen.getByText("Container");
    const outcomes = screen.getByRole("heading", { name: "Return outcomes" });
    const caption = screen.getByText(/Damaged or missing units are recorded against the borrower/);
    const photo = screen.getByLabelText("Return photo");
    const remark = screen.getByLabelText(/^Return remark/);
    before(container, outcomes);
    before(outcomes, caption);
    before(caption, photo);
    before(photo, remark);
    expect(screen.getByRole("button", { name: "Record return" })).toBeVisible();
  });

  it("direct handout return: scan, outcomes, photo, remark, with the accountability caption", () => {
    const loan: DirectLoan = {
      id: 3, public_token: "t", status: "checked_out", target_label: "Scope loan", due_at: null, issued_by: null,
      items: [{ product_name: "Oscilloscope", quantity: 2 }],
      return_items: [{ item_id: 21, product_name: "Oscilloscope", tracking_mode: "quantity", remaining_quantity: 2, assets: [] }],
    };
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DirectLoanReturnModal
          loan={loan} makerspaceId={7} evidenceId={null} notes="" qrPayload="" pending={false} error=""
          onEvidenceUploaded={() => {}} onNotesChange={() => {}} onQrPayloadChange={() => {}} onCancel={() => {}} onSubmit={() => {}}
        />
      </QueryClientProvider>,
    );

    const scan = screen.getByLabelText(/^Return QR scan/);
    const outcomes = screen.getByText("Return outcomes");
    const caption = screen.getByText(/Damaged or missing units are recorded against the borrower/);
    const photo = screen.getByLabelText("Return photo");
    const remark = screen.getByLabelText(/^Return remark/);
    before(scan, outcomes);
    before(outcomes, caption);
    before(caption, photo);
    before(photo, remark);
    expect(screen.getByText("Still needed: a return photo, a return remark.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Record return" })).toBeDisabled();
  });
});
