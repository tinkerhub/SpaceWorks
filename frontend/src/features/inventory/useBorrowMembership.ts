import { useQuery } from "@tanstack/react-query";
import type { MyMemberships } from "../../generated/api";
import { getSessionGeneration, publicV1Request } from "../../lib/api";

export function useBorrowMembership(slug: string, enabled: boolean) {
  return useQuery({
    queryKey: ["borrow-membership", slug, getSessionGeneration()],
    enabled,
    retry: false,
    staleTime: 0,
    refetchOnWindowFocus: true,
    queryFn: async ({ signal }) => {
      const response = await publicV1Request<MyMemberships>("/memberships/me", { signal });
      const member = response.memberships.find((row) => row.makerspace.slug === slug);
      if (member?.membership_status !== "active") return "membership_required";
      return member.waiver_acceptance_required ? "waiver_acceptance_required" : "eligible";
    },
  });
}
