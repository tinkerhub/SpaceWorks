/**
 * The operator switched the public request mode ("anyone" <-> "checked in") while a visitor
 * had the form open. The server answers the stale body with a typed 409
 * `request_mode_changed` instead of field errors for fields this form never showed; the
 * form must say so and offer a Reload, because no edit of the old form can succeed.
 *
 * And the account-less ("anyone") body itself must never carry the check-in field, or the
 * server's stale-shape check could misread a correct submission.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiError } from "../../lib/apiErrors";

const { submitPublicRequest, getAccessToken, refreshAccessToken } = vi.hoisted(() => ({
  submitPublicRequest: vi.fn(),
  getAccessToken: vi.fn(),
  refreshAccessToken: vi.fn(),
}));

vi.mock("./api", async () => {
  const actual = await vi.importActual<typeof import("./api")>("./api");
  return { ...actual, submitPublicRequest };
});

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, getAccessToken, refreshAccessToken };
});

import { PublicRequestPanel } from "./PublicRequestPanel";

const MODE_CHANGED = "This makerspace changed how requests work. Reload the page.";

function renderAnyone() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <PublicRequestPanel requestAccess="anyone" items={[{ productId: 7, name: "Logic analyzer", quantity: 1 }]}
        makerspaceSlug="makerspace" onClear={() => {}} />
    </QueryClientProvider>,
  );
}

async function fillAndSubmit() {
  await waitFor(() => expect(screen.getByLabelText(/your name/i)).toBeTruthy());
  fireEvent.change(screen.getByLabelText(/your name/i), { target: { value: "Ada Lovelace" } });
  fireEvent.change(screen.getByLabelText(/^email$/i), { target: { value: "ada@example.test" } });
  fireEvent.change(screen.getByLabelText(/request purpose/i), { target: { value: "Bench diagnostics" } });
  fireEvent.click(screen.getByRole("button", { name: /submit request/i }));
  await waitFor(() => expect(submitPublicRequest).toHaveBeenCalledTimes(1));
}

describe("public borrow form after the request mode changed", () => {
  const reload = vi.fn();
  const original = window.location;

  beforeEach(() => {
    submitPublicRequest.mockReset();
    getAccessToken.mockReset();
    getAccessToken.mockReturnValue("");
    refreshAccessToken.mockReset();
    refreshAccessToken.mockResolvedValue(false);
    reload.mockReset();
    Object.defineProperty(window, "location", { configurable: true, value: { ...original, reload } });
  });

  afterEach(() => {
    Object.defineProperty(window, "location", { configurable: true, value: original });
  });

  it("sends an account-less body with contact details and no check-in field", async () => {
    submitPublicRequest.mockResolvedValue({ public_token: "tok-1" });
    renderAnyone();
    await fillAndSubmit();

    const [, payload] = submitPublicRequest.mock.calls[0];
    expect(payload).toMatchObject({ contact_name: "Ada Lovelace", contact_email: "ada@example.test" });
    expect(payload).not.toHaveProperty("checkin_mid");
  });

  it("explains the change and offers a Reload instead of field errors", async () => {
    submitPublicRequest.mockRejectedValue(apiError(409, { detail: MODE_CHANGED, code: "request_mode_changed" }));
    renderAnyone();
    await fillAndSubmit();

    expect(await screen.findByText(MODE_CHANGED)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reload" }));
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("offers no Reload for an ordinary refusal", async () => {
    submitPublicRequest.mockRejectedValue(apiError(400, { detail: "One or more products are unavailable for request." }));
    renderAnyone();
    await fillAndSubmit();

    expect(await screen.findByText(/unavailable for request/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reload" })).not.toBeInTheDocument();
  });
});
