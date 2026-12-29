import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import DataTable from "../parts/DataTable";
import { show } from "./helpers";

afterEach(() => vi.restoreAllMocks());

/** Three columns of 100 px in a place that is 250 px wide. */
function place() {
  let scrolled = 0;
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    if (this.tagName !== "TH") return { left: 0, right: 250 } as DOMRect;
    const i = [...this.parentElement!.children].indexOf(this);
    return { left: i * 100 - scrolled, right: i * 100 + 100 - scrolled } as DOMRect;
  });
  return (to: number) => {
    scrolled = to;
    act(() => void fireEvent.scroll(screen.getByRole("region")));
  };
}

const table = {
  columns: [{ name: "month", type: "VARCHAR" }, { name: "sales", type: "DOUBLE" }, { name: "margin", type: "DOUBLE" }],
  rows: [["Oktober", 1553616, 34.47]],
  row_count: 1,
  truncated: false,
};

it("shows a number whole or not at all, and says that there are more columns", () => {
  const scroll = place();
  show(<DataTable table={table as never} label="Tall" />);
  const cell = (text: string) => screen.getByText((_, el) => el?.tagName === "TD" && el.textContent!.replace(/\s/g, " ") === text).closest("td")!;
  expect(cell("34,47").hasAttribute("data-cut")).toBe(true);
  expect(cell("1 553 616").hasAttribute("data-cut")).toBe(false);
  expect(screen.getByText("Tabellen har 3 kolonner. Dra den sidelengs for å se alle.")).toBeTruthy();
  scroll(50);
  expect(cell("34,47").hasAttribute("data-cut")).toBe(false);
  scroll(150);
  expect(cell("1 553 616").hasAttribute("data-cut")).toBe(true);
});
