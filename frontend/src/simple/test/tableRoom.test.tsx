import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import TableScroll from "../parts/TableScroll";
import { show } from "./helpers";

/** A table on a tile 300 px wide, with columns as wide as they are told to be. */
function table(widths: number[], main?: number) {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    const cells = [...(this.parentElement?.children ?? [])] as HTMLElement[];
    const wide = (el: HTMLElement) => Math.max(parseFloat(el.style.minWidth) || 0, Number(el.dataset.w ?? 0));
    if (!this.dataset.w) return { left: 0, right: 300, width: 300, top: 0, bottom: 0, height: 0 } as DOMRect;
    const left = cells.slice(0, cells.indexOf(this)).reduce((sum, el) => sum + wide(el), 0);
    return { left, right: left + wide(this), width: wide(this), top: 0, bottom: 0, height: 0 } as DOMRect;
  });
  show(
    <TableScroll label="Kostnader" columns={widths.length} small>
      <table>
        <thead>
          <tr>
            {widths.map((w, i) => (
              <th key={i} data-w={w} className={i ? "sv-num" : undefined} data-main={i === main ? "" : undefined}>
                {`K${i}`}
              </th>
            ))}
          </tr>
        </thead>
      </table>
    </TableScroll>,
  );
  return screen.getAllByRole("columnheader").map((h) => parseFloat(h.style.minWidth) || 0);
}

describe("a table wider than its tile", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lets the columns that fit fill the width", async () => {
    const shared = table([100, 80, 90, 90]);
    await waitFor(() => expect(shared.slice(0, 3).reduce((a, b) => a + b, 0)).toBeCloseTo(300));
    expect(shared[3]).toBe(0);
  });

  it("makes the names narrower when the number they belong to is just out of sight", () => {
    expect(table([250, 90, 90], 1)).toEqual([210, 90, 90]);
  });

  it("leaves a table alone that fits", () => {
    expect(table([100, 80])).toEqual([0, 0]);
  });
});
