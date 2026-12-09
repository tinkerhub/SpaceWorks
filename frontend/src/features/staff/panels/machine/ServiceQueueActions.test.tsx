import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { json, http } from "../../../../test/staffUploadHarness";
import { serviceJob, serviceRead } from "../../../../test/staffServiceOwnershipHarness";
import { actionForm, FlowConsole, flowLifecycle, jobArticle, mountFlow, queueHttp } from "./serviceFlowTestHarness";

flowLifecycle();

it("collects a completed job while its pending payment remains independently payable", async () => {
  const net = queueHttp([{
    ...serviceJob(), status: "completed", can_record_payment: true, can_collect: true,
    payment: { id: 41, status: "pending", amount: "20", currency: "inr" },
  } as ReturnType<typeof serviceJob>]);
  mountFlow(<FlowConsole />);
  const row = await jobArticle();
  const user = userEvent.setup();
  expect(within(row).getByRole("button", { name: /Record payment/ })).toBeEnabled();
  await user.click(within(row).getByRole("button", { name: "Collect" }));
  await user.click(within(row).getByRole("button", { name: "Mark collected" }));
  await waitFor(() => expect(net.writes().some(({ path }) => path.endsWith("/4/collect"))).toBe(true));
});

it("keeps a pending payment available to the manager after handover", async () => {
  queueHttp([{
    ...serviceJob(), status: "collected", can_record_payment: true, can_collect: false,
    payment: { id: 41, status: "pending", amount: "20", currency: "inr" },
  } as ReturnType<typeof serviceJob>]);
  mountFlow(<FlowConsole />);
  const row = await jobArticle();
  expect(within(row).getByRole("button", { name: /Record payment/ })).toBeEnabled();
  expect(within(row).queryByRole("button", { name: "Collect" })).not.toBeInTheDocument();
});

it.each(["removed", "converted"])("clears a %s consumable after refresh and records the remaining usage", async (change) => {
  let links: { id: number; measurement: string; product_name: string; available: number | null }[] = [
    { id: 81, measurement: "count", product_name: "Removed fastener", available: 6 },
    { id: 82, measurement: "count", product_name: "Kept fastener", available: 6 },
  ];
  const net = http((call) => {
    if (call.path.includes("/requests?")) return json([serviceJob()]);
    if (call.path.endsWith("/11/consumables")) return json(links);
    return serviceRead(call);
  });
  const view = mountFlow(<FlowConsole />);
  const invalidation = vi.spyOn(view.client, "invalidateQueries");
  const user = userEvent.setup();
  const row = await jobArticle();
  await user.click(within(row).getByRole("button", { name: "Complete" }));
  const removed = await screen.findByLabelText("Removed fastener (units)");
  await user.type(removed, "1");
  await user.type(screen.getByLabelText("Kept fastener (units)"), "2");
  links = change === "removed" ? links.slice(1) : [{ ...links[0], available: null }, links[1]];
  await user.click(screen.getByRole("button", { name: "Refresh requests" }));
  const clear = await screen.findByRole("button", {
    name: change === "removed" ? "Clear amount for consumable #81" : "Clear amount for Removed fastener",
  });
  const submit = within(actionForm(row)).getByRole("button", { name: "Complete job" });
  expect(submit).toBeDisabled();
  await user.click(clear);
  expect(screen.getByLabelText("Kept fastener (units)")).toHaveValue("2");
  await user.click(submit);
  await waitFor(() => expect(net.writes().find(({ path }) => path.endsWith("/4/complete"))?.body).toMatchObject({
    consumptions: [{ machine_consumable_id: 82, quantity: "2" }],
  }));
  await waitFor(() => expect(invalidation).toHaveBeenCalledWith({ queryKey: ["payments", 1] }));
});
