import { useState } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ConfirmDialog } from "./ConfirmDialog";
import { DetailDrawer } from "./DetailDrawer";
import { Modal } from "./Modal";

function ConfirmHarness({
  Shell, onConfirm,
}: {
  Shell: typeof Modal | typeof DetailDrawer;
  onConfirm: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  return (
    <Shell open title="Editor" onClose={() => {}}>
      <button type="button" onClick={() => setConfirming(true)}>Open confirmation</button>
      <ConfirmDialog
        open={confirming}
        title="Confirm change"
        onCancel={() => setConfirming(false)}
        onConfirm={() => {
          onConfirm();
          setConfirming(false);
        }}
      />
    </Shell>
  );
}

describe("portalled dialog layers", () => {
  it.each([["modal", Modal], ["drawer", DetailDrawer]] as const)(
    "accepts a confirmation pointer click from inside a %s and restores its opener",
    async (_, Shell) => {
      const user = userEvent.setup();
      const onConfirm = vi.fn();
      render(<ConfirmHarness Shell={Shell} onConfirm={onConfirm} />);
      const editor = screen.getByRole("dialog", { name: "Editor" });
      const opener = within(editor).getByRole("button", { name: "Open confirmation" });

      await user.click(opener);

      const confirmation = screen.getByRole("alertdialog", { name: "Confirm change" });
      expect(editor.parentElement?.parentElement).toBe(confirmation.parentElement?.parentElement);
      expect(editor.closest("[inert]")).toBe(editor.parentElement);
      expect(confirmation.closest("[inert]")).toBeNull();
      expect(confirmation).toHaveAttribute("aria-modal", "true");
      expect(editor).not.toHaveAttribute("aria-modal");
      expect(getComputedStyle(editor.parentElement!).pointerEvents).toBe("none");

      await user.click(within(confirmation).getByRole("button", { name: "Confirm" }));

      expect(onConfirm).toHaveBeenCalledOnce();
      expect(confirmation).not.toBeInTheDocument();
      expect(editor.closest("[inert]")).toBeNull();
      expect(opener).toHaveFocus();
    },
  );

  it("traps Tab and handles one Escape at a time through two levels of nesting", async () => {
    const user = userEvent.setup();
    function Harness() {
      const [outer, setOuter] = useState(false);
      const [inner, setInner] = useState(false);
      const [confirming, setConfirming] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOuter(true)}>Open editor</button>
          <Modal open={outer} title="Outer editor" onClose={() => setOuter(false)}>
            <button type="button" onClick={() => setInner(true)}>Open details</button>
            <Modal open={inner} title="Inner editor" onClose={() => setInner(false)}>
              <button type="button" onClick={() => setConfirming(true)}>Open confirmation</button>
              <ConfirmDialog
                open={confirming}
                title="Confirm update"
                onCancel={() => setConfirming(false)}
                onConfirm={() => setConfirming(false)}
              />
            </Modal>
          </Modal>
        </>
      );
    }
    render(<Harness />);
    const outerOpener = screen.getByRole("button", { name: "Open editor" });
    await user.click(outerOpener);
    const outer = screen.getByRole("dialog", { name: "Outer editor" });
    const innerOpener = within(outer).getByRole("button", { name: "Open details" });
    await user.click(innerOpener);
    const inner = screen.getByRole("dialog", { name: "Inner editor" });
    const confirmOpener = within(inner).getByRole("button", { name: "Open confirmation" });
    await user.click(confirmOpener);

    const confirmation = screen.getByRole("alertdialog", { name: "Confirm update" });
    expect(outer.parentElement?.parentElement).toBe(confirmation.parentElement?.parentElement);
    expect(inner.parentElement?.parentElement).toBe(confirmation.parentElement?.parentElement);
    expect(outer.closest("[inert]")).toBe(outer.parentElement);
    expect(inner.closest("[inert]")).toBe(inner.parentElement);
    expect(confirmation.closest("[inert]")).toBeNull();
    const cancel = within(confirmation).getByRole("button", { name: "Cancel" });
    const confirm = within(confirmation).getByRole("button", { name: "Confirm" });
    expect(cancel).toHaveFocus();
    await user.tab({ shift: true });
    expect(confirm).toHaveFocus();
    await user.tab();
    expect(cancel).toHaveFocus();

    await user.keyboard("{Escape}");
    expect(confirmation).not.toBeInTheDocument();
    expect(inner).toHaveAttribute("aria-modal", "true");
    expect(confirmOpener).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(inner).not.toBeInTheDocument();
    expect(outer).toHaveAttribute("aria-modal", "true");
    expect(innerOpener).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(outer).not.toBeInTheDocument();
    expect(outerOpener).toHaveFocus();
  });
});
