import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Queues, type HardwareRequest } from "./Queues";
import type { Makerspace } from "./shared";

const { staffRequest, issueResult } = vi.hoisted(() => ({ staffRequest: vi.fn(), issueResult: vi.fn() }));
vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

const makerspace: Makerspace = {
  id: 7, name: "Workshop", slug: "workshop", public_code: "workshop",
  telegram_group_chat_id: "", frontend_domain: null, hidden_from_central_directory: false, enabled_modules: ["containers"],
};
const accepted: HardwareRequest = {
  id: 4, status: "accepted", requester_username: "asha", requested_for: "Debugging",
  return_due_at: null, return_reminder_sent_at: null, assigned_box_id: null, assigned_box_label: null, assignment_revision: null,
  items: [{
    id: 21, product_id: 5, product_name: "Oscilloscope", storage_location: "Bench",
    tracking_mode: "quantity", requires_asset_qr: false, requested_quantity: 1, accepted_quantity: 1,
    issued_quantity: 0, returned_quantity: 0, damaged_quantity: 0, missing_quantity: 0, needs_fix_quantity: 0,
  }],
};

let queryClient: QueryClient;
let serverRow: HardwareRequest;
let issued: boolean;

beforeEach(() => {
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  serverRow = { ...accepted };
  issued = false;
  issueResult.mockReset().mockResolvedValue({});
  staffRequest.mockReset().mockImplementation(async (path: string, options?: RequestInit) => {
    if (path.includes("/accepted-requests?")) {
      return { count: issued ? 0 : 1, next: null, previous: null, results: issued ? [] : [{ ...serverRow }] };
    }
    if (path.includes("/active-loans?") || path.includes("/pending-requests?")) {
      return { count: 0, next: null, previous: null, results: [] };
    }
    if (path.includes("/qr/containers?")) return { results: [{ id: 1, code: "bin-code", label: "Kit bin" }] };
    if (path.includes("/uploads/evidence-url")) {
      return { evidence_id: 9, upload_url: "http://storage.test/evidence", fields: { key: "k" }, object_key: "k" };
    }
    if (path === "/admin/qr/resolve") return { target: { type: "asset", product_id: 5, product: "Oscilloscope", asset_tag: "OSC-01" } };
    if (path === "/admin/requests/4/assign-box") {
      serverRow = { ...serverRow, assigned_box_id: 1, assigned_box_label: "Kit bin", assignment_revision: 101 };
      return serverRow;
    }
    if (path === "/admin/requests/4/issue") {
      const result = await issueResult(JSON.parse(String(options?.body)));
      issued = true;
      return result;
    }
    throw new Error(`Unexpected staff API call: ${path}`);
  });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));
  vi.stubGlobal("matchMedia", (media: string) => ({
    matches: false, media, onchange: null, addEventListener() {}, removeEventListener() {},
    addListener() {}, removeListener() {}, dispatchEvent: () => false,
  }));
});

afterEach(() => {
  queryClient.clear();
  vi.unstubAllGlobals();
});

