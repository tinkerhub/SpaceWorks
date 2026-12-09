import { afterEach, describe, expect, it, vi } from "vitest";

import { readStorage, removeStorage, writeStorage } from "./safeStorage";

const key = "inventory-search-test";

afterEach(() => {
  vi.restoreAllMocks();
  removeStorage(key);
});

describe("writeStorage", () => {
  it("reports a persisted search", () => {
    expect(writeStorage(key, "meter")).toBe(true);
    expect(readStorage(key)).toBe("meter");
  });

  it("reports a rejected write and preserves the previous search", () => {
    window.localStorage.setItem(key, "saw");
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("Storage quota reached", "QuotaExceededError");
    });
    expect(writeStorage(key, "meter")).toBe(false);
    expect(readStorage(key)).toBe("saw");
  });
});
