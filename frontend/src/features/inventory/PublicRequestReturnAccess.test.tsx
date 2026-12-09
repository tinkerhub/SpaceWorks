import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { getSessionGeneration, setAccessToken } from "../../lib/apiSession";
import { accessToken } from "../../test/accessTokens";
import { lendingClient, mountLending, resetLendingSession, selection } from "../../test/publicLendingHarness";
import { PublicRequestPanel } from "./PublicRequestPanel";

const { tenantPublicRequest } = vi.hoisted(() => ({ tenantPublicRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../lib/api")>(), publicV1Request: vi.fn(async (path: string) => path === "/memberships/me"
      ? { memberships: [{ makerspace: { slug: "a" }, membership_status: "active", waiver_acceptance_required: false }] }
      : { access_status: "active" }), tenantPublicRequest,
}));

beforeEach(() => { resetLendingSession(); tenantPublicRequest.mockReset(); });
const panel = (selfCheckout: boolean) => <PublicRequestPanel makerspaceSlug="a" items={selection} onClear={vi.fn()}
  membershipOn selfCheckout={selfCheckout} memberAreaHref="/m/a/member" />;

it("keeps inline evidence and scanning behind the settled sign-in gate", async () => {
  const user = userEvent.setup();
  mountLending(panel(true));
  await user.click(screen.getByRole("button", { name: "Scan a tool" }));
  expect(await screen.findByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/m/a/member");
  expect(screen.queryByLabelText("Issue photo")).toBeNull();
  expect(screen.queryByLabelText("Return photo")).toBeNull();
  expect(tenantPublicRequest).not.toHaveBeenCalled();
});

it("offers an outstanding borrower inline return with checkout disabled", async () => {
  const user = userEvent.setup();
  setAccessToken(accessToken("return-member", { user_id: 9 }));
  tenantPublicRequest.mockResolvedValue({ active: true, session: null, can_return_tools: true });
  mountLending(panel(false));
  await user.click(await screen.findByRole("button", { name: "Return a tool" }));
  expect(screen.getByLabelText("Return photo")).toBeEnabled();
  expect(screen.queryByLabelText("Issue photo")).toBeNull();
});

it("invalidates signed-in hardware history for the submitting tenant", async () => {
  const user = userEvent.setup();
  setAccessToken(accessToken("history-member", { user_id: 9 }));
  tenantPublicRequest.mockImplementation((_slug: string, path: string) => Promise.resolve(
    path.endsWith("/tools/return-access") ? { can_return_tools: false } : {
      public_token: "fresh-reference", status: "pending_approval",
    },
  ));
  const client = lendingClient();
  const mine = ["my-requests", "a", getSessionGeneration(), "hardware", "recent"];
  const other = ["my-requests", "b", getSessionGeneration(), "hardware", "recent"];
  client.setQueryData(mine, []);
  client.setQueryData(other, []);
  mountLending(panel(false), client);
  const submit = await screen.findByRole("button", { name: "Send request" });
  await waitFor(() => expect(submit).toBeEnabled());
  await user.click(submit);
  expect(await screen.findByText("fresh-reference")).toBeVisible();
  expect(client.getQueryState(mine)?.isInvalidated).toBe(true);
  expect(client.getQueryState(other)?.isInvalidated).toBe(false);
});
