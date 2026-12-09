import type { RequestCartItem } from "../../types/inventory";

export const MAX_REQUEST_LINES = 20;
export const MAX_REQUEST_QUANTITY = 99;
export const MAX_REQUEST_PURPOSE_LENGTH = 500;

export function borrowCartProblem(items: RequestCartItem[]) {
  if (items.length > MAX_REQUEST_LINES) return `Request up to ${MAX_REQUEST_LINES} different items at a time.`;
  if (items.some(({ quantity }) => !Number.isInteger(quantity) || quantity < 1 || quantity > MAX_REQUEST_QUANTITY)) {
    return `Request 1 to ${MAX_REQUEST_QUANTITY} units per item.`;
  }
  return undefined;
}
