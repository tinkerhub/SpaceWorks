import { cn } from "../../lib/cn";

/**
 * Still placeholder block while content loads (DS skeleton-loader: no shimmer sweep, a still block under reduced
 * motion too). Decorative: give it the final content's geometry (height/width classes) so nothing shifts when the
 * content arrives, and announce the loading once elsewhere (one `role="status"` and `aria-busy` on the region).
 */
export function Skeleton({ className = "" }: { className?: string }) {
  return <div data-skeleton="" className={cn("sw-skeleton rounded-md", className)} aria-hidden="true" />;
}

/** Placeholder table rows in the final row geometry; hidden from assistive technology as a whole. */
export function SkeletonRows({ rows = 5, cols }: { rows?: number; cols: number }) {
  return (
    <>
      {Array.from({ length: rows }, (_, rowIndex) => (
        <tr key={rowIndex} aria-hidden="true" className="h-12">
          {Array.from({ length: cols }, (_, colIndex) => (
            <td key={colIndex} className="px-4 py-3">
              <Skeleton className="h-4 w-full" />
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}
