import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button, useToast } from "../../components/ui";
import { StructuredApiError } from "../../lib/apiErrors";
import type { RequestCartItem, RequestSubmitResponse } from "../../types/inventory";
import type { AuthAction, useAuthActionOwner } from "../auth/useAuthActionOwner";
import { saveRequestCapability, type CapabilityOutcome } from "../requests/requestCapabilities";
import { invalidatePublicInventory } from "../staff/queryInvalidation";
import { submitPublicRequest, type CheckinMatch } from "./api";
import { borrowCartProblem, MAX_REQUEST_PURPOSE_LENGTH } from "./borrowRequestLimits";
import { BorrowRequestCard } from "./BorrowRequestCard";
import type { DeskIdentity } from "./PublicRequestHeader";
import { StartPresenceAction } from "./StartPresenceAction";

type Props = {
  owner: ReturnType<typeof useAuthActionOwner>;
  slug: string;
  items: RequestCartItem[];
  identity: DeskIdentity;
  accountLess: boolean;
  checkedIn: boolean;
  confirmed: CheckinMatch | null;
  ready: boolean;
  onClear: (admitted?: RequestCartItem[]) => void;
  onComplete: (response: RequestSubmitResponse, tokenOnly: boolean, persistence?: CapabilityOutcome) => void;
  onNewDraft: () => void;
  onPending: (pending: boolean) => void;
};
type Submission = {
  slug: string;
  body: Parameters<typeof submitPublicRequest>[1];
  key: string;
  action: AuthAction;
  items: RequestCartItem[];
  tokenOnly: boolean;
};

function newKey() {
  return globalThis.crypto?.randomUUID?.() ?? `req-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

/** Draft state lasts for one person visit; completion is owned by the enclosing desk. */
export function PublicBorrowRequestForm({
  owner, slug, items, identity, accountLess, checkedIn, confirmed, ready,
  onClear, onComplete, onNewDraft, onPending,
}: Props) {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const [draft, setDraft] = useState({ requestedFor: "", contactName: "", contactEmail: "", contactPhone: "", website: "" });
  const [stored, setView] = useState<{ action: AuthAction; pending: boolean; error?: string; code?: string } | null>(null);
  const view = stored && owner.isCurrent(stored.action) ? stored : null;
  const pending = view?.pending ?? false;
  const attempt = useRef<{ fingerprint: string; key: string } | null>(null);
  const mutation = useMutation({
    mutationFn: (input: Submission) => {
      // TanStack can defer mutationFn until after a route/person/session transition.
      if (!owner.isCurrent(input.action)) throw new Error("Request context changed.");
      return submitPublicRequest(input.slug, input.body, input.key);
    },
    onSuccess: (response, input) => {
      if (!owner.isCurrent(input.action)) return;
      const persistence = response.public_token ? saveRequestCapability(input.slug, "hardware", response.public_token) : undefined;
      invalidatePublicInventory(queryClient, input.slug);
      if (!input.tokenOnly) void queryClient.invalidateQueries({ queryKey: ["my-requests", input.slug] });
      onClear(input.items);
      attempt.current = null;
      onComplete(response, input.tokenOnly, persistence);
      showToast("Request submitted", { tone: "success" });
    },
    onError: (error, input) => {
      if (!owner.isCurrent(input.action)) return;
      const code = error instanceof StructuredApiError ? error.code : undefined;
      setView({ action: input.action, pending: false, error: error.message, code });
      showToast("Your request was not submitted", { tone: "error" });
    },
    onSettled: (_data, _error, input) => {
      if (!owner.isCurrent(input.action)) return;
      setView((current) => current?.action === input.action ? { ...current, pending: false } : current);
      onPending(false);
      owner.finish(input.action);
    },
  });
  // A signed-in member without a presence session can fix that here instead of at a dead end.
  const presenceRequired = view?.code === "presence_required" && !view.pending;
  // The operator switched between "anyone" and "checked in" while this form was open: the
  // fields it shows belong to the old mode, so the only fix is a fresh page.
  const modeChanged = view?.code === "request_mode_changed" && !view.pending;
  const cartProblem = borrowCartProblem(items);
  const canSubmit = ready && draft.requestedFor.trim().length <= MAX_REQUEST_PURPOSE_LENGTH && items.length > 0 && !cartProblem &&
    (!accountLess || Boolean(draft.contactName.trim() && draft.contactEmail.trim())) &&
    (!checkedIn || confirmed !== null) && !pending && !modeChanged && !presenceRequired;

  function edit(field: keyof typeof draft, value: string) {
    if (!owner.isContextCurrent() || owner.isPending()) return;
    onNewDraft();
    setDraft((current) => ({ ...current, [field]: value }));
  }
  function submit() {
    if (!canSubmit) return;
    const action = owner.begin();
    if (!action) return;
    const body: Submission["body"] = {
      requested_for: draft.requestedFor.trim(),
      items: items.map((item) => ({ product_id: item.productId, quantity: item.quantity })),
      website: draft.website,
      ...(accountLess ? {
        contact_name: draft.contactName.trim(), contact_email: draft.contactEmail.trim(), contact_phone: draft.contactPhone.trim(),
      } : {}),
      ...(checkedIn && confirmed ? { name: confirmed.name, checkin_mid: confirmed.mid } : {}),
    };
    const fingerprint = JSON.stringify(body);
    const previous = attempt.current;
    const submittedAttempt = previous?.fingerprint === fingerprint ? previous : { fingerprint, key: newKey() };
    attempt.current = submittedAttempt;
    const input: Submission = {
      slug, body, action, key: submittedAttempt.key,
      items: items.map((item) => ({ ...item })), tokenOnly: accountLess || checkedIn,
    };
    onNewDraft();
    onPending(true);
    setView({ action, pending: true });
    mutation.mutate(input);
  }

  return (
    <BorrowRequestCard
      canSubmit={canSubmit} items={items} requestedFor={draft.requestedFor}
      submitError={cartProblem ?? (presenceRequired ? undefined : view?.error)} submitPending={pending} submitted={false}
      submitErrorAction={presenceRequired
        ? <StartPresenceAction slug={slug} onStarted={() => setView(null)} />
        : modeChanged ? <Button variant="secondary" size="sm" onClick={() => window.location.reload()}>Reload</Button> : undefined}
      totalItems={items.reduce((total, item) => total + item.quantity, 0)}
      onClear={() => {
        if (!owner.isContextCurrent() || owner.isPending()) return;
        onNewDraft(); onClear();
      }}
      onRequestedForChange={(value) => edit("requestedFor", value)} onSubmit={submit} identity={identity}
      contactName={draft.contactName} contactEmail={draft.contactEmail} contactPhone={draft.contactPhone}
      onContactNameChange={(value) => edit("contactName", value)}
      onContactEmailChange={(value) => edit("contactEmail", value)}
      onContactPhoneChange={(value) => edit("contactPhone", value)}
      website={draft.website} onWebsiteChange={(value) => edit("website", value)}
    />
  );
}
