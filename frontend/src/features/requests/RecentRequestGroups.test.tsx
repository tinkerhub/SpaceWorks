import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { hardware } from "../../test/requestHistoryHarness";
import { RecentRequestGroups } from "./RecentRequestGroups";

describe("recent hardware request groups", () => {
  it("renders the supplied groups and rows in order with totals for truncated groups and private links", () => {
    const issued = ["new / one", "middle", "older"].map((token) => hardware(token, "issued"));
    render(<MemoryRouter><RecentRequestGroups basePath="/m/a" groups={[
      { status: "issued", count: 5, results: issued },
      { status: "returned", count: 1, results: [hardware("done", "returned")] },
    ]} /></MemoryRouter>);

    expect(screen.getAllByRole("heading").map((heading) => heading.textContent)).toEqual(["Issued", "Returned"]);
    const group = within(screen.getByRole("heading", { name: "Issued" }).closest("section")!);
    expect(group.getByText("Showing 3 of 5")).toBeVisible();
    expect(group.getAllByRole("link", { name: "Open private status link" }).map((link) => link.getAttribute("href")))
      .toEqual(["/m/a/request?token=new%20%2F%20one", "/m/a/request?token=middle", "/m/a/request?token=older"]);
    const returned = within(screen.getByRole("heading", { name: "Returned" }).closest("section")!);
    expect(returned.getByText("Tool done")).toBeVisible();
    expect(returned.queryByText(/Showing/)).not.toBeInTheDocument();
  });

  it("renders token-free rows with dates and quantities, without a total or private link", () => {
    const { status, created_at, items } = hardware("public summary", "partially_returned");
    render(<RecentRequestGroups basePath="/m/a" groups={[{ status, results: [{ status, created_at, items }] }]} />);

    expect(screen.getByRole("heading", { name: "Partially returned" })).toBeVisible();
    expect(screen.getByText("Tool public summary")).toBeVisible();
    expect(screen.getByText(/^Submitted /)).toBeVisible();
    expect(screen.getByText("Handed out").nextElementSibling).toHaveTextContent("4");
    expect(screen.queryByText(/Showing/)).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});
