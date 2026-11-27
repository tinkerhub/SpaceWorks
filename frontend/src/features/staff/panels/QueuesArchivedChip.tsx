import { Chip } from "../../../components/ui";
import type { RequestItem } from "./Queues";

/** Marks a request line whose item was archived. Accepting such a line is refused
 *  (decline it with 0, or unarchive the item); a line accepted before the archive still
 *  issues and returns normally. */
export function ArchivedItemChip({ item }: { item: Pick<RequestItem, "product_is_archived"> }) {
  return item.product_is_archived ? <Chip tone="outline" size="sm">Archived</Chip> : null;
}
