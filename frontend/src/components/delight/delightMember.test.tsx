import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { memberRequest, staffRequestBlob } = vi.hoisted(() => ({ memberRequest: vi.fn(), staffRequestBlob: vi.fn() }));
vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, memberRequest, staffRequestBlob };
});
// The row actions fetch on their own; they are not what these tests are about.
vi.mock("../../features/members/MemberCalendarActions", () => ({ MemberCalendarActions: () => null }));
vi.mock("../../features/members/MemberCancelActions", () => ({ MemberEventCancel: () => null, MemberBookingCancel: () => null }));

import { MemberActivityPanel, type MemberActivity } from "../../features/members/MemberActivity";
import { MemberEventFeedback } from "../../features/members/MemberEventFeedback";
import { preferReducedMotion } from "./delightTestUtils";

const activity: MemberActivity = {
  active_hardware_loans: [],
  event_registrations: [{
    registration_id: 7, event_title: "Soldering night", starts_at: "2026-12-01T18:00:00Z", status: "registered",
    waitlist_position: null, checkin_token: "chk-7", feedback_available: false, feedback_path: null, certificate: null,
  }],
  recent_presence_sessions: [],
  currently_checked_in: false,
  accountability: { membership_active: true, waiver_acceptance_required: false, restriction_code: null },
};

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><MemoryRouter>{children}</MemoryRouter></QueryClientProvider>);
}
const renderActivity = () => wrap(<MemberActivityPanel activity={activity} makerspaceId={3} makerspaceSlug="forge" />);
// The panel's own root: QueryClientProvider and MemoryRouter render no element of their own.
const activityPanel = () => document.body.firstElementChild?.firstElementChild;

beforeEach(() => {
  staffRequestBlob.mockResolvedValue(new Blob(["<svg/>"], { type: "image/svg+xml" }));
  // jsdom has no object URLs; the QR is handed to <img> as one.
  URL.createObjectURL = vi.fn(() => "blob:qr");
  URL.revokeObjectURL = vi.fn();
  memberRequest.mockImplementation(async (_path: string, init?: RequestInit) => init?.method === "POST"
    ? {}
    : { survey: { title: "How was it?", questions: [] }, requires_auth: false, certificate: null });
});
afterEach(() => {
  vi.unstubAllGlobals();
  memberRequest.mockReset();
  staffRequestBlob.mockReset();
});

describe("logbook open (DS feedback sw-delight-logbook) on the member's activity log", () => {
  it("opens the activity log like a cover when it mounts", () => {
    renderActivity();
    expect(activityPanel()).toHaveClass("sw-delight-logbook");
  });

  it("is silent under reduced motion", () => {
    preferReducedMotion();
    renderActivity();
    expect(activityPanel()).not.toHaveClass("sw-delight-logbook");
  });
});

describe("pass tear (DS feedback sw-delight-pass) on the event check-in pass", () => {
  it("tears the check-in QR in from above when the member opens it", async () => {
    renderActivity();
    fireEvent.click(screen.getByRole("button", { name: "Show check-in QR" }));
    expect(await screen.findByRole("img", { name: "Your check-in QR code" })).toHaveClass("sw-delight-pass");
  });

  it("is silent under reduced motion", async () => {
    preferReducedMotion();
    renderActivity();
    fireEvent.click(screen.getByRole("button", { name: "Show check-in QR" }));
    expect(await screen.findByRole("img", { name: "Your check-in QR code" })).not.toHaveClass("sw-delight-pass");
  });
});

describe("result arrive on recorded event feedback", () => {
  async function sendFeedback() {
    wrap(<MemberEventFeedback makerspaceId={3} makerspaceSlug="forge" registrationId={7} feedbackPath="/member/feedback/7/" certificate={null} />);
    fireEvent.click(screen.getByRole("button", { name: "Leave feedback" }));
    fireEvent.click(await screen.findByRole("button", { name: "Send feedback" }));
    return (await screen.findByText("Feedback recorded.")).closest("[role=status]");
  }

  it("lands the recorded result with the small scale-in", async () => {
    expect(await sendFeedback()).toHaveClass("sw-delight-result");
  });

  it("is silent under reduced motion", async () => {
    preferReducedMotion();
    expect(await sendFeedback()).not.toHaveClass("sw-delight-result");
  });
});
