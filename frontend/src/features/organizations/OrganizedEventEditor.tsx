import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { Button, DetailDrawer, ErrorText, Skeleton, useToast } from "../../components/ui";
import { EventFields, payloadFor, valuesFor } from "../staff/EventFormFields";
import { useEvent, useUpdateEvent, type EventPatch, type StaffEvent } from "../staff/eventsApi";
import { eventErrorText } from "../staff/eventUi";

export function OrganizedEventEditor({ eventId, onClose }: { eventId: number; onClose: () => void }) {
  const event = useEvent(eventId);
  return <DetailDrawer open title={event.data?.title ?? "Event details"} onClose={onClose}>
    {event.isPending ? <Skeleton className="h-64 w-full" /> : null}
    {event.error ? <ErrorText message={eventErrorText(event.error)} /> : null}
    {event.data ? <EditDetails key={event.data.id} event={event.data} /> : null}
  </DetailDrawer>;
}

function EditDetails({ event }: { event: StaffEvent }) {
  const [values, setValues] = useState(() => valuesFor(event));
  const [saved, setSaved] = useState(() => payloadFor(valuesFor(event)));
  const { showToast } = useToast();
  const client = useQueryClient();
  const update = useUpdateEvent(event.makerspace_id, event.id);
  const readOnly = event.status === "cancelled" || event.status === "completed";

  function save() {
    const next = payloadFor(values);
    const changed = Object.fromEntries(
      Object.entries(next).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(saved[key as keyof typeof saved])),
    ) as EventPatch;
    if (Object.keys(changed).length === 0) return;
    update.mutate(changed, {
      onSuccess: () => {
        setSaved(next);
        void client.invalidateQueries({ queryKey: ["public-events"] });
        void client.invalidateQueries({ queryKey: ["public-organization"] });
        void client.invalidateQueries({ queryKey: ["member"] });
        showToast("Event saved", { tone: "success" });
      },
    });
  }

  return <form className="grid gap-4" onSubmit={(event) => { event.preventDefault(); save(); }}>
    <EventFields values={values} setValues={setValues} disabled={readOnly} approvalLocked={event.status !== "draft"} />
    {readOnly ? <p className="text-body-ui text-ink-muted">Completed and cancelled events are read-only.</p>
      : <div><Button type="submit" loading={update.isPending}>Save changes</Button></div>}
    <ErrorText message={update.error ? eventErrorText(update.error) : null} />
  </form>;
}
