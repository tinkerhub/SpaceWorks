import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { invalidateEventViews } from "./eventInvalidation";

/** Seeds one cached query per key and reports which of them were invalidated. */
async function invalidatedKeys(keys: unknown[][], eventId?: number) {
  const client = new QueryClient();
  for (const key of keys) client.setQueryData(key, { seeded: true });
  await invalidateEventViews(client, 7, eventId);
  return keys
    .filter((key) => client.getQueryState(key)?.isInvalidated)
    .map((key) => JSON.stringify(key));
}

describe("invalidateEventViews", () => {
  it("refreshes every view an event registration change is visible in", async () => {
    const touched = await invalidatedKeys([
      ["event", 5],
      ["event", 5, "registrations", 1],
      ["event", 5, "eligible-members"],
      ["event", 5, "feedback-survey"],
      ["events", 7, "list", 1],
      ["events", "organized", "list", 1, 50],
      ["event-series", 9, "occurrences"],
      ["event-series", 7],
      ["payments", 7, "list"],
      ["dashboard", 7],
      ["public-events", "host"],
      ["public-event-feedback", "host", "token"],
      ["public-organization", "organiser", "events", 2],
      ["member", "partner", "activity"],
      ["member", "partner", "partner-events"],
      ["member", "partner", "event-feedback", 8],
      ["member", "partner", "payments"],
      ["member", "directory", 9, 4],
      ["member", "profile-page", 9],
      ["member", "archived-payments"],
      ["member", "partner", "presence"],
    ], 5);

    expect(touched).toEqual([
      JSON.stringify(["event", 5]),
      JSON.stringify(["event", 5, "registrations", 1]),
      JSON.stringify(["event", 5, "eligible-members"]),
      JSON.stringify(["event", 5, "feedback-survey"]),
      JSON.stringify(["events", 7, "list", 1]),
      JSON.stringify(["events", "organized", "list", 1, 50]),
      JSON.stringify(["event-series", 9, "occurrences"]),
      JSON.stringify(["event-series", 7]),
      JSON.stringify(["payments", 7, "list"]),
      JSON.stringify(["dashboard", 7]),
      JSON.stringify(["public-events", "host"]),
      JSON.stringify(["public-event-feedback", "host", "token"]),
      JSON.stringify(["public-organization", "organiser", "events", 2]),
      JSON.stringify(["member", "partner", "activity"]),
      JSON.stringify(["member", "partner", "partner-events"]),
      JSON.stringify(["member", "partner", "event-feedback", 8]),
      JSON.stringify(["member", "partner", "payments"]),
      JSON.stringify(["member", "directory", 9, 4]),
      JSON.stringify(["member", "profile-page", 9]),
      JSON.stringify(["member", "archived-payments"]),
    ]);
  });

  it("leaves other events and other makerspaces alone when given one event", async () => {
    const touched = await invalidatedKeys([["event", 6], ["payments", 8], ["dashboard", 8]], 5);
    expect(touched).toEqual([]);
  });

  it("refreshes every cached event when a series action can touch many of them", async () => {
    const touched = await invalidatedKeys([["event", 5], ["event", 6, "registrations", 1]]);
    expect(touched).toHaveLength(2);
  });
});
