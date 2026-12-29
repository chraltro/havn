import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { copyPlain, plainNumber } from "../copiedNumbers";

/** What a copy of `node` puts on the clipboard; empty when the browser's own copy is left alone. */
function copied(node: Node): Record<string, string> {
  const range = document.createRange();
  range.selectNodeContents(node);
  const chosen = document.getSelection()!;
  chosen.removeAllRanges();
  chosen.addRange(range);
  const got: Record<string, string> = {};
  const event = new Event("copy", { cancelable: true }) as ClipboardEvent;
  Object.assign(event, { clipboardData: { setData: (kind: string, text: string) => (got[kind] = text) } });
  copyPlain(event);
  expect(event.defaultPrevented).toBe(Object.keys(got).length > 0);
  return got;
}

describe("numbers copied to a spreadsheet", () => {
  it("have an ordinary minus and no spaces in them", () => {
    expect(["−68\u00a0698,16", "1\u202f234", "−20,3\u00a0%", "−68,698.16"].map(plainNumber)).toEqual(["-68698,16", "1234", "-20,3\u00a0%", "-68,698.16"]);
    for (const same of ["Drill 18 V", "2026-10-31", "a − b", "−", "31. okt. 2026"]) expect(plainNumber(same)).toBe(same);
  });

  it("are so in the table that is copied, and its words are as they were", () => {
    const { container } = render(
      <div>
        <table>
          <tbody>
            <tr>
              <td>Resultat − uten renter</td>
              <td>−68&nbsp;698,16</td>
            </tr>
          </tbody>
        </table>
        <p>−5 grader</p>
      </div>,
    );
    const html = copied(container.querySelector("tbody")!)["text/html"];
    expect(html).toContain("<td>-68698,16</td>");
    expect(html).toMatch(/^<table>.*Resultat − uten renter/);
    expect(copied(container.querySelectorAll("td")[1])).toEqual({ "text/plain": "-68698,16" });
    expect(copied(container.querySelector("p")!)).toEqual({});
  });
});
