import { useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { useDialogLayer } from "./dialogLayer";
import { Input } from "./inputs";
// Bundle the wasm binary with our own build (Vite emits it under /assets) instead
// of letting zxing-wasm fetch it from the jsdelivr CDN - the strict app CSP only
// allows connect-src 'self', so the CDN fetch would be blocked and detection would
// silently fail on browsers without a native BarcodeDetector (e.g. desktop Windows).
import zxingWasmUrl from "zxing-wasm/reader/zxing_reader.wasm?url";

type QrScannerProps = {
  onScan: (payload: string) => void;
  onClose: () => void;
};

let zxingReaderPromise: Promise<typeof import("zxing-wasm/reader")> | null = null;
const loadZxingReader = () => {
  zxingReaderPromise ??= import("zxing-wasm/reader").then((mod) => {
    mod.setZXingModuleOverrides({ locateFile: () => zxingWasmUrl });
    return mod;
  });
  return zxingReaderPromise;
};

const SECURE_CONTEXT_ERROR =
  "Camera needs a secure connection (https:// or localhost). Open this site over HTTPS or on the same machine to scan.";

// Same wording as CameraCapture, so both camera surfaces fail the same way.
function cameraErrorMessage(error: unknown) {
  if (error instanceof Error && error.message === SECURE_CONTEXT_ERROR) return error.message;
  if (error instanceof DOMException) {
    if (error.name === "NotAllowedError") {
      return "Camera permission was denied. Allow camera access in your browser and try again.";
    }
    if (error.name === "NotFoundError") return "No camera was found on this device.";
  }
  return "The camera couldn't start. Close this window and try again.";
}

/** The fallback when a label will not scan or there is no camera: the code printed under the QR. */
function TypedCodeForm({ onSubmit }: { onSubmit: (code: string) => void }) {
  const inputId = useId();
  const [code, setCode] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (code.trim()) onSubmit(code.trim());
  };
  return (
    <form className="grid gap-1.5" onSubmit={submit}>
      <label htmlFor={inputId} className="text-label text-ink">Type the code</label>
      <div className="flex gap-2">
        <Input id={inputId} className="min-w-0 flex-1" value={code} autoComplete="off" spellCheck={false} onChange={(event) => setCode(event.target.value)} />
        <button className="desk-button shrink-0" type="submit" disabled={!code.trim()}>
          Use code
        </button>
      </div>
    </form>
  );
}

