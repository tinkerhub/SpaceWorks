import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Queues } from "./Queues";
import {
  containers, countedRequest, dialog, endHardwareTest, hardwareHttp, json, maker,
  mountHardware, page, startHardwareTest, waitForChoice,
} from "../../../test/hardwareOwnershipHarness";
import { photo } from "../../../test/staffUploadHarness";

vi.mock("../../../components/ui/QrScanner", async () => {
  const { Modal } = await import("../../../components/ui");
  return { default: ({ onScan, onClose }: { onScan: (payload: string) => void; onClose: () => void }) =>
    <Modal open title="Scan return label" onClose={onClose}>
      <button type="button" onClick={() => onScan("revoked-original-label")}>Read camera label</button>
    </Modal>,
  };
});

beforeEach(startHardwareTest);
afterEach(endHardwareTest);

it("offers due dates only after review and recovers when accepting the last row on page two", async () => {
  const user = userEvent.setup();
  const first = { ...countedRequest, id: 100, status: "pending_approval", requester_username: "First page borrower" };
  const last = { ...countedRequest, status: "pending_approval", requester_username: "Last page borrower" };
  let accepted = false;
  const net = hardwareHttp(({ path }) => {
    if (path.endsWith("/accept")) {
      accepted = true;
      return json({ ...last, status: "accepted" });
    }
    if (!path.includes("/pending-requests?")) return undefined;
    const second = path.includes("page=2");
    if (accepted && second) return json({ detail: "Invalid page." }, 404);
    return json({ ...page([second ? last : first]), count: accepted ? 24 : 25 });
  }, [countedRequest]);
  mountHardware(<Queues makerspace={maker} guestOnly={false} canReviewRequests canIssueRequest canReturnRequest />);
  const pending = within((await screen.findByRole("heading", { name: "Pending review" })).closest("section")!);
  expect(pending.queryByRole("button", { name: "Set due" })).toBeNull();
  const ready = within((await screen.findByRole("heading", { name: "Ready for handover" })).closest("section")!);
  expect(await ready.findByRole("button", { name: "Set due" })).toBeVisible();
  await user.click(await pending.findByRole("button", { name: "Next" }));
  await pending.findByText("Last page borrower");
  await user.click(pending.getByRole("button", { name: "Accept" }));
  await user.click(dialog().getByRole("button", { name: /accept/i }));
  expect(await pending.findByText("First page borrower")).toBeVisible();
  expect(pending.queryByText("Invalid page.")).toBeNull();
  expect(net.calls.some(({ path }) => path.endsWith("/accept"))).toBe(true);
});

it.each(["camera", "manual"])("issues with the saved %s assignment revision without another assignment", async (source) => {
  const user = userEvent.setup();
  const net = hardwareHttp(undefined, [{
    ...countedRequest, assigned_box_id: 31, assigned_box_label: "Blue container",
    assignment_revision: 102, assignment_capture_source: source,
  }]);
  mountHardware(<Queues makerspace={maker} guestOnly canIssueRequest canAssignBox canReviewRequests={false} canReturnRequest={false} />);
  await user.click(await screen.findByRole("button", { name: "Issue" }));
  expect(dialog().queryByLabelText("Available container")).toBeNull();
  await user.upload(dialog().getByLabelText("Issue photo"), photo);
  await dialog().findByText("Photo uploaded");
  await user.click(dialog().getByRole("button", { name: "Issue 2 units" }));
  await waitFor(() => expect(net.calls.find(({ path }) => path.endsWith("/issue"))?.body)
    .toMatchObject({ expected_box_id: 31, expected_assignment_revision: 102 }));
  expect(net.calls.some(({ path }) => path.endsWith("/assign-box"))).toBe(false);
});

it("passes a return-only operator's camera payload directly to reviewed return validation", async () => {
  const user = userEvent.setup();
  const net = hardwareHttp(undefined, [{
    ...countedRequest, status: "issued", assigned_box_id: 31, assigned_box_label: "Blue container",
    assignment_revision: 102, items: countedRequest.items.map((item) => ({ ...item, issued_quantity: 2 })),
  }]);
  mountHardware(<Queues makerspace={maker} guestOnly canReturnRequest canReviewRequests={false} />);
  await user.click(await screen.findByRole("button", { name: "Return" }));
  expect(dialog().getByLabelText("Confirm assigned container")).toBeVisible();
  expect(net.calls.some(({ path }) => path.includes("/containers"))).toBe(false);
  await user.click(dialog().getByRole("button", { name: "Scan" }));
  const scan = screen.getByRole("button", { name: "Read camera label" });
  expect(scan.closest("[inert]")).toBeNull();
  await user.click(scan);
  await user.upload(dialog().getByLabelText("Return photo"), photo);
  await dialog().findByText("Photo uploaded");
  await user.type(dialog().getByLabelText(/^Return remark/), "Received at the desk");
  await user.click(dialog().getByRole("button", { name: "Record return" }));
  await waitFor(() => expect(net.calls.find(({ path }) => path.endsWith("/return"))?.body)
    .toMatchObject({ box_code: "revoked-original-label", capture_source: "camera" }));
  expect(net.calls.some(({ path }) => path === "/admin/qr/resolve")).toBe(false);
});

it("lists a container out on a tool loan as unavailable for assignment", async () => {
  const user = userEvent.setup();
  hardwareHttp(({ path }) => path.includes("/qr/containers?")
    ? json(page([{ ...containers[0], has_active_tool_loan: true }, containers[1]])) : undefined, [countedRequest]);
  mountHardware(<Queues makerspace={maker} guestOnly canAssignBox canReviewRequests={false} canReturnRequest={false} />);
  await user.click(await screen.findByRole("button", { name: "Assign container" }));
  await waitForChoice("Available container", "31");
  await user.click(dialog().getByRole("combobox", { name: "Available container" }));
  expect(await screen.findByRole("option", { name: "Blue container (out on loan)" })).toHaveAttribute("aria-disabled", "true");
  expect(screen.getByRole("option", { name: "Green container" })).not.toHaveAttribute("aria-disabled");
});
