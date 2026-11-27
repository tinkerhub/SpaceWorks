/**
 * The checked-in borrow form when the roster cannot be read, or refuses at submit.
 *
 * The backend fails closed: an unreadable roster is a 503, never "not checked in", and
 * submit re-verifies against a FRESH roster, so a person who checked out after the
 * lookup is refused there. The form must say which of those happened and must never
 * let a request out without a confirmed roster identity.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiError } from "../../lib/apiErrors";

const { submitPublicRequest, lookupCheckin, getAccessToken, refreshAccessToken } = vi.hoisted(() => ({
  submitPublicRequest: vi.fn(),
  lookupCheckin: vi.fn(),
  getAccessToken: vi.fn(),
  refreshAccessToken: vi.fn(),
}));

vi.mock("./api", async () => {
  const actual = await vi.importActual<typeof import("./api")>("./api");
  return { ...actual, submitPublicRequest, lookupCheckin };
});

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, getAccessToken, refreshAccessToken };
});

import { PublicRequestPanel } from "./PublicRequestPanel";

const ELIGIBLE = {
  mid: 443, name: "Ada Example", avatar: "", purpose: "Working on a project",
  project_name: "Metrocard", eligible: true, reason: "" as const,
};

function renderPanel() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <PublicRequestPanel requestAccess="checked_in" items={[{ productId: 7, name: "Logic analyzer", quantity: 1 }]}
        makerspaceSlug="makerspace" onClear={() => {}} />
    </QueryClientProvider>,
  );
}

async function lookUp() {
  fireEvent.change(await screen.findByLabelText(/your name/i), { target: { value: "ada example" } });
  fireEvent.click(screen.getByRole("button", { name: /find me/i }));
  await waitFor(() => expect(lookupCheckin).toHaveBeenCalledTimes(1));
}

function fillPurpose() {
  fireEvent.change(screen.getByLabelText(/what.*for|purpose|needed for/i), { target: { value: "Bench testing" } });
}

describe("checked-in borrow requests when the roster says no or cannot answer", () => {
  beforeEach(() => {
    submitPublicRequest.mockReset();
    lookupCheckin.mockReset();
    getAccessToken.mockReset();
    getAccessToken.mockReturnValue(null);
    refreshAccessToken.mockReset();
    refreshAccessToken.mockResolvedValue(null);
  });

  it("reports an unreadable roster as an outage, not as 'not checked in', and keeps submit locked", async () => {
    lookupCheckin.mockRejectedValue(apiError(503, { detail: "Check-in service is unavailable.", code: "checkin_unavailable" }));
    renderPanel();
    await lookUp();

    expect(await screen.findByRole("alert")).toHaveTextContent(/could not check the check-in list/i);
    expect(screen.queryByText(/no one is checked in under that name/i)).not.toBeInTheDocument();
    fillPurpose();
    expect(screen.getByRole("button", { name: /submit|send request/i })).toBeDisabled();
    expect(submitPublicRequest).not.toHaveBeenCalled();
  });

  it("tells the visitor to ask the desk when the space has no roster set up", async () => {
    lookupCheckin.mockRejectedValue(apiError(503, {
      detail: "Check-in is not set up for this makerspace yet. Please ask the staff at the desk.",
      code: "checkin_unavailable", reason: "not_configured",
    }));
    renderPanel();
    await lookUp();

    expect(await screen.findByRole("alert")).toHaveTextContent(/ask the staff at the desk/i);
    expect(screen.queryByText(/please try again/i)).not.toBeInTheDocument();
  });

  it("lets the person search again after an outage", async () => {
    lookupCheckin.mockRejectedValueOnce(apiError(503, { detail: "Check-in service is unavailable.", code: "checkin_unavailable" }));
    lookupCheckin.mockResolvedValueOnce([ELIGIBLE]);
    renderPanel();
    await lookUp();
    await screen.findByRole("alert");

    fireEvent.click(screen.getByRole("button", { name: /find me/i }));

    expect(await screen.findByText("Metrocard")).toBeInTheDocument();
    expect(screen.queryByText(/could not check the check-in list/i)).not.toBeInTheDocument();
  });

  it.each([
    [403, "not_checked_in", "You are not currently checked in."],
    [403, "project_required", "Set your check-in to 'Working on a project' and choose a project, then try again."],
    [503, "checkin_unavailable", "Check-in service is unavailable."],
  ])("shows the server's %s %s refusal at submit and keeps the same retry key", async (status, code, detail) => {
    lookupCheckin.mockResolvedValue([ELIGIBLE]);
    submitPublicRequest.mockRejectedValueOnce(apiError(status, { detail, code }));
    submitPublicRequest.mockResolvedValueOnce({ public_token: "tok-1", status: "pending_approval" });
    renderPanel();
    await lookUp();
    fillPurpose();
    const submit = screen.getByRole("button", { name: /submit|send request/i });
    await waitFor(() => expect(submit).toBeEnabled());

    fireEvent.click(submit);
    expect(await screen.findByText(detail)).toBeInTheDocument();

    await waitFor(() => expect(screen.getByRole("button", { name: /submit|send request/i })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: /submit|send request/i }));
    await waitFor(() => expect(submitPublicRequest).toHaveBeenCalledTimes(2));
    const [first, second] = submitPublicRequest.mock.calls;
    // An unchanged retry reuses its Idempotency-Key, so a submit that DID land
    // server-side before the error is replayed rather than filed twice.
    expect(second[2]).toBe(first[2]);
    expect(second[1]).toMatchObject({ checkin_mid: 443, name: "Ada Example" });
  });
});
