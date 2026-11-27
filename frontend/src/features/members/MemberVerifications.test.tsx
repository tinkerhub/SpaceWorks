import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ToastProvider } from "../../components/ui";

const { memberRequest } = vi.hoisted(() => ({ memberRequest: vi.fn() }));
vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, memberRequest };
});

import { MemberVerifications } from "./MemberVerifications";

function renderSection() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ToastProvider><MemberVerifications makerspaceId={3} /></ToastProvider>
    </QueryClientProvider>,
  );
}

describe("Verify members (delegated verifier)", () => {
  let pending: { membership_id: number; username: string; display_name: string; activated_at: string | null }[];

  beforeEach(() => {
    pending = [{ membership_id: 11, username: "grace", display_name: "Grace Hopper", activated_at: null }];
    memberRequest.mockReset();
    memberRequest.mockImplementation((path: string, init?: RequestInit) => {
      if (path === "/member/makerspaces/3/verifications") {
        return Promise.resolve({ count: pending.length, next: null, previous: null, results: pending });
      }
      if (path === "/member/makerspaces/3/verifications/11/verify" && init?.method === "POST") {
        pending = [];
        return Promise.resolve({ membership_id: 11, verified_at: "2026-11-27T10:00:00Z" });
      }
      throw new Error(`Unexpected member request ${path}`);
    });
  });

  it("lists unverified members and refreshes the list after verifying one", async () => {
    renderSection();
    expect(await screen.findByText("Grace Hopper")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Verify" }));

    await waitFor(() => expect(memberRequest).toHaveBeenCalledWith("/member/makerspaces/3/verifications/11/verify", { method: "POST" }));
    expect(await screen.findByText("Everyone is verified")).toBeInTheDocument();
  });
});
