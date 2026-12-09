import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { Button, ErrorText, Field, Input } from "../../components/ui";
import { memberRequest } from "../../lib/api";
import { AccountCard } from "../account/AccountCard";

export function MemberEmailVerification({ emailEnabled, onVerified }: {
  emailEnabled: boolean;
  onVerified: () => Promise<unknown>;
}) {
  const [code, setCode] = useState("");
  const send = useMutation({
    mutationFn: () => memberRequest("/auth/email-verification/resend", { method: "POST" }),
  });
  const confirm = useMutation({
    mutationFn: () => memberRequest("/auth/email-verification/confirm", {
      method: "POST", body: JSON.stringify({ code }),
    }),
    onSuccess: onVerified,
  });
  return <AccountCard title="Verify your email to join" description={emailEnabled
    ? "Request a verification code for the email address on your account."
    : "Email verification is unavailable here. Contact makerspace staff about joining."}>
    {emailEnabled ? <form className="grid gap-3" onSubmit={(event) => { event.preventDefault(); confirm.mutate(); }}>
      <div><Button loading={send.isPending} disabled={confirm.isPending} onClick={() => send.mutate()}>
        {send.isSuccess ? "Resend code" : "Send verification code"}
      </Button></div>
      {send.isSuccess ? <>
        <p role="status">Check your email for the verification code.</p>
        <Field label="Verification code">
          <Input autoComplete="one-time-code" inputMode="numeric" value={code} required onChange={(event) => setCode(event.target.value)} />
        </Field>
        <div><Button type="submit" variant="primary" loading={confirm.isPending}>Verify email</Button></div>
      </> : null}
      <ErrorText message={(confirm.error ?? send.error)?.message} />
    </form> : null}
  </AccountCard>;
}
