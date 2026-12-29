import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { count, counted, useCellSum } from "./cellSum";

const rows: [string, number, number, number][] = [["A", 1000.1, 10, 2024], ["B", 2000.2, 20, 2025], ["C", -500, 30, 2026]];

function Table({ onPress = () => {} }: { onPress?: () => void }) {
  useCellSum();
  return (
    <table>
      <tbody onClick={onPress}>
        {rows.map((r) => (
          <tr key={r[0]}>
            <td>{r[0]}</td>
            <td {...counted("sales", true, r[1], false)}>{r[1]}</td>
            <td {...counted("margin_pct", true, r[2], false)}>{r[2]}</td>
            <td {...counted("year", true, r[3], true)}>{r[3]}</td>
          </tr>
        ))}
      </tbody>
      <tfoot><tr><td>Sum</td><td>2500.3</td><td /><td /></tr></tfoot>
    </table>
  );
}

const cell = (text: string) => screen.getByText(text).closest("td")!;
function drag(from: Element, to: Element, pointerType = "mouse") {
  const event = (name: string, over: object) => Object.assign(new MouseEvent(name, { bubbles: true, cancelable: true, button: 0, ...over }), { pointerType });
  fireEvent(from, event("pointerdown", { buttons: 1 }));
  fireEvent(to, event("pointermove", { buttons: 1 }));
}

afterEach(() => {
  cleanup();
  document.documentElement.lang = "";
});

describe("dragging over the numbers of a table", () => {
  it("says the sum, the average and how many, in the language of the page", () => {
    document.documentElement.lang = "en";
    render(<Table />);
    drag(cell("1000.1"), cell("-500"));
    expect(screen.getByRole("status")).toHaveTextContent("Sum 2,500.3 Average 833.43 Count 3".replace(/ (Average|Count)/g, "$1"));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("status")).toBeNull();
    expect(document.querySelector("[data-chosen]")).toBeNull();
  });

  it("does not add up shares, and does not count years or names", () => {
    document.documentElement.lang = "nb";
    render(<Table />);
    drag(cell("10"), cell("30"));
    expect(screen.getByRole("status")).toHaveTextContent("Snitt 20Antall 3");
    drag(cell("2024"), cell("2026"));
    expect(screen.queryByRole("status")?.textContent ?? "").toBe("");
  });

  it("is written in thousands where the numbers are", () => {
    const cells = [1000, 2500].map((v) => {
      const td = document.createElement("td");
      Object.entries(counted("sales", true, v, false, 1000)).forEach(([k, x]) => td.setAttribute(k, x!));
      return td;
    });
    expect(count(cells)).toEqual({ count: 2, sum: 3500, average: 1750, size: 1000 });
    cells[0].removeAttribute("data-size");
    expect(count(cells)!.size).toBe(1);
  });

  it("is no press on the row, and a press is still a press", () => {
    const press = vi.fn();
    render(<Table onPress={press} />);
    drag(cell("1000.1"), cell("2000.2"));
    fireEvent.click(cell("B"));
    expect(press).not.toHaveBeenCalled();
    fireEvent.click(cell("B"));
    expect(press).toHaveBeenCalledTimes(1);
  });

  it("leaves a finger to scroll, and copies what was dragged over", () => {
    render(<Table />);
    drag(cell("1000.1"), cell("2000.2"), "touch");
    expect(document.querySelector("[data-chosen]")).toBeNull();
    drag(cell("A"), cell("2000.2"));
    const setData = vi.fn();
    const copied = Object.assign(new Event("copy", { bubbles: true, cancelable: true }), { clipboardData: { setData } });
    fireEvent(document, copied);
    expect(setData).toHaveBeenCalledWith("text/plain", "A\t1000.1\nB\t2000.2");
  });
});
