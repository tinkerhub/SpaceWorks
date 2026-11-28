import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "../../lib/apiSession";
import { installLiveMatchMedia } from "../../test/liveMatchMedia";
import { accessToken, json, requestHistoryNetwork } from "../../test/requestHistoryHarness";
import { MemberArea } from "./MemberArea";

let net: ReturnType<typeof requestHistoryNetwork>;
beforeEach(() => {
  net = requestHistoryNetwork({ accounts: true });
  setAccessToken(accessToken("member-without-membership"));
  net.refresh.mockImplementation(async () => json({ access: accessToken("refreshed-member") }));
  net.me.mockImplementation(async () => json({ username: "ada-account", email_verified: true, must_change_password: false }));
  net.other.mockImplementation(async (url) => {
    if (url.pathname.endsWith("/config")) return json({ member_accounts: { enabled: true } });
    if (url.pathname.endsWith("/memberships/me")) return json({ memberships: [], requests: [] });
    if (url.pathname.endsWith("/memberships/invitations")) return json({ invitations: [] });
    if (url.pathname.endsWith("/member/archived-payments")) return json([]);
    throw new Error(`Unexpected member HTTP: ${url}`);
  });
});
afterEach(() => { net.dispose(); vi.unstubAllGlobals(); });

function Search() {
  return <output data-testid="search">{useLocation().search}</output>;
}

function mount(path: string) {
  net.mount(<><Routes><Route path="/m/:slug/member" element={<MemberArea />} /></Routes><Search /></>, path);
}

describe("member area sections as URLs and phone bottom tabs (DS S16, UX-9.5, UX-9.9)", () => {
  it("opens the section named in ?tab= and keeps the tab row on wider screens", async () => {
    installLiveMatchMedia(1280);
    mount("/m/a/member?tab=account");
    const account = await screen.findByRole("tab", { name: "Account" });
    expect(account).toHaveAttribute("aria-selected", "true");
    expect(document.querySelector("[data-bottom-tabs]")).toBeNull();
    const overview = screen.getByRole("tab", { name: "Overview" });
    fireEvent.mouseDown(overview, { button: 0, ctrlKey: false }); fireEvent.click(overview);
    // Overview is the section's home: no parameter.
    await waitFor(() => expect(screen.getByTestId("search")).toHaveTextContent(/^$/));
  });

  it("shows the gated sections as bottom tabs on phones, each a ?tab= link", async () => {
    installLiveMatchMedia(375);
    mount("/m/a/member");
    await screen.findByText("Signed in as ada-account");
    const bar = await waitFor(() => {
      const node = document.querySelector("[data-bottom-tabs]") as HTMLElement | null;
      if (!node) throw new Error("no bottom tabs yet");
      return node;
    });
    expect(bar).toHaveAccessibleName("Member area sections");
    const tabs = within(bar);
    expect(tabs.getAllByRole("link").map((link) => link.textContent)).toEqual(["Overview", "Requests", "Account"]);
    expect(tabs.getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
    // Gated sections stay absent here too.
    expect(tabs.queryByRole("link", { name: "Profile" })).not.toBeInTheDocument();
    fireEvent.click(tabs.getByRole("link", { name: "Account" }));
    await waitFor(() => expect(screen.getByTestId("search")).toHaveTextContent("?tab=account"));
    expect(tabs.getByRole("link", { name: "Account" })).toHaveAttribute("aria-current", "page");
  });
});
