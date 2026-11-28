import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { RequestsPagination } from "./RequestsListParts";

describe("RequestsPagination", () => {
  it.each([[1, "1 request ·"], [0, "0 requests ·"], [7, "7 requests ·"]])("counts %i in words that agree", (count, text) => {
    render(<RequestsPagination page={1} count={count} size={24} hasNext={false} onPage={vi.fn()} />);
    expect(screen.getByText((content) => content.startsWith(text))).toBeInTheDocument();
  });
});
