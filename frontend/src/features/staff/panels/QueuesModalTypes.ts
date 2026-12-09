import type { IssueQuantities } from "../handover/IssueQuantityFields";
import type { HardwareRequest } from "./Queues";

export type ReturnDueValues = {
  returnDueAt: string;
};

export type RejectRequestValues = {
  reason: string;
};

// A counted line rejects `broken` units by item_id; an individually tracked unit is
// rejected by its own scanned QR (asset_qr_payload), its line resolved server-side.
export type IssueReject =
  | { item_id: number; broken: number; disposition: "needs_fix" | "remove" }
  | { asset_qr_payload: string; disposition: "needs_fix" | "remove" };

export type BoxCapture = { source: "list"; boxId: number } | { source: "camera" | "manual" };

export function boxCapturePayload(code: string, capture?: BoxCapture) {
  if (capture?.source === "list") return { box_id: capture.boxId, capture_source: "list" };
  return { box_code: code, capture_source: code ? capture?.source : undefined };
}

export type AssignIssueValues = {
  boxCode: string;
  boxCapture?: BoxCapture;
  evidenceId: number;
  remark: string;
  rejects: IssueReject[];
  assetQrPayloads: string[];
  issueQuantities: IssueQuantities;
  shortReason: string;
};

export type AssetReturnOutcome = "returned" | "damaged" | "missing";

export type ReturnRequestValues = {
  evidenceId: number;
  boxCode: string;
  boxCapture?: BoxCapture;
  remark: string;
  resolutions: Array<{
    item_id: number;
    returned: number;
    damaged: number;
    missing: number;
    assets?: Array<{ asset_id: number; outcome: AssetReturnOutcome }>;
  }>;
};

export type FormModalProps<T> = {
  row: HardwareRequest | null;
  open: boolean;
  pending: boolean;
  error: string;
  onClose: () => void;
  onSubmit: (values: T) => void;
};
