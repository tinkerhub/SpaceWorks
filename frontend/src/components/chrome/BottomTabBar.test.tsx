import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { BottomTabBar, type BottomTab } from "./BottomTabBar";

const tab = (key: string, current = false, extra: Partial<BottomTab> = {}): BottomTab => ({
  key, label: key[0].toUpperCase() + key.slice(1), icon: <svg />, to: `/desk/${key}`, current, ...extra,
});

function mount(tabs: BottomTab[]) {
  render(<MemoryRouter><BottomTabBar label="Staff sections" tabs={tabs} /></MemoryRouter>);
  return screen.getByRole("navigation", { name: "Staff sections" });
}

describe("BottomTabBar (DS UX-9.9)", () => {
  it("shows five or fewer destinations as tabs with the current one marked from the route", () => {
    const onSelect = vi.fn();
    const nav = mount([tab("requests", true), tab("direct", false, { onSelect }), tab("handover"), tab("payments"), tab("inbox")]);
    const links = within(nav).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Requests", "Direct", "Handover", "Payments", "Inbox"]);
    expect(within(nav).getByRole("link", { name: "Requests" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Direct" })).not.toHaveAttribute("aria-current");
    expect(within(nav).queryByRole("button", { name: /More/ })).not.toBeInTheDocument();
    fireEvent.click(within(nav).getByRole("link", { name: "Direct" }));
    expect(onSelect).toHaveBeenCalledOnce();
    // UX-2.9: the bar clears the home indicator; the page pads itself through `data-bottom-tabs`.
    expect(nav).toHaveAttribute("data-bottom-tabs");
    expect(nav.className).toContain("env(safe-area-inset-bottom)");
  });

  it("keeps an unread count in the accessible name, not only in the badge", () => {
    const nav = mount([tab("inbox", false, { badge: 3, accessibleName: "Inbox, 3 unread" })]);
    expect(within(nav).getByRole("link", { name: "Inbox, 3 unread" })).toBeInTheDocument();
  });

  it("puts the fifth and later destinations under More, which says when it holds the current one", () => {
    const nav = mount([tab("overview"), tab("requests"), tab("activity"), tab("profile"), tab("payments", true), tab("account")]);
    expect(within(nav).getAllByRole("link").map((link) => link.textContent)).toEqual(["Overview", "Requests", "Activity", "Profile"]);
    const more = within(nav).getByRole("button", { name: "More, current: Payments" });
    fireEvent.keyDown(more, { key: "Enter" });
    const menu = screen.getByRole("menu");
    expect(within(menu).getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["Payments", "Account"]);
    expect(within(menu).getByRole("menuitem", { name: "Payments" })).toHaveAttribute("aria-current", "page");
    expect(within(menu).getByRole("menuitem", { name: "Account" })).toHaveAttribute("href", "/desk/account");
  });
});
