import { useQuery } from "@tanstack/react-query";
import { getAccessToken, getSessionGeneration, publicV1Request, refreshAccessToken, StructuredApiError } from "../../lib/api";
import { parseSessionIntent } from "../../lib/sessionIntent";
import type { AccessStatusEnum } from "../../generated/api";

type RequestAccount = {
  access_status?: AccessStatusEnum; return_only?: boolean; email_verified?: boolean; must_change_password?: boolean;
};

export function useRequestAccount(authenticated: boolean, makerspaceId?: number) {
  const intent = authenticated ? parseSessionIntent(getAccessToken()) : null;
  const query = useQuery({
    queryKey: ["request-account", getSessionGeneration()],
    enabled: authenticated,
    retry: false,
    staleTime: 0,
    refetchOnWindowFocus: true,
    queryFn: async ({ signal }) => {
      const read = async () => {
        const account = await publicV1Request<RequestAccount>("/auth/me", { signal, cache: "no-store" });
        if (!account) throw new Error("Account access couldn't be checked.");
        const { access_status, return_only, email_verified, must_change_password } = account;
        return { access_status, return_only, email_verified, must_change_password };
      };
      try {
        return await read();
      } catch (error) {
        // Keep the rejected account visible as blocked if it cannot refresh. Falling
        // back to an anonymous write would switch identity on an open request desk.
        if (error instanceof StructuredApiError && error.status === 401 && await refreshAccessToken() && !signal.aborted) {
          return read();
        }
        throw error;
      }
    },
  });
  const claim = intent?.token_type === "claim_access" ? intent : null;
  const outsideClaim = Boolean(claim && makerspaceId !== undefined && String(makerspaceId) !== claim.claim_makerspace_id);
  const verificationRequired = intent?.surface === "verification_only" && query.data?.email_verified !== true;
  return {
    claim,
    outsideClaim,
    verificationRequired,
    passwordRequired: query.data?.must_change_password === true,
    loading: authenticated && query.isPending,
    restricted: authenticated && (query.data?.return_only === true || query.data?.access_status === "restricted"),
    blocked: authenticated && (query.isError || query.data?.access_status === "suspended" || verificationRequired || outsideClaim),
    error: query.error,
    retry: query.refetch,
  };
}
