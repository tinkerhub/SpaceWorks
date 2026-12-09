import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { Button, Callout, buttonClasses } from "../../components/ui";
import { bootstrapTenant, getSessionGeneration, StructuredApiError, tenantPublicRequest } from "../../lib/api";
import { isGatewayClientRejection } from "../../lib/apiErrors";
import { PublicSignInCallout } from "../inventory/PublicSignInCallout";
import type { usePublicSession } from "../inventory/usePublicSession";

export function usePublicSubmissionEligibility(slug: string, path: string, submitPath: string, enabled: boolean) {
  return useQuery({
    queryKey: ["public-submission-eligibility", slug, path, getSessionGeneration()],
    enabled,
    retry: false,
    staleTime: 30_000,
    queryFn: async () => {
      try {
        await tenantPublicRequest(slug, path, { method: "GET" });
      } catch (error) {
        // An open SPA can have a cached capability from before the API rolled back.
        if (!(error instanceof StructuredApiError) || ![401, 404, 405].includes(error.status)) throw error;
        if ((await bootstrapTenant({ slug })).public_api.submission_eligibility_get !== true) return true;
        // An existing browser client can have submission scope without the new read route.
        if (!isGatewayClientRejection(error)) throw error;
        await tenantPublicRequest(slug, `${submitPath}?eligibility=true`, { method: "POST", body: "{}" });
      }
      return true;
    },
  });
}

export function PublicSubmissionEligibility({ session, eligibility, memberHref, action }: {
  session: ReturnType<typeof usePublicSession>;
  eligibility: ReturnType<typeof usePublicSubmissionEligibility>;
  memberHref?: string;
  action: string;
}) {
  if (session.signedOut) return <PublicSignInCallout href={memberHref}>{`Sign in to ${action}.`}</PublicSignInCallout>;
  if (!session.authenticated) return <p role="status" aria-label="Checking sign-in">Checking sign-in…</p>;
  if (eligibility.isPending || eligibility.isFetching) return <p role="status">Checking eligibility…</p>;
  if (!eligibility.error) return null;
  const code = eligibility.error instanceof StructuredApiError ? eligibility.error.code : undefined;
  const title = code === "membership_required" ? "Check your makerspace membership"
    : code === "waiver_acceptance_required" ? "Accept the current waiver"
    : code === "presence_required" ? "Start a presence session"
    : "Eligibility check failed";
  return <Callout title={title} role="alert">
    <p>{eligibility.error.message}</p>
    <div className="mt-3 flex flex-wrap gap-2">
      {memberHref && code ? <Link to={memberHref} className={buttonClasses({ variant: "secondary", size: "sm" })}>Open member area</Link> : null}
      <Button size="sm" variant="secondary" onClick={() => void eligibility.refetch()}>Check again</Button>
    </div>
  </Callout>;
}
