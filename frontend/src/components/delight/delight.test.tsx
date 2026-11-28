import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BorrowRequestCard } from "../../features/inventory/BorrowRequestCard";
import { PublicBorrowCompletion } from "../../features/inventory/PublicBorrowRequest";
import { ServiceStatusPanel, type useServiceStatus } from "../../features/machineService/ServiceStatusPanel";
import { PrintStatusPanel } from "../../features/printing/PublicPrintRequestPanels";
import { preferReducedMotion } from "./delightTestUtils";
import { StaggerGroup } from "./StaggerGroup";
import { delightAllowedOn } from "./useDelight";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  window.history.pushState({}, "", "/");
});

// jsdom has no AnimationEvent, so React listens for the vendor-prefixed name there; send both (browsers send one).
function animationEnded(target: Element) {
  fireEvent(target, new Event("animationend", { bubbles: true }));
  fireEvent(target, new Event("webkitAnimationEnd", { bubbles: true }));
}
const items = (count: number) => Array.from({ length: count }, (_, index) => <div key={index}>Item {index + 1}</div>);
const group = () => screen.getByTestId("group");

describe("delight placement", () => {
  it("runs on public and member pages but never on kiosk, scanner, checkout or the check-in station", () => {
    for (const path of ["/", "/m/forge", "/m/forge/member", "/m/forge/events"]) expect(delightAllowedOn(path)).toBe(true);
    for (const path of ["/checkout", "/m/forge/checkout", "/kiosk/forge", "/scanner", "/m/forge/event-check-in/abc"]) {
      expect(delightAllowedOn(path)).toBe(false);
    }
  });
});

describe("StaggerGroup (DS page-enter list stagger)", () => {
  it("staggers the first appearance, then drops the class when the eighth item's rise ends", () => {
    render(<StaggerGroup data-testid="group" className="grid">{items(10)}</StaggerGroup>);
    expect(group()).toHaveClass("grid", "sw-stagger");
    animationEnded(group().children[2]);
    expect(group()).toHaveClass("sw-stagger");
    animationEnded(group().children[7]);
    expect(group()).not.toHaveClass("sw-stagger");
    expect(group()).toHaveClass("grid");
  });

  it("drops the class after 600 ms even when no animation reports its end, so it never replays", () => {
    vi.useFakeTimers();
    render(<StaggerGroup data-testid="group">{items(3)}</StaggerGroup>);
    expect(group()).toHaveClass("sw-stagger");
    act(() => { vi.advanceTimersByTime(600); });
    expect(group()).not.toHaveClass("sw-stagger");
  });

  it("renders a list element when asked and keeps its children usable", () => {
    render(<StaggerGroup as="ul" data-testid="group"><li><button type="button">Open</button></li></StaggerGroup>);
    expect(group().tagName).toBe("UL");
    expect(screen.getByRole("button", { name: "Open" })).toBeEnabled();
  });

  it("is silent under reduced motion", () => {
    preferReducedMotion();
    render(<StaggerGroup data-testid="group">{items(3)}</StaggerGroup>);
    expect(group()).not.toHaveClass("sw-stagger");
  });

  it("is silent on a checkout path", () => {
    window.history.pushState({}, "", "/m/forge/checkout");
    render(<StaggerGroup data-testid="group">{items(3)}</StaggerGroup>);
    expect(group()).not.toHaveClass("sw-stagger");
  });
});

const completion = { response: { public_token: "tok-123", status: "pending_approval" }, tokenOnly: true };
const tracker = { submitted: true, token: "", persistence: undefined, retry: () => undefined, onSuccess: () => undefined,
  query: { data: undefined, error: null, isPending: false, isError: false, isFetching: false } } as unknown as ReturnType<typeof useServiceStatus>;

function renderResults() {
  return render(<MemoryRouter>
    <PublicBorrowCompletion completion={completion} statusHref="/m/forge/request" onStart={() => undefined} />
    <BorrowRequestCard canSubmit={false} items={[]} requestedFor="" submitPending={false} submitted totalItems={0}
      onClear={() => undefined} onRequestedForChange={() => undefined} onSubmit={() => undefined} identity="member" />
    <PrintStatusPanel submitted tokenStatusPending={false} tokenStatusError={null} />
    <ServiceStatusPanel tracker={tracker} statusPath="/m/forge/machine-service" />
  </MemoryRouter>);
}
const submittedResults = () => screen.getAllByRole("status").filter((node) => node.textContent?.includes("Request submitted"));

describe("result arrive (DS feedback sw-delight-result) on a submitted request", () => {
  it("lands every request-submitted result with the small scale-in", () => {
    renderResults();
    const results = submittedResults();
    expect(results).toHaveLength(4);
    for (const result of results) expect(result).toHaveClass("sw-delight-result");
  });

  it("is silent under reduced motion", () => {
    preferReducedMotion();
    renderResults();
    const results = submittedResults();
    expect(results).toHaveLength(4);
    for (const result of results) expect(result).not.toHaveClass("sw-delight-result");
  });
});
