import { Link, useLocation } from "react-router-dom";
import { Card } from "../../components/ui";
import { getSessionGeneration } from "../../lib/api";
import { usePublicSession } from "../inventory/usePublicSession";
import { HeldHardwareRequests } from "./HeldHardwareRequests";
import { OwnRequests } from "./OwnRequests";
import { RequestAccountNotice } from "./RequestAccountNotice";
import { SavedRequests } from "./SavedRequests";
import { useRequestAccount } from "./useRequestAccount";

type Props = {
  slug: string; hardwareOn: boolean; machineOn: boolean; memberAccountsOn: boolean;
  basePath: string; memberAreaHref?: string;
};
export function MyRequestsPanel(props: Props) {
  const session = usePublicSession(props.slug, props.memberAccountsOn && (props.hardwareOn || props.machineOn));
  const account = useRequestAccount(session.authenticated);
  const location = useLocation();
  const generation = getSessionGeneration();
  // A new route visit, tenant or installed/cleared session destroys the private subtree.
  const boundary = JSON.stringify([props.slug, generation, session.authenticated, location.key]);
  if (account.loading || account.blocked || account.restricted) {
    return <div key={boundary} className="space-y-6">
      <RequestAccountNotice account={account} />
      {account.restricted && !account.blocked && !account.passwordRequired && props.hardwareOn ?
        <HeldHardwareRequests slug={props.slug} generation={generation} /> : null}
      {account.restricted && !account.blocked && props.memberAreaHref ?
        <Link to={props.memberAreaHref} className="text-body-ui font-semibold underline">Open member area to return a tool</Link> : null}
    </div>;
  }
  return <div key={boundary} className="space-y-8">
    {session.authenticated ? account.claim || account.passwordRequired ? <Card>
      <p className="text-body-ui text-ink-secondary">{account.claim
        ? "Account request history requires a personal sign-in."
        : "Change your password in the member area to view account request history."}</p>
    </Card> : <OwnRequests {...props} generation={generation} />
      : props.memberAccountsOn ? <Card>
        <p className="text-body-ui text-ink-secondary">{!session.settled ? "Checking account sign-in…" : "Sign in to view requests filed under your account."}</p>
        {session.settled && props.memberAreaHref ? <Link to={props.memberAreaHref}
          className="mt-3 inline-block text-body-ui font-semibold text-ink underline underline-offset-4">Open member area to sign in</Link> : null}
      </Card> : null}
    <SavedRequests {...props} generation={generation} />
  </div>;
}
