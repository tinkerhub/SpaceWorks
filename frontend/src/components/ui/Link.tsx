import { forwardRef, type AnchorHTMLAttributes } from "react";
import { Link as RouterLink } from "react-router-dom";
import { ArrowUpRight } from "lucide-react";

import { cn } from "../../lib/cn";

/**
 * DS link (docs/components/link.md): accent-ink text, underlined, the 2px focus ring with its offset, long
 * labels and URLs wrapping. `inline` sits in prose and may use the inline target-size exception; `standalone`
 * (a Back link, a link on its own line or in navigation) keeps the 44px house target.
 */
export function linkClasses({ standalone = false, className }: { standalone?: boolean; className?: string } = {}) {
  return cn(
    "rounded-sm text-accent-ink underline underline-offset-4 [overflow-wrap:anywhere] hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
    standalone && "inline-flex min-h-11 items-center gap-1.5 [&_svg]:size-4 [&_svg]:shrink-0",
    className,
  );
}

type TextLinkProps = AnchorHTMLAttributes<HTMLAnchorElement> & {
  href: string;
  /** Own line / navigation use: a 44px target. */
  standalone?: boolean;
  /** Announced after the label when the link opens a new tab. */
  newTabLabel?: string;
};

/**
 * A text link that names its destination. Like the DS RouteLink, an app path (one leading slash, same tab) uses
 * client-side routing; anything else (another site, a hash, a new tab, a download) is an ordinary anchor. A
 * new-tab link shows the external arrow and says so to assistive technology. There is no disabled link: an
 * unavailable destination is plain text with its reason.
 */
export const TextLink = forwardRef<HTMLAnchorElement, TextLinkProps>(function TextLink(
  { href, standalone = false, newTabLabel = "(opens in a new tab)", className, children, target, rel, ...props },
  ref,
) {
  const classes = linkClasses({ standalone, className });
  const newTab = target === "_blank";
  if (/^\/(?!\/)/.test(href) && !newTab && !props.download) {
    return (
      <RouterLink ref={ref} to={href} className={classes} {...props}>
        {children}
      </RouterLink>
    );
  }
  return (
    <a ref={ref} href={href} target={target} rel={newTab ? (rel ?? "noopener noreferrer") : rel} className={classes} {...props}>
      {children}
      {newTab ? (
        <>
          <ArrowUpRight aria-hidden="true" className="ml-0.5 inline size-4 align-[-2px]" />{" "}
          <span className="sr-only">{newTabLabel}</span>
        </>
      ) : null}
    </a>
  );
});
