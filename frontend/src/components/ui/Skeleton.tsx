import { cn } from "../../lib/cn";

/** Still placeholder block while content loads (DS motion/skeleton: no shimmer sweep). Decorative. */
export function Skeleton({ className = "" }: { className?: string }) {
  return <div data-skeleton="" className={cn("sw-skeleton rounded-md", className)} aria-hidden="true" />;
}

export function SkeletonRows({ rows = 5, cols }: { rows?: number; cols: number }) {
  return (
    <>
      {Array.from({ length: rows }, (_, rowIndex) => (
        <tr key={rowIndex}>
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
