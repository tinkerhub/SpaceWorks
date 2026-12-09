import { useQuery } from "@tanstack/react-query";
import { Button, Card, EmptyState, Skeleton } from "../../components/ui";
import { fetchOwnRequests, ownRequestsKey } from "./requestsApi";
import { requestError } from "./RequestsListParts";

export function HeldHardwareRequests({ slug, generation }: { slug: string; generation: number }) {
  const held = useQuery({
    queryKey: ownRequestsKey(slug, generation, "hardware", "held"),
    retry: false,
    queryFn: async ({ signal }) => {
      const quantities = new Map<string, { units: number; upperBound: boolean }>();
      for (let page = 1; ; page += 1) {
        signal.throwIfAborted();
        const result = await fetchOwnRequests(slug, "hardware", page, signal);
        for (const row of result.results) {
          if (!("items" in row) || (row.status !== "issued" && row.status !== "partially_returned")) continue;
          for (const item of row.items) {
            const outstanding = item.issued_quantity - item.returned_quantity;
            if (outstanding > 0) {
              const current = quantities.get(item.product_name);
              // The public history omits damaged and missing dispositions, which can
              // settle individual units before a partially returned request closes.
              quantities.set(item.product_name, {
                units: (current?.units ?? 0) + outstanding,
                upperBound: current?.upperBound === true || row.status === "partially_returned",
              });
            }
          }
        }
        if (!result.next) return [...quantities.entries()];
      }
    },
  });

  return <section aria-label="Items you have" className="space-y-3">
    <h2 className="text-h4 text-ink">Items you have</h2>
    {held.isPending ? <Card aria-busy="true" aria-label="Loading your items"><Skeleton className="h-16 w-full" /></Card>
      : held.isError ? <EmptyState tone="error" title="Your items didn't load" description={requestError(held.error)}
        action={<Button loading={held.isFetching} onClick={() => void held.refetch()}>Try again</Button>} />
      : held.data.length ? <Card>
        <ul className="space-y-2">
          {held.data.map(([name, quantity]) => <li key={name} className="flex justify-between gap-3 text-body-ui">
            <span>{name}</span><span className="tabular-nums">{quantity.upperBound ? `Up to ${quantity.units}` : `×${quantity.units}`}</span>
          </li>)}
        </ul>
      </Card>
      : <EmptyState title="Nothing to return" description="You have no items out under this account here." />}
  </section>;
}
