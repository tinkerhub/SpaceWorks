import { retryAfterSeconds, StructuredApiError } from "../../lib/apiErrors";

const CONCURRENCY = 6;
const FALLBACK_RETRY_SECONDS = 60;

/** One queue per reveal. Query cancellation also removes an individual forgotten link. */
export function createSavedStatusQueue(retryAt: { current: number }, onPause: (paused: boolean) => void) {
  const controller = new AbortController();
  const pending = new Set<() => void>();
  let active = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function drain() {
    if (controller.signal.aborted || timer !== undefined) return;
    const wait = retryAt.current - Date.now();
    onPause(wait > 0);
    if (wait > 0) {
      timer = setTimeout(() => {
        timer = undefined;
        drain();
      }, Math.min(wait, 2_147_483_647));
      return;
    }
    for (const start of pending) {
      if (active >= CONCURRENCY) break;
      pending.delete(start);
      start();
    }
  }

  function enqueue<T>(querySignal: AbortSignal, load: (signal: AbortSignal) => Promise<T>): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      if (controller.signal.aborted || querySignal.aborted) {
        reject(new DOMException("Saved status request cancelled.", "AbortError"));
        return;
      }
      const request = new AbortController();

      function cleanup() {
        controller.signal.removeEventListener("abort", abort);
        querySignal.removeEventListener("abort", abort);
      }

      function abort() {
        request.abort();
        if (pending.delete(start)) {
          cleanup();
          reject(request.signal.reason);
        }
      }

      async function start() {
        active += 1;
        try {
          resolve(await load(request.signal));
        } catch (error) {
          if (!request.signal.aborted && error instanceof StructuredApiError && error.status === 429) {
            const delay = retryAfterSeconds(error) ?? FALLBACK_RETRY_SECONDS;
            retryAt.current = Math.max(retryAt.current, Date.now() + delay * 1000);
          }
          reject(error);
        } finally {
          cleanup();
          active -= 1;
          drain();
        }
      }

      controller.signal.addEventListener("abort", abort, { once: true });
      querySignal.addEventListener("abort", abort, { once: true });
      pending.add(start);
      drain();
    });
  }

  drain();
  return {
    enqueue,
    signal: controller.signal,
    abort() {
      controller.abort();
      clearTimeout(timer);
    },
  };
}
