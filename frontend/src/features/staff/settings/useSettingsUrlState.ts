import { useState } from "react";
import { useSearchParams } from "react-router-dom";

import type { SettingsEntry, SettingsGroupId } from "./settingsTypes";

export const sectionAnchorId = (id: string) => `settings-${id}`;

/** Scrolls a card into view and moves focus to its heading, so keyboard and screen-reader
 *  users land where sighted users are looking. */
export function revealSection(id: string) {
  const anchor = document.getElementById(sectionAnchorId(id));
  if (!anchor) return;
  const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  // jsdom has no scrollIntoView; real browsers all do.
  anchor.scrollIntoView?.({ block: "start", behavior: reduce ? "auto" : "smooth" });
  const heading = anchor.querySelector<HTMLElement>("h2, h3") ?? anchor;
  if (!heading.hasAttribute("tabindex")) heading.setAttribute("tabindex", "-1");
  heading.focus({ preventScroll: true });
}

/**
 * The active group and focused card live in the query string (`?group=…&section=…`), so
 * a group or a single card is deep-linkable and back/forward moves between them. A query
 * string rather than a settings subpath: `TABS_WITH_SUBPATHS` deliberately admits only
 * the machines tab, and every other tab normalises trailing segments away.
 */
export function useSettingsUrlState(groups: { id: SettingsGroupId }[], entries: SettingsEntry[]) {
  const [params, setParams] = useSearchParams();
  // Bumped on every explicit selection so picking the same card twice still scrolls to it.
  const [revealRequest, setRevealRequest] = useState(0);
  const sectionParam = params.get("section");
  const section = entries.find((entry) => entry.kind === "card" && entry.id === sectionParam);
  const groupParam = params.get("group");
  // An unknown or hidden group falls back to the linked card's group, then the first tab.
  const group = groups.find((item) => item.id === groupParam)?.id ?? section?.group ?? groups[0]?.id ?? "";
  // The reveal itself runs in SettingsGroupContent, not here: a newly selected tab's
  // content mounts a render AFTER the URL commits (Radix Presence), so an effect here would
  // look for the card before it exists.
  const focused = section && section.group === group ? section.id : null;

  const write = (nextGroup: string, nextSection?: string) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.set("group", nextGroup);
      if (nextSection) next.set("section", nextSection);
      else next.delete("section");
      return next;
    });

  return {
    group,
    focused,
    revealRequest,
    selectGroup: (nextGroup: string) => write(nextGroup),
    selectSection: (entry: SettingsEntry) => {
      write(entry.group, entry.id);
      setRevealRequest((count) => count + 1);
    },
  };
}