async function openIssue() {
  render(
    <QueryClientProvider client={queryClient}>
      <Queues makerspace={makerspace} guestOnly canIssueRequest canAssignBox canReturnRequest canReviewRequests={false} />
    </QueryClientProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Issue" }));
  return within(screen.getByRole("dialog", { name: "Issue request #4" }));
}

async function uploadPhoto() {
  const file = new File([new Uint8Array([0xff, 0xd8, 0xff])], "issue.jpg", { type: "image/jpeg" });
  fireEvent.change(screen.getByLabelText("Issue photo"), { target: { files: [file] } });
  expect(await screen.findByText("Photo uploaded")).toBeVisible();
}

async function chooseContainer() {
  fireEvent.click(await screen.findByRole("combobox", { name: "Available container" }));
  fireEvent.click(await screen.findByRole("option", { name: "Kit bin" }));
}

function handoverCalls() {
  return staffRequest.mock.calls
    .filter(([path]) => String(path).startsWith("/admin/requests/4/"))
    .map(([path, options]) => ({ path, body: JSON.parse(String(options.body)) }));
}

describe("Queues issue flow with the real handover form", () => {
  it.each([false, true])("skips assignment when no container is chosen (selected then cleared: %s)", async (toggleOff) => {
    const modal = await openIssue();
    if (toggleOff) {
      fireEvent.click(modal.getByRole("checkbox", { name: /^Use a container/ }));
      await chooseContainer();
      fireEvent.click(modal.getByRole("checkbox", { name: /^Use a container/ }));
      expect(modal.queryByLabelText("Available container")).not.toBeInTheDocument();
    }
    await uploadPhoto();
    fireEvent.change(modal.getByLabelText(/^Remark/), { target: { value: "Handed over loose." } });
    fireEvent.click(modal.getByRole("button", { name: /^Issue \d+ units?$/ }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(handoverCalls()).toEqual([{
      path: "/admin/requests/4/issue",
      body: { evidence_id: 9, remark: "Handed over loose.", rejects: [], asset_qr_payloads: [], issue_quantities: { 21: 1 }, short_reason: "", expected_box_id: null, expected_assignment_revision: null },
    }]);
    expect(issueResult).toHaveBeenCalledTimes(1);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("lets a container-only role assign without issue or evidence access", async () => {
    render(<QueryClientProvider client={queryClient}>
      <Queues makerspace={makerspace} guestOnly canAssignBox canReturnRequest={false} canReviewRequests={false} canViewEvidence={false} />
    </QueryClientProvider>);
    fireEvent.click(await screen.findByRole("button", { name: "Assign container" }));
    expect(screen.queryByRole("button", { name: "Issue" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "History" })).not.toBeInTheDocument();
    await chooseContainer();
    expect(staffRequest).toHaveBeenCalledWith("/admin/qr/containers?makerspace_id=7&page_size=1000");
    expect(staffRequest.mock.calls.some(([path]) => path.includes("/admin/makerspace/7/containers"))).toBe(false);
    const modal = within(screen.getByRole("dialog", { name: "Assign container to request #4" }));
    fireEvent.click(modal.getByRole("button", { name: "Assign container" }));
    await waitFor(() => expect(handoverCalls()).toEqual([{ path: "/admin/requests/4/assign-box", body: { box_id: 1, capture_source: "list" } }]));
  });

  it("blocks issue without evidence access", async () => {
    render(<QueryClientProvider client={queryClient}>
      <Queues makerspace={makerspace} guestOnly canIssueRequest canAssignBox={false} canReturnRequest={false} canReviewRequests={false} canViewEvidence={false} />
    </QueryClientProvider>);
    expect(await screen.findByRole("button", { name: "Issue" })).toBeDisabled();
    expect(screen.getByText("Issue requires evidence upload access.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Assign container" })).not.toBeInTheDocument();
  });

  it("posts an intentional short handover and trims its reason", async () => {
    serverRow = { ...accepted, items: [{ ...accepted.items[0], requested_quantity: 2, accepted_quantity: 2 }] };
    const modal = await openIssue();
    await uploadPhoto();
    const qty = modal.getByRole("spinbutton", { name: "Handing over Oscilloscope" });
    expect(qty).toHaveValue(2);
    expect(qty).toHaveAttribute("max", "2");
    fireEvent.change(qty, { target: { value: "0" } });
    fireEvent.click(modal.getByRole("button", { name: "Issue 0 units" }));
    expect(handoverCalls()).toEqual([]);
    fireEvent.change(qty, { target: { value: "1" } });
    const reason = modal.getByLabelText("Reason for giving fewer");
    fireEvent.change(reason, { target: { value: "  " } });
    fireEvent.click(modal.getByRole("button", { name: "Issue 1 unit" }));
    expect(handoverCalls()).toEqual([]);
    fireEvent.change(reason, { target: { value: "  Borrower only needs one  " } });
    fireEvent.click(modal.getByRole("button", { name: "Issue 1 unit" }));
    await waitFor(() => expect(issueResult).toHaveBeenCalledWith(expect.objectContaining({
      issue_quantities: { 21: 1 }, short_reason: "Borrower only needs one", expected_box_id: null,
    })));
  });

  it("locks a successful container assignment and preserves photo, scans and remark for issue retry", async () => {
    serverRow = { ...accepted, items: [{ ...accepted.items[0], tracking_mode: "individual", requires_asset_qr: true }] };
    issueResult.mockRejectedValueOnce(new Error("Issue temporarily unavailable."));
    const modal = await openIssue();
    fireEvent.click(modal.getByRole("checkbox", { name: /^Use a container/ }));
    await chooseContainer();
    await uploadPhoto();
    fireEvent.change(modal.getByLabelText(/^Remark/), { target: { value: "Probe included; checked at desk." } });
    fireEvent.change(modal.getByLabelText(/^Asset QR code/), { target: { value: "asset-payload" } });
    fireEvent.click(modal.getByRole("button", { name: "Add code" }));
    expect(await modal.findByText("Asset QR codes (1/1)")).toBeVisible();
    fireEvent.click(modal.getByRole("button", { name: /^Issue \d+ units?$/ }));
    await modal.findByText("Confirm the physical label on Kit bin.");
    fireEvent.click(modal.getByRole("button", { name: "Enter code manually" }));
    fireEvent.change(modal.getByLabelText("Container code"), { target: { value: "bin-code" } });
    fireEvent.click(modal.getByRole("button", { name: /^Issue \d+ units?$/ }));

    expect(await modal.findByText(/Container assigned, but issue failed: Issue temporarily unavailable/)).toBeVisible();
    await waitFor(() => expect(modal.getByRole("button", { name: /^Issue \d+ units?$/ })).toBeEnabled());
    // Assignment also refetches the queue with a changed row. The open form must stay intact.
    await waitFor(() => expect(queryClient.getQueryData<{ results: HardwareRequest[] }>(["accepted", 7, 1, 24, ""])?.results[0].assigned_box_id).toBe(1));
    const toggle = modal.getByRole("checkbox", { name: /^Use a container/ });
    expect(toggle).toBeChecked();
    expect(toggle).toBeDisabled();
    expect(modal.getByText(/Confirm the physical label/)).toHaveTextContent("Kit bin");
    expect(modal.queryByLabelText("Available container")).not.toBeInTheDocument();
    expect(modal.getByText("Photo uploaded")).toBeVisible();
    expect(modal.getByText("Asset QR codes (1/1)")).toBeVisible();
    expect(modal.getByRole("button", { name: "Remove OSC-01" })).toBeEnabled();
    expect(modal.getByLabelText(/^Remark/)).toHaveValue("Probe included; checked at desk.");
    const issueBody = {
      evidence_id: 9, remark: "Probe included; checked at desk.", rejects: [], asset_qr_payloads: ["asset-payload"],
      issue_quantities: { 21: 1 }, short_reason: "", expected_box_id: 1, expected_assignment_revision: 101,
      box_code: "bin-code", capture_source: "manual",
    };
    expect(handoverCalls()).toEqual([
      { path: "/admin/requests/4/assign-box", body: { box_id: 1, capture_source: "list" } },
      { path: "/admin/requests/4/issue", body: issueBody },
    ]);

    fireEvent.click(modal.getByRole("button", { name: /^Issue \d+ units?$/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(handoverCalls()).toEqual([
      { path: "/admin/requests/4/assign-box", body: { box_id: 1, capture_source: "list" } },
      { path: "/admin/requests/4/issue", body: issueBody },
      { path: "/admin/requests/4/issue", body: issueBody },
    ]);
    expect(issueResult).toHaveBeenCalledTimes(2);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(staffRequest.mock.calls.filter(([path]) => String(path).includes("/uploads/evidence-url"))).toHaveLength(1);
    expect(staffRequest.mock.calls.filter(([path]) => path === "/admin/qr/resolve")).toHaveLength(1);
  });
});
