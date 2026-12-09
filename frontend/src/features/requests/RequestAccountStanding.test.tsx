import { screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { Route, Routes } from "react-router-dom";
import { setAccessToken } from "../../lib/apiSession";
import { accessToken, hardware, json, page, requestHistoryNetwork } from "../../test/requestHistoryHarness";
import { PublicRequestPanel } from "../inventory/PublicRequestPanel";
import { PublicMachineServicePage } from "../machineService/PublicMachineServicePage";
import { genericType, printerType } from "../machineService/serviceTestFixtures";
import { PublicPrintRequestPage } from "../printing/PublicPrintRequestPage";
import { MyRequestsPage } from "./MyRequestsPage";

let net: ReturnType<typeof requestHistoryNetwork>;
beforeEach(() => {
  net = requestHistoryNetwork({ accounts: true });
  setAccessToken(accessToken("borrower"));
});
afterEach(() => net.dispose());

describe("request surfaces use current server standing", () => {
  it("only shows outstanding items for a restricted member, including loans on later pages", async () => {
    net.me.mockResolvedValue(json({ username: "borrower", access_status: "restricted", return_only: true }));
    const held = hardware("held");
    net.mine.mockImplementation(async (url) => json(url.searchParams.get("page") === "1"
      ? page([hardware("old-returned", "returned")], 2, "?page=2")
      : page([{ ...held, items: [
        ...held.items,
        { ...held.items[0], product_name: "Already handed back", issued_quantity: 2, returned_quantity: 2 },
      ] }], 2)));
    net.mount(<Routes><Route path="/m/:slug/my-requests" element={<MyRequestsPage />} /></Routes>);
    expect(await screen.findByText("Tool held")).toBeVisible();
    expect(screen.getByText("Up to 2")).toBeVisible();
    expect(screen.queryByText("Already handed back")).not.toBeInTheDocument();
    expect(screen.queryByText("Tool old-returned")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open private status link" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show requests saved on this browser" })).not.toBeInTheDocument();
    expect(net.mine.mock.calls.map(([url]) => [url.pathname, url.search])).toEqual([
      ["/api/v1/public/a/requests/mine", "?page=1"], ["/api/v1/public/a/requests/mine", "?page=2"],
    ]);
  });

  it.each(["restricted", "suspended", "membership", "waiver"] as const)("keeps the hardware form closed for %s", async (barrier) => {
    if (barrier === "suspended") net.me.mockResolvedValue(json({ detail: "Account access is suspended." }, 401));
    else net.me.mockResolvedValue(json({ username: "borrower", access_status: barrier === "restricted" ? "restricted" : "active" }));
    net.other.mockImplementation(async (url) => {
      if (url.pathname.endsWith("/memberships/me")) return json({ memberships: barrier === "waiver"
        ? [{ makerspace: { slug: "a" }, membership_status: "active", waiver_acceptance_required: true }] : [] });
      if (url.pathname.endsWith("/presence-sessions/current")) return json({ active: false, can_return_tools: false });
      throw new Error(`Unexpected request: ${url}`);
    });
    net.mount(<PublicRequestPanel makerspaceSlug="a" items={[{ productId: 1, name: "Tool", quantity: 1 }]}
      membershipOn={barrier === "membership" || barrier === "waiver"}
      requestAccess={barrier === "restricted" ? "checked_in" : undefined}
      selfCheckout memberAreaHref="/m/a/member" checkoutHref="/m/a/checkout" onClear={() => {}} />);
    expect(await screen.findByText({
      restricted: "Your access is restricted", suspended: "Account access is suspended.",
      membership: "An active membership is required", waiver: "Accept the current waiver",
    }[barrier])).toBeVisible();
    expect(screen.queryByRole("button", { name: "Send request" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/as it appears/)).not.toBeInTheDocument();
    expect(net.other.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
  });

  it.each([false, true])("never opens intake or upload controls to a restricted account (printing=%s)", async (printing) => {
    net.me.mockResolvedValue(json({ username: "borrower", access_status: "restricted" }));
    const bootstrap = net.bootstraps.get("a")!;
    bootstrap.modules.push("machines", "printing");
    bootstrap.makerspace.request_access = "checked_in";
    net.other.mockImplementation(async (url) => {
      if (url.pathname.endsWith("/machine-service/types")) {
        return json(page([genericType, printerType]));
      }
      throw new Error(`Unexpected request: ${url}`);
    });
    net.mount(<Routes><Route path="/m/:slug/service" element={printing ? <PublicPrintRequestPage /> : <PublicMachineServicePage />} /></Routes>,
      "/m/a/service?type=11");
    expect(await screen.findByText("Your access is restricted")).toBeVisible();
    expect(screen.queryByLabelText(/as it appears|^Title$|^Attachments$/i)).not.toBeInTheDocument();
    expect(net.other.mock.calls.every(([url]) => url.pathname.endsWith("/machine-service/types"))).toBe(true);
  });
});
