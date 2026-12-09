import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it } from "vitest";

import { DirectLoans } from "./DirectLoans";
import { endHardwareTest, field, hardwareHttp, json, loanA, maker, members, mountHardware, page, startHardwareTest } from "../../test/hardwareOwnershipHarness";
import { photo } from "../../test/staffUploadHarness";

beforeEach(startHardwareTest);
afterEach(endHardwareTest);

const borrower = { membership_id: 301, user_id: 81, display_name: "Anita Singh", username: "anita", is_walk_in: true };

it("pages the roster and searches beyond page one", async () => {
  const user = userEvent.setup();
  const net = hardwareHttp((call) => {
    const [path, query] = call.path.split("?");
    if (!path.endsWith("/direct-loan-members")) return;
    const params = new URLSearchParams(query);
    if (params.get("search") === "Anita") return json(page([borrower]));
    if (params.get("page") === "2") return json({ ...page([borrower]), count: 25 });
    return json({ ...page(members), count: 25, next: "?page=2" });
  });
  mountHardware(<DirectLoans makerspace={maker} />);
  await user.click(await screen.findByRole("button", { name: "Next" }));
  await waitFor(() => expect(Array.from((field("Borrowing member") as HTMLSelectElement).options, (option) => option.value)).toContain("81"));
  await user.type(screen.getByRole("textbox", { name: "Search people" }), "Anita");
  await user.click(screen.getByRole("button", { name: "Search" }));
  const picker = screen.getByRole("combobox", { name: "Borrowing member" });
  await waitFor(() => expect(picker).toBeEnabled());
  await user.click(picker);
  await user.click(await screen.findByRole("option", { name: "Anita Singh" }));
  expect(field("Borrowing member")).toHaveValue("81");
  expect(net.calls.map((call) => call.path)).toContain("/admin/makerspace/7/direct-loan-members?page=1&search=Anita");
});

it("filters every tenant roster page when 1.0.0 ignores search, even when the first page matches", async () => {
  const user = userEvent.setup();
  const matches = Array.from({ length: 24 }, (_, index) => ({ ...borrower, user_id: 100 + index,
    membership_id: 400 + index, display_name: `Anita ${index}` }));
  const net = hardwareHttp((call) => {
    if (!call.path.startsWith("/admin/makerspace/7/direct-loan-members?")) return;
    const params = new URLSearchParams(call.path.split("?")[1]);
    return params.get("page") === "2" ? json({ ...page([borrower, ...members]), count: 27 })
      : json({ ...page(matches), count: 27, next: "https://legacy.invalid/api/page/2" });
  });
  mountHardware(<DirectLoans makerspace={maker} />);
  await user.type(screen.getByRole("textbox", { name: "Search people" }), "ANITA");
  await user.click(screen.getByRole("button", { name: "Search" }));
  await user.click(await screen.findByRole("button", { name: "Next" }));
  const picker = screen.getByRole("combobox", { name: "Borrowing member" });
  await waitFor(() => expect(picker).toBeEnabled());
  await user.click(picker);
  expect(await screen.findByRole("option", { name: "Anita Singh" })).toBeVisible();
  expect(screen.queryByRole("option", { name: members[0].display_name })).not.toBeInTheDocument();
  expect(net.calls.some(({ path }) => path.includes("direct-loan-members?page=2&search="))).toBe(true);
});

it.each([false, true])("selects the canonical walk-in by user ID (legacy API: %s)", async (legacy) => {
  const user = userEvent.setup();
  const net = hardwareHttp((call) => {
    const [path, query] = call.path.split("?");
    if (path.endsWith("/walk-in-members")) return json({ user_id: 81, display_name: "New receipt", username: "anita" }, 201);
    if (!path.endsWith("/direct-loan-members")) return;
    const params = new URLSearchParams(query);
    if (params.get("user_id") === "81") {
      if (legacy && params.get("page") === "1") return json({ ...page(members), count: 25, next: "?page=2" });
      return json(page([borrower]));
    }
    return json(page(members));
  });
  mountHardware(<DirectLoans makerspace={maker} />);
  await user.click(screen.getByRole("button", { name: "Not in the list? Add a walk-in" }));
  await user.type(screen.getByRole("textbox", { name: "Name" }), "Anita Singh");
  await user.click(screen.getByRole("button", { name: "Add walk-in" }));
  await waitFor(() => expect(field("Borrowing member")).toHaveValue("81"));
  expect(screen.getByRole("combobox", { name: "Borrowing member" })).toHaveTextContent("Anita Singh");
  expect(net.calls.filter((call) => call.path.includes("user_id=81"))).toHaveLength(legacy ? 2 : 1);
  expect(net.calls.filter((call) => call.path.endsWith("/walk-in-members"))).toHaveLength(1);
});

