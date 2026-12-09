import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { StructuredApiError } from "../../lib/api";
import { MemberDirectory } from "./MemberDirectory";
import { MemberProfilePanel, type MemberProfile } from "./MemberProfilePanel";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async () => ({
  ...await vi.importActual<typeof import("../../lib/api")>("../../lib/api"), staffRequest,
}));

const base = "/member/makerspaces/8";
const directoryKey = ["member", "directory", 8];
const entry = { membership_id: 4, display_name: "Ada", headline: "", avatar_url: null };
const profile = {
  ...entry, bio: "Builds robots", is_visible: true, show_attended_events: false, institution: "",
  interests: [], languages: [], education: [], github_username: "", github_contributions: null, projects: [],
  activity: {},
} satisfies MemberProfile;

function show(child: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}>{child}</QueryClientProvider>);
  return client;
}

beforeEach(() => { staffRequest.mockReset(); });

it("shows a loading status for the expanded profile and can retry a failed request", async () => {
  const user = userEvent.setup();
  let rejectDetail!: (error: Error) => void;
  const pending = new Promise((_, reject) => { rejectDetail = reject; });
  staffRequest.mockImplementation((path: string) => path.endsWith("/4")
    ? pending : Promise.resolve({ members: [entry], hidden_count: 0 }));
  show(<MemberDirectory makerspaceId={8} />);
  await user.click(await screen.findByRole("button", { name: "Ada" }));
  expect(screen.getByText("Loading profile…")).toBeVisible();

  rejectDetail(new Error("Network error"));
  expect(await screen.findByText("Couldn't load this profile.")).toBeVisible();
  staffRequest.mockResolvedValue(profile);
  await user.click(screen.getByRole("button", { name: "Retry profile" }));
  expect(await screen.findByText("Builds robots")).toBeVisible();
});

it("refreshes the directory when a profile has been withdrawn", async () => {
  const user = userEvent.setup();
  staffRequest.mockResolvedValueOnce({ members: [entry], hidden_count: 0 })
    .mockRejectedValueOnce(new StructuredApiError(404, { detail: "Not found." }))
    .mockResolvedValueOnce({ members: [], hidden_count: 1 });
  show(<MemberDirectory makerspaceId={8} />);
  await user.click(await screen.findByRole("button", { name: "Ada" }));
  await user.click(await screen.findByRole("button", { name: "Refresh members" }));
  expect(await screen.findByText("Nobody has published a profile yet.")).toBeVisible();
});

it.each(["Avatar", "Project photo"])("refreshes list and detail cache after removing %s", async (label) => {
  const user = userEvent.setup();
  const imagePath = `${base}/profile/image${label === "Avatar" ? "" : "?project_id=5"}`;
  let removed = false;
  staffRequest.mockImplementation((path: string, init?: RequestInit) => {
    if (path === imagePath && init?.method === "DELETE") {
      removed = true;
      return Promise.resolve(profile);
    }
    if (path === `${base}/profile`) return Promise.resolve({
      ...profile,
      avatar_url: label === "Avatar" && !removed ? "https://example.test/avatar" : null,
      projects: label === "Avatar" ? [] : [{ id: 5, title: "Robot", description: "", links: [],
        image_url: removed ? null : "https://example.test/robot" }],
    });
    throw new Error(`Unexpected ${path}`);
  });
  const client = show(<MemberProfilePanel makerspaceId={8} />);
  client.setQueryData(directoryKey, { members: [entry], hidden_count: 0 });
  client.setQueryData([...directoryKey, 4], profile);
  await user.click(await screen.findByRole("button", { name: "Remove" }));
  await waitFor(() => expect(client.getQueryState(directoryKey)?.isInvalidated).toBe(true));
  expect(staffRequest).toHaveBeenCalledWith(imagePath, { method: "DELETE" });
  expect(client.getQueryState([...directoryKey, 4])?.isInvalidated).toBe(true);
});
