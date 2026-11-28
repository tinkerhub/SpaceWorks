import { describe, expect, it } from "vitest";

import { archiveConfirmMessage } from "./inventoryArchiveMessage";

describe("archive confirmation consequences", () => {
  it("keeps the plain message when nothing is reserved or out", () => {
    expect(archiveConfirmMessage({ reserved_quantity: 0, issued_quantity: 0 })).toBe(
      "It disappears from active inventory and the public page. You can bring it back from Archived.",
    );
  });

  it("states that reserved and loaned stock still moves normally", () => {
    expect(archiveConfirmMessage({ reserved_quantity: 3, issued_quantity: 2 })).toBe(
      "3 reserved and 2 on loan will still be issued and returned normally; the item stays hidden from the public "
      + "and pending requests for it can't be accepted. You can bring it back from Archived.",
    );
  });

  it("names only the bucket that holds stock", () => {
    expect(archiveConfirmMessage({ reserved_quantity: 0, issued_quantity: 4 })).toMatch(/^4 on loan will still be returned normally;/);
    expect(archiveConfirmMessage({ reserved_quantity: 1, issued_quantity: 0 })).toMatch(/^1 reserved will still be issued and returned normally;/);
  });
});
