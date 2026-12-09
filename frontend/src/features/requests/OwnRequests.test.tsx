import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import { setAccessToken } from "../../lib/apiSession";
import { accessToken, hardware, json, machine, page, recent, requestHistoryNetwork } from "../../test/requestHistoryHarness";
import { MyRequestsPage } from "./MyRequestsPage";

let net: ReturnType<typeof requestHistoryNetwork>;
afterEach(() => net.dispose());
function start(modules?: string[]) {
  net = requestHistoryNetwork({ accounts: true, modules });
  setAccessToken(accessToken("account-one"));
}
const mount = () => net.mount(<Routes><Route path="/m/:slug/my-requests" element={<MyRequestsPage />} /></Routes>);
const branch = (kind: "Hardware" | "Machine service") => within(screen.getByRole("region", { name: `${kind} requests` }));
const findBranch = async (kind: "Hardware" | "Machine service") =>
  within(await screen.findByRole("region", { name: `${kind} requests` }));

describe("real account history transport and presentation", () => {
  it("starts with three recent requests per hardware status and lets the user switch views", async () => {
    start(["request_workflow"]);
    net.mine.mockImplementation(async (url) => url.searchParams.get("view") === "recent"
      ? json(recent(["issued", "returned"].map((status) => ({
        status, count: 5, results: [5, 4, 3].map((index) => hardware(`${status}-${index}`, status)),
      })))) : json(page([hardware("older-hardware")])));
    mount();
    const hw = await findBranch("Hardware");
    await hw.findByRole("heading", { name: "Issued" });
    for (const status of ["Issued", "Returned"]) {
      const group = within(hw.getByRole("heading", { name: status }).closest("section")!);
      expect(group.getAllByRole("link", { name: "Open private status link" }).map((link) => link.getAttribute("href")))
        .toEqual([5, 4, 3].map((index) => `/m/a/request?token=${status.toLowerCase()}-${index}`));
      expect(group.getByText("Showing 3 of 5")).toBeVisible();
    }
    expect(hw.queryByRole("navigation", { name: "Request pages" })).not.toBeInTheDocument();
    expect(net.mine.mock.calls.map(([url]) => url.pathname + url.search)).toEqual(["/api/v1/public/a/requests/mine?view=recent"]);
    fireEvent.click(hw.getByRole("button", { name: "Show all requests" }));
    expect(await hw.findByText("Tool older-hardware")).toBeVisible();
    expect(hw.queryByRole("heading", { name: "Issued" })).not.toBeInTheDocument();
    fireEvent.click(hw.getByRole("button", { name: "Show recent requests" }));
    expect(await hw.findByText("Tool issued-5")).toBeVisible();
    expect(net.mine.mock.calls.map(([url]) => url.search)).toEqual(["?view=recent", "?page=1"]);
  });

  it("paginates the full hardware and machine lists independently using local page URLs", async () => {
    start();
    net.mine.mockImplementation(async (url) => {
      if (url.searchParams.get("view") === "recent") return json(recent([]));
      const second = url.searchParams.get("page") === "2";
      const isMachine = url.pathname.includes("machine-service");
      const results = second ? [isMachine ? machine("machine-25") : hardware("hardware-25")]
        : Array.from({ length: 24 }, (_, index) => isMachine ? machine(`machine-${index + 1}`) : hardware(`hardware-${index + 1}`));
      return json(page(results, 25, second ? null : "https://attacker.example/private?name=Ada"));
    });
    mount();
    const hw = await findBranch("Hardware"), ms = await findBranch("Machine service");
    await hw.findByText("No recent hardware requests filed under this account in this makerspace.");
    fireEvent.click(hw.getByRole("button", { name: "Show all requests" }));
    await hw.findByText("Tool hardware-24");
    await ms.findByText("Project machine-24");
    expect(hw.getAllByRole("link", { name: "Open private status link" })).toHaveLength(24);
    expect(ms.getAllByRole("link", { name: "Open private status link" })).toHaveLength(24);
    expect(hw.getByText(/25 requests · Page 1 · Up to 24/)).toBeVisible();
    expect(hw.getByRole("button", { name: "Previous" })).toBeDisabled();
    fireEvent.click(hw.getByRole("button", { name: "Next" }));
    await screen.findByText("Tool hardware-25");
    expect(screen.queryByText("Tool hardware-1")).not.toBeInTheDocument();
    expect(ms.getByText("Project machine-1")).toBeVisible();
    expect(hw.getByRole("button", { name: "Next" })).toBeDisabled();
    expect(hw.getByRole("link", { name: "Open private status link" })).toHaveAttribute("href", "/m/a/request?token=hardware-25");
    expect(ms.getAllByRole("link", { name: "Open private status link" })[0]).toHaveAttribute("href", "/m/a/machine-service?token=machine-1");
    fireEvent.click(ms.getByRole("button", { name: "Next" }));
    await screen.findByText("Project machine-25");
    fireEvent.click(hw.getByRole("button", { name: "Previous" }));
    await screen.findByText("Tool hardware-1");
    expect(ms.getByText("Project machine-25")).toBeVisible();
    expect(net.mine.mock.calls.map(([url]) => url.pathname + url.search).sort()).toEqual([
      "/api/v1/public/a/machine-service-requests/mine?page=1", "/api/v1/public/a/machine-service-requests/mine?page=2",
      "/api/v1/public/a/requests/mine?page=1", "/api/v1/public/a/requests/mine?page=2", "/api/v1/public/a/requests/mine?view=recent",
    ]);
    expect(net.fetch.mock.calls.every(([url]) => !String(url).includes("attacker.example"))).toBe(true);
    for (const [, init] of net.mine.mock.calls) {
      expect(new Headers(init?.headers).get("Authorization")).toBe(`Bearer ${accessToken("account-one")}`);
      expect(new Headers(init?.headers).get("X-Publishable-Key")).toBe("public-a");
    }
    expect(net.other).not.toHaveBeenCalled();
  });

  it.each(["request_workflow", "machine_service"])("never calls the off branch when only %s is enabled", async (module) => {
    start([module]); mount();
    await screen.findByText(module === "request_workflow" ? "Tool hardware-1" : "Project machine-1");
    expect(net.mine).toHaveBeenCalledOnce();
    expect(net.mine.mock.calls[0][0].pathname).toContain(module === "request_workflow" ? "/requests/mine" : "/machine-service-requests/mine");
    expect(net.mine.mock.calls[0][0].search).toBe(module === "request_workflow" ? "?view=recent" : "?page=1");
    expect(screen.queryByRole("region", { name: module === "request_workflow" ? "Machine service requests" : "Hardware requests" })).not.toBeInTheDocument();
  });

  it.each(["hardware", "machine"])("keeps the other branch usable after a %s 404, then retries independently", async (failed) => {
    start();
    let fail = true;
    net.mine.mockImplementation(async (url) => {
      const isMachine = url.pathname.includes("machine-service");
      if (fail && isMachine === (failed === "machine")) return json({ detail: "Gone" }, 404);
      const request = hardware();
      return json(isMachine ? page([machine()]) : url.searchParams.has("view")
        ? recent([{ status: request.status, results: [request] }]) : page([request]));
    });
    mount();
    expect(await screen.findByText("These requests are unavailable here.")).toBeVisible();
    expect(await screen.findByText(failed === "machine" ? "Tool hardware-1" : "Project machine-1")).toBeVisible();
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByText(failed === "machine" ? "Project machine-1" : "Tool hardware-1");
    expect(net.mine).toHaveBeenCalledTimes(failed === "machine" ? 3 : 4);
  });

  it.each([200, 404])("renders and paginates 1.0.0 hardware history after a %s recent response", async (status) => {
    start(["request_workflow"]);
    net.mine.mockImplementation(async (url) => {
      const second = url.searchParams.get("page") === "2";
      if (status === 404 && url.searchParams.has("view")) return json({ detail: "Not found." }, 404);
      return json(page([hardware(second ? "page-two" : "page-one")], 25, second ? null : "next"));
    });
    mount();
    const hw = await findBranch("Hardware");
    expect(await hw.findByText("Tool page-one")).toBeVisible();
    expect(hw.queryByRole("button", { name: /show all|show recent/i })).not.toBeInTheDocument();
    fireEvent.click(hw.getByRole("button", { name: "Next" }));
    expect(await hw.findByText("Tool page-two")).toBeVisible();
    expect(net.mine.mock.calls.map(([url]) => url.search)).toEqual(
      status === 200 ? ["?view=recent", "?page=2"] : ["?view=recent", "?page=1", "?page=2"],
    );
  });

  it("offers the paginated hardware list when the recent view is unavailable", async () => {
    start(["request_workflow"]);
    net.mine.mockImplementation(async (url) => url.searchParams.has("view")
      ? json({ detail: "Unavailable" }, 503) : json(page([hardware("from-full-history")])));
    mount();
    const hw = await findBranch("Hardware");
    expect(await hw.findByText("Hardware requests didn't load")).toBeVisible();
    expect(net.mine.mock.calls.map(([url]) => url.search)).toEqual(["?view=recent"]);
    fireEvent.click(hw.getByRole("button", { name: "Show all requests" }));
    expect(await hw.findByText("Tool from-full-history")).toBeVisible();
    expect(net.mine.mock.calls.map(([url]) => url.search)).toEqual(["?view=recent", "?page=1"]);
  });

  it("shows exact per-request quantities and excludes unrelated PII, evidence, staff reasons and cancel actions", async () => {
    start(["request_workflow"]);
    net.mine.mockResolvedValueOnce(json(recent([{ status: "cancelled", results: [hardware("owned", "cancelled")] }])));
    mount();
    const region = await findBranch("Hardware");
    await region.findByText("Cancelled");
    const values = { Requested: "9", Accepted: "6", "Handed out": "4", Returned: "2" };
    for (const [label, value] of Object.entries(values)) expect(region.getByText(label).parentElement).toHaveTextContent(value);
    expect(screen.queryByText(/Private staff reason|other@example.com|unrelated-person|private-photo.jpg/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /cancel/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /cancel/i })).not.toBeInTheDocument();
  });

  it("reports a typed account denial without using a public identity or roster fallback", async () => {
    start(); net.mine.mockImplementation(async () => json({ detail: "Forbidden" }, 403)); mount();
    await waitFor(() => expect(screen.getAllByText("This account cannot access this request history.")).toHaveLength(2));
    expect(net.mine).toHaveBeenCalledTimes(2); expect(net.status).not.toHaveBeenCalled();
    expect(net.other).not.toHaveBeenCalled();
  });

  it("retains private status links throughout the hardware lifecycle", async () => {
    start(["request_workflow"]);
    const states = [
      ["pending_approval", "Pending approval"], ["accepted", "Accepted"],
      ["rejected", "Rejected"], ["cancelled", "Cancelled"], ["issued", "Issued"], ["future_state", "Future state"],
      ["partially_returned", "Partially returned"], ["returned", "Returned"], ["closed_with_issue", "Closed with issue"],
    ];
    net.mine.mockResolvedValueOnce(json(recent(states.map(([status]) => ({ status, results: [hardware(status, status)] })))));
    mount(); await screen.findByText("Tool closed_with_issue");
    for (const [status, label] of states) {
      const group = within(branch("Hardware").getByRole("heading", { name: label }).closest("section")!);
      expect(group.getByText(`Tool ${status}`)).toBeVisible();
      expect(group.getByRole("link", { name: "Open private status link" })).toHaveAttribute("href", `/m/a/request?token=${status}`);
    }
    expect(net.mine).toHaveBeenCalledOnce();
  });
});
