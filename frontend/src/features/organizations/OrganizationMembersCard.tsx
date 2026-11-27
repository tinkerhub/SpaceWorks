import { useState } from "react";

import { Card, CardHeader, EmptyState, ErrorText, Pagination, SkeletonRows, StatusChip, Table, TBody, TD, TH, THead, TR } from "../../components/ui";
import { errorText } from "../staff/panels/shared";
import { GOVERNANCE_LABELS, useOrganizationMembers } from "./organizationConsoleApi";

const PAGE_SIZE = 24;

function actionList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

/** Read-only member list; membership changes happen through invitations (and /control/). */
export function OrganizationMembersCard({ organizationId }: { organizationId: number }) {
  const [page, setPage] = useState(1);
  const members = useOrganizationMembers(organizationId, page, true);
  const rows = members.data?.results ?? [];
  const totalPages = Math.max(1, Math.ceil((members.data?.count ?? 0) / PAGE_SIZE));

  return (
    <Card as="section">
      <CardHeader title="Members" description="People who hold a role in this organization." />
      <ErrorText message={members.error ? errorText(members.error, "Could not load members.") : undefined} />
      {!members.isLoading && !members.isError && rows.length === 0 ? (
        <EmptyState title="No members yet" description="Invite people from the Invitations section." />
      ) : (
        <Table label="Organization members">
          <THead>
            <tr><TH>Person</TH><TH>Can do</TH><TH>Status</TH></tr>
          </THead>
          <TBody>
            {members.isLoading ? <SkeletonRows rows={2} cols={3} /> : rows.map((row) => {
              const governance = actionList(row.governance_actions).map((action) => GOVERNANCE_LABELS[action] ?? action);
              const granted = actionList(row.granted_actions);
              return (
                <TR key={row.id}>
                  <TD>
                    <span className="block font-semibold">{row.display_name || row.username}</span>
                    {row.display_name ? <span className="block text-caption text-ink-muted">{row.username}</span> : null}
                  </TD>
                  <TD className="text-ink-secondary">
                    {[...governance, ...(granted.length ? [`${granted.length} makerspace ${granted.length === 1 ? "permission" : "permissions"}`] : [])].join(", ") || "Member"}
                  </TD>
                  <TD><StatusChip size="sm" tone={row.status === "active" ? "success" : "neutral"}>{row.status === "active" ? "Active" : "Suspended"}</StatusChip></TD>
                </TR>
              );
            })}
          </TBody>
        </Table>
      )}
      <Pagination page={page} totalPages={totalPages} onChange={setPage} count={members.data?.count} pageSize={PAGE_SIZE} disabled={members.isFetching} />
    </Card>
  );
}
