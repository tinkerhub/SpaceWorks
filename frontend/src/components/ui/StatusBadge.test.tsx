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
});
