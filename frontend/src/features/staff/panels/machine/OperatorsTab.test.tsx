import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it } from "vitest";

import { cleanUploadSession, http, json, mountStaff, noContent, resetUploadSession } from "../../../../test/staffUploadHarness";
import { OperatorsTab } from "./OperatorsTab";

beforeEach(resetUploadSession);
afterEach(cleanUploadSession);

it("lets a full operator manage lower levels and protects existing full operators", async () => {
  const net = http((call) => {
    if (call.method === "DELETE") return noContent();
    if (call.path.endsWith("/operators")) return json([
      { id: 1, user: 20, username: "admin operator", access_level: "full", assigned_at: "2026-11-01" },
      { id: 2, user: 21, username: "floor operator", access_level: "operate", assigned_at: "2026-11-01" },
    ]);
    return json([]);
  });
  mountStaff(<OperatorsTab machineId={7} canDelegate canAssignFull={false} />);
  const user = userEvent.setup();
  const protectedRow = await screen.findByRole("row", { name: /admin operator/ });
  expect(within(protectedRow).queryByRole("combobox")).not.toBeInTheDocument();
  expect(within(protectedRow).queryByRole("button", { name: "Remove…" })).not.toBeInTheDocument();

  const editableRow = screen.getByRole("row", { name: /floor operator/ });
  await user.click(within(editableRow).getByRole("combobox", { name: "Access level for floor operator" }));
  expect(within(screen.getByRole("listbox")).queryByRole("option", { name: "Full" })).not.toBeInTheDocument();
  await user.keyboard("{Escape}");
  await user.click(within(editableRow).getByRole("button", { name: "Remove…" }));
  await user.click(await screen.findByRole("button", { name: "Remove operator" }));
  await waitFor(() => expect(net.writes().some(({ path, method }) => path.endsWith("/operators/21") && method === "DELETE")).toBe(true));
});
