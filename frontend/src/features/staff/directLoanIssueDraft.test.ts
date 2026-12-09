import { describe, expect, it } from "vitest";
import { countedHandoutDraft } from "./directLoanIssueDraft";
import type { ProductOption } from "./DirectLoanTypes";

const product: ProductOption = {
  id: 5, name: "Clamps", available_quantity: 4, storage_location: "", tracking_mode: "quantity",
  is_public: true, public_self_checkout_enabled: false, is_archived: false,
};
const products = new Map([[product.id, product]]);
const line = (key: number, quantity: string) => ({ key, productId: "5", quantity });

describe("counted handout draft", () => {
  it.each(["", "0", "1.5", "5"])("rejects a selected line with quantity %j even beside a valid item", (quantity) => {
    expect(countedHandoutDraft([line(1, "1"), line(2, quantity)], products).errors[2]).toBeTruthy();
  });

  it("rejects individually valid duplicate lines that together exceed stock", () => {
    expect(countedHandoutDraft([line(1, "2"), line(2, "3")], products).errors[2]).toContain("across all lines");
    expect(countedHandoutDraft([line(1, "2"), line(2, "2")], products)).toEqual({
      items: [{ product_id: 5, quantity: 2 }, { product_id: 5, quantity: 2 }], errors: {},
    });
  });
});
