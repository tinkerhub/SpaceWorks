import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { installLiveMatchMedia } from "../../test/liveMatchMedia";
import { Button } from "../ui";
import { HeaderActions } from "./HeaderActions";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function mount() {
  const csv = vi.fn();
  const archive = vi.fn();
  render(
    <HeaderActions
      primary={<Button variant="primary">Add item</Button>}
      secondary={{ label: "Export", menu: [{ label: "Export CSV", onSelect: csv }, { label: "Export XLSX", onSelect: vi.fn() }] }}
      overflow={[{ label: "Archive all", onSelect: archive }]}
    />,
  );
  return { csv, archive };
}

describe("HeaderActions (DS P2, UX-5.4)", () => {
  it("shows one primary, one outline secondary and the rest under ⋯ on wider screens", () => {
    installLiveMatchMedia(1280);
    const { csv } = mount();
    expect(screen.getByRole("button", { name: "Add item" })).toBeInTheDocument();
    const exportButton = screen.getByRole("button", { name: "Export" });
    expect(exportButton).toHaveAttribute("aria-haspopup", "menu");
    expect(screen.queryByRole("button", { name: "Export CSV" })).not.toBeInTheDocument();
    fireEvent.keyDown(exportButton, { key: "Enter" });
    fireEvent.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "Export CSV" }));
    expect(csv).toHaveBeenCalledOnce();
    expect(screen.getByRole("button", { name: "More actions" })).toBeInTheDocument();
  });

  it("collapses to the primary plus ⋯ on phones, with the secondary inside the menu", () => {
    installLiveMatchMedia(375);
    const { archive } = mount();
    expect(screen.getByRole("button", { name: "Add item" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Export" })).not.toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole("button", { name: "More actions" }), { key: "Enter" });
    const menu = screen.getByRole("menu");
    expect(within(menu).getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["Export CSV", "Export XLSX", "Archive all"]);
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Archive all" }));
    expect(archive).toHaveBeenCalledOnce();
  });

  it("renders only the primary when there is nothing else, at any width", () => {
    installLiveMatchMedia(375);
    render(<HeaderActions primary={<Button variant="primary">Add staff</Button>} />);
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Add staff"]);
  });
});
