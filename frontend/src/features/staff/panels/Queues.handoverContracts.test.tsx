import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { Queues } from "./Queues";
import {
  field, containers, countedRequest, dialog, endHardwareTest, hardwareHttp, held, json,
  maker, mountHardware, page, queueAction, release, requestA, scanAsset,
  setValue, startHardwareTest, uploadPhoto, waitForChoice,
} from "../../../test/hardwareOwnershipHarness";

beforeEach(startHardwareTest);
afterEach(endHardwareTest);
const panel = () => <Queues makerspace={maker} guestOnly={false} canIssueRequest canAssignBox canReturnRequest canReviewRequests />;

function confirmPhysicalLabel() {
  fireEvent.click(dialog().getByRole("button", { name: "Enter code manually" }));
  setValue("Container code", "BOX-A");
}

it.each([404, 405])("assigns and issues with the 1.0.0 container codes when the picker returns %s", async (status) => {
  const legacy = { ...countedRequest, assignment_revision: undefined };
  const net = hardwareHttp((call) => call.path.includes("/qr/containers?")
    ? json({ detail: "Picker unavailable" }, status) : call.path.endsWith("/assign-box")
    ? json({ assigned_box_id: 31, assigned_box_label: "Blue container" }) : undefined, [legacy]);
  mountHardware(panel());
  await screen.findByText("Borrower A");
  queueAction("Borrower A");
  fireEvent.click(screen.getByRole("checkbox", { name: /^Use a container/ }));
  await waitForChoice("Available container", "BOX-A");
  setValue("Available container", "BOX-A");
  expect(dialog().queryByRole("spinbutton", { name: "Handing over Scope" })).not.toBeInTheDocument();
  await uploadPhoto();
  fireEvent.click(dialog().getByRole("button", { name: "Issue 2 units" }));
  await screen.findByText("Request #1 issued.");
  expect(net.calls.find((call) => call.path.endsWith("/assign-box"))?.body).toEqual({ box_code: "BOX-A" });
  expect(net.calls.find((call) => call.path.endsWith("/issue"))?.body).toEqual({
    evidence_id: 71, remark: "Issued from staff app.", rejects: [], asset_qr_payloads: [],
  });
});

it("does not silently issue the full approval after the API switches to 1.0.0 during a short handover", async () => {
  const net = hardwareHttp((call) => call.path.endsWith("/assign-box")
    ? json({ assigned_box_id: 31, assigned_box_label: "Blue container" }) : undefined, [countedRequest]);
  mountHardware(panel());
  await screen.findByText("Borrower A");
  queueAction("Borrower A");
  fireEvent.click(screen.getByRole("checkbox", { name: /^Use a container/ }));
  fireEvent.click(dialog().getByRole("button", { name: "Enter code manually" }));
  setValue("Container code", "BOX-A");
  setValue("Handing over Scope", "1");
  setValue("Reason for giving fewer", "Only one is needed");
  await uploadPhoto();
  fireEvent.click(dialog().getByRole("button", { name: "Issue 1 unit" }));
  expect(await dialog().findByText(/This API cannot record a short handover/)).toBeVisible();
  expect(net.calls.some((call) => call.path.endsWith("/issue"))).toBe(false);
});

