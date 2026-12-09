import { afterEach, describe, expect, it } from "vitest";
import { cleanUploadSession, http, resetUploadSession } from "../../test/staffUploadHarness";
import { getWarranty } from "./warrantyApi";

afterEach(cleanUploadSession);

describe("warranty wire response during a split rollout", () => {
  it.each(["", "null"])("reads an absent warranty for body %j", async (body) => {
    resetUploadSession();
    const net = http(() => new Response(body, { headers: { "Content-Type": "application/json" } }));
    await expect(getWarranty("asset", 19)).resolves.toBeNull();
    expect(net.calls[0].path).toBe("/admin/assets/19/warranty");
  });

  it("keeps the populated warranty and rejects malformed nonempty JSON", async () => {
    resetUploadSession();
    const existing = { id: 12, host_kind: "machine", host_id: 19, documents: [] };
    http(() => new Response(JSON.stringify(existing)));
    await expect(getWarranty("machine", 19)).resolves.toEqual(existing);

    http(() => new Response("{"));
    await expect(getWarranty("machine", 19)).rejects.toBeInstanceOf(SyntaxError);
  });
});
