import { useRef } from "react";

export function newSubmissionKey(): string {
  if (globalThis.crypto.randomUUID) return globalThis.crypto.randomUUID();
  // getRandomValues is also available on HTTP self-hosted installations.
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

/** Reuse an intent's key when its submitted fields are unchanged. */
export function useSubmissionKey() {
  const previous = useRef<{ fingerprint: string; key: string } | null>(null);
  return {
    forPayload: (scope: unknown, body: unknown) => {
      const fingerprint = JSON.stringify([scope, body]);
      if (previous.current?.fingerprint !== fingerprint) previous.current = { fingerprint, key: newSubmissionKey() };
      return previous.current.key;
    },
    clear: () => { previous.current = null; },
  };
}
