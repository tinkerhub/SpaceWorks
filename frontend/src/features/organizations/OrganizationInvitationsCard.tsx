import { useState } from "react";

import {
  Button, Callout, Card, CardHeader, CheckboxField, EmptyState, ErrorText, Field, Input, Pagination, SkeletonRows,
  StatusChip, Table, TBody, TD, TH, THead, TR, useToast, type StatusTone,
} from "../../components/ui";
import type { OrganizationDetail } from "../../generated/api";
import { errorText } from "../staff/panels/shared";
import {
  GOVERNANCE_LABELS, invitationLink, useCreateOrganizationInvitation, useOrganizationInvitations,
  useRevokeOrganizationInvitation,
} from "./organizationConsoleApi";
import { formatDate } from "../../lib/format";

const PAGE_SIZE = 24;
const STATE_TONES: Record<string, StatusTone> = { active: "warning", redeemed: "success", revoked: "neutral", expired: "neutral" };

function toggle(list: string[], value: string, on: boolean) {
  return on ? [...new Set([...list, value])] : list.filter((item) => item !== value);
}

function humanize(value: string) {
  const words = value.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/**
 * Single-use invitation links for `manage_organization_members` holders.
 *
 * Offers only what the admin holds: the server refuses an invitation granting more than
 * its creator's current authority (non-escalation), so listing other actions would only
 * produce refusals. The raw token comes back exactly once, in the create response, and
 * is never listed again -- the link is shown here once and the admin must copy it then.
 */
export function OrganizationInvitationsCard({ detail }: { detail: OrganizationDetail }) {
  const { showToast } = useToast();
  const [page, setPage] = useState(1);
  const [governance, setGovernance] = useState<string[]>([]);
  const [granted, setGranted] = useState<string[]>([]);
  const [days, setDays] = useState("7");
  const [link, setLink] = useState<string | null>(null);
  const invitations = useOrganizationInvitations(detail.id, page, true);
  const create = useCreateOrganizationInvitation(detail.id);
  const revoke = useRevokeOrganizationInvitation();
  const rows = invitations.data?.results ?? [];
  const totalPages = Math.max(1, Math.ceil((invitations.data?.count ?? 0) / PAGE_SIZE));
  const expiresInDays = Number(days);
  const validDays = Number.isInteger(expiresInDays) && expiresInDays >= 1 && expiresInDays <= 30;

  return (
    <Card as="section">
      <CardHeader title="Invitations" description="Create a single-use link for someone to join this organisation." />
      <form
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (!validDays) return;
          create.mutate(
            { governance_actions: governance, granted_actions: granted, expires_in_days: expiresInDays },
            {
              onSuccess: (created) => { setLink(invitationLink(created.token)); setGovernance([]); setGranted([]); showToast("Invitation created", { tone: "success" }); },
              onError: () => showToast("Invitation not created", { tone: "error" }),
            },
          );
        }}
      >
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-body-ui font-semibold text-ink">Organisation access</legend>
          {detail.governance_actions.map((action) => (
            <CheckboxField key={action} label={GOVERNANCE_LABELS[action] ?? humanize(action)} checked={governance.includes(action)}
              onCheckedChange={(checked) => setGovernance(toggle(governance, action, checked === true))} />
          ))}
        </fieldset>
        {detail.granted_actions.length ? (
          <fieldset className="grid gap-2">
            <legend className="mb-1 text-body-ui font-semibold text-ink">Makerspace permissions</legend>
            {detail.granted_actions.map((action) => (
              <CheckboxField key={action} label={humanize(action)} checked={granted.includes(action)}
                onCheckedChange={(checked) => setGranted(toggle(granted, action, checked === true))} />
            ))}
          </fieldset>
        ) : null}
        <Field label="Link expires after (days)">
          <Input type="number" inputMode="numeric" min={1} max={30} value={days} onChange={(event) => setDays(event.target.value)} />
        </Field>
        <ErrorText message={create.error ? errorText(create.error, "The invitation was not created.") : undefined} />
        <div>
          <Button type="submit" variant="primary" disabled={!validDays} loading={create.isPending} loadingLabel="Creating…">Create invitation link</Button>
        </div>
      </form>
      {link ? (
        <Callout tone="info" className="mt-4">
          <p className="font-semibold">Copy this link now. It is shown only once.</p>
          <Input aria-label="Invitation link" readOnly value={link} className="mt-2" onFocus={(event) => event.currentTarget.select()} />
          <div className="mt-2 flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" onClick={async () => {
            try {
              if (!navigator.clipboard) throw new Error("Clipboard unavailable");
              await navigator.clipboard.writeText(link);
              showToast("Link copied", { tone: "success" });
            } catch {
              showToast("Couldn't copy the link. Select and copy it from the field.", { tone: "error" });
            }
          }}>Copy link</Button>
            <Button size="sm" variant="quiet" onClick={() => setLink(null)}>Done</Button>
          </div>
        </Callout>
      ) : null}
      <h3 className="mt-6 text-body-ui font-semibold text-ink">Sent invitations</h3>
      <ErrorText message={invitations.error ? errorText(invitations.error, "Couldn't load invitations.") : undefined} />
      {!invitations.isLoading && !invitations.isError && rows.length === 0 ? (
        <EmptyState title="No invitations yet" description="Invitation links you create appear here." />
      ) : (
        <Table label="Organisation invitations">
          <THead>
            <tr><TH>Created</TH><TH>Expires</TH><TH>State</TH><TH><span className="sr-only">Actions</span></TH></tr>
          </THead>
          <TBody>
            {invitations.isLoading ? <SkeletonRows rows={2} cols={4} /> : rows.map((row) => (
              <TR key={row.id}>
                <TD>{formatDate(row.created_at)}</TD>
                <TD>{formatDate(row.expires_at)}</TD>
                <TD><StatusChip size="sm" tone={STATE_TONES[row.state] ?? "neutral"}>{humanize(row.state)}</StatusChip></TD>
                <TD>
                  {row.state === "active" ? (
                    <Button size="sm" variant="danger-quiet" disabled={revoke.isPending}
                      onClick={() => revoke.mutate(row.id, {
                        onSuccess: () => showToast("Invitation revoked", { tone: "success" }),
                        onError: (error) => showToast(errorText(error, "Invitation not revoked"), { tone: "error" }),
                      })}>Revoke</Button>
                  ) : null}
                </TD>
              </TR>
            ))}
          </TBody>
        </Table>
      )}
      <Pagination page={page} totalPages={totalPages} onChange={setPage} count={invitations.data?.count} pageSize={PAGE_SIZE} disabled={invitations.isFetching} />
    </Card>
  );
}
