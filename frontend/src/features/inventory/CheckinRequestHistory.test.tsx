import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { confirmPerson, nextPerson, rosterMatch, selection } from "../../test/publicLendingHarness";
import { deferred, hardware, json, requestHistoryNetwork } from "../../test/requestHistoryHarness";
import { PublicRequestPanel } from "./PublicRequestPanel";

let net: ReturnType<typeof requestHistoryNetwork>;
const group = (status: string, tool: string) => {
  const { created_at, items } = hardware(tool, status);
  return { status, results: [{ status, created_at, items }] };
};
const showHistory = () => fireEvent.click(screen.getByRole("button", { name: "Show my recent requests" }));
const changePerson = () => fireEvent.click(screen.getByRole("button", { name: "Not you?" }));
const historyCalls = () => net.other.mock.calls.filter(([url]) => url.pathname.endsWith("/checkin/history"));
const mount = () => net.mount(<PublicRequestPanel makerspaceSlug="a" requestAccess="checked_in"
  items={selection} onClear={vi.fn()} />, "/m/a");

beforeEach(() => {
  net = requestHistoryNetwork();
  net.other.mockImplementation(async (url, init) => {
    const body = JSON.parse(String(init?.body));
    if (url.pathname.endsWith("/checkin/lookup")) return json([body.name === "bea typed" ? nextPerson : rosterMatch]);
    if (url.pathname.endsWith("/checkin/history")) return json({ groups: body.checkin_mid === nextPerson.mid
      ? [group("issued", "Bea drill")] : [group("accepted", "Ada drill"), group("returned", "Ada saw")] });
    throw new Error(`Unexpected check-in request: ${url}`);
  });
});
afterEach(() => net.dispose());

describe("recent check-in history", () => {
  it("waits for an explicit click after auto-confirm, then renders token-free groups with a private cache key", async () => {
    const { client } = mount();
    expect(screen.queryByRole("button", { name: "Show my recent requests" })).not.toBeInTheDocument();
    await confirmPerson();
    expect(screen.getByRole("button", { name: "Show my recent requests" })).toBeEnabled();
    expect(historyCalls()).toHaveLength(0);
    expect(screen.queryByText("Tool Ada drill")).not.toBeInTheDocument();

    showHistory();
    const recent = within(screen.getByRole("region", { name: "Recent requests" }));
    const accepted = within((await recent.findByRole("heading", { name: "Accepted" })).closest("section")!);
    const returned = within(recent.getByRole("heading", { name: "Returned" }).closest("section")!);
    expect(accepted.getByText("Tool Ada drill")).toBeVisible();
    expect(returned.getByText("Tool Ada saw")).toBeVisible();
    expect(recent.queryByRole("link")).not.toBeInTheDocument();
    expect(recent.queryByText(/Showing \d+ of/)).not.toBeInTheDocument();
    expect(historyCalls()).toHaveLength(1);
    const [[url, init]] = historyCalls();
    expect(url.pathname + url.search).toBe("/api/v1/public/a/checkin/history");
    expect(init?.method).toBe("POST");
    expect(init?.cache).toBe("no-store");
    expect(JSON.parse(String(init?.body))).toEqual({ checkin_mid: rosterMatch.mid, name: rosterMatch.name });

    const queries = client.getQueryCache().findAll({ queryKey: ["checkin-history"] });
    expect(queries).toHaveLength(1);
    const [{ queryKey }] = queries;
    expect(queryKey).toEqual(["checkin-history", "a", expect.any(String)]);
    for (const identifier of [String(rosterMatch.mid), rosterMatch.name, "ada typed"]) {
      expect(JSON.stringify(queryKey)).not.toContain(identifier);
    }
  });

  it.each([
    [403, { code: "not_checked_in" }, "You need an eligible check-in to view recent requests. Check in and try again."],
    [403, { code: "project_required" }, "Choose a project in the check-in app, then try again."],
    [429, { detail: "Request was throttled. Expected available in 85 seconds." }, "Too many requests for check-in history. Wait 2 minutes and try again."],
    [503, { reason: "upstream_unavailable" }, "We couldn't check the check-in list. Try again."],
    [503, { reason: "not_configured" }, "Check-in is not set up for this makerspace yet. Ask the staff at the desk."],
  ])("shows the %i history error (%j) and supports an explicit retry", async (status, body, message) => {
    mount();
    await confirmPerson();
    net.other.mockResolvedValueOnce(json(body, status)).mockResolvedValueOnce(json({ groups: [] }));
    showHistory();
    const recent = within(screen.getByRole("region", { name: "Recent requests" }));
    const alert = await recent.findByRole("alert");
    expect(alert).toHaveTextContent(message);
    expect(historyCalls()).toHaveLength(1);
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await recent.findByText("No recent requests for this check-in.")).toBeVisible();
    expect(historyCalls()).toHaveLength(2);
  });

  it("hides history on a 1.0.0 404 while keeping the check-in confirmed", async () => {
    mount();
    await confirmPerson();
    net.other.mockResolvedValueOnce(json({ detail: "Not found." }, 404));
    showHistory();
    await waitFor(() => expect(screen.queryByRole("region", { name: "Recent requests" })).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Not you?" })).toBeEnabled();
    expect(historyCalls()).toHaveLength(1);
  });

  it("removes the first person's results and cache entry and requires a fresh click for the next person", async () => {
    const { client } = mount();
    await confirmPerson();
    showHistory();
    await screen.findByText("Tool Ada drill");
    const [{ queryKey: adaKey }] = client.getQueryCache().findAll({ queryKey: ["checkin-history"] });

    changePerson();
    expect(screen.queryByText("Tool Ada drill")).not.toBeInTheDocument();
    await confirmPerson("bea typed");
    expect(screen.getByRole("button", { name: "Show my recent requests" })).toBeEnabled();
    expect(historyCalls()).toHaveLength(1);
    await waitFor(() => expect(client.getQueryState(adaKey)).toBeUndefined());

    showHistory();
    expect(await screen.findByText("Tool Bea drill")).toBeVisible();
    expect(screen.queryByText("Tool Ada drill")).not.toBeInTheDocument();
    expect(historyCalls()).toHaveLength(2);
    expect(JSON.parse(String(historyCalls()[1][1]?.body))).toEqual({ checkin_mid: nextPerson.mid, name: nextPerson.name });
  });

  it("aborts an in-flight history read when a different person takes over", async () => {
    const held = deferred<Response>();
    mount();
    await confirmPerson();
    net.other.mockReturnValueOnce(held.promise);
    showHistory();
    await waitFor(() => expect(historyCalls()).toHaveLength(1));
    const signal = historyCalls()[0][1]?.signal;
    expect(signal?.aborted).toBe(false);

    changePerson();
    expect(signal?.aborted).toBe(true);
    await confirmPerson("bea typed");
    await act(async () => { held.resolve(json({ groups: [group("accepted", "Stale Ada drill")] })); });
    expect(screen.getByRole("button", { name: "Show my recent requests" })).toBeEnabled();
    expect(screen.queryByText("Tool Stale Ada drill")).not.toBeInTheDocument();
    expect(historyCalls()).toHaveLength(1);
  });
});
