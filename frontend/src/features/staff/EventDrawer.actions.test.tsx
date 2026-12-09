import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { EventDrawer } from "./EventDrawer";

const { staffRequest, loadOfflineState, wipeOfflineState } = vi.hoisted(() => ({
  staffRequest: vi.fn(),
  loadOfflineState: vi.fn(),
  wipeOfflineState: vi.fn(),
}));
vi.mock("../../lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../lib/api")>()), staffRequest,
}));
vi.mock("./eventCheckInOfflineStore", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./eventCheckInOfflineStore")>()),
  loadOfflineState,
  wipeOfflineState,
  pruneExpiredOfflineStates: vi.fn().mockResolvedValue(undefined),
}));
vi.mock("./ImageUploader", () => ({ ImageUploader: () => null }));
vi.mock("./EventOrganizers", () => ({ EventOrganizers: () => null }));
vi.mock("./EventRegisterMember", () => ({ EventRegisterMember: () => null }));

const event = {
  id: 5, makerspace_id: 7, title: "Open studio", description: "", status: "published",
  starts_at: "2030-01-01T10:00:00Z", ends_at: "2030-01-01T12:00:00Z", timezone_name: "UTC",
  capacity: 0, payment_amount: "0.00", registration_open: true,
  registration_requires_approval: true, custom_form: null, location: "", is_public: true,
  offline_checkin_enabled: true, updated_at: "u1",
  registration_counts: { pending_approval: 1, registered: 1, attended: 1, waitlisted: 0, rejected: 0, cancelled: 0 },
};
const rows = [
  { id: 1, name: "Pat", status: "pending_approval" },
  { id: 2, name: "Lee", status: "attended" },
  { id: 3, name: "Kim", status: "registered", payment: { id: 41, amount: "12.50", currency: "USD", status: "pending" } },
];
const certificate = { id: 31, status: "active", revision: 1 };

function page<T>(results: T[]) {
  return { count: results.length, results, next: null, previous: null };
}

beforeEach(() => {
  staffRequest.mockReset();
  wipeOfflineState.mockReset().mockResolvedValue(undefined);
  loadOfflineState.mockReset().mockResolvedValue({
    roster: { expires_at: "2030-01-01T12:00:00Z" },
    operations: [], conflicts: [], lastSyncedAt: null,
  });
  staffRequest.mockImplementation(async (path: string, init?: RequestInit) => {
    if (init?.method) return {};
    switch (path) {
      case "/admin/events/5/": return event;
      case "/admin/events/5/registrations/?page=1": return page(rows);
      case "/admin/events/5/badge-template/": return null;
      case "/admin/events/5/collaborators/": return [
        { id: 7, makerspace_name: "Partner Lab", makerspace_slug: "partner", status: "accepted" },
      ];
      case "/admin/events/5/check-in/station/": return { configured: true, enabled: true, version: 1 };
      case "/admin/events/5/feedback-survey/": return {
        survey: { id: 9, title: "Feedback", thank_you_text: "", questions: [], is_open: false, answered_question_ids: [], response_count: 2 },
      };
      case "/admin/events/5/feedback-responses/?page=1":
        return page([
          { id: 8, answers: { answers: [] }, created_at: event.starts_at, certificate },
          { id: 9, answers: { answers: [] }, created_at: event.starts_at, certificate: { ...certificate, id: 32, status: "rendering" } },
        ]);
      default: return {};
    }
  });
});

function renderDrawer() {
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <EventDrawer makerspaceId={7} eventId={5} onClose={vi.fn()} />
  </QueryClientProvider>);
}

async function pointerConfirm(opener: string, label: string, person?: string) {
  const user = userEvent.setup();
  const trigger = person
    ? within((await screen.findByText(person)).closest("tr")!).getByRole("button", { name: opener })
    : await screen.findByRole("button", { name: opener });
  await user.click(trigger);
  const confirmation = within(await screen.findByRole("alertdialog")).getByRole("button", { name: label });
  expect(confirmation.closest("[inert]")).toBeNull();
  await user.click(confirmation);
}

it.each([
  ["Reject…", "Reject", "Pat", "/admin/event-registrations/1/reject/", { method: "POST", body: "{}" }],
  ["Correct attendance…", "Correct attendance", "Lee", "/admin/event-registrations/2/correct-attendance/", { method: "POST", body: "{}" }],
  ["Cancel registration…", "Cancel registration", "Kim", "/admin/event-registrations/3/cancel/", { method: "POST", body: "{}" }],
  ["Waive…", "Waive payment", "Kim", "/admin/makerspace/7/payments/41/waive", { method: "POST" }],
  ["Revoke…", "Revoke", undefined, "/admin/event-certificates/31/revoke/", { method: "POST", body: '{"reason":"staff_revoked"}' }],
  ["Stop preparation…", "Stop preparation", undefined, "/admin/event-certificates/32/revoke/", { method: "POST", body: '{"reason":"staff_revoked"}' }],
  ["Turn off…", "Turn off station", undefined, "/admin/events/5/check-in/station/", { method: "DELETE" }],
  ["Remove…", "Remove partner", undefined, "/admin/event-collaborations/7/remove/", { method: "POST", body: "{}" }],
] as const)("confirms %s through the event drawer", async (opener, label, person, path, init) => {
  renderDrawer();
  await pointerConfirm(opener, label, person);
  await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(path, init));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
});

it("wipes locally retained attendee data through the event drawer", async () => {
  renderDrawer();
  await pointerConfirm("Wipe attendee data…", "Wipe data");
  expect(await screen.findByText("No attendee data on this device")).toBeVisible();
  expect(wipeOfflineState).toHaveBeenCalledExactlyOnceWith("staff:5");
});
