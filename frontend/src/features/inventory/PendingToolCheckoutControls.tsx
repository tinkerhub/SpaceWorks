import type { ReactNode } from "react";
import { QrCode } from "lucide-react";

import { MAX_HARDWARE_QR_BATCH } from "../../lib/hardwareQrBatch";
import { Button } from "../../components/ui";

type PendingToolCheckoutControlsProps = {
  payloads: string[];
  isPending: boolean;
  submitDisabled: boolean;
  showScanWhenEmpty?: boolean;
  pendingLabel?: string;
  children?: ReactNode;
  onRemove: (payload: string) => void;
  onScanAnother: () => void;
  onSubmit: () => void;
};

export function PendingToolCheckoutControls({
  payloads,
  isPending,
  submitDisabled,
  showScanWhenEmpty = false,
  pendingLabel = "Checking out…",
  children,
  onRemove,
  onScanAnother,
  onSubmit,
}: PendingToolCheckoutControlsProps) {
  const atLimit = payloads.length >= MAX_HARDWARE_QR_BATCH;
  return (
    <>
      {payloads.length > 0 ? (
        <ul className="mt-3 divide-y divide-line rounded-md border border-line" aria-label="Pending tools">
          {payloads.map((payload, index) => (
            <li className="flex items-center justify-between gap-3 px-3 py-2" key={payload}>
              <span className="min-w-0 flex-1">
                <span className="block text-label text-ink">Tool {index + 1}</span>
                <span className="block break-all font-mono text-xs text-ink-muted">{payload}</span>
              </span>
              <Button variant="quiet" size="sm" aria-label={`Remove tool ${index + 1}`} disabled={isPending} onClick={() => onRemove(payload)}>
                Remove
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
      {showScanWhenEmpty || payloads.length > 0 ? (
        <Button className="mt-3" fullWidth startIcon={<QrCode />} disabled={isPending || atLimit} onClick={onScanAnother}>
          {payloads.length > 0 ? "Scan another" : "Scan QR"}
        </Button>
      ) : null}
      {atLimit ? <p className="text-caption text-ink-muted" role="status">You can check out up to {MAX_HARDWARE_QR_BATCH} tools at a time.</p> : null}
      {children}
      <Button
        className="mt-3"
        variant="primary"
        fullWidth
        disabled={submitDisabled || isPending || payloads.length > MAX_HARDWARE_QR_BATCH}
        loading={isPending}
        loadingLabel={pendingLabel}
        onClick={onSubmit}
      >
        {`Check out ${payloads.length} ${payloads.length === 1 ? "tool" : "tools"}`}
      </Button>
    </>
  );
}
