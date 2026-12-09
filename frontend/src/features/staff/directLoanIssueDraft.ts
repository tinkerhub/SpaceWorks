import type { LineDraft, ProductOption } from "./DirectLoanTypes";

export function countedHandoutDraft(lines: LineDraft[], products: Map<number, ProductOption>) {
  const stockTotals = new Map<number, number>();
  const errors: Record<number, string> = {};
  const items: { product_id: number; quantity: number }[] = [];
  for (const line of lines) {
    if (!line.productId) continue;
    const productId = Number(line.productId);
    const product = products.get(productId);
    if (!product) {
      errors[line.key] = "Choose an available inventory item.";
      continue;
    }
    // The item picker explains that individual units are added by QR.
    if (product.tracking_mode === "individual") continue;
    const quantity = Number(line.quantity);
    if (!Number.isSafeInteger(quantity) || quantity < 1) {
      errors[line.key] = "Enter a positive whole number.";
      continue;
    }
    const total = (stockTotals.get(productId) ?? 0) + quantity;
    if (total > product.available_quantity) {
      errors[line.key] = `Only ${product.available_quantity} available across all lines for ${product.name}.`;
    }
    stockTotals.set(productId, total);
    items.push({ product_id: productId, quantity });
  }
  return { items, errors };
}
