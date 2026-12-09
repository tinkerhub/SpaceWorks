import { Card, StatusBadge } from "../../components/ui";
import { RequestSummary } from "./RequestsListParts";
import type { HardwareRequestStatus } from "./requestsApi";

type RecentGroup = {
  status: string;
  count?: number;
  results: (HardwareRequestStatus & { public_token?: string })[];
};

export function RecentRequestGroups({ groups, basePath }: { groups: RecentGroup[]; basePath?: string }) {
  return <div className="space-y-5">
    {groups.map(({ status, count, results }) => <section key={status} className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <h4><StatusBadge status={status} /></h4>
        {count !== undefined && count > results.length ?
          <p className="text-caption text-ink-muted">Showing {results.length} of {count}</p> : null}
      </div>
      <ul className="space-y-3">
        {results.map((data, index) => <li key={data.public_token ?? `${data.created_at}-${index}`}><Card>
          <RequestSummary kind="hardware" data={data} token={data.public_token} basePath={basePath} showStatus={false} />
        </Card></li>)}
      </ul>
    </section>)}
  </div>;
}
