import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { EventSeriesDrawer } from "./EventSeriesDrawer";
import { EventsPanel } from "./EventsPanel";
import { eventDateTime } from "./eventUi";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../lib/api")>()),
  staffRequest,
}));
vi.mock("./CollaborationInbox", () => ({ CollaborationInbox: () => null }));
vi.mock("./EventSeriesCollaborationInbox", () => ({ EventSeriesCollaborationInbox: () => null }));
vi.mock("./EventCreateDialog", () => ({ EventCreateDialog: () => null }));
vi.mock("./ImageUploader", () => ({ ImageUploader: () => null }));
vi.mock("./EventDrawer", () => ({
  EventDrawer: ({ eventId }: { eventId: number }) => <p>Selected event {eventId}</p>,
}));

const first = { id: 9, title: "Open studio", status: "published", future_occurrence_count: 51 };
const second = {
  ...first, id: 10, title: "Woodworking",
  description: "", location: "", capacity: 0, payment_amount: "0.00",
  registration_requires_approval: false, is_public: true,
  recurrence_timezone: "UTC", dtstart_local_date: "2030-01-01", dtstart_local_time: "10:00:00",
  recurrence_rule: "FREQ=WEEKLY;INTERVAL=1", duration_minutes: 60, updated_at: "u1",
};
const date = { id: 51, starts_at: "2030-01-01T10:00:00Z", status: "published" };
const laterDate = { ...date, id: 52, starts_at: "2030-01-08T10:00:00Z" };
const needsNext = { count: 51, next: "page 2", previous: null };
const lastPage = { count: 51, next: null, previous: "page 1" };

function servePages() {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (path: string) => {
    switch (path) {
      case "/admin/makerspaces/3/event-series/":
        return { ...needsNext, results: [first] };
      case "/admin/makerspaces/3/event-series/?page=2":
        return { ...lastPage, results: [second] };
      case "/admin/event-series/10/":
        return second;
      case "/admin/event-series/11/":
        return { ...second, id: 11, title: "Finishing" };
      case "/admin/event-series/10/occurrences/":
      case "/admin/event-series/11/occurrences/":
        return { ...needsNext, results: [date] };
      case "/admin/event-series/10/occurrences/?page=2":
        return { ...lastPage, results: [laterDate] };
      case "/admin/event-series/10/collaborators/":
        return [{ id: 7, makerspace_name: "Partner Lab", makerspace_slug: "partner", status: "accepted" }];
      case "/admin/event-series/11/collaborators/":
        return [];
      case "/admin/event-series-collaborations/7/remove/":
        return undefined;
      default:
        return { count: 0, next: null, previous: null, results: [] };
    }
  });
}

it("opens a series on page two and selects a later occurrence", async () => {
  servePages();
  const user = userEvent.setup();
  render(<QueryClientProvider client={new QueryClient()}><EventsPanel makerspaceId={3} /></QueryClientProvider>);
  await user.click(await screen.findByRole("tab", { name: "Series" }));
  const seriesPages = await screen.findByRole("navigation", { name: "Series pages" });
  await user.click(within(seriesPages).getByRole("button", { name: "Next" }));
  await user.click(await screen.findByRole("button", { name: "Woodworking" }));
  const datePages = await screen.findByRole("navigation", { name: "Date pages" });
  await user.click(within(datePages).getByRole("button", { name: "Next" }));
  await user.click((await screen.findByText(eventDateTime(laterDate.starts_at))).closest("button")!);
  expect(await screen.findByText("Selected event 52")).toBeVisible();
});

it("removes a partner through the actual series drawer", async () => {
  servePages();
  const user = userEvent.setup();
  render(<QueryClientProvider client={new QueryClient()}>
    <EventSeriesDrawer seriesId={10} makerspaceId={3} onClose={vi.fn()} onSelectOccurrence={vi.fn()} />
  </QueryClientProvider>);
  await user.click(await screen.findByRole("button", { name: "Remove…" }));
  const confirm = within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove partner" });
  expect(confirm.closest("[inert]")).toBeNull();
  await user.click(confirm);
  await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
    "/admin/event-series-collaborations/7/remove/", { method: "POST" },
  ));
});

it("returns to page one when the open series changes", async () => {
  servePages();
  const user = userEvent.setup();
  const client = new QueryClient();
  const onClose = vi.fn();
  const onSelect = vi.fn();
  const drawer = (seriesId: number) => <QueryClientProvider client={client}>
    <EventSeriesDrawer seriesId={seriesId} makerspaceId={3} onClose={onClose} onSelectOccurrence={onSelect} />
  </QueryClientProvider>;
  const { rerender } = render(drawer(10));
  const pages = await screen.findByRole("navigation", { name: "Date pages" });
  await user.click(within(pages).getByRole("button", { name: "Next" }));
  await screen.findByText(eventDateTime(laterDate.starts_at));
  rerender(drawer(11));
  await screen.findByRole("dialog", { name: "Finishing" });
  expect(await screen.findByText(eventDateTime(date.starts_at))).toBeVisible();
  expect(staffRequest).not.toHaveBeenCalledWith("/admin/event-series/11/occurrences/?page=2");
});
