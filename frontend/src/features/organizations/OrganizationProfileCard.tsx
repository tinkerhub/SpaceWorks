import { useEffect, useState } from "react";

import { Button, Card, CardHeader, ErrorText, Field, Input, SwitchRow, Textarea, useToast } from "../../components/ui";
import type { OrganizationDetail } from "../../generated/api";
import { errorText } from "../staff/panels/shared";
import { useUpdateOrganizationProfile } from "./organizationConsoleApi";

type Draft = { name: string; description: string; website: string; public_profile_enabled: boolean };

function draftFrom(detail: OrganizationDetail): Draft {
  return {
    name: detail.name,
    description: detail.description,
    website: detail.website,
    public_profile_enabled: detail.public_profile_enabled,
  };
}

/**
 * The organization's public profile, editable by a holder of
 * `manage_organization_profile`. Read-only for everyone else in the organization: the
 * server refuses the PATCH without that governance action, so offering a form would only
 * produce a 403.
 */
export function OrganizationProfileCard({ detail }: { detail: OrganizationDetail }) {
  const { showToast } = useToast();
  const canEdit = detail.governance_actions.includes("manage_organization_profile");
  const [draft, setDraft] = useState<Draft>(() => draftFrom(detail));
  // A refetch after save (or another admin's edit) replaces the draft with what is stored.
  useEffect(() => setDraft(draftFrom(detail)), [detail]);
  const save = useUpdateOrganizationProfile(detail.id);
  const dirty = JSON.stringify(draft) !== JSON.stringify(draftFrom(detail));

  return (
    <Card as="section">
      <CardHeader
        title="Profile"
        description={canEdit ? "How this organization appears on its public page and on the events it organizes." : "Only organization admins with profile access can edit this."}
      />
      <form
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (!canEdit || !dirty || !draft.name.trim()) return;
          save.mutate(
            { ...draft, name: draft.name.trim(), website: draft.website.trim() },
            { onSuccess: () => showToast("Profile saved", { tone: "success" }), onError: () => showToast("Profile not saved", { tone: "error" }) },
          );
        }}
      >
        <Field label="Name">
          <Input value={draft.name} disabled={!canEdit} onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
        </Field>
        <Field label="Description">
          <Textarea rows={4} value={draft.description} disabled={!canEdit} onChange={(event) => setDraft({ ...draft, description: event.target.value })} />
        </Field>
        <Field label="Website">
          <Input type="url" inputMode="url" value={draft.website} disabled={!canEdit} onChange={(event) => setDraft({ ...draft, website: event.target.value })} />
        </Field>
        <SwitchRow
          label="Public profile"
          description="Show this organization's page and the public events it organizes."
          checked={draft.public_profile_enabled}
          disabled={!canEdit}
          onCheckedChange={(checked) => setDraft({ ...draft, public_profile_enabled: checked })}
        />
        <ErrorText message={save.error ? errorText(save.error, "The profile was not saved.") : undefined} />
        {canEdit ? (
          <div>
            <Button type="submit" variant="primary" disabled={!dirty || !draft.name.trim()} loading={save.isPending} loadingLabel="Saving…">Save profile</Button>
          </div>
        ) : null}
      </form>
    </Card>
  );
}
