import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Menu, MenuContent, MenuItem, MenuTrigger } from "./Menu";

function renderMenu(onArchive = vi.fn(), onDelete = vi.fn()) {
  render(
    <Menu>
      <MenuTrigger>More actions for Drill press</MenuTrigger>
      <MenuContent>
        <MenuItem onSelect={() => undefined}>View history</MenuItem>
        <MenuItem disabled onSelect={onArchive}>Archive</MenuItem>
        <MenuItem danger onSelect={onDelete}>Delete…</MenuItem>
      </MenuContent>
    </Menu>,
  );
  return { trigger: screen.getByRole("button", { name: "More actions for Drill press" }), onArchive, onDelete };
}

function openWithKeyboard(trigger: HTMLElement, key: "ArrowDown" | "ArrowUp") {
  trigger.focus();
  fireEvent.keyDown(trigger, { key });
}

describe("Menu (DS menu)", () => {
  it("keeps a disabled item in keyboard traversal but never runs it", async () => {
    const { trigger, onArchive } = renderMenu();
    openWithKeyboard(trigger, "ArrowDown");

    const archive = await screen.findByRole("menuitem", { name: "Archive" });
    expect(archive).toHaveAttribute("aria-disabled", "true");
    expect(archive).toHaveClass("aria-disabled:text-muted");

    // ArrowDown from the first item lands on the disabled one rather than skipping it.
    const first = screen.getByRole("menuitem", { name: "View history" });
    first.focus();
    fireEvent.keyDown(first, { key: "ArrowDown" });
    await waitFor(() => expect(archive).toHaveFocus());

    fireEvent.click(archive);
    expect(onArchive).not.toHaveBeenCalled();
    expect(screen.getByRole("menu")).toBeInTheDocument();
  });

  it("opens at the last item on ArrowUp", async () => {
    vi.useFakeTimers({ toFake: ["requestAnimationFrame"] });
    try {
      const { trigger } = renderMenu();
      openWithKeyboard(trigger, "ArrowUp");
      await act(async () => {
        vi.advanceTimersToNextFrame();
      });
      expect(screen.getByRole("menuitem", { name: "Delete…" })).toHaveFocus();
    } finally {
      vi.useRealTimers();
    }
  });

  it("closes on Tab and returns focus to its trigger", async () => {
    const { trigger } = renderMenu();
    openWithKeyboard(trigger, "ArrowDown");
    const first = await screen.findByRole("menuitem", { name: "View history" });

    fireEvent.keyDown(first, { key: "Tab" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    await waitFor(() => expect(trigger).toHaveFocus());
  });
});
