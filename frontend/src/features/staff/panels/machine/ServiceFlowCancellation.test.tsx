import { fireEvent, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";

import { serviceJob } from "../../../../test/staffServiceOwnershipHarness";
import {
  acceptedJob, actionForm, editField, FlowConsole, flowLifecycle, jobArticle, mountFlow, queueHttp,
} from "./serviceFlowTestHarness";

flowLifecycle();

it("sends only a reason when cancelling before the machine starts", async () => {
  const net = queueHttp([acceptedJob("generic")]);
  mountFlow(<FlowConsole />);
  const article = await jobArticle();
  fireEvent.click(within(article).getByRole("button", { name: "Cancel job…" }));
  const form = actionForm(article);
  expect(within(form).queryByLabelText("Actual minutes")).toBeNull();
  expect(within(form).getByRole("button", { name: "Cancel job" })).toBeDisabled();
  editField(form, "Reason", "Requested by borrower");
  fireEvent.submit(form);
  await waitFor(() => expect(net.writes()[0]?.path).toBe("/admin/machine-service/requests/4/cancel"));
  expect(net.writes()[0].body).toEqual({ reason: "Requested by borrower" });
});

it("includes actual usage when cancelling a running print", async () => {
  const net = queueHttp([{ ...acceptedJob("printer"), status: "in_progress" }]);
  mountFlow(<FlowConsole kind="printer" />);
  const article = await jobArticle();
  fireEvent.click(within(article).getByRole("button", { name: "Cancel job…" }));
  const form = actionForm(article);
  editField(form, "Reason", "Nozzle jam");
  editField(form, "Actual minutes", "9");
  editField(form, "Actual quantity (g)", "1.25");
  editField(form, "Percent complete", "25");
  fireEvent.submit(form);
  await waitFor(() => expect(net.writes()[0]?.path).toBe("/admin/machine-service/requests/4/cancel"));
  expect(net.writes()[0].body).toEqual({
    reason: "Nozzle jam", actual_minutes: 9, actual_grams: "1.25", percent_complete: 25,
  });
});

it("allows bounded partial copy approval and sends the approved count", async () => {
  const net = queueHttp([{ ...serviceJob(4, "printer"), status: "pending", capability_payload: { quantity: 3 } }]);
  mountFlow(<FlowConsole kind="printer" />);
  const article = await jobArticle();
  fireEvent.click(within(article).getByRole("button", { name: "Accept" }));
  const form = actionForm(article);
  expect(within(form).getByLabelText("Accepted copies")).toHaveValue("3");
  editField(form, "Accepted copies", "4");
  expect(within(form).getByRole("button", { name: "Accept job" })).toBeDisabled();
  editField(form, "Accepted copies", "2");
  fireEvent.submit(form);
  await waitFor(() => expect(net.writes()[0]?.path).toBe("/admin/machine-service/requests/4/accept"));
  expect(net.writes()[0].body).toMatchObject({ accepted_copies: 2 });
});

it("keeps the 1.0.0 printer accept payload and hides unsupported controls", async () => {
  const legacy = { ...serviceJob(4, "printer"), accepted_copies: undefined, can_record_payment: undefined,
    can_reprint: undefined, status: "pending" as const, capability_payload: { quantity: 3 } };
  const net = queueHttp([legacy, { ...legacy, id: 5, title: "Accepted job", status: "accepted" }]);
  mountFlow(<FlowConsole kind="printer" />);
  const article = await jobArticle();
  const accepted = await jobArticle("Accepted job");
  expect(within(accepted).getByRole("button", { name: "Start" })).toBeVisible();
  expect(within(accepted).queryByRole("button", { name: "Cancel job…" })).not.toBeInTheDocument();
  fireEvent.click(within(article).getByRole("button", { name: "Accept" }));
  const form = actionForm(article);
  expect(within(form).queryByLabelText("Accepted copies")).not.toBeInTheDocument();
  fireEvent.submit(form);
  await waitFor(() => expect(net.writes()[0]?.path).toBe("/admin/machine-service/requests/4/accept"));
  expect(net.writes()[0].body).toEqual({ estimated_minutes: 60 });
});

it("keeps the 1.0.0 reprint action and renders a cancelled job without an action", async () => {
  const legacy = { ...serviceJob(4, "printer"), can_reprint: undefined, status: "failed" as const };
  const net = queueHttp([legacy, { ...legacy, id: 5, title: "Stopped print", status: "cancelled", can_reprint: false }]);
  mountFlow(<FlowConsole kind="printer" />);
  const stopped = await jobArticle("Stopped print");
  expect(within(stopped).getByText("Cancelled")).toBeVisible();
  expect(within(stopped).queryByRole("button", { name: "Reprint" })).not.toBeInTheDocument();
  const article = await jobArticle();
  fireEvent.click(within(article).getByRole("button", { name: "Reprint" }));
  fireEvent.submit(actionForm(article));
  await waitFor(() => expect(net.writes()[0]?.path).toBe("/admin/machine-service/requests/4/reprint"));
  expect(net.writes()[0].body).toEqual({});
});
