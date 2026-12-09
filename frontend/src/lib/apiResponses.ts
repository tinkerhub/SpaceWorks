import { apiError } from "./apiErrors";
import { getSessionGeneration } from "./apiSession";

// One owner survives fetch, decoding and retries. Only a request's own synchronous
// credential clear may advance it; a response must never adopt an external login/logout.
export type ApiResponseOwner = { generation: number };

export function requireCurrentSession(owner: ApiResponseOwner) {
  if (owner.generation !== getSessionGeneration()) {
    throw apiError(401, { code: "session_changed", detail: "Your session changed. Retry this action." });
  }
}

export async function readApiResponse<T>(
  response: Response,
  owner: ApiResponseOwner,
  kind: "json" | "blob",
): Promise<T> {
  requireCurrentSession(owner);
  try {
    if (!response.ok) {
      const retryAfter = response.status === 429 ? response.headers.get("Retry-After") ?? undefined : undefined;
      throw apiError(response.status, await response.json().catch(() => ({})), retryAfter);
    }
    if (kind === "blob") return (await response.blob()) as T;
    if (response.status === 204) return null as T;
    // DRF renders Response(None) as an empty 200. Read the body once so malformed
    // nonempty payloads still fail, while an absent body matches explicit JSON null.
    const body = await response.text();
    return (body === "" ? null : JSON.parse(body)) as T;
  } finally {
    // Check failed decoding too: a stale parse/transport error is obsolete work.
    requireCurrentSession(owner);
  }
}
