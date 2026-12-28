import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, test, vi } from "vitest";
import Sentence from "./Sentence";

function Form({ sent, off = false }: { sent: () => void; off?: boolean }) {
  const [text, setText] = useState("");
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        sent();
      }}
    >
      <Sentence aria-label="ask" value={text} onChange={setText} />
      <button disabled={off}>Send</button>
    </form>
  );
}

describe("a field for a sentence", () => {
  test("Enter sends it and adds no line", () => {
    const sent = vi.fn();
    render(<Form sent={sent} />);
    const field = screen.getByLabelText("ask");
    fireEvent.change(field, { target: { value: "Why did it fall?" } });
    expect(fireEvent.keyDown(field, { key: "Enter" })).toBe(false);
    expect(sent).toHaveBeenCalledTimes(1);
    expect(field).toHaveValue("Why did it fall?");
  });
  test("Enter sends nothing while the button is off, or while a letter is being composed", () => {
    const sent = vi.fn();
    const { rerender } = render(<Form sent={sent} off />);
    fireEvent.keyDown(screen.getByLabelText("ask"), { key: "Enter" });
    rerender(<Form sent={sent} />);
    fireEvent.keyDown(screen.getByLabelText("ask"), { key: "Enter", isComposing: true });
    expect(sent).not.toHaveBeenCalled();
  });
  test("a text of several lines is pasted as one", () => {
    render(<Form sent={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("ask"), { target: { value: "Revenue\n  per month\r\nin May" } });
    expect(screen.getByLabelText("ask")).toHaveValue("Revenue per month in May");
  });
});
