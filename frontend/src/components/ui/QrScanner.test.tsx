import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Modal } from "./Modal";
import QrScanner from "./QrScanner";

function denyCamera(name: string) {
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: vi.fn().mockRejectedValue(new DOMException("denied", name)) },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("QrScanner camera failure", () => {
  it("explains a denied camera, focuses Close and accepts a typed code", async () => {
    denyCamera("NotAllowedError");
    const onScan = vi.fn();
    render(<QrScanner onScan={onScan} onClose={() => undefined} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(/camera permission was denied/i);
    expect(screen.getByRole("button", { name: "Close" })).toHaveFocus();

    fireEvent.change(screen.getByLabelText("Type the code"), { target: { value: "  tool-42 " } });
    fireEvent.click(screen.getByRole("button", { name: "Use code" }));
    expect(onScan).toHaveBeenCalledWith("tool-42");
  });

  it("says when there is no camera at all", async () => {
    denyCamera("NotFoundError");
    render(<QrScanner onScan={() => undefined} onClose={() => undefined} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(/no camera was found/i);
  });

  it("focuses Close once when the scanner becomes active after a covered denial", async () => {
    let rejectPermission!: (reason: DOMException) => void;
    const permission = new Promise<MediaStream>((_resolve, reject) => { rejectPermission = reject; });
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: vi.fn().mockReturnValue(permission) },
    });

    function Harness({ covered }: { covered: boolean }) {
      return (
        <>
          <QrScanner onScan={() => undefined} onClose={() => undefined} />
          <Modal open={covered} onClose={() => undefined} title="Covering dialog">
            <button type="button">Cover action</button>
          </Modal>
        </>
      );
    }

    const { rerender } = render(<Harness covered={false} />);
    const scanner = screen.getByRole("dialog", { name: "QR scanner" });
    rerender(<Harness covered />);
    expect(scanner.closest("[inert]")).not.toBeNull();
    const coverAction = screen.getByRole("button", { name: "Cover action" });
    expect(coverAction).toHaveFocus();

    await act(async () => {
      rejectPermission(new DOMException("Permission denied", "NotAllowedError"));
    });
    expect(within(scanner).getByRole("alert")).toHaveTextContent(/permission was denied/i);
    expect(coverAction).toHaveFocus();

    rerender(<Harness covered={false} />);
    expect(within(scanner).getByRole("button", { name: "Close" })).toHaveFocus();

    const input = within(scanner).getByRole("textbox", { name: "Type the code" });
    input.focus();
    rerender(<Harness covered />);
    rerender(<Harness covered={false} />);
    expect(input).toHaveFocus();
  });
});
