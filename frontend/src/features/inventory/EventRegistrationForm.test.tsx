import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { getAccessToken, refreshAccessToken, tenantPublicRequest } = vi.hoisted(() => ({
  getAccessToken: vi.fn(),
  refreshAccessToken: vi.fn(),
  tenantPublicRequest: vi.fn(),
}));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, getAccessToken, refreshAccessToken, tenantPublicRequest };
});

import { EventRegistrationForm } from "./EventRegistrationForm";

function renderForm() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <EventRegistrationForm
          makerspaceSlug="forge"
          signInHref="/m/forge/member"
          publicToken="evt-1"
          waitlist={false}
          approvalRequired={false}
          customForm={[]}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("event registration session", () => {
  beforeEach(() => {
    getAccessToken.mockReturnValue("");
    refreshAccessToken.mockReset();
    tenantPublicRequest.mockReset();
  });

  it("restores a reloaded member's session and shows the form", async () => {
    refreshAccessToken.mockResolvedValue(true);
    renderForm();

    expect(await screen.findByRole("button", { name: "Register" })).toBeInTheDocument();
    expect(refreshAccessToken).toHaveBeenCalled();
  });

  it("acknowledges the generic result without claiming a place was recorded", async () => {
    const user = userEvent.setup();
    getAccessToken.mockReturnValue("signed-in");
    tenantPublicRequest.mockResolvedValue({ status: "registered" });
    renderForm();
    await user.click(screen.getByRole("button", { name: "Register" }));
    expect(await screen.findByText("Check your event activity to see whether a place has been confirmed.")).toBeVisible();
    expect(screen.queryByText("The makerspace has recorded your registration.")).toBeNull();
  });

  it("offers sign-in before the form when nobody is signed in", async () => {
    refreshAccessToken.mockResolvedValue(false);
    renderForm();

    expect(await screen.findByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/m/forge/member");
    expect(screen.queryByRole("button", { name: "Register" })).not.toBeInTheDocument();
  });
});
