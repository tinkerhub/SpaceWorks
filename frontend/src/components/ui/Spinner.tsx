import { cn } from "../../lib/cn";
import { BoxArt, LogoLoader } from "../brand/BoxLoader";

type SpinnerProps = {
  className?: string;
  /** Announced text. Ignored when `decorative`. */
  label?: string;
  /** Hide from assistive tech, e.g. inside a button that already says "Saving…". */
  decorative?: boolean;
  /** Draw the box in the surrounding text colour (DS mono variant, for buttons). */
  mono?: boolean;
};

/**
 * Inline busy state: the DS box-open spinner (motion/box-open `BoxSpinner`), 20 px by default; size it with
 * height classes. A bare `<Spinner />` announces "Loading" as a status. The DS allows no generic spinner.
 */
export function Spinner({ className, label = "Loading", decorative = false, mono = false }: SpinnerProps) {
  const box = <BoxArt mono={mono} className={cn("aspect-[136/126] h-5", className)} />;
  if (decorative) return box;
  return (
    <span role="status" aria-label={label} className="inline-flex items-center gap-3 text-muted">
      {box}
      <span className="sr-only">{label}</span>
    </span>
  );
}

/** Page and panel loading: the DS box-open loader (`LogoLoader`, 72 px), centred; the still open logo under reduced motion. */
export function Loader({ label = "Loading", className }: { label?: string; className?: string }) {
  return <LogoLoader label={label} className={cn("py-2", className)} />;
}

/** Loader centred in the viewport, for route-level loading screens. */
export function PageLoader({ label = "Loading" }: { label?: string }) {
  return (
    <div className="fixed inset-0 z-40 grid place-items-center">
      <Loader label={label} />
    </div>
  );
}
