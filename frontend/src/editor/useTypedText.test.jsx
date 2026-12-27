import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render } from "@testing-library/react";
import { useTypedText } from "./useTypedText";

let hook;
function Probe({ content, name, onChange = () => {} }) {
  hook = useTypedText(content, name, onChange);
  return null;
}
const show = (rerender, content, name = "a.sql") => rerender(<Probe content={content} name={name} />);

describe("the text a code editor is handed", () => {
  it("hands over text from outside as it is", () => {
    render(<Probe content="select 1" name="a.sql" />);
    expect(hook[0]).toBe("select 1");
  });

  it("leaves the editor alone while the page is behind the typing", () => {
    const onChange = vi.fn();
    const { rerender } = render(<Probe content="" name="a.sql" onChange={onChange} />);
    hook[1]("H");
    hook[1]("HA");
    hook[1]("HAV");
    show(rerender, "H");
    expect(hook[0]).toBeUndefined();
    show(rerender, "HA");
    expect(hook[0]).toBeUndefined();
    show(rerender, "HAV");
    expect(hook[0]).toBeUndefined();
    expect(onChange.mock.calls.map((c) => c[0])).toEqual(["H", "HA", "HAV"]);
  });

  it("leaves the editor alone for a letter typed while the page was being drawn", () => {
    const { rerender } = render(<Probe content="" name="a.sql" />);
    hook[1]("H");
    show(rerender, "H");
    const drawn = hook[0];
    hook[1]("HA");
    expect(drawn).toBeUndefined();
  });

  it("hands over the file's own text when changes are discarded, although it was typed on the way", () => {
    const { rerender } = render(<Probe content="a" name="a.sql" />);
    hook[1]("ab");
    hook[1]("a");
    hook[1]("ac");
    show(rerender, "ac");
    show(rerender, "a");
    expect(hook[0]).toBe("a");
  });

  it("hands over a reformatted text, and the earlier text again when that comes back", () => {
    const { rerender } = render(<Probe content="" name="a.sql" />);
    hook[1]("select  1");
    show(rerender, "select  1");
    show(rerender, "SELECT 1");
    expect(hook[0]).toBe("SELECT 1");
    show(rerender, "select  1");
    expect(hook[0]).toBe("select  1");
  });

  it("hands over another file's text although the same text was typed in the first", () => {
    const { rerender } = render(<Probe content="one" name="a.sql" />);
    hook[1]("one two");
    hook[1]("one");
    hook[1]("one three");
    show(rerender, "one", "b.sql");
    expect(hook[0]).toBe("one");
  });

  it("hands over the text again when the same file is opened after being closed", () => {
    const { rerender } = render(<Probe content="x" name="a.sql" />);
    hook[1]("xy");
    show(rerender, "xy");
    show(rerender, "", null);
    show(rerender, "xy");
    expect(hook[0]).toBe("xy");
  });

  it("gives the same answer when the page is drawn twice", () => {
    const { rerender } = render(<Probe content="one" name="a.sql" />);
    show(rerender, "two");
    const first = hook[0];
    show(rerender, "two");
    expect([first, hook[0]]).toEqual(["two", "two"]);
  });

  it("reports nothing typed as an empty text", () => {
    const onChange = vi.fn();
    render(<Probe content="x" name="a.sql" onChange={onChange} />);
    hook[1](undefined);
    expect(onChange).toHaveBeenCalledWith("");
  });
});
