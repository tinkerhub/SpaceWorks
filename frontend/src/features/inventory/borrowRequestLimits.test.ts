import { expect, it } from "vitest";
import { borrowCartProblem } from "./borrowRequestLimits";

it("admits 20 products of at most 99 units and rejects either overflow", () => {
  const items = Array.from({ length: 20 }, (_, productId) => ({ productId, name: "Tool", quantity: 99 }));
  expect(borrowCartProblem(items)).toBeUndefined();
  expect(borrowCartProblem([...items, { productId: 21, name: "Extra line", quantity: 1 }])).toContain("20 different items");
  expect(borrowCartProblem([{ ...items[0], quantity: 100 }])).toContain("1 to 99 units");
});
