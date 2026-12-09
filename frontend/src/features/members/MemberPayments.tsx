import type { MemberPayment as ApiMemberPayment } from "../../generated/api";
import { Button, StatusChip, buttonClasses } from "../../components/ui";
import { statusLabel, statusTone } from "./memberUi";

export type MemberPayment = ApiMemberPayment & { checkout_eligible?: boolean };

// Refund markers on a settled charge whose booking/registration was cancelled. Typed locally
// until the generated client is regenerated; the API always sends both (null when unset).
type RefundMarkers = { refund_due_at?: string | null; refunded_at?: string | null };

function refundText(payment: RefundMarkers) {
  if (payment.refunded_at) return "Refunded";
  if (payment.refund_due_at) return "Refund due from the space";
  return "";
}

export function MemberPaymentRows({
  payments,
  checkoutPaymentId,
  onCheckout,
}: {
  payments: MemberPayment[];
  checkoutPaymentId?: number;
  onCheckout: (paymentId: number) => void;
}) {
  return (
    <ul className="divide-y divide-line rounded-lg border border-line">
      {payments.map((payment) => (
        <li key={payment.id} className="flex flex-col gap-3 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="min-w-0 font-semibold text-ink [overflow-wrap:anywhere]">{payment.subject_label}</span>
            <StatusChip size="sm" tone={statusTone(payment.status ?? "")}>{statusLabel(payment.status ?? "unknown")}</StatusChip>
            {refundText(payment as RefundMarkers) ? <StatusChip size="sm" tone={(payment as RefundMarkers).refunded_at ? "neutral" : "warning"}>{refundText(payment as RefundMarkers)}</StatusChip> : null}
          </div>
          {payment.status === "pending" && payment.checkout_eligible === false ? (
            <span className="text-body-ui text-ink-muted">Open this charge in the app to pay, or contact the makerspace.</span>
          ) : payment.checkout_url ? (
            <a className={buttonClasses({ variant: "primary", size: "sm", className: "self-start sm:self-auto" })} href={payment.checkout_url}>
              Pay now
            </a>
          ) : payment.status === "pending" ? (
            <Button
              size="sm"
              className="self-start sm:self-auto"
              disabled={checkoutPaymentId !== undefined}
              loading={checkoutPaymentId === payment.id}
              onClick={() => onCheckout(payment.id)}
            >
              Generate payment link
            </Button>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
