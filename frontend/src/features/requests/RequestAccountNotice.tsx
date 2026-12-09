import { Button, Callout } from "../../components/ui";
import type { useRequestAccount } from "./useRequestAccount";

export function RequestAccountNotice({ account }: { account: ReturnType<typeof useRequestAccount> }) {
  if (account.loading) return <p role="status">Checking account access…</p>;
  if (account.outsideClaim) return <Callout role="alert" title="This sign-in is for another makerspace" />;
  if (account.verificationRequired && !account.error) {
    return <Callout tone="warning" role="status" title="Verify your email">Confirm your account email to continue.</Callout>;
  }
  if (account.blocked) return <Callout tone="warning" role="alert" title="Account access unavailable"
    action={account.error ? <Button onClick={() => void account.retry()}>Check again</Button> : undefined}>
    {account.error?.message || "This account cannot access requests."}
  </Callout>;
  if (account.restricted) return <Callout tone="warning" role="status" title="Your access is restricted">
    You can return tools you have. New requests and checkouts are paused.
  </Callout>;
  return null;
}
