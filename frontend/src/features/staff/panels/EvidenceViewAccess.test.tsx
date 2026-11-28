import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DirectLoanList, type DirectLoan } from "../DirectLoanList";
import type { HardwareRequest } from "./Queues";
import { RequestDetailDrawer } from "./QueuesRequestDetail";
import { ReturnRequestModal } from "./QueuesReturnRequestModal";

// Opening a stored photo is gated on UPLOAD_EVIDENCE (`/admin/evidence/<id>`, a Hard Rule
// in CLAUDE.md). A reviewer without it must not be offered a photo that can only fail.
const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

const item = {
  id: 21, product_id: 5, product_name: "Oscilloscope", storage_location: "", tracking_mode: "quantity",
  requires_asset_qr: false, requested_quantity: 1, accepted_quantity: 1, issued_quantity: 1,
  returned_quantity: 0, damaged_quantity: 0, missing_quantity: 0, needs_fix_quantity: 0,
};
const issued = {
  id: 4, status: "issued", requester_username: "asha", requested_for: "Debugging", return_due_at: null,
  return_reminder_sent_at: null, assigned_box_id: null, assigned_box_label: null, items: [item],
  issue_evidence_id: 9, return_evidence_ids: [12],
} as HardwareRequest;
const loan: DirectLoan = {
  id: 11, public_token: "tok", status: "returned", target_label: "Handout #11", due_at: null,
  issued_by: { username: "desk", role: "staff" }, borrower_name: "Borrower", issue_evidence_id: 5,
  return_evidence_id: 6, items: [{ product_name: "Multimeter", quantity: 1 }],
};
const evidenceCalls = () => staffRequest.mock.calls.filter(([path]) => String(path).startsWith("/admin/evidence/"));

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockResolvedValue({ url: "http://storage.test/photo" });
});

describe("evidence photos follow upload_evidence", () => {
  it("offers request photos only to an actor who can open them", () => {
    const { unmount } = render(<RequestDetailDrawer row={issued} canViewAudit={false} onClose={() => {}} />);
    expect(screen.getByRole("button", { name: "View issue photo" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "View return photo" })).toBeInTheDocument();
    unmount();

    render(<RequestDetailDrawer row={issued} canViewAudit={false} canViewEvidence={false} onClose={() => {}} />);
    expect(screen.queryByRole("button", { name: /View (issue|return) photo/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Evidence" })).not.toBeInTheDocument();
  });

  it("shows direct-handout photos as on file without the buttons", () => {
    render(<DirectLoanList loans={[loan]} canViewEvidence={false} />);
    expect(screen.queryByRole("button", { name: /View (issue|return) photo/ })).not.toBeInTheDocument();
    expect(screen.getAllByText("On file").length).toBeGreaterThan(0);
  });

  it("fetches the comparison issue photo on return only when it can be opened", async () => {
    const props = { row: issued, open: true, pending: false, error: "", onClose: () => {}, onSubmit: () => {}, makerspaceId: 7 };
    const { unmount } = render(<ReturnRequestModal {...props} />);
    await waitFor(() => expect(evidenceCalls()).toHaveLength(1));
    unmount();
    staffRequest.mockClear();

    render(<ReturnRequestModal {...props} canViewEvidence={false} />);
    expect((await screen.findAllByText(/Return photo/)).length).toBeGreaterThan(0);
    expect(evidenceCalls()).toHaveLength(0);
  });
});
