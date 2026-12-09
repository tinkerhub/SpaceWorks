import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { EventRegistrationRoster } from "./EventRegistrationRoster";
import type { StaffEvent } from "./eventsApi";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../lib/api")>()),
  staffRequest,
}));
vi.mock("./EventCheckInOperator", () => ({ EventCheckInOperator: () => null }));
vi.mock("./EventRegisterMember", () => ({ EventRegisterMember: () => null }));
// Use a small batch in the UI test so it crosses pages in a few pointer clicks.
vi.mock("./eventsBadgeApi", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./eventsBadgeApi")>()),
  EVENT_BADGE_BATCH_LIMIT: 2,
}));

const event = {
  id: 5, title: "Studio", status: "published", capacity: 0,
  ends_at: "2030-01-01T12:00:00Z", registration_counts: { registered: 3, attended: 0 },
} as StaffEvent;
const row = (id: number) => ({ id, name: "Guest " + id, status: "registered", payment: null });

it("caps selections across pages and lets staff free a slot again", async () => {
  const user = userEvent.setup();
  staffRequest.mockImplementation(async (path: string) => {
    if (path.endsWith("?page=1")) return { count: 3, next: "page 2", previous: null, results: [row(1), row(2)] };
    if (path.endsWith("?page=2")) return { count: 3, next: null, previous: "page 1", results: [row(3)] };
    return null;
  });
  render(<QueryClientProvider client={new QueryClient()}>
    <EventRegistrationRoster event={event} makerspaceId={7} offlineCheckInEnabled={false} />
  </QueryClientProvider>);

  const selected = (id: number) => screen.findByRole("checkbox", { name: "Select Guest " + id + " for a badge" });
  await user.click(await selected(1));
  await user.click(await selected(2));
  await user.click(screen.getByRole("button", { name: "Next" }));
  expect(await selected(3)).toBeDisabled();
  expect(screen.getByText("2 of 2 registrations selected")).toBeVisible();
  expect(screen.getByRole("button", { name: "Download PDF (2)" })).toBeEnabled();
  await user.click(screen.getByRole("button", { name: "Previous" }));
  const first = await selected(1);
  expect(first).toBeChecked();
  await user.click(first);
  await user.click(screen.getByRole("button", { name: "Next" }));
  await user.click(await selected(3));
  expect(await selected(3)).toBeChecked();
  expect(screen.getByText("2 of 2 registrations selected")).toBeVisible();
});
