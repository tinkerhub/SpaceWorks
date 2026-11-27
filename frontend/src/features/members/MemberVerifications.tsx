import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Button, EmptyState, ErrorText, Spinner, useToast } from "../../components/ui";
import { memberRequest } from "../../lib/api";
import { AccountCard } from "../account/AccountCard";

type PendingVerification = {
  membership_id: number;
  username: string;
  display_name: string;
  activated_at: string | null;
};
type Page = { count: number; next: string | null; previous: string | null; results: PendingVerification[] };

export const memberVerificationKeys = {
  list: (makerspaceId: number) => ["member", makerspaceId, "verifications"] as const,
};

/**
 * "Verify members" for a member a manager trusted with `can_verify`.
 *
 * The capability was grantable and the verify endpoint accepted the delegate, but the only
 * list of who still needed verifying was the staff roster -- so the delegate held an
 * authority with nowhere to use it. This lists the space's unverified active members
 * (display name and username only: a verifier recognises a person, they do not contact
 * one) and verifies one at a time. The server re-checks the capability and audits each.
 */
export function MemberVerifications({ makerspaceId }: { makerspaceId: number }) {
  const client = useQueryClient();
  const { showToast } = useToast();
  const pending = useQuery({
    queryKey: memberVerificationKeys.list(makerspaceId),
    queryFn: () => memberRequest<Page>(`/member/makerspaces/${makerspaceId}/verifications`),
    retry: false,
  });
  const verify = useMutation({
    mutationFn: (membershipId: number) => memberRequest(
      `/member/makerspaces/${makerspaceId}/verifications/${membershipId}/verify`, { method: "POST" },
    ),
    onSuccess: () => {
      showToast("Member verified", { tone: "success" });
      // The directory and profile pages show the verified badge, so they refresh too.
      void client.invalidateQueries({ queryKey: ["member", "directory", makerspaceId] });
      return client.invalidateQueries({ queryKey: memberVerificationKeys.list(makerspaceId) });
    },
    onError: () => showToast("Member not verified", { tone: "error" }),
  });

  const rows = pending.data?.results ?? [];
  return (
    <AccountCard title="Verify members" description="Members of this makerspace who have not been verified yet. Verify someone only after checking who they are in person.">
      {pending.isLoading ? (
        <span className="inline-flex items-center gap-2 text-body-ui text-ink-muted"><Spinner decorative className="size-4" />Loading members to verify…</span>
      ) : pending.isError ? (
        <ErrorText message={pending.error instanceof Error ? pending.error.message : "Could not load members to verify."} />
      ) : rows.length === 0 ? (
        <EmptyState title="Everyone is verified" description="No member here is waiting for verification." />
      ) : (
        <ul className="divide-y divide-line rounded-lg border border-line">
          {rows.map((row) => (
            <li key={row.membership_id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <div className="min-w-0">
                <p className="break-words text-body-ui font-semibold text-ink">{row.display_name || row.username}</p>
                {row.display_name ? <p className="break-words text-caption text-ink-muted">{row.username}</p> : null}
              </div>
              <Button
                variant="secondary"
                size="sm"
                loading={verify.isPending && verify.variables === row.membership_id}
                loadingLabel="Verifying…"
                disabled={verify.isPending}
                onClick={() => verify.mutate(row.membership_id)}
              >
                Verify
              </Button>
            </li>
          ))}
        </ul>
      )}
      {pending.data && pending.data.count > rows.length ? (
        <p className="mt-3 text-caption text-ink-muted">Showing {rows.length} of {pending.data.count}. Verify these to see the rest.</p>
      ) : null}
    </AccountCard>
  );
}
