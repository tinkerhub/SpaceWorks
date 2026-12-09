import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button, Card, EmptyState, Skeleton } from "../../components/ui";
import { useAuthActionOwner } from "../auth/useAuthActionOwner";
import type { PaginatedResponse } from "../../types/inventory";
import { RecentRequestGroups } from "./RecentRequestGroups";
import type { RequestKind } from "./requestCapabilities";
import { fetchOwnRecentRequests, fetchOwnRequests, ownRequestsKey, type OwnHardwareRequest } from "./requestsApi";
import { requestError, RequestSummary, RequestsPagination } from "./RequestsListParts";

type Props = { slug: string; generation: number; basePath: string; hardwareOn: boolean; machineOn: boolean };
export function OwnRequests(props: Props) {
  return <section aria-label="Account requests" className="space-y-6">
    <div><h2 className="text-h3 text-ink">Filed under your account</h2>
      <p className="mt-2 text-body-ui text-ink-secondary">Requests made using check-in names or without an account are available through their private links.</p></div>
    {props.hardwareOn ? <OwnHardwareRequests key={`hardware-${props.slug}-${props.generation}`} {...props} /> : null}
    {props.machineOn ? <section key={`machine-${props.slug}-${props.generation}`} aria-label="Machine service requests" className="space-y-4">
      <h3 className="text-h4 text-ink">Machine service requests</h3>
      <OwnRequestPages {...props} kind="machine" title="Machine service requests" />
    </section> : null}
  </section>;
}

function OwnHardwareRequests(props: Props) {
  const [showAll, setShowAll] = useState(false);
  const owner = useAuthActionOwner(JSON.stringify([props.slug, props.generation, showAll]));
  const { slug, generation, basePath } = props;
  const query = useQuery({
    queryKey: ownRequestsKey(slug, generation, "hardware", "recent"),
    enabled: !showAll,
    queryFn: async ({ signal }) => {
      if (!owner.isContextCurrent()) throw new Error("Request context changed.");
      const result = await fetchOwnRecentRequests(slug, signal);
      if (signal.aborted || !owner.isContextCurrent()) throw new Error("Request context changed.");
      return result;
    },
    retry: false,
    refetchOnWindowFocus: false,
  });
  const recent = query.data && "groups" in query.data ? query.data : undefined;
  const usePages = query.isSuccess && !recent;
  const firstPage = query.data && "results" in query.data ? query.data : undefined;
  return <section aria-label="Hardware requests" className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h3 className="text-h4 text-ink">Hardware requests</h3>
      {!usePages ? <Button variant="quiet" onClick={() => { if (owner.isContextCurrent()) setShowAll(!showAll); }}>
        {showAll ? "Show recent requests" : "Show all requests"}
      </Button> : null}
    </div>
    {showAll || usePages ? <OwnRequestPages {...props} kind="hardware" title="Hardware requests" firstPage={firstPage} />
      : query.isPending ? <Card aria-busy="true" aria-label="Loading hardware requests"><Skeleton className="h-24 w-full" /></Card>
      : query.isError ? <EmptyState tone="error" title="Hardware requests didn't load" description={requestError(query.error)}
        action={<Button disabled={query.isFetching} onClick={() => { if (owner.isContextCurrent()) void query.refetch(); }}>Try again</Button>} />
      : recent?.groups.length ? <RecentRequestGroups groups={recent.groups} basePath={basePath} />
      : <EmptyState message="No recent hardware requests filed under this account in this makerspace." />}
  </section>;
}

function OwnRequestPages({ slug, generation, basePath, kind, title, firstPage }: Props & {
  kind: RequestKind; title: string; firstPage?: PaginatedResponse<OwnHardwareRequest>;
}) {
  const [page, setPage] = useState(1);
  const owner = useAuthActionOwner(JSON.stringify([slug, generation, kind, page]));
  const query = useQuery({
    queryKey: ownRequestsKey(slug, generation, kind, page),
    initialData: page === 1 ? firstPage : undefined,
    refetchOnMount: page === 1 && firstPage ? false : undefined,
    queryFn: async ({ signal }) => {
      if (!owner.isContextCurrent()) throw new Error("Request context changed.");
      const result = await fetchOwnRequests(slug, kind, page, signal);
      if (signal.aborted || !owner.isContextCurrent()) throw new Error("Request context changed.");
      return result;
    },
    retry: false,
    refetchOnWindowFocus: false,
  });
  return <>
    {query.isPending ? <Card aria-busy="true" aria-label={`Loading ${title.toLowerCase()}`}><Skeleton className="h-24 w-full" /></Card>
      : query.isError ? <EmptyState tone="error" title={`${title} didn't load`} description={requestError(query.error)}
        action={<div className="flex flex-wrap gap-3">
          <Button disabled={query.isFetching} onClick={() => { if (owner.isContextCurrent()) void query.refetch(); }}>Try again</Button>
          {page > 1 ? <Button variant="quiet" onClick={() => { if (owner.isContextCurrent()) setPage(page - 1); }}>Previous page</Button> : null}
        </div>} />
        : query.data ? <>
          {query.data.results.length ? <ul className="space-y-4">
            {query.data.results.map((data) => <li key={data.public_token}><Card>
              <RequestSummary kind={kind} data={data} token={data.public_token} basePath={basePath} />
            </Card></li>)}
          </ul> : <EmptyState title={`No ${title.toLowerCase()} yet`} description="Requests filed under this account in this makerspace will appear here." />}
          <RequestsPagination page={page} count={query.data.count} size={24} hasNext={Boolean(query.data.next)}
            busy={query.isFetching} onPage={(next) => { if (owner.isContextCurrent()) setPage(next); }} />
        </> : null}
  </>;
}