it("held list populated during a failed assignment re-enables with options without another GET", async () => {
  const list = held<Response>(); const assignment = held<Response>(); let reads = 0;
  const net = hardwareHttp((call) => call.method === "GET" && call.path.includes("/containers") ? (++reads, list.promise)
    : call.path.endsWith("/assign-box") ? assignment.promise : undefined, [countedRequest]);
  mountHardware(panel());
  await screen.findByText("Borrower A");
  queueAction("Borrower A");
  fireEvent.click(screen.getByRole("checkbox", { name: /^Use a container/ }));
  await waitFor(() => expect(reads).toBe(1));
  fireEvent.click(dialog().getByRole("button", { name: "Enter code manually" }));
  setValue("Container code", "BOX-A");
  await uploadPhoto();
  fireEvent.click(dialog().getByRole("button", { name: /^Issue \d+ units?$/ }));
  await waitFor(() => expect(net.calls.some((call) => call.path.endsWith("/assign-box"))).toBe(true));
  expect(net.calls.find((call) => call.path.endsWith("/assign-box"))?.body)
    .toEqual({ box_code: "BOX-A", capture_source: "manual" });
  await release(list, json(page(containers)));
  await waitForChoice("Available container", "32");
  expect(field("Available container")).toBeDisabled();
  await release(assignment, json({ detail: "Container temporarily busy" }, 409));
  await screen.findAllByText("Container temporarily busy");
  await waitFor(() => expect(field("Available container")).toBeEnabled());
  setValue("Available container", "32");
  expect(field("Available container")).toHaveValue("32");
  expect(reads).toBe(1);
  expect(net.calls.some((call) => call.path.endsWith("/issue"))).toBe(false);
});

it("assigned container, photo, scans and remark survive failed issue; explicit retry issues once without reassignment", async () => {
  let attempts = 0;
  const net = hardwareHttp((call) => call.path.endsWith("/issue") && ++attempts === 1
    ? json({ detail: "Issue service busy" }, 409) : undefined, [requestA]);
  mountHardware(panel());
  await screen.findByText("Borrower A");
  queueAction("Borrower A");
  fireEvent.click(screen.getByRole("checkbox", { name: /^Use a container/ }));
  await waitForChoice("Available container", "31");
  setValue("Available container", "31");
  setValue("Remark", "Both units photographed");
  await uploadPhoto();
  await scanAsset("UNIT-1");
  await screen.findByRole("button", { name: "Remove UNIT-1" });
  await scanAsset("UNIT-2");
  await screen.findByRole("button", { name: "Remove UNIT-2" });
  fireEvent.click(dialog().getByRole("button", { name: /^Issue \d+ units?$/ }));
  await screen.findByText(/Confirm the physical label on Blue container/);
  expect(net.calls.some((call) => call.path.endsWith("/issue"))).toBe(false);
  confirmPhysicalLabel();
  fireEvent.click(dialog().getByRole("button", { name: /^Issue \d+ units?$/ }));
  await screen.findByText(/Container assigned, but issue failed: Issue service busy/);
  await waitFor(() => expect(field("Remark")).toBeEnabled());
  expect(field("Remark")).toHaveValue("Both units photographed");
  expect(screen.getByText("Photo uploaded")).toBeVisible();
  expect(screen.getByRole("heading", { name: "Asset QR codes (2/2)" })).toBeVisible();
  expect(screen.getByText(/Confirm the physical label on Blue container/)).toBeVisible();
  fireEvent.click(dialog().getByRole("button", { name: /^Issue \d+ units?$/ }));
  await screen.findByText("Request #1 issued.");
  expect(net.calls.filter((call) => call.path.endsWith("/assign-box"))).toHaveLength(1);
  const issues = net.calls.filter((call) => call.path.endsWith("/issue"));
  expect(issues).toHaveLength(2);
  expect(issues[1].body).toEqual(issues[0].body);
  expect(issues[1].body).toEqual({ evidence_id: 71, remark: "Both units photographed", rejects: [], asset_qr_payloads: ["UNIT-1", "UNIT-2"], issue_quantities: { 21: 2 }, short_reason: "", expected_box_id: 31, expected_assignment_revision: 101, box_code: "BOX-A", capture_source: "manual" });
});

