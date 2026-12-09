import { useRef, useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";

import { KIOSK_TARGETS, KioskHeader } from "../../components/chrome/KioskHeader";
import { PublicContainer, PublicShell } from "../../components/chrome/PublicShell";
import { Button, Card, ConfirmDialog, ErrorText, Field, Input, PageHeader, useToast } from "../../components/ui";
import { StructuredApiError } from "../../lib/api";
import { useMakerspacePublic } from "../inventory/useMakerspacePublic";
import {
  downloadStationRoster,
  endStationSession,
  startStationSession,
  syncStationRoster,
} from "../staff/eventCheckInOfflineApi";
import { wipeOfflineState } from "../staff/eventCheckInOfflineStore";
import { OfflineCheckInOperator } from "../staff/OfflineCheckInOperator";

export function EventCheckInStationPage() {
  const { stationToken = "" } = useParams();
  return <EventCheckInStation key={stationToken} stationToken={stationToken} />;
}

function EventCheckInStation({ stationToken }: { stationToken: string }) {
  const space = useMakerspacePublic();
  const { showToast } = useToast();
  const scope = `station:${stationToken}`;
  const [pin, setPin] = useState("");
  const [active, setActive] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmExit, setConfirmExit] = useState(false);
  const [exiting, setExiting] = useState(false);
  const [needsRevocation, setNeedsRevocation] = useState(false);
  const session = useRef({ expiresAt: null as number | null });

  async function submit(event: FormEvent) {
    event.preventDefault(); setPending(true); setError(null);
    try { await startStationSession(stationToken, pin); session.current = { expiresAt: null }; setPin(""); setActive(true); showToast("Station unlocked", { tone: "success" }); }
    catch { setError("The station credential is invalid or outside its event window."); showToast("Station stayed locked", { tone: "error" }); }
    finally { setPending(false); }
  }

  async function downloadRoster() {
    const current = session.current;
    const roster = await downloadStationRoster(stationToken);
    const remaining = Date.parse(roster.sync_deadline) - Date.parse(roster.server_time);
    // The station cookie expires at the sync deadline. Use server time to avoid kiosk clock skew.
    if (current.expiresAt === null && remaining >= 0) current.expiresAt = performance.now() + remaining;
    return roster;
  }

  async function revokeSession() {
    try {
      await endStationSession(stationToken);
    } catch (error) {
      // 1.0.0 refuses an expired cookie with the same 403 it uses for other refusals.
      const expiresAt = session.current.expiresAt;
      const expired = expiresAt !== null && performance.now() > expiresAt;
      if (!expired || !(error instanceof StructuredApiError) || error.status !== 403 || error.detail !== "Invalid station request.") {
        setNeedsRevocation(true);
        return;
      }
    }
    setNeedsRevocation(false);
    showToast("Attendee data wiped and station locked", { tone: "success" });
  }

  async function exit() {
    setExiting(true);
    try {
      await wipeOfflineState(scope);
      setConfirmExit(false);
      setActive(false);
      setPin("");
      setNeedsRevocation(true);
      await revokeSession();
    } catch {
      showToast("Couldn't wipe this station. Try again.", { tone: "error" });
    } finally {
      setExiting(false);
    }
  }

  async function retryRevocation() {
    setExiting(true);
    await revokeSession();
    setExiting(false);
  }

  return (
    // A door station screen: DS kiosk motion (motion/kiosk-display) zeroes the distances so every layer only fades.
    <div className="sw-kiosk contents">
    {/* DS L10: a kiosk header with no site navigation, and 56px targets in the station's work area. */}
    <PublicShell header={<KioskHeader name={space.header.name} logoUrl={space.header.logoUrl} context="Door station" page="Event check-in" />}>
      <PublicContainer width={active ? "lg" : "sm"} className={KIOSK_TARGETS}>
        <PageHeader
          kicker="Door station"
          title="Event check-in station"
          description={active ? "Scan or search guests to check them in. Changes sync when the station is online." : "Enter the eight-digit PIN provided by the event organiser."}
          actions={active ? <Button variant="danger" onClick={() => setConfirmExit(true)}>Wipe data and lock station…</Button> : undefined}
        />
        {needsRevocation ? <Card className="mt-8 space-y-3">
          <p role="status">Attendee data was wiped from this device.</p>
          {exiting ? null : <ErrorText message="The station session could not be revoked. Retry when the station is online." />}
          <Button loading={exiting} onClick={() => { void retryRevocation(); }}>Retry station lock</Button>
        </Card> : !active ? (
          <Card className="mt-8">
            <form className="grid gap-4" onSubmit={submit}>
              <Field label="Station PIN" helperText="Eight digits, from the organiser's check-in desk.">
                <Input
                  id="event-station-pin"
                  className="font-mono text-xl tracking-[0.3em]"
                  inputMode="numeric"
                  autoComplete="off"
                  pattern="[0-9]{8}"
                  maxLength={8}
                  required
                  value={pin}
                  onChange={(event) => setPin(event.target.value.replace(/\D/g, ""))}
                />
              </Field>
              <Button variant="primary" type="submit" disabled={pin.length !== 8} loading={pending} loadingLabel="Unlocking…">
                Unlock station
              </Button>
              {error ? <ErrorText message={error} /> : null}
            </form>
          </Card>
        ) : (
          <section className="mt-8" aria-label="Check-in">
            <OfflineCheckInOperator scope={scope} autoDownload download={downloadRoster} synchronize={(roster, operations) => syncStationRoster(stationToken, roster, operations)} />
          </section>
        )}
        <ConfirmDialog
          open={confirmExit}
          title="Wipe this station?"
          message="The guest list and any check-ins saved on this device are deleted, and the station locks. Check-ins that already synced stay on the server."
          confirmLabel="Wipe and lock"
          tone="danger"
          pending={exiting}
          onConfirm={() => { void exit(); }}
          onCancel={() => setConfirmExit(false)}
        />
      </PublicContainer>
    </PublicShell>
    </div>
  );
}