it("submits a partial return with the matching QR and invalidates loan history", async () => {
  const user = userEvent.setup();
  const partial = { ...loanA, partial_return_supported: true, return_scan_required: false, matching_return_scan_required: true };
  const net = hardwareHttp(undefined, [], [partial]);
  const { client } = mountHardware(<DirectLoans makerspace={maker} canIssue={false} />);
  const dirty = [["request-timeline", 88], ["chain-of-custody", 5], ["audit", "makerspace=7&page=1"], ["audit", "page=1"]];
  const other = ["audit", "makerspace=8&page=1"];
  for (const key of [...dirty, other]) {
    client.setQueryDefaults(key, { gcTime: Infinity });
    client.setQueryData(key, {});
  }
  await user.click(await screen.findByRole("button", { name: "Return" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.click(dialog.getByRole("checkbox", { name: "Record a partial return" }));
  const returned = dialog.getByRole("spinbutton", { name: "Returned" });
  await user.clear(returned);
  await user.type(returned, "1");
  await user.type(dialog.getByRole("textbox", { name: "Return remark" }), "One unit back");
  await user.upload(dialog.getByLabelText("Return photo"), photo);
  await dialog.findByText("Photo uploaded");
  const submit = dialog.getByRole("button", { name: "Record return" });
  expect(submit).toBeDisabled();
  await user.type(dialog.getByRole("textbox", { name: "Return QR scan" }), "MATCHING-QR");
  await user.click(submit);
  await screen.findByText("Return recorded.");
  expect(net.writes()).toEqual(expect.arrayContaining([expect.objectContaining({
    path: "/admin/direct-loans/81/return",
    body: { evidence_id: 71, notes: "One unit back", qr_payload: "MATCHING-QR", allow_partial: true,
      resolutions: [{ item_id: 91, returned: 1, damaged: 0, missing: 0 }] },
  })]));
  expect(dirty.every((key) => client.getQueryState(key)?.isInvalidated)).toBe(true);
  expect(client.getQueryState(other)?.isInvalidated).toBe(false);
});

it("searches for a walk-in and issues a claim code without evidence access", async () => {
  const user = userEvent.setup();
  const net = hardwareHttp((call) => {
    const [path, query] = call.path.split("?");
    if (path.endsWith("/direct-loan-members")) {
      return json(page(new URLSearchParams(query).get("search") === "Anita" ? [borrower] : members));
    }
    if (!path.endsWith("/member-claim-codes")) return;
    return call.method === "GET" ? json([]) : json({
      id: 9, member_display_name: borrower.display_name, code: "WALK-IN-CODE", qr_svg: "<svg/>",
      expires_at: "2026-12-01T10:00:00Z",
    });
  });
  mountHardware(<DirectLoans makerspace={{ ...maker, enabled_modules: ["membership", "member_accounts"] }} canViewEvidence={false} />);
  await user.type(screen.getByRole("textbox", { name: "Search walk-ins for claim codes" }), "Anita");
  await user.click(screen.getByRole("button", { name: "Search" }));
  await waitFor(() => expect(Array.from((field("Walk-in member") as HTMLSelectElement).options, (option) => option.value)).toContain("301"));
  await user.click(screen.getByRole("combobox", { name: "Walk-in member" }));
  await user.click(await screen.findByRole("option", { name: "Anita Singh" }));
  await user.click(screen.getByRole("button", { name: "Issue claim code" }));
  expect(await screen.findByText("WALK-IN-CODE")).toBeVisible();
  expect(net.writes()).toContainEqual(expect.objectContaining({
    path: "/admin/makerspaces/7/member-claim-codes", body: { membership_id: 301 },
  }));
});
