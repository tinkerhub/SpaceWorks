import { describe, expect, it } from "vitest";

import { readApiResponse } from "./apiResponses";
import { getSessionGeneration } from "./apiSession";

const readJson = (response: Response) => readApiResponse<unknown>(
  response, { generation: getSessionGeneration() }, "json",
);

describe("API response decoding", () => {
  it.each([
    ["an empty 200", () => new Response(null, { status: 200 })],
    ["a zero-length 200 body", () => new Response("", { status: 200 })],
    ["a 204", () => new Response(null, { status: 204 })],
    ["explicit JSON null", () => Response.json(null)],
  ] as const)("normalizes %s to null", async (_, respond) => {
    await expect(readJson(respond())).resolves.toBeNull();
  });

  it("continues to reject a malformed nonempty success body", async () => {
    await expect(readJson(new Response("<html>"))).rejects.toBeInstanceOf(SyntaxError);
  });

  it("keeps an empty error response tied to its HTTP status", async () => {
    await expect(readJson(new Response(null, { status: 404 }))).rejects.toMatchObject({
      status: 404,
      message: "Request failed (404)",
    });
  });
});
