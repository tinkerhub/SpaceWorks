import { useEffect, useState } from "react";

import { Button, Dropdown, Field, Input, useToast } from "../../components/ui";
import { useBookingRules, useUpdateApprovalMode, type ApprovalMode, type BookableSpace } from "./bookingsApi";

export const APPROVAL_LABELS: Record<ApprovalMode, string> = {
  instant: "Instant confirmation",
  approve: "Staff approval required",
};

const MANAGER_HINT = "Changed by a Space Manager in Booking rules.";

/**
 * Approval mode inside the space form. It is a booking rule, not a space field: the
 * space save never carries it, so this control saves on its own through the
 * booking-rules endpoint, and only for people that endpoint lets in.
 */
export function SpaceApprovalMode({ makerspaceId, space }: { makerspaceId: number; space: BookableSpace }) {
  const { showToast } = useToast();
  const rules = useBookingRules(space.id, space.is_active);
  const update = useUpdateApprovalMode(makerspaceId, space.id);
  const [draft, setDraft] = useState<ApprovalMode>(space.approval_mode);
  useEffect(() => setDraft(space.approval_mode), [space.approval_mode]);

  if (!space.is_active || !rules.isSuccess) {
    return (
      <Field label="Approval mode" helperText={rules.isPending && space.is_active ? undefined : MANAGER_HINT}>
        <Input readOnly value={APPROVAL_LABELS[space.approval_mode]} />
      </Field>
    );
  }

  return (
    <div className="grid content-start gap-2">
      <Field label="Approval mode" helperText="Saved on its own as a booking rule, not with the rest of this form.">
        <Dropdown value={draft} disabled={update.isPending} onChange={(event) => setDraft(event.target.value as ApprovalMode)}>
          <option value="instant">{APPROVAL_LABELS.instant}</option>
          <option value="approve">{APPROVAL_LABELS.approve}</option>
        </Dropdown>
      </Field>
      <Button
        type="button"
        size="sm"
        className="w-fit"
        disabled={draft === space.approval_mode}
        loading={update.isPending}
        loadingLabel="Saving…"
        onClick={() => update.mutate(draft, {
          onSuccess: () => showToast("Approval mode saved", { tone: "success" }),
          onError: (error) => showToast(error instanceof Error ? error.message : "Couldn't save the approval mode", { tone: "error" }),
        })}
      >
        Save approval mode
      </Button>
    </div>
  );
}
