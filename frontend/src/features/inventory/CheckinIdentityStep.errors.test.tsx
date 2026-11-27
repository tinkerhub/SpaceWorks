import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { lookupCheckin } = vi.hoisted(() => ({ lookupCheckin: vi.fn() }));
vi.mock("./api", async () => ({ ...await vi.importActual<typeof import("./api")>("./api"), lookupCheckin }));

import { StructuredApiError } from "../../lib/apiErrors";
import { renderCheckin, startLookup } from "../../test/checkinRegressionHarness";

beforeEach(() => { lookupCheckin.mockReset(); });

describe("CheckinIdentityStep lookup errors", () => {
  it("tells a throttled visitor to wait instead of blaming the roster", async () => {
    lookupCheckin.mockRejectedValue(new StructuredApiError(429, {
      detail: "Request was throttled. Expected available in 42 seconds.",
      code: "throttled",
    }));
    renderCheckin();
    startLookup();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many lookups from this network. Wait a minute and try again.",
    );
    expect(screen.queryByText(/could not check the check-in list/i)).not.toBeInTheDocument();
  });

  it("rounds a longer throttle window up to whole minutes", async () => {
    lookupCheckin.mockRejectedValue(new StructuredApiError(429, {
      detail: "Request was throttled. Expected available in 125 seconds.",
    }));
    renderCheckin();
    startLookup();
    expect(await screen.findByRole("alert")).toHaveTextContent("Wait 3 minutes and try again.");
  });

  it("keeps the roster-outage message for other failures", async () => {
    lookupCheckin.mockRejectedValue(new StructuredApiError(503, { detail: "Roster down" }));
    renderCheckin();
    startLookup();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "We could not check the check-in list just now. Please try again.",
    );
  });
});
