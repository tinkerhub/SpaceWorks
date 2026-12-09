import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { IssueDialog } from "./IssueDialog";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../../lib/api")>(), staffRequest,
}));

afterEach(() => vi.unstubAllGlobals());

it("reduces the required tracked scans and posts the actual issued quantity", async () => {
  staffRequest.mockReset().mockImplementation(async (path: string) => path.includes("/uploads/evidence-url")
    ? { evidence_id: 41, upload_url: "http://storage.test/issue", fields: { key: "k" } } : {});
  vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));
  const row = { id: 4, items: [{
    id: 5, product_name: "Scope", tracking_mode: "individual", accepted_quantity: 2,
    issued_quantity: 0, returned_quantity: 0, damaged_quantity: 0, missing_quantity: 0,
  }] };
  render(<QueryClientProvider client={new QueryClient()}>
    <IssueDialog row={row} makerspace={{ id: 7 }} onClose={() => {}} />
  </QueryClientProvider>);
  expect(screen.getByLabelText("Scope unit 2 asset QR")).toBeVisible();
  fireEvent.change(screen.getByRole("spinbutton", { name: "Handing over Scope" }), { target: { value: "1" } });
  expect(screen.queryByLabelText("Scope unit 2 asset QR")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Scope unit 1 asset QR"), { target: { value: "tool-a" } });
  const file = new File([new Uint8Array([0xff, 0xd8, 0xff])], "issue.jpg", { type: "image/jpeg" });
  fireEvent.change(screen.getByLabelText("Evidence photo"), { target: { files: [file] } });
  expect(await screen.findByText("Photo uploaded")).toBeVisible();
  const submit = screen.getByRole("button", { name: "Issue" });
  expect(submit).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Reason for giving fewer"), { target: { value: "  Second unit not needed  " } });
  fireEvent.click(submit);
  await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/requests/4/issue", {
    method: "POST", body: JSON.stringify({
      evidence_id: 41, remark: "", asset_qr_payloads: ["tool-a"],
      issue_quantities: { 5: 1 }, short_reason: "Second unit not needed", expected_box_id: null,
    }),
  }));
});


it("requires the physical label before issuing a list-assigned request", async () => {
  const user = userEvent.setup();
  staffRequest.mockReset().mockImplementation(async (path: string) => path.includes("/uploads/evidence-url")
    ? { evidence_id: 41, upload_url: "http://storage.test/issue", fields: { key: "k" } } : {});
  vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 204 })));
  const row = {
    id: 4, assigned_box_id: 8, assignment_revision: 90, assignment_capture_source: "list",
    items: [{ id: 5, product_name: "Scope", tracking_mode: "quantity", accepted_quantity: 1,
      issued_quantity: 0, returned_quantity: 0, damaged_quantity: 0, missing_quantity: 0 }],
  };
  render(<QueryClientProvider client={new QueryClient()}>
    <IssueDialog row={row} makerspace={{ id: 7 }} onClose={() => {}} />
  </QueryClientProvider>);
  await user.upload(screen.getByLabelText("Evidence photo"),
    new File(["photo"], "issue.jpg", { type: "image/jpeg" }));
  await screen.findByText("Photo uploaded");
  const submit = screen.getByRole("button", { name: "Issue" });
  expect(submit).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Enter code manually" }));
  await user.type(screen.getByLabelText("Container code"), "original-label");
  await user.click(submit);
  await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/requests/4/issue", {
    method: "POST", body: expect.stringContaining('"capture_source":"manual"'),
  }));
  const issue = staffRequest.mock.calls.find(([path]) => path === "/admin/requests/4/issue");
  expect(JSON.parse(issue?.[1]?.body as string)).toMatchObject({
    expected_box_id: 8, expected_assignment_revision: 90, box_code: "original-label",
  });
});
