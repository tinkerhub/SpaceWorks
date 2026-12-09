export type ApiErrorBody = Record<string, unknown> & {
  detail?: unknown;
  code?: unknown;
};

export class StructuredApiError extends Error {
  readonly status: number;
  readonly detail?: string;
  readonly code?: string;
  readonly body: ApiErrorBody;

  constructor(status: number, body: ApiErrorBody, readonly retryAfterHeader?: string) {
    const flattenMessages = (value: unknown): string[] => {
      if (typeof value === "string") return value.trim() ? [value.trim()] : [];
      if (Array.isArray(value)) return value.flatMap(flattenMessages);
      if (value && typeof value === "object") return Object.values(value).flatMap(flattenMessages);
      return [];
    };
    const detail = typeof body.detail === "string" ? body.detail.trim() : "";
    super(detail || Object.values(body).flatMap(flattenMessages).join(" ") || `Request failed (${status})`);
    this.name = "StructuredApiError";
    this.status = status;
    this.detail = detail || undefined;
    this.code = typeof body.code === "string" ? body.code : undefined;
    this.body = body;
  }
}

export function isGatewayClientRejection(error: unknown): boolean {
  return error instanceof StructuredApiError && error.status === 401 && error.detail === "Invalid client signature.";
}

export function apiError(status: number, value: unknown, retryAfter?: string) {
  const body = value && typeof value === "object" && !Array.isArray(value)
    ? value as ApiErrorBody
    : {};
  return new StructuredApiError(status, body, retryAfter);
}

export function retryAfterSeconds(error: StructuredApiError): number | null {
  const header = error.retryAfterHeader?.trim();
  if (header) {
    const delay = /^\d+$/.test(header) ? Number(header) : Math.ceil((Date.parse(header) - Date.now()) / 1000);
    if (Number.isFinite(delay)) return Math.max(0, delay);
  }
  // Split-origin clients may only see DRF's "Expected available in N seconds" detail.
  const match = /(\d+)\s*second/i.exec(error.detail ?? "");
  const delay = Number(match?.[1]);
  return Number.isFinite(delay) ? delay : null;
}

export function messageForStatus(status: number): string {
  if (status === 401) {
    return "Inventory client is not authorised";
  }

  if (status === 404) {
    return "Makerspace not found";
  }

  if (status >= 500) {
    return "Inventory service is unavailable";
  }

  return "Couldn't load inventory";
}
