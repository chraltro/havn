import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import SortableTable from "../SortableTable";

const rows = Array.from({ length: 11 }, (_, i) => [`City ${i}`, i]);
const size = (name, value) => vi.spyOn(HTMLElement.prototype, name, "get").mockImplementation(value);

/** Eleven rows of 20 pixels under a header, and a total, in a box of `high`. */
function inABox(high) {
  size("offsetHeight", function () {
    return this.tagName === "TR" || this.tagName === "TFOOT" ? 20 : high;
  });
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(high);
  vi.spyOn(Element.prototype, "scrollHeight", "get").mockReturnValue(13 * 20);
}

afterEach(() => vi.restoreAllMocks());

describe("rows below what a dashboard table shows", () => {
  it("says how many there are, scrolls on, and goes away at the end", () => {
    inABox(220);
    const { container } = render(<SortableTable countBelow showSummary columns={["city", "revenue"]} rows={rows} />);
    const sign = screen.getByRole("button", { name: /2 more rows/ });
    const box = container.querySelector("table").parentElement;
    box.scrollBy = vi.fn();
    fireEvent.click(sign);
    expect(box.scrollBy).toHaveBeenCalled();
    box.scrollTop = 40;
    fireEvent.scroll(box);
    expect(screen.queryByRole("button", { name: /more row/ })).toBeNull();
  });

  it("says nothing when every row fits, or where nobody asked", () => {
    inABox(260);
    const { unmount } = render(<SortableTable countBelow columns={["city", "revenue"]} rows={rows} />);
    expect(screen.queryByRole("button", { name: /more row/ })).toBeNull();
    unmount();
    vi.restoreAllMocks();
    inABox(100);
    render(<SortableTable columns={["city", "revenue"]} rows={rows} />);
    expect(screen.queryByRole("button", { name: /more row/ })).toBeNull();
  });
});
