import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";

// DS motion/toast: keeps a dismissed toast mounted (inert) while its exit plays; immediate in tests and under reduced motion.
import { usePresence } from "../../../vendor/spaceworks-design-system/motion/toast/react/usePresence";

export type ToastTone = "success" | "error" | "warning" | "info";
export type ToastAction = { label: string; onClick: () => void };
/** `durationMs` defaults to 8 s for non-errors; errors stay until dismissed unless a duration is given. */
export type ToastOptions = { tone?: ToastTone; action?: ToastAction; durationMs?: number };

type ToastState = { id: number; message: string; tone: ToastTone; action?: ToastAction; durationMs: number };

type ToastContextValue = {
  showToast: (message: string, options?: ToastOptions) => void;
  dismissToast: () => void;
};

/** DS toast (UX P30): a non-error toast stays for 8 s of reading time; errors never expire on their own. */
export const TOAST_DURATION_MS = 8000;

const noop = () => undefined;
// Outside a provider (isolated component tests) toasts are a no-op rather than a crash.
const ToastContext = createContext<ToastContextValue>({ showToast: noop, dismissToast: noop });

// Tone icons in each tone's readable ink on the panel (the pastel fills would be under 3:1 there).
const icons: Record<ToastTone, ReactNode> = {
  success: <CheckCircle2 className="text-success-ink" />,
  error: <XCircle className="text-danger" />,
  warning: <AlertTriangle className="text-warn-ink" />,
  info: <Info className="text-info-ink" />,
};

/**
 * DS toast (docs/components/toast.md, P30): a floating panel with an outline edge and the overlay shadow,
 * bottom-centre on phones and bottom-left from 640px, with one optional action such as Undo and a Dismiss button.
 * A newer toast replaces the current one. Non-errors expire after 8 s; errors persist until dismissed. Expiry
 * pauses while the pointer is over the toast or focus is inside it, so a timer never removes a focused control,
 * and an explicit dismissal returns focus to where it was before it entered the toast. A toast never takes focus
 * on arrival. Errors are announced assertively (role="alert"), everything else politely (role="status"), through
 * two live regions that are always mounted.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<ToastState | null>(null);
  const counter = useRef(0);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const remaining = useRef<{ id: number; ms: number } | null>(null);
  const returnFocus = useRef<HTMLElement | null>(null);

  const dismissToast = useCallback(() => setToast(null), []);
  const showToast = useCallback((message: string, { tone = "info", action, durationMs }: ToastOptions = {}) => {
    counter.current += 1;
    const ms = durationMs ?? (tone === "error" ? Number.POSITIVE_INFINITY : TOAST_DURATION_MS);
    setToast({ id: counter.current, message, tone, action, durationMs: ms });
  }, []);

  // A replaced toast takes its hover/focus with it; the new one starts unpaused.
  useEffect(() => {
    setHovered(false);
    setFocused(false);
  }, [toast?.id]);

  // Expiry counts down only while the toast is neither hovered nor focused, resuming with the time left.
  const paused = hovered || focused;
  useEffect(() => {
    if (!toast || paused) return;
    if (remaining.current?.id !== toast.id) remaining.current = { id: toast.id, ms: toast.durationMs };
    const ms = remaining.current.ms;
    if (!Number.isFinite(ms)) return;
    const started = Date.now();
    const timer = window.setTimeout(() => setToast((current) => (current?.id === toast.id ? null : current)), ms);
    return () => {
      window.clearTimeout(timer);
      if (remaining.current?.id === toast.id) remaining.current.ms = Math.max(0, ms - (Date.now() - started));
    };
  }, [toast, paused]);

  // Explicit dismissal from inside the toast hands focus back to the control the user came from.
  const dismissFromToast = () => {
    const back = returnFocus.current;
    returnFocus.current = null;
    dismissToast();
    if (back?.isConnected) back.focus();
  };

  const value = useMemo(() => ({ showToast, dismissToast }), [showToast, dismissToast]);
  // The last toast stays on screen for its exit (DS toast: base x .75, dropping back to its arrival offset).
  const [last, setLast] = useState<ToastState | null>(toast);
  if (toast && toast !== last) setLast(toast);
  const presence = usePresence(toast !== null);
  const visible = toast ?? (presence.present ? last : null);
  const card = visible ? (
    <div
      key={visible.id}
      data-state={presence.state}
      inert={presence.closing}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocus={(event) => {
        const from = event.relatedTarget;
        if (from instanceof HTMLElement && !event.currentTarget.contains(from)) returnFocus.current = from;
        setFocused(true);
      }}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setFocused(false);
      }}
      className="sw-fx-toast pointer-events-auto flex w-full max-w-[460px] items-center gap-3 rounded-lg border border-outline bg-panel py-3 pl-4 pr-2 text-body-ui text-ink shadow-overlay"
    >
      <span aria-hidden="true" className="inline-flex shrink-0 [&_svg]:size-5">{icons[visible.tone]}</span>
      <p className={`min-w-0 flex-1 [overflow-wrap:anywhere] ${visible.tone === "error" ? "text-danger" : "text-ink"}`}>{visible.message}</p>
      {visible.action ? (
        <button
          type="button"
          onClick={() => {
            visible.action?.onClick();
            dismissFromToast();
          }}
          className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-control px-3 text-sm font-semibold text-accent-ink underline underline-offset-4 hover:bg-accent-soft active:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          {visible.action.label}
        </button>
      ) : null}
      <button
        type="button"
        onClick={dismissFromToast}
        aria-label="Dismiss"
        className="inline-flex size-11 shrink-0 items-center justify-center rounded-control border border-transparent text-ink hover:bg-hover active:bg-line focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      >
        <X aria-hidden="true" className="size-5" />
      </button>
    </div>
  ) : null;
  const assertive = visible?.tone === "error";

  return (
    <ToastContext.Provider value={value}>
      {children}
      {/* Both live regions stay mounted from the first render and only their content changes:
          a region that appears (or swaps its role) at the moment it gets text is often missed
          by screen readers. Errors go to the assertive region, everything else to the polite one.
          Phone placement keeps the toast off the controls it would otherwise cover: it sits above a
          bottom tab bar, and while a dialog is open (a bottom sheet with its primary action at the
          bottom edge) it moves to the top edge instead. */}
      <div
        data-toast-region=""
        className="pointer-events-none fixed inset-x-0 bottom-0 z-[140] flex flex-col items-center p-4 pb-[max(1rem,env(safe-area-inset-bottom))] sm:items-start sm:p-6 [body:has([data-bottom-tabs])_&]:pb-[calc(5rem+env(safe-area-inset-bottom))] max-sm:[body:has([role=dialog])_&]:bottom-auto max-sm:[body:has([role=dialog])_&]:top-0 max-sm:[body:has([role=dialog])_&]:pt-[max(1rem,env(safe-area-inset-top))]"
      >
        <div role="status" aria-live="polite" className="flex w-full max-w-[460px] justify-center sm:justify-start">
          {assertive ? null : card}
        </div>
        <div role="alert" aria-live="assertive" className="flex w-full max-w-[460px] justify-center sm:justify-start">
          {assertive ? card : null}
        </div>
      </div>
    </ToastContext.Provider>
  );
}

/** `const { showToast } = useToast(); showToast("Saved", { tone: "success", action: { label: "Undo", onClick } })`. */
export function useToast() {
  return useContext(ToastContext);
}