it("an existing assigned container still requires its code and issue evidence", async () => {
  const net = hardwareHttp(undefined, [{ ...countedRequest, assigned_box_id: 31, assigned_box_label: "Blue container" }]);
  mountHardware(panel());
  await screen.findByText("Borrower A");
  queueAction("Borrower A");
  fireEvent.click(dialog().getByRole("button", { name: /^Issue \d+ units?$/ }));
  expect(screen.getByText("Scan or choose a container before issuing.")).toBeVisible();
  await waitForChoice("Available container", "31");
  setValue("Available container", "31");
  fireEvent.click(dialog().getByRole("button", { name: /^Issue \d+ units?$/ }));
  expect(screen.getByText("Upload an issue photo before issuing.")).toBeVisible();
  expect(net.calls.some((call) => call.path.endsWith("/issue"))).toBe(false);
  await uploadPhoto();
  fireEvent.click(dialog().getByRole("button", { name: /^Issue \d+ units?$/ }));
  await screen.findByText(/Confirm the physical label on Blue container/);
  confirmPhysicalLabel();
  fireEvent.click(dialog().getByRole("button", { name: /^Issue \d+ units?$/ }));
  await screen.findByText("Request #1 issued.");
  expect(net.calls.find((call) => call.path.endsWith("/assign-box"))?.body).toEqual({ box_id: 31, capture_source: "list" });
});

it.each([true, false])("reviewed return preserves evidence and uses the matching container contract (legacy: %s)", async (legacy) => {
  const row = { ...requestA, status: "issued", assigned_box_id: 31, assigned_box_label: "Blue container",
    assignment_revision: legacy ? undefined : 101,
    items: requestA.items.map((item) => ({ ...item, issued_quantity: 2,
      issued_assets: [{ asset_id: 51, asset_tag: "UNIT-1", serial_number: "" }, { asset_id: 52, asset_tag: "UNIT-2", serial_number: "" }] })) };
  const net = hardwareHttp(undefined, [row]);
  mountHardware(panel());
  await screen.findByText("Borrower A");
  queueAction("Borrower A", "Return");
  fireEvent.click(dialog().getByRole("button", { name: "Record return" }));
  expect(screen.getByText("Upload a return photo before submitting.")).toBeVisible();
  await uploadPhoto("Return photo");
  fireEvent.click(dialog().getByRole("button", { name: "Record return" }));
  expect(screen.getByText("Return remark is required.")).toBeVisible();
  setValue("Remark", "One unit damaged");
  fireEvent.click(dialog().getByRole("button", { name: "Record return" }));
  expect(screen.getByText("Scan or choose the loan's container before submitting.")).toBeVisible();
  const chooser = legacy ? "Available container" : "Confirm assigned container";
  const value = legacy ? "BOX-A" : "31";
  await waitForChoice(chooser, value);
  setValue(chooser, value);
  setValue("UNIT-2", "damaged");
  fireEvent.click(dialog().getByRole("button", { name: "Record return" }));
  await screen.findByText("Return recorded for request #1.");
  const capture = legacy ? {} : { capture_source: "list" };
  expect(net.calls.find((call) => call.path.endsWith("/return"))?.body).toEqual({ evidence_id: 71,
    ...(legacy ? { box_code: "BOX-A" } : { box_id: 31, ...capture }), remark: "One unit damaged",
    resolutions: [{ item_id: 21, returned: 1, damaged: 1, missing: 0, assets: [{ asset_id: 51, outcome: "returned", ...capture }, { asset_id: 52, outcome: "damaged", ...capture }] }] });
});

it("asks an issuer to reopen a request if its confirmed assignment revision changed", async () => {
  const assigned = { ...countedRequest, assigned_box_id: 31, assigned_box_label: "Blue container", assignment_revision: 101 };
  const net = hardwareHttp((call) => call.path.endsWith("/issue") ? json({
    code: "invalid_transition", detail: "The container assignment changed. Confirm the latest assignment before issuing.",
  }, 409) : undefined, [assigned]);
  mountHardware(<Queues makerspace={maker} guestOnly canIssueRequest canAssignBox={false}
    canReviewRequests={false} canReturnRequest={false} />);
  await screen.findByText("Borrower A");
  queueAction("Borrower A");
  await uploadPhoto();
  fireEvent.click(dialog().getByRole("button", { name: /^Issue \d+ units?$/ }));
  expect(await screen.findByText("The container assignment changed. Reopen this request to confirm the current container.")).toBeVisible();
  expect(net.calls.find((call) => call.path.endsWith("/issue"))?.body).toMatchObject({
    expected_box_id: 31, expected_assignment_revision: 101,
  });
});
