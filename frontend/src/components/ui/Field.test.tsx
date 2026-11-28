import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Button } from "./Button";
import { Field } from "./Field";
import { Input, PasswordInput, SearchInput } from "./inputs";

describe("Field", () => {
  it("labels the control and links helper text through aria-describedby", () => {
    render(
      <Field label="Email" helperText="We send receipts here.">
        <Input type="email" />
      </Field>,
    );

    const input = screen.getByLabelText("Email");
    const describedBy = input.getAttribute("aria-describedby");
    expect(describedBy).toBeTruthy();
    expect(document.getElementById(describedBy!)).toHaveTextContent("We send receipts here.");
    expect(input).not.toHaveAttribute("aria-invalid");
  });

  it("marks the control invalid and describes it with the error instead of the helper", () => {
    render(
      <Field label="Name" helperText="As on your ID." error="Enter your name.">
        <input />
      </Field>,
    );

    const input = screen.getByLabelText("Name");
    expect(input).toHaveAttribute("aria-invalid", "true");
    const message = document.getElementById(input.getAttribute("aria-describedby")!);
    expect(message).toHaveTextContent("Enter your name.");
    expect(screen.queryByText("As on your ID.")).toBeNull();
  });

  it("keeps an existing aria-describedby and the control's own id", () => {
    render(
      <>
        <p id="extra">Extra context</p>
        <Field label="Code" hint="Six digits.">
          <input id="code-input" aria-describedby="extra" />
        </Field>
      </>,
    );

    const input = screen.getByLabelText("Code");
    expect(input.id).toBe("code-input");
    expect(input.getAttribute("aria-describedby")?.split(" ")).toEqual(["extra", "code-input-description"]);
  });

  it("still labels composite content by wrapping it in the label", () => {
    render(
      <Field label="Quantity" hint="Whole units.">
        <div>
          <input type="number" />
        </div>
      </Field>,
    );

    expect(screen.getByRole("spinbutton", { name: /Quantity/ })).toBeInTheDocument();
  });
});

describe("PasswordInput", () => {
  it("toggles between hidden and visible text and says which state it is in", () => {
    render(
      <Field label="Password">
        <PasswordInput defaultValue="hunter2" />
      </Field>,
    );

    const input = screen.getByLabelText("Password");
    expect(input).toHaveAttribute("type", "password");

    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(input).toHaveAttribute("type", "text");
    expect(screen.getByRole("button", { name: "Hide password" })).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(input).toHaveAttribute("type", "password");
  });
});

describe("SearchInput", () => {
  it("shows a clear button only while there is a value", () => {
    const onClear = vi.fn();
    const { rerender } = render(<SearchInput aria-label="Search" value="" onChange={() => undefined} onClear={onClear} />);
    expect(screen.queryByRole("button", { name: "Clear search" })).toBeNull();

    rerender(<SearchInput aria-label="Search" value="drill" onChange={() => undefined} onClear={onClear} />);
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(onClear).toHaveBeenCalledTimes(1);
  });
});

describe("SearchInput Escape (DS SearchField)", () => {
  it("clears a non-empty query on Escape, keeps focus and stops the key there", () => {
    const onClear = vi.fn();
    const outer = vi.fn();
    render(
      <div onKeyDown={outer}>
        <SearchInput aria-label="Search" value="drill" onChange={() => undefined} onClear={onClear} />
      </div>,
    );
    const input = screen.getByRole("searchbox", { name: "Search" });
    input.focus();
    fireEvent.keyDown(input, { key: "Escape" });
    expect(onClear).toHaveBeenCalledTimes(1);
    expect(outer).not.toHaveBeenCalled();
    expect(input).toHaveFocus();
    // The clear button is pointer-only; keyboard users clear with Escape.
    expect(screen.getByRole("button", { name: "Clear search" })).toHaveAttribute("tabindex", "-1");
  });

  it("lets Escape through when empty, read-only or opted out", () => {
    const onClear = vi.fn();
    const outer = vi.fn();
    const { rerender } = render(
      <div onKeyDown={outer}>
        <SearchInput aria-label="Search" value="" onChange={() => undefined} onClear={onClear} />
      </div>,
    );
    fireEvent.keyDown(screen.getByRole("searchbox"), { key: "Escape" });
    rerender(
      <div onKeyDown={outer}>
        <SearchInput aria-label="Search" value="drill" readOnly onClear={onClear} />
      </div>,
    );
    expect(screen.queryByRole("button", { name: "Clear search" })).toBeNull();
    fireEvent.keyDown(screen.getByRole("searchbox"), { key: "Escape" });
    rerender(
      <div onKeyDown={outer}>
        <SearchInput aria-label="Search" value="drill" onChange={() => undefined} onClear={onClear} clearOnEscape={false} />
      </div>,
    );
    fireEvent.keyDown(screen.getByRole("searchbox"), { key: "Escape" });
    expect(onClear).not.toHaveBeenCalled();
    expect(outer).toHaveBeenCalledTimes(3);
  });
});

describe("Button", () => {
  it("disables itself and reports busy while loading, keeping its name", () => {
    const onClick = vi.fn();
    render(<Button variant="primary" loading onClick={onClick}>Save</Button>);

    const button = screen.getByRole("button", { name: "Save" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    fireEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("follows the DS button geometry: 44px minimum both ways, 12px inline padding, 16px icons", () => {
    render(<Button startIcon={<svg data-testid="icon" />}>Save changes</Button>);
    const button = screen.getByRole("button", { name: "Save changes" });
    expect(button).toHaveClass("min-h-11", "min-w-11", "px-3", "py-2", "rounded-control");
    expect(screen.getByTestId("icon").parentElement).toHaveClass("[&>svg]:size-4");
  });

  it("keeps an aria-disabled button focusable with the explicit opaque disabled look", () => {
    render(<Button variant="primary" aria-disabled="true">Save changes</Button>);
    const button = screen.getByRole("button", { name: "Save changes" });
    expect(button).not.toBeDisabled();
    expect(button).toHaveClass("aria-disabled:bg-surface", "aria-disabled:text-muted", "aria-disabled:border-line");
  });

  it("defaults to type=button so it never submits a form by accident", () => {
    render(<Button>Cancel</Button>);
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveAttribute("type", "button");
  });
});
