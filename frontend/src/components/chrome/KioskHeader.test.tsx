import { describe, expect, it } from "vitest";

import { KIOSK_TARGETS } from "./KioskHeader";

describe("KIOSK_TARGETS", () => {
  it("lifts every kind of kiosk target to 56px, links included (DS L10)", () => {
    const rules = KIOSK_TARGETS.split(" ");
    for (const element of ["button", "a", "input", "select"]) {
      expect(rules).toContain(`[&_${element}]:min-h-14`);
    }
  });
});
