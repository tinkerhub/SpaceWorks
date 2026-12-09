import { useState } from "react";
import { Link } from "react-router-dom";

import { useDelightTouch } from "../../components/delight/useDelight";
import { Button, Callout } from "../../components/ui";
import { cn } from "../../lib/cn";
import type { RequestCartItem, RequestSubmitResponse } from "../../types/inventory";
import { useAuthActionOwner } from "../auth/useAuthActionOwner";
import type { CapabilityOutcome } from "../requests/requestCapabilities";
import type { CheckinMatch } from "./api";
import { CheckinIdentityStep } from "./CheckinIdentityStep";
import { CheckinRequestHistory } from "./CheckinRequestHistory";
import { PublicBorrowRequestForm } from "./PublicBorrowRequestForm";
import type { DeskIdentity } from "./PublicRequestHeader";

type Props = {
  slug: string;
  items: RequestCartItem[];
  identity: DeskIdentity;
  checkedIn: boolean;
  showCheckinHistory?: boolean;
  accountLess: boolean;
  ready: boolean;
  onClear: (admitted?: RequestCartItem[]) => void;
  onComplete: (response: RequestSubmitResponse, tokenOnly: boolean, persistence?: CapabilityOutcome) => void;
  onNewDraft: () => void;
};

/** Each person gets a fresh draft without clearing the desk-owned completion. */
export function PublicBorrowRequest({ slug, items, identity, checkedIn, showCheckinHistory = true, accountLess, ready, onClear, onComplete, onNewDraft }: Props) {
  const [confirmed, setConfirmed] = useState<CheckinMatch | null>(null);
  const [visit, setVisit] = useState(0);
  const [identityKey, setIdentityKey] = useState(0);
  const [pending, setPending] = useState(false);
  const owner = useAuthActionOwner(JSON.stringify([slug, visit, confirmed?.mid, confirmed?.name]));
  function changePerson(match: CheckinMatch | null) {
    // A synchronous admission lock also fences old event handlers before React remounts.
    const transition = owner.begin();
    if (!transition) return;
    onNewDraft();
    if (confirmed?.mid !== match?.mid || confirmed?.name !== match?.name) {
      setConfirmed(match);
      setVisit((current) => current + 1);
    } else {
      owner.finish(transition);
    }
  }

  return (
    <div onFocusCapture={() => { if (owner.isContextCurrent() && !owner.isPending()) onNewDraft(); }}>
      {checkedIn ? (
        <div className="mb-4">
          <CheckinIdentityStep key={identityKey} makerspaceSlug={slug} confirmed={confirmed}
            onConfirm={changePerson} disabled={pending} />
          {confirmed && showCheckinHistory ? <CheckinRequestHistory key={`${slug}-${visit}`} slug={slug} confirmed={confirmed} /> : null}
        </div>
      ) : null}
      <PublicBorrowRequestForm key={visit} owner={owner} slug={slug} items={items} identity={identity}
        checkedIn={checkedIn} accountLess={accountLess} confirmed={confirmed} ready={ready}
        onClear={onClear} onNewDraft={onNewDraft} onPending={setPending}
        onComplete={(response, tokenOnly, persistence) => {
          onComplete(response, tokenOnly, persistence);
          setConfirmed(null);
          setIdentityKey((current) => current + 1);
          setVisit((current) => current + 1);
          setPending(false);
        }} />
    </div>
  );
}

export type BorrowCompletion = { response: RequestSubmitResponse; tokenOnly: boolean; persistence?: CapabilityOutcome };

/** Completion stays with the Maker/auth desk, including while its draft tab is unmounted. */
export function PublicBorrowCompletion({ completion, checkedIn = false, statusHref, onStart }: {
  completion: BorrowCompletion; checkedIn?: boolean; statusHref?: string; onStart: () => void;
}) {
  const arrive = useDelightTouch("result");
  return (
    <Callout className={cn("mt-4", arrive)} tone="success" role="status" title="Request submitted">
      <p>{checkedIn
        ? "Keep this private link to check this request's status later, including after you check out."
        : completion.tokenOnly ? "Keep this private reference. Requests made without an account need their private link to check status."
        : "It is filed under your account. Staff review it before anything is handed over. Keep this private link to check its status."}</p>
      {completion.response.public_token ? <>
        <p className="mt-2 break-all rounded-md bg-canvas px-2 py-1 font-mono text-xs text-ink">{completion.response.public_token}</p>
        {statusHref ? <Link className="mt-2 inline-block font-semibold underline underline-offset-4 pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center"
          to={`${statusHref}?token=${encodeURIComponent(completion.response.public_token)}`}>Check its status</Link> : null}
        {completion.persistence?.saved ? <p className="mt-2 text-caption">Saved on this browser. Open My requests to reveal saved links.</p> : null}
        {completion.persistence?.warning ? <p className="mt-2 text-body-ui" role="status">{completion.persistence.warning}</p> : null}
      </> : null}
      <Button className="mt-3" variant="quiet" onClick={onStart}>Start another request</Button>
    </Callout>
  );
}
