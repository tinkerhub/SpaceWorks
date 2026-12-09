import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { CustomFormBuilder } from "./CustomFormBuilder";
import { CustomFormFields } from "./CustomFormFields";
import type { CustomFormQuestion } from "./customFormTypes";

const answered: CustomFormQuestion = {
  id: "answered",
  label: "Would you return?",
  type: "yes_no",
  options: [],
  required: true,
};

describe("feedback form controls", () => {
  it("locks answered question content and excludes unsupported date questions", () => {
    render(<CustomFormBuilder
      value={[answered]}
      onChange={vi.fn()}
      allowedTypes={["short_text", "yes_no", "number"]}
      lockedQuestionIds={["answered"]}
      legend="Feedback questions"
    />);

    expect(screen.getByDisplayValue("Would you return?")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Remove" })).toBeDisabled();
    expect(screen.queryByRole("option", { name: "Date" })).toBeNull();
  });

  it("starts unanswered and records an explicit No for a required question", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<CustomFormFields
      schema={[answered]}
      answers={{}}
      onChange={onChange}
    />);

    const no = screen.getByRole("radio", { name: "No" });
    expect(no).not.toBeChecked();
    expect(screen.getByRole("radio", { name: "Yes" })).not.toBeChecked();
    await user.click(no);
    expect(onChange).toHaveBeenCalledWith({ answered: false });
  });
});
