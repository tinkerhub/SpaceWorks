import { useDeferredValue, useState } from "react";
import { useNavigate } from "react-router-dom";

import { SearchInput, Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui";
import { Panel, type Makerspace } from "./StaffPanels";
import { SettingsGroupContent } from "./settings/SettingsGroupContent";
import { SettingsSearchResults } from "./settings/SettingsSearchResults";
import {
  searchSettingsEntries,
  visibleSettingsEntries,
  visibleSettingsGroups,
  type SettingsEntry,
} from "./settings/settingsRegistry";
import { useSettingsContext } from "./settings/useSettingsContext";
import { useSettingsUrlState } from "./settings/useSettingsUrlState";

type Props = {
  makerspace: Makerspace;
  isSuperadmin: boolean;
  canManageMakerspace: boolean;
  /** Gates the per-machine public-listing link, as the machine drawer does. */
  canManageMachines: boolean;
  /** The sidebar's tab list; links to other settings pages appear only when it has them. */
  allowedTabs: readonly string[];
  /** Origin-locked site: console links drop the /m/<slug> prefix. */
  singleTenantLocked?: boolean;
};

/**
 * Every card, its group and its gate live in `settings/settingsRegistry`; this panel only
 * lays the registry out as group tabs and searches it. A gated-off entry is filtered once,
 * up front, so it can be neither rendered nor found.
 */
export function MakerspaceSettingsPanel({
  makerspace,
  isSuperadmin,
  canManageMakerspace,
  canManageMachines,
  allowedTabs,
  singleTenantLocked = false,
}: Props) {
  const ctx = useSettingsContext({
    makerspace, isSuperadmin, canManage: canManageMakerspace, canManageMachines, singleTenantLocked, allowedTabs,
  });
  const entries = visibleSettingsEntries(ctx);
  const groups = visibleSettingsGroups(entries);
  const { group, focused, revealRequest, selectGroup, selectSection } = useSettingsUrlState(groups, entries);
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  // Typing stays responsive while the result list catches up. Clearing is NOT deferred:
  // the tabs must be back in the same commit that asks a card to scroll into view.
  const deferredQuery = useDeferredValue(query);
  const searching = query.trim().length > 0 && deferredQuery.trim().length > 0;
  const results = searching ? searchSettingsEntries(entries, deferredQuery) : [];

  const select = (entry: SettingsEntry) => {
    setQuery("");
    if (entry.kind === "link") navigate(entry.href(ctx));
    else selectSection(entry);
  };

  return (
    <Panel title="Settings" description={`How ${makerspace.name} looks, who it notifies and what it connects to.`}>
      <div className="grid min-w-0 gap-4">
        <SearchInput
          aria-label="Search settings"
          placeholder="Search settings, e.g. smtp, domain, roles"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onClear={() => setQuery("")}
          onKeyDown={(event) => {
            if (event.key === "Enter" && results[0]) {
              event.preventDefault();
              select(results[0]);
            } else if (event.key === "Escape" && query) {
              event.preventDefault();
              setQuery("");
            }
          }}
        />
        {searching ? (
          <SettingsSearchResults query={deferredQuery} results={results} ctx={ctx} onSelectCard={select} />
        ) : (
          <Tabs value={group} onValueChange={selectGroup}>
            <TabsList aria-label="Settings sections">
              {groups.map((item) => (
                <TabsTrigger key={item.id} value={item.id}>{item.label}</TabsTrigger>
              ))}
            </TabsList>
            {groups.map((item) => (
              <TabsContent key={item.id} value={item.id} className="grid min-w-0 gap-6">
                <SettingsGroupContent
                  entries={entries.filter((entry) => entry.group === item.id)}
                  ctx={ctx}
                  focused={focused}
                  revealRequest={revealRequest}
                />
              </TabsContent>
            ))}
          </Tabs>
        )}
      </div>
    </Panel>
  );
}
