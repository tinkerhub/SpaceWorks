import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

import { StructuredApiError } from "../../lib/api";
import { EventCheckInStationPage } from "./EventCheckInStationPage";

const { download, revoke, unlock, wipe } = vi.hoisted(() => ({
  download: vi.fn(), revoke: vi.fn(), unlock: vi.fn(), wipe: vi.fn(),
}));
vi.mock("../staff/eventCheckInOfflineApi", () => ({
  endStationSession: revoke, startStationSession: unlock, downloadStationRoster: download, syncStationRoster: vi.fn(),
}));
vi.mock("../staff/eventCheckInOfflineStore", () => ({ wipeOfflineState: wipe }));
vi.mock("../staff/OfflineCheckInOperator", () => ({ OfflineCheckInOperator: ({ download }: { download: () => Promise<unknown> }) => <>
  <p>Attendee roster</p><button onClick={() => void download()}>Fetch roster</button>
</> }));
vi.mock("../inventory/useMakerspacePublic", () => ({
  useMakerspacePublic: () => ({ header: { name: "Forge", logoUrl: null } }),
}));

beforeEach(() => vi.resetAllMocks());

async function unlockStation() {
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={["/event-check-in/door"]}><Routes>
    <Route path="/event-check-in/:stationToken" element={<EventCheckInStationPage />} />
  </Routes></MemoryRouter>);
  await user.type(screen.getByLabelText("Station PIN"), "12345678");
  await user.click(screen.getByRole("button", { name: "Unlock station" }));
  await screen.findByText("Attendee roster");
  return user;
}

async function wipeStation(user: Awaited<ReturnType<typeof unlockStation>>) {
  await user.click(await screen.findByRole("button", { name: "Wipe data and lock station…" }));
  await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Wipe and lock" }));
}

it("wipes the local roster once and retries an unconfirmed station revocation", async () => {
  revoke.mockRejectedValueOnce(new Error("Offline")).mockResolvedValueOnce(undefined);
  const user = await unlockStation();
  await wipeStation(user);

  expect(await screen.findByText(/station session could not be revoked/)).toBeVisible();
  expect(screen.getByText("Attendee data was wiped from this device.")).toBeVisible();
  expect(screen.queryByText("Attendee roster")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Retry station lock" }));

  await waitFor(() => expect(screen.getByLabelText("Station PIN")).toBeVisible());
  expect(wipe).toHaveBeenCalledExactlyOnceWith("station:door");
  expect(revoke.mock.calls).toEqual([["door"], ["door"]]);
});

it.each([true, false])("handles a legacy 403 using the server's session deadline (expired: %s)", async (expired) => {
  download.mockResolvedValue({ server_time: "2026-07-23T10:00:00Z", sync_deadline: expired
    ? "2026-07-23T10:00:00Z" : "2026-07-23T11:00:00Z" });
  revoke.mockRejectedValue(new StructuredApiError(403, { detail: "Invalid station request." }));
  const user = await unlockStation();
  await user.click(screen.getByRole("button", { name: "Fetch roster" }));
  await wipeStation(user);

  if (expired) {
    expect(await screen.findByLabelText("Station PIN")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Retry station lock" })).not.toBeInTheDocument();
  } else {
    expect(await screen.findByRole("button", { name: "Retry station lock" })).toBeVisible();
    expect(screen.queryByLabelText("Station PIN")).not.toBeInTheDocument();
  }
  expect(wipe).toHaveBeenCalledExactlyOnceWith("station:door");
});
