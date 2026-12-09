import { StructuredApiError, tenantPublicRequest } from "../../lib/api";
import type { OwnRequestStatus, PublicRequestStatus } from "../../generated/api";
import type { PaginatedResponse } from "../../types/inventory";
import type { ServiceStatus } from "../machineService/publicApi";
import type { RequestKind } from "./requestCapabilities";

export type OwnHardwareRequest = OwnRequestStatus;
export type HardwareRequestStatus = PublicRequestStatus;
export type RequestStatus = HardwareRequestStatus | ServiceStatus;
type OwnRecentRequests = { groups: { status: string; count: number; results: OwnHardwareRequest[] }[] };

export const ownRequestsKey = (slug: string, generation: number, kind: RequestKind, page: number | "recent" | "held") =>
  ["my-requests", slug, generation, kind, page] as const;
export const savedRequestKey = (slug: string, generation: number, kind: RequestKind, token: string) =>
  ["saved-request-status", slug, generation, kind, token] as const;

export function fetchOwnRequests(slug: string, kind: RequestKind, page: number, signal: AbortSignal) {
  const resource = kind === "hardware" ? "requests" : "machine-service-requests";
  return tenantPublicRequest<PaginatedResponse<OwnHardwareRequest | ServiceStatus>>(
    slug, `/public/${encodeURIComponent(slug)}/${resource}/mine?page=${page}`, { signal },
  );
}

type OwnRequestPage = PaginatedResponse<OwnHardwareRequest>;

export async function fetchOwnRecentRequests(slug: string, signal: AbortSignal): Promise<OwnRecentRequests | OwnRequestPage | null> {
  try {
    const result = await tenantPublicRequest<OwnRecentRequests | OwnRequestPage>(
      slug, `/public/${encodeURIComponent(slug)}/requests/mine?view=recent`, { signal },
    );
    if (result && (("groups" in result && Array.isArray(result.groups)) ||
      ("results" in result && Array.isArray(result.results) && typeof result.count === "number"))) return result;
    throw new Error("Recent request groups are unavailable.");
  } catch (error) {
    if (error instanceof StructuredApiError && (error.status === 404 || error.status === 405 ||
      (error.status === 400 && "view" in error.body))) return null;
    throw error;
  }
}

export function fetchSavedRequest(slug: string, kind: RequestKind, token: string, signal: AbortSignal) {
  const resource = kind === "hardware" ? "requests" : "machine-service/requests";
  return tenantPublicRequest<RequestStatus>(
    slug, `/public/${resource}/${encodeURIComponent(token)}/status`, { signal },
  );
}
