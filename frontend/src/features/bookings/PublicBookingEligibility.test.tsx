import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

import { StructuredApiError } from "../../lib/api";
import { PublicBookingForm } from "./PublicBookingForm";
import type { PublicBookableSpace } from "./publicBookingsApi";

const { request, bootstrap, session, calendar } = vi.hoisted(() => ({
  request: vi.fn(), bootstrap: vi.fn(), session: vi.fn(), calendar: vi.fn(),
}));
vi.mock("../../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../lib/api")>(),
  tenantPublicRequest: request,
  bootstrapTenant: bootstrap,
}));
vi.mock("../inventory/usePublicSession", () => ({ usePublicSession: session }));
vi.mock("./AvailabilityCalendar", () => ({
  AvailabilityCalendar: () => { calendar(); return <p>Public availability</p>; },
}));

const space: PublicBookableSpace = {
  public_token: "room", name: "Meeting room", kind: "meeting", description: "",
  capacity: 10, location: "", image_url: "", approval_mode: "approve",
  show_public_availability: true, show_public_booker_names: false, custom_form: null,
};

function mount(eligibilitySupported: boolean | undefined = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><MemoryRouter>
    <PublicBookingForm makerspaceSlug="forge" space={space} memberHref="/m/forge/member" eligibilitySupported={eligibilitySupported} />
  </MemoryRouter></QueryClientProvider>);
}

beforeEach(() => {
  request.mockReset();
  bootstrap.mockReset();
  session.mockReturnValue({ authenticated: true, settled: true, signedOut: false });
});

it("offers sign-in while keeping availability public", () => {
  session.mockReturnValue({ authenticated: false, settled: true, signedOut: true });
  mount();
  expect(screen.getByText("Public availability")).toBeVisible();
  expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/m/forge/member");
  expect(screen.queryByRole("button", { name: "Request booking" })).not.toBeInTheDocument();
  expect(request).not.toHaveBeenCalled();
});

it("uses the server's presence gate and unlocks booking after a recheck", async () => {
  request.mockRejectedValueOnce(new StructuredApiError(403, {
    code: "presence_required", detail: "An active presence session is required.",
  })).mockResolvedValueOnce({ eligible: true });
  mount();
  expect(await screen.findByText("Start a presence session")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Request booking" })).not.toBeInTheDocument();
  await userEvent.setup().click(screen.getByRole("button", { name: "Check again" }));
  expect(await screen.findByRole("button", { name: "Request booking" })).toBeEnabled();
  expect(request).toHaveBeenCalledWith("forge", "/public/forge/spaces/room/book/eligibility/", {
    method: "GET",
  });
});

it("leaves the 1.0.0 submission quota untouched until the user requests a booking", async () => {
  request.mockResolvedValueOnce({ status: "pending" });
  mount(false);
  const submit = await screen.findByRole("button", { name: "Request booking" });
  expect(request).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("Starts"), { target: { value: "2099-01-01T10:00" } });
  fireEvent.change(screen.getByLabelText("Ends"), { target: { value: "2099-01-01T11:00" } });
  await userEvent.setup().click(submit);
  await screen.findByText("Booking request received");
  expect(request).toHaveBeenCalledExactlyOnceWith("forge", "/public/forge/spaces/room/book/", {
    method: "POST", body: expect.stringContaining('"starts_at"'),
  });
});

it("rechecks the capability after an open SPA sees the API roll back", async () => {
  request.mockRejectedValueOnce(new StructuredApiError(401, { detail: "Unknown route" }));
  bootstrap.mockResolvedValueOnce({ public_api: {} });
  mount();
  expect(await screen.findByRole("button", { name: "Request booking" })).toBeEnabled();
  expect(bootstrap).toHaveBeenCalledExactlyOnceWith({ slug: "forge" });
  expect(request).toHaveBeenCalledTimes(1);
});

it("uses the existing submission route for an eligible legacy browser client", async () => {
  request.mockRejectedValueOnce(new StructuredApiError(401, { detail: "Invalid client signature." }))
    .mockResolvedValueOnce({ eligible: true });
  bootstrap.mockResolvedValueOnce({ public_api: { submission_eligibility_get: true } });
  mount();

  expect(await screen.findByRole("button", { name: "Request booking" })).toBeEnabled();
  expect(request).toHaveBeenNthCalledWith(2, "forge", "/public/forge/spaces/room/book/?eligibility=true", {
    method: "POST", body: "{}",
  });
});

it("retains the form and explains when the slot already has a request with different answers", async () => {
  const user = userEvent.setup();
  const detail = "You already requested this slot with different answers. Contact staff to update your request.";
  request.mockResolvedValueOnce({ eligible: true }).mockRejectedValueOnce(new StructuredApiError(409, {
    code: "pending_booking_answers_conflict", detail,
  }));
  mount();

  const submit = await screen.findByRole("button", { name: "Request booking" });
  const starts = screen.getByLabelText("Starts");
  const ends = screen.getByLabelText("Ends");
  fireEvent.change(starts, { target: { value: "2099-01-01T10:00" } });
  fireEvent.change(ends, { target: { value: "2099-01-01T11:00" } });
  await user.click(submit);

  expect(await screen.findByText(detail)).toBeVisible();
  expect(starts).toHaveValue("2099-01-01T10:00");
  expect(ends).toHaveValue("2099-01-01T11:00");
  expect(screen.getByRole("button", { name: "Request booking" })).toBeEnabled();
});
