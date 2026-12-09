import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { serviceJob, serviceRead, type ConsoleKind } from "../../../../test/staffServiceOwnershipHarness";
import { http, json } from "../../../../test/staffUploadHarness";
import { acceptedJob, actionForm, editField, FlowConsole, flowLifecycle, jobArticle, mountFlow, pickOption, queueHttp } from "./serviceFlowTestHarness";

flowLifecycle();

describe.each<ConsoleKind>(["generic", "printer"])("%s job settlement", (kind) => {
  it.each(["Complete", "Fail…"] as const)("validates %s and sends only consumables linked to the assigned machine", async (action) => {
    const row = { ...serviceJob(4, kind), status: "in_progress", assigned_machine: { id: 12, name: "Assigned machine", status: "running" } };
    const net = http((call) => {
      if (call.path.includes("/requests?")) return json([row]);
      if (call.path === "/admin/machines/12/consumables") {
        return json([{ id: 3, measurement: "count", product_name: "Nozzle", available: 4 }]);
      }
      return serviceRead(call);
    });
    mountFlow(<FlowConsole kind={kind} />);
    const article = await jobArticle();
    fireEvent.click(within(article).getByRole("button", { name: action }));
    const form = actionForm(article);
    await within(form).findByLabelText("Nozzle (units)");
    if (action === "Fail…") editField(form, "Reason", "Interrupted job");
    editField(form, "Actual minutes", "1.5");
    fireEvent.submit(form);
    expect(within(form).getByText(/Actual minutes must be/)).toBeVisible();
    expect(net.writes()).toHaveLength(0);
    editField(form, "Actual minutes", "12");
    editField(form, "Nozzle (units)", "0.5");
    fireEvent.submit(form);
    expect(within(form).getByText(/Enter valid consumable quantities/)).toBeVisible();
    expect(net.writes()).toHaveLength(0);
    editField(form, "Nozzle (units)", "2");
    fireEvent.submit(form);
    await waitFor(() => expect(net.writes()).toHaveLength(1));
    expect(net.writes()[0].body).toMatchObject({
      actual_minutes: 12, consumptions: [{ machine_consumable_id: 3, quantity: "2" }],
    });
  });
});

it("keeps a reprint retry's intent key and creates a fresh key for a new confirmation", async () => {
  const net = http((call) => call.path.includes("/requests?")
    ? json([{ ...serviceJob(), status: "completed", can_reprint: true }])
    : call.path.endsWith("/reprint") ? json({ detail: "Connection interrupted." }, 503)
      : serviceRead(call));
  mountFlow(<FlowConsole />);
  const article = await jobArticle();
  fireEvent.click(within(article).getByRole("button", { name: "Reprint" }));
  const confirm = () => fireEvent.click(within(actionForm(article)).getByRole("button", { name: "Queue reprint" }));
  confirm();
  await screen.findByText(/Couldn't queue the reprint/);
  await waitFor(() => expect(within(article).getByRole("button", { name: "Queue reprint" })).toBeEnabled());
  confirm();
  await waitFor(() => expect(net.writes()).toHaveLength(2));
  expect(net.writes()[0].body.idempotency_key).toEqual(expect.any(String));
  expect(net.writes()[1].body.idempotency_key).toBe(net.writes()[0].body.idempotency_key);
  await waitFor(() => expect(within(article).getByRole("button", { name: "Cancel" })).toBeEnabled());
  fireEvent.click(within(article).getByRole("button", { name: "Cancel" }));
  fireEvent.click(within(article).getByRole("button", { name: "Reprint" }));
  confirm();
  await waitFor(() => expect(net.writes()).toHaveLength(3));
  expect(net.writes()[2].body.idempotency_key).not.toBe(net.writes()[0].body.idempotency_key);
});

it.each(["0.00", undefined])("requires a positive estimate, pool and planned grams when stored grams are %s", async (plannedGrams) => {
  const net = queueHttp([{ ...acceptedJob("printer", 4, 0), planned_grams: plannedGrams }]);
  mountFlow(<FlowConsole kind="printer" />);
  const article = await jobArticle();
  fireEvent.click(within(article).getByRole("button", { name: "Start" }));
  const form = actionForm(article);
  pickOption(form, "Printer", "Machine 11");
  expect(within(form).getByText(/Enter positive estimated minutes/)).toBeVisible();
  fireEvent.submit(form);
  expect(net.writes()).toHaveLength(0);
  editField(form, "Estimated minutes", "12");
  expect(within(form).getByText(/Choose a consumable pool/)).toBeVisible();
  pickOption(form, "Pool", "PLA");
  expect(within(form).getByText(/Enter a planned quantity/)).toBeVisible();
  editField(form, "Planned quantity (g)", "0");
  expect(within(form).getByText(/Enter a positive planned quantity/)).toBeVisible();
  fireEvent.submit(form);
  expect(net.writes()).toHaveLength(0);
  editField(form, "Planned quantity (g)", "3");
  fireEvent.submit(form);
  await waitFor(() => expect(net.writes()).toHaveLength(1));
  expect(net.writes()[0].body).toMatchObject({ estimated_minutes: 12, consumable_pool_id: 31, planned_grams: "3" });
});
