import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type {
  OrganizationDetail,
  OrganizationInvitationCreate,
  OrganizationInvitationCreated,
  OrganizationInvitationList,
  OrganizationMembershipList,
  PatchedOrganizationProfileUpdate,
} from "../../generated/api";
import { staffRequest } from "../../lib/api";
import { organizationKeys } from "../staff/organizationsApi";

/**
 * Server state for the staff console's Organization page.
 *
 * Every key sits under `organizationKeys.all` (["organizations"]), so one invalidation of
 * that root after a mutation refreshes the summary list the event-organizer picker reads
 * as well as this page -- a renamed organization must not linger in the picker.
 */
export const organizationConsoleKeys = {
  detail: (id: number) => [...organizationKeys.all, "detail", id] as const,
  members: (id: number, page: number) => [...organizationKeys.all, "members", id, page] as const,
  invitations: (id: number, page: number) => [...organizationKeys.all, "invitations", id, page] as const,
};

export const GOVERNANCE_LABELS: Record<string, string> = {
  manage_organization_profile: "Edit the organisation profile",
  manage_organization_members: "Manage members and invitations",
};

export function useOrganizationDetail(id: number) {
  return useQuery({
    queryKey: organizationConsoleKeys.detail(id),
    queryFn: () => staffRequest<OrganizationDetail>(`/admin/organizations/${id}/`),
    retry: false,
  });
}

export function useOrganizationMembers(id: number, page: number, enabled: boolean) {
  return useQuery({
    queryKey: organizationConsoleKeys.members(id, page),
    queryFn: () => staffRequest<OrganizationMembershipList>(`/admin/organizations/${id}/memberships/?page=${page}`),
    enabled,
    retry: false,
  });
}

export function useOrganizationInvitations(id: number, page: number, enabled: boolean) {
  return useQuery({
    queryKey: organizationConsoleKeys.invitations(id, page),
    queryFn: () => staffRequest<OrganizationInvitationList>(`/admin/organizations/${id}/invitations/?page=${page}`),
    enabled,
    retry: false,
  });
}

function useRefreshOrganizations() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: organizationKeys.all });
}

export function useUpdateOrganizationProfile(id: number) {
  const client = useQueryClient();
  const refresh = useRefreshOrganizations();
  return useMutation({
    mutationFn: (body: PatchedOrganizationProfileUpdate) =>
      staffRequest<OrganizationDetail>(`/admin/organizations/${id}/`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: () => Promise.all([refresh(), client.invalidateQueries({ queryKey: ["public-organization"] })]),
  });
}

export function useCreateOrganizationInvitation(id: number) {
  const refresh = useRefreshOrganizations();
  return useMutation({
    mutationFn: (body: OrganizationInvitationCreate) =>
      staffRequest<OrganizationInvitationCreated>(`/admin/organizations/${id}/invitations/`, { method: "POST", body: JSON.stringify(body) }),
    onSuccess: refresh,
  });
}

export function useRevokeOrganizationInvitation() {
  const refresh = useRefreshOrganizations();
  return useMutation({
    mutationFn: (invitationId: number) =>
      staffRequest<void>(`/admin/organization-invitations/${invitationId}/`, { method: "DELETE" }),
    onSuccess: refresh,
  });
}

/** The browser link an invitee opens; the raw token is shown once and never listed again. */
export function invitationLink(token: string) {
  return `${window.location.origin}/organization-invitations/redeem/${encodeURIComponent(token)}`;
}
