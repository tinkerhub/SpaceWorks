import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { NotificationRecipientPicker } from "./NotificationRecipientPicker";
import { EMPTY_SCOPE, type RecipientRulesResponse } from "./notificationDestinationTypes";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({ ...await importOriginal<typeof import("../../lib/api")>(), staffRequest }));

const response: RecipientRulesResponse = {
  delegated: false,
  features: [{ key: "events", events: ["registered", "cancelled"] }, { key: "bookings", events: ["requested"] }],
  roles: [], members: [], managed_policy_markers: [],
  scope_options: { machine_types: [], machines: [], categories: [] },
  rules: [{ id: 1, feature: "events", event: "registered", kind: "requester", role_id: null, user_id: null, scope: EMPTY_SCOPE }],
};

it.each([
  ["Event", "Cancelled", "events", "cancelled"],
  ["Area", "Bookings", "bookings", "requested"],
] as const)("isolates the previous draft when the %s changes", async (selector, choice, feature, event) => {
  staffRequest.mockReset().mockImplementation((path: string) => Promise.resolve(path.endsWith("/notification-recipient-rules") ? response : []));
  const user = userEvent.setup();
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <NotificationRecipientPicker makerspaceId={7} machinesOn={false} />
  </QueryClientProvider>);

  await user.click(await screen.findByRole("button", { name: "Add recipient" }));
  await user.click(screen.getByRole("combobox", { name: selector }));
  await user.click(await screen.findByRole("option", { name: choice }));
  expect(screen.getByRole("button", { name: "Save recipients" })).toBeDisabled();
  expect(screen.queryByRole("combobox", { name: "Recipient 1 type" })).toBeNull();

  await user.click(screen.getByRole("button", { name: "Add recipient" }));
  await user.click(screen.getByRole("combobox", { name: "Recipient 1 type" }));
  await user.click(await screen.findByRole("option", { name: "The person it is about" }));
  await user.click(screen.getByRole("button", { name: "Save recipients" }));

  await waitFor(() => expect(staffRequest).toHaveBeenCalledWith("/admin/makerspace/7/notification-recipient-rules", {
    method: "PUT", body: JSON.stringify({ feature, event, rules: [{ kind: "requester", role_id: null, user_id: null, scope: EMPTY_SCOPE }] }),
  }));
});
