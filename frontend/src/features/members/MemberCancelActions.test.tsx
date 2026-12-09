import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { StructuredApiError } from "../../lib/api";
import { MemberBookingCancel, MemberEventCancel } from "./MemberCancelActions";

const { memberRequest } = vi.hoisted(() => ({ memberRequest: vi.fn() }));
vi.mock("../../lib/api", async () => ({
  ...await vi.importActual<typeof import("../../lib/api")>("../../lib/api"), memberRequest,
}));

const FUTURE = new Date(Date.now() + 86_400_000).toISOString();
const PAST = new Date(Date.now() - 60_000).toISOString();

function show(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
  return invalidate;
}

async function confirm(label: string) {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: `${label}…` }));
  const dialog = await screen.findByRole("alertdialog");
  await user.click(within(dialog).getByRole("button", { name: label }));
}

beforeEach(() => { memberRequest.mockReset(); });

describe("member event cancellation", () => {
  it.each(["pending_approval", "registered", "waitlisted"])("cancels a %s registration and refreshes activity, payments and the listing", async (status) => {
    memberRequest.mockResolvedValue({ status: "cancelled" });
    const invalidate = show(<MemberEventCancel makerspaceId={7} makerspaceSlug="lab" registrationId={11} status={status} startsAt={FUTURE} />);
    await confirm("Cancel registration");
    await waitFor(() => expect(memberRequest).toHaveBeenCalledWith(
      "/member/makerspaces/7/event-registrations/11/cancel/", { method: "POST", body: "{}" },
    ));
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ["member", "lab", "activity"] }));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["member", "lab", "payments"] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["public-events", "lab"] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["member", "lab", "partner-events"] });
  });

  it.each(["attended", "rejected", "cancelled"])("offers nothing for %s", (status) => {
    show(<MemberEventCancel makerspaceId={7} makerspaceSlug="lab" registrationId={11} status={status} startsAt={FUTURE} />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("offers nothing once the event has started", () => {
    show(<MemberEventCancel makerspaceId={7} makerspaceSlug="lab" registrationId={11} status="registered" startsAt={PAST} />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows a conflict and keeps the control available", async () => {
    memberRequest.mockRejectedValue(new StructuredApiError(409, { detail: "This event has already started." }));
    show(<MemberEventCancel makerspaceId={7} makerspaceSlug="lab" registrationId={11} status="registered" startsAt={FUTURE} />);
    await confirm("Cancel registration");
    expect(await screen.findByText("This event has already started.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Cancel registration…" })).toBeEnabled();
  });
});

describe("member booking cancellation", () => {
  it("cancels a future confirmed booking through the member route", async () => {
    memberRequest.mockResolvedValue({ status: "cancelled" });
    const invalidate = show(<MemberBookingCancel makerspaceId={7} makerspaceSlug="lab" bookingId={3} status="confirmed" startsAt={FUTURE} />);
    await confirm("Cancel booking");
    await waitFor(() => expect(memberRequest).toHaveBeenCalledWith(
      "/member/makerspaces/7/bookings/3/cancel/", { method: "POST", body: "{}" },
    ));
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ["public-spaces", "lab"] }));
  });

  it.each([
    ["completed", FUTURE, 3], ["confirmed", PAST, 3], ["confirmed", FUTURE, undefined],
  ] as const)("offers nothing for %s / started / unknown id", (status, startsAt, bookingId) => {
    show(<MemberBookingCancel makerspaceId={7} makerspaceSlug="lab" bookingId={bookingId} status={status} startsAt={startsAt} />);
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("module-off absence", () => {
  it("renders no cancel controls when the API omits bookings and events (modules off)", async () => {
    const { MemberActivityPanel } = await import("./MemberActivity");
    show(<MemberActivityPanel makerspaceId={7} makerspaceSlug="lab" activity={{
      active_hardware_loans: [], recent_presence_sessions: [], currently_checked_in: false,
      accountability: { membership_active: true, waiver_acceptance_required: false, restriction_code: null },
    }} />);
    expect(screen.queryByRole("button", { name: /Cancel (registration|booking)/ })).toBeNull();
    expect(memberRequest).not.toHaveBeenCalled();
  });
});
