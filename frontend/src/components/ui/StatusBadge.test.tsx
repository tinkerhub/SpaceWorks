import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { chipToneClasses } from "./Chip";
import { StatusBadge, statusToneMap } from "./StatusBadge";

describe("StatusBadge tones", () => {
  it("shows hardware out on loan in the accent tone, not as a fault (DS H.7)", () => {
    expect(statusToneMap.issued).toBe("accent");
    expect(statusToneMap.checked_out).toBe("accent");
    render(<StatusBadge status="issued" />);
    const badge = screen.getByText("Issued").parentElement as HTMLElement;
    for (const token of chipToneClasses.accent.split(" ")) expect(badge).toHaveClass(token);
    expect(statusToneMap.lost).toBe("danger");
  });

  it("follows the DS domain vocabulary (brand spec C)", () => {
    expect(statusToneMap.accepted).toBe("info");
    expect(statusToneMap.reserved).toBe("info");
    expect(statusToneMap.limited).toBe("emphasis");
    expect(statusToneMap.pending_approval).toBe("warn");
    expect(statusToneMap.retired).toBe("neutral");
    render(<StatusBadge status="limited" label="2 left" />);
    const badge = screen.getByText("2 left").parentElement as HTMLElement;
    for (const token of chipToneClasses.emphasis.split(" ")) expect(badge).toHaveClass(token);
  });
});
