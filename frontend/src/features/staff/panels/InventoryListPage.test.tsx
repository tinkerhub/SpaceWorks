import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it } from "vitest";
import { cleanUploadSession, http, json, mountStaff, resetUploadSession } from "../../../test/staffUploadHarness";
import { useInventoryListPage } from "./InventoryListPage";

beforeEach(resetUploadSession);
afterEach(cleanUploadSession);

it("opens page two using the same scoped collection endpoint", async () => {
  const user = userEvent.setup();
  const path = "/admin/inventory/needs-fix?makerspace=7";
  const net = http((call) => json({
    count: 25, results: [{ name: call.path.endsWith("&page=2") ? "Second-page record" : "First-page record" }],
  }));
  function Harness() {
    const page = useInventoryListPage<{ name: string }>(["needs-fix-shelf", 7], path);
    return <>{page.data?.results.map((item) => <p key={item.name}>{item.name}</p>)}{page.pagination}</>;
  }
  mountStaff(<Harness />);
  await screen.findByText("First-page record");
  await user.click(within(screen.getByRole("navigation", { name: "Pagination" })).getByRole("button", { name: "Next" }));
  expect(await screen.findByText("Second-page record")).toBeVisible();
  expect(net.calls.map((call) => call.path)).toEqual([path, `${path}&page=2`]);
});