export default function QrScanner({ onScan, onClose }: QrScannerProps) {
  const titleId = useId();
  const { active, layerRef, panelRef, portal } = useDialogLayer<HTMLDivElement>(true, () => close());
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const intervalRef = useRef<number | null>(null);
  const detectorRef = useRef<any>(null);
  const nativeFailedRef = useRef(false);
  const onScanRef = useRef(onScan);
  const lastScanRef = useRef({ value: "", at: 0 });
  const isDetectingRef = useRef(false);
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  const closeButtonRef = useRef<HTMLButtonElement | null>(null);
  const focusedErrorRef = useRef("");

  const stopScanner = () => {
    if (intervalRef.current !== null) {
      window.clearInterval(intervalRef.current);
      intervalRef.current = null;
    }
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
  };

  const emitScan = (value: string) => {
    const payload = value.trim();
    const now = Date.now();
    if (!payload) return;
    if (lastScanRef.current.value === payload && now - lastScanRef.current.at < 1500) return;
    lastScanRef.current = { value: payload, at: now };
    onScanRef.current(payload);
  };

  useEffect(() => {
    onScanRef.current = onScan;
  }, [onScan]);
  useLayoutEffect(() => {
    const closeButton = closeButtonRef.current;
    if (!active || !error || focusedErrorRef.current === error || !closeButton) return;
    // Move focus when the fallback becomes active, once per error so later dialogs
    // can restore focus to the typed-code field.
    closeButton.focus();
    focusedErrorRef.current = error;
  }, [active, error]);
  useEffect(() => {
    let cancelled = false;

    const detect = async () => {
      const video = videoRef.current;
      if (!video || isDetectingRef.current || video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) return;
      isDetectingRef.current = true;
      try {
        if ("BarcodeDetector" in window && !nativeFailedRef.current) {
          try {
            const Detector = (window as any).BarcodeDetector;
            detectorRef.current ??= new Detector({ formats: ["qr_code"] });
            const results = await detectorRef.current.detect(video);
            emitScan(results[0]?.rawValue ?? "");
          } catch {
            // Native BarcodeDetector exists but can't construct/read qr_code on this
            // browser - stop retrying it and fall through to the zxing-wasm reader.
            nativeFailedRef.current = true;
            detectorRef.current = null;
          }
        } else {
          const { readBarcodesFromImageData } = await loadZxingReader();
          const width = video.videoWidth;
          const height = video.videoHeight;
          if (!width || !height) return;
          const canvas = document.createElement("canvas");
          canvas.width = width;
          canvas.height = height;
          const context = canvas.getContext("2d");
          if (!context) return;
          context.drawImage(video, 0, 0, width, height);
          const imageData = context.getImageData(0, 0, width, height);
          const results = await readBarcodesFromImageData(imageData, { formats: ["QRCode"] });
          emitScan(results[0]?.text ?? "");
        }
      } catch (err) {
        if (cancelled) return;
        setError(cameraErrorMessage(err));
        stopScanner();
      } finally {
        isDetectingRef.current = false;
      }
    };

    const getStream = async () => {
      // Secure-context guard: navigator.mediaDevices is undefined over plain HTTP
      // (anything other than localhost / HTTPS), which would otherwise throw an
      // opaque "Cannot read properties of undefined" instead of a clear message.
      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error(SECURE_CONTEXT_ERROR);
      }
      try {
        return await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
      } catch (err) {
        // Desktops with only a front webcam can reject the "environment" preference
        // on some setups - retry with any available camera before giving up.
        if (err instanceof DOMException && (err.name === "OverconstrainedError" || err.name === "NotFoundError")) {
          return await navigator.mediaDevices.getUserMedia({ video: true });
        }
        throw err;
      }
    };

    const start = async () => {
      try {
        const stream = await getStream();
        if (cancelled) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }
        streamRef.current = stream;
        const video = videoRef.current;
        if (video) {
          video.srcObject = stream;
          // play() can reject (autoplay/AbortError) without meaning the camera failed;
          // the stream is already live, so swallow that rejection.
          try {
            await video.play();
          } catch {
            /* ignore - frames still arrive via the detect() interval */
          }
        }
        setReady(true);
        intervalRef.current = window.setInterval(detect, 400);
      } catch (err) {
        if (cancelled) return;
        setError(cameraErrorMessage(err));
      }
    };

    start();
    return () => {
      cancelled = true;
      stopScanner();
    };
  }, []);

  const close = () => {
    stopScanner();
    onClose();
  };

  return portal(
    <div ref={layerRef} inert={!active} className="dialog-overlay fixed inset-0 z-[100] flex items-center justify-center bg-overlay" onMouseDown={(event) => { if (active && event.target === event.currentTarget) close(); }}>
      <div ref={panelRef} role="dialog" aria-modal={active ? "true" : undefined} aria-labelledby={titleId} tabIndex={-1} className="dialog-panel flex w-full max-w-lg flex-col gap-3 overflow-y-auto rounded-lg border border-line bg-canvas p-5 shadow-overlay focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus">
        <h2 id={titleId} className="sr-only">QR scanner</h2>
        {error ? (
          <div className="grid gap-3">
            <p role="alert" className="text-sm text-danger">{error}</p>
            <TypedCodeForm key="typed-code" onSubmit={(code) => onScanRef.current(code)} />
            <button ref={closeButtonRef} className="desk-button w-full" type="button" onClick={close}>
              Close
            </button>
          </div>
        ) : (
          <div className="grid gap-3">
            <div className="relative">
              <video
                ref={videoRef}
                className="aspect-video max-h-[60dvh] w-full rounded-md bg-black object-cover"
                autoPlay
                muted
                playsInline
              />
              {!ready ? (
                <p className="absolute inset-0 grid place-items-center text-sm text-white">Starting camera…</p>
              ) : null}
            </div>
            <p className="text-center text-sm text-muted">Point the camera at a QR code</p>
            <TypedCodeForm key="typed-code" onSubmit={(code) => onScanRef.current(code)} />
            <button className="desk-button-primary w-full" type="button" onClick={close}>
              Done
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
