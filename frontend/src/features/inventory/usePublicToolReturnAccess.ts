import { useQuery } from "@tanstack/react-query";
import { getSessionGeneration, StructuredApiError, tenantPublicRequest } from "../../lib/api";
import { isGatewayClientRejection } from "../../lib/apiErrors";

type ReturnAccess = { active: boolean; can_return_tools?: boolean };

export function usePublicToolReturnAccess(slug: string, enabled: boolean) {
  const query = useQuery({
    queryKey: ["public-tool-return-access", slug, getSessionGeneration()],
    queryFn: async ({ signal }) => {
      const root = `/public/${encodeURIComponent(slug)}`;
      try {
        return await tenantPublicRequest<ReturnAccess>(slug, `${root}/tools/return-access`, { signal });
      } catch (error) {
        const missing = error instanceof StructuredApiError && error.status === 404;
        if (!missing && !isGatewayClientRejection(error)) throw error;
        // Older deployments and frozen API-client scopes use the presence surface.
        return tenantPublicRequest<ReturnAccess>(slug, `${root}/presence-sessions/current`, { signal });
      }
    },
    enabled: enabled && Boolean(slug),
    retry: false,
  });
  return { allowed: enabled && query.data?.can_return_tools === true, active: enabled ? query.data?.active : undefined,
    pending: enabled && query.isPending, refresh: query.refetch };
}
