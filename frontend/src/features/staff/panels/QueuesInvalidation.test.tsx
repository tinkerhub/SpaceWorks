import { QueryClient } from "@tanstack/react-query";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it } from "vitest";
import { useQueueActions } from "./useQueueActions";
import { endHardwareTest, hardwareHttp, json, maker, requestA, requestB, startHardwareTest } from "../../../test/hardwareOwnershipHarness";
import { mountStaff } from "../../../test/staffUploadHarness";

beforeEach(startHardwareTest);
afterEach(endHardwareTest);

it("marks the updated request, affected product, and scoped audit history stale", async () => {
  const user = userEvent.setup();
  hardwareHttp((call) => call.path.endsWith("/accept") ? json(requestA) : undefined);
  function Actions() {
    const { runAction } = useQueueActions(maker);
    return <button onClick={() => void runAction("/admin/requests/1/accept", {}, "Saved", "Failed")}>Accept request</button>;
  }
  const { client } = mountStaff(<Actions />, new QueryClient());
  const updated = [["request-timeline", requestA.id], ["chain-of-custody", requestA.items[0].product_id], ["audit", "makerspace=7&page=2"]];
  const untouched = [["request-timeline", requestB.id], ["chain-of-custody", 999], ["audit", "makerspace=8&page=1"]];
  for (const key of [...updated, ...untouched]) client.setQueryData(key, {});
  await user.click(screen.getByRole("button", { name: "Accept request" }));
  await screen.findByText("Saved");
  expect(updated.every((key) => client.getQueryState(key)?.isInvalidated)).toBe(true);
  expect(untouched.every((key) => client.getQueryState(key)?.isInvalidated === false)).toBe(true);
});
