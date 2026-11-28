import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { HardwareRequest } from "./Queues";
import { RequestList } from "./QueuesList";

const base: HardwareRequest = {
  id: 21,
  status: "pending_approval",
  requester_username: "member_anon",
  requester_display: "Grace Visitor",
  requester_contact_email: "grace@example.test",
  requested_for: "Soldering practice",
  return_due_at: null,
  return_reminder_sent_at: null,
  items: [{
    id: 1, product_id: 3, product_name: "Soldering iron", storage_location: "", tracking_mode: "quantity",
    requires_asset_qr: false, requested_quantity: 1, accepted_quantity: 0, issued_quantity: 0, returned_quantity: 0,
    damaged_quantity: 0, missing_quantity: 0, needs_fix_quantity: 0,
  }],
};

const accountLess: HardwareRequest = { ...base, requester_contact_verified: false };
const member: HardwareRequest = { ...base, id: 22, requester_contact_verified: true };
const checkedIn: HardwareRequest = {
  ...base,
  id: 23,
  requester_contact_email: "",
  requester_contact_verified: false,
  checkin_purpose: "Working on a project",
  checkin_project_name: "Metrocard",
  checkin_verified_at: "2026-11-20T10:00:00Z",
};

beforeEach(() => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: false, media: query, onchange: null,
    addEventListener: () => undefined, removeEventListener: () => undefined,
    addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function rowFor(id: number) {
  return screen.getAllByRole("row").find((tableRow) => within(tableRow).queryByText(`#${id}`)) as HTMLElement;
}

describe("unverified account-less contact", () => {
  it("marks only the account-less request, in words", () => {
    render(<RequestList rows={[accountLess, member, checkedIn]} label="Pending review" actions={() => null} />);

    expect(within(rowFor(21)).getByText("Unverified contact")).toBeInTheDocument();
    expect(within(rowFor(22)).queryByText("Unverified contact")).toBeNull();
    expect(within(rowFor(23)).queryByText("Unverified contact")).toBeNull();
  });

  it("marks a check-in request in its row, not only in the drawer", () => {
    render(<RequestList rows={[accountLess, member, checkedIn]} label="Pending review" actions={() => null} />);

    expect(within(rowFor(23)).getByText("Checked in")).toBeInTheDocument();
    expect(within(rowFor(21)).queryByText("Checked in")).toBeNull();
    expect(within(rowFor(22)).queryByText("Checked in")).toBeNull();
  });

  it("repeats the mark in the request drawer for the account-less request only", () => {
    render(<RequestList rows={[accountLess, checkedIn]} label="Pending review" actions={() => null} />);

    fireEvent.click(screen.getByRole("button", { name: "Details for request #21" }));
    const drawer = screen.getByRole("dialog", { name: "Request #21" });
    expect(within(drawer).getByText("Unverified contact")).toBeInTheDocument();
    fireEvent.click(within(drawer).getByRole("button", { name: "Close" }));

    fireEvent.click(screen.getByRole("button", { name: "Details for request #23" }));
    const checkinDrawer = screen.getByRole("dialog", { name: "Request #23" });
    expect(within(checkinDrawer).getByText(/Working on a project/)).toBeInTheDocument();
    expect(within(checkinDrawer).queryByText("Unverified contact")).toBeNull();
  });
});
