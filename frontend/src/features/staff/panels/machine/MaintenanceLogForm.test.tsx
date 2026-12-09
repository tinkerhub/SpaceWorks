import userEvent from "@testing-library/user-event";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";

import { http, json } from "../../../../test/staffUploadHarness";
import { MaintenanceLogForm } from "./MaintenanceLogForm";
import { flowLifecycle, mountFlow } from "./serviceFlowTestHarness";
import type { MaintenanceSchedule } from "./maintenanceApi";

flowLifecycle();

const schedule: MaintenanceSchedule = { id: 4, machine_id: 12, description: "Clean optics",
  interval_days: 14, next_due: "2026-11-28", is_active: true, created_by_id: 7, created_at: "", updated_at: "", overdue: false };

it("reuses the operation key and displayed due date when a schedule completion is retried", async () => {
  let attempts = 0;
  const net = http((call) => call.method !== "POST" ? json({})
    : ++attempts === 1 ? json({ detail: "Response lost" }, 503) : json({ id: 8 }));
  const view = mountFlow(<MaintenanceLogForm makerspaceId={7} machineId={12} schedule={schedule} />);
  const submit = () => fireEvent.click(screen.getByRole("button", { name: "Complete maintenance" }));
  submit();
  await screen.findByText("Response lost");
  view.rerender(<MaintenanceLogForm makerspaceId={7} machineId={12} schedule={{ ...schedule, next_due: "2026-12-12" }} />);
  submit();
  await waitFor(() => expect(net.writes()).toHaveLength(2));
  expect(net.writes()[0].body).toMatchObject({
    idempotency_key: expect.stringMatching(/^[a-f0-9-]{36}$/), schedule_id: 4, expected_due: "2026-11-28",
  });
  expect(net.writes()[1].body).toEqual(net.writes()[0].body);
});

it.each([true, false])("completes work through the 1.0.0 serializer (scheduled: %s)", async (scheduled) => {
  let nextDue = schedule.next_due;
  const net = http((call) => {
    if (call.path.endsWith("/schedules/?page=1")) return json({ results: [], next: "?page=2" });
    if (call.path.endsWith("/schedules/?page=2")) return json({ results: [{ ...schedule, next_due: nextDue }] });
    if (call.method !== "POST") return json({});
    if ("idempotency_key" in call.body) return json({ idempotency_key: "Unexpected field.",
      ...(scheduled ? { expected_due: ["Unexpected field."] } : {}) }, 400);
    if (call.body.schedule_id === schedule.id) nextDue = "2026-12-12";
    return json({ id: 8 });
  });
  mountFlow(<MaintenanceLogForm makerspaceId={7} machineId={12} schedule={scheduled ? schedule : undefined} />);
  if (!scheduled) fireEvent.change(screen.getByLabelText("Summary"), { target: { value: "Clean optics" } });
  await userEvent.setup().click(screen.getByRole("button", { name: scheduled ? "Complete maintenance" : "Log maintenance" }));
  await screen.findByText(scheduled ? "Scheduled maintenance completed" : "Maintenance logged");
  expect(net.writes()).toHaveLength(2);
  expect(net.writes()[1].body).toEqual({ summary: "Clean optics", cost: null, parts_note: "", set_idle: false,
    ...(scheduled ? { schedule_id: schedule.id } : {}),
  });
  expect(nextDue).toBe(scheduled ? "2026-12-12" : schedule.next_due);
});

it("does not advance a second occurrence when a prior legacy completion may have succeeded", async () => {
  const net = http((call) => call.method === "POST"
    ? json({ idempotency_key: "Unexpected field.", expected_due: "Unexpected field." }, 400)
    : call.path.endsWith("/schedules/?page=1") ? json({ results: [{ ...schedule, next_due: "2026-12-12" }] }) : json({}));
  mountFlow(<MaintenanceLogForm makerspaceId={7} machineId={12} schedule={schedule} />);
  fireEvent.click(screen.getByRole("button", { name: "Complete maintenance" }));
  await screen.findByText(/The maintenance schedule changed/);
  expect(net.writes()).toHaveLength(1);
});

it("keeps the selected occurrence on validation errors", async () => {
  const net = http((call) => call.method !== "POST" ? json({}) : json({ expected_due: ["Invalid date."] }, 400));
  mountFlow(<MaintenanceLogForm makerspaceId={7} machineId={12} schedule={schedule} />);
  fireEvent.click(screen.getByRole("button", { name: "Complete maintenance" }));
  await screen.findByText("Invalid date.");
  expect(net.writes()).toHaveLength(1);
});
