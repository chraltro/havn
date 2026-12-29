import { describe, it, expect } from "vitest";
import { isCode, totalOf } from "./table/totals";

describe("isCode", () => {
  it("matches columns ending in _id", () => {
    expect(isCode("account_id")).toBe(true);
    expect(isCode("customer_id")).toBe(true);
    expect(isCode("branch_id")).toBe(true);
  });

  it("matches a column literally named 'id'", () => {
    expect(isCode("id")).toBe(true);
    expect(isCode("ID")).toBe(true);
  });

  it("matches number-shaped identifier suffixes", () => {
    expect(isCode("invoice_no")).toBe(true);
    expect(isCode("order_nr")).toBe(true);
    expect(isCode("phone_number")).toBe(true);
    expect(isCode("product_code")).toBe(true);
    expect(isCode("postal_code")).toBe(true);
    expect(isCode("zip")).toBe(true);
    expect(isCode("zipcode")).toBe(true);
    expect(isCode("kundenr")).toBe(true);
    expect(isCode("Kontonummer")).toBe(true);
  });

  it("does not match value/quantity columns that happen to contain id-like substrings", () => {
    // "paid", "valid", "width" all contain "id" but not as a token boundary.
    expect(isCode("paid")).toBe(false);
    expect(isCode("valid")).toBe(false);
    expect(isCode("width")).toBe(false);
    // "amount", "balance", "rate", "price" — the things we want to KEEP
    // formatted with thousand separators.
    expect(isCode("amount")).toBe(false);
    expect(isCode("balance")).toBe(false);
    expect(isCode("running_balance_nok")).toBe(false);
    expect(isCode("rate")).toBe(false);
    expect(isCode("vat_amount")).toBe(false);
    expect(isCode("number_of_orders")).toBe(false);
    expect(isCode("price")).toBe(false);
    expect(isCode("count")).toBe(false);
  });

  it("handles empty/null", () => {
    expect(isCode("")).toBe(false);
    expect(isCode(null)).toBe(false);
    expect(isCode(undefined)).toBe(false);
  });
});

// Layout cannot be measured in jsdom, so these pin the STRUCTURE that makes a
// sticky header work in a real browser: exactly one scroll container around
// the table, bounded so it can scroll vertically itself, with the sticky
// element inside it. The original bug was an overflow-x:auto wrapper (which
// forces overflow-y:auto) that never scrolled, so the header stuck to nothing.
import { render, screen, fireEvent } from "@testing-library/react";
import SortableTable from "./SortableTable";

function scrollContainersAround(el) {
  const found = [];
  for (let p = el.parentElement; p; p = p.parentElement) {
    const s = p.style || {};
    if (/(auto|scroll)/.test(s.overflow || "") || /(auto|scroll)/.test(s.overflowX || "")
      || /(auto|scroll)/.test(s.overflowY || "")) found.push(p);
  }
  return found;
}

describe("SortableTable sticky header structure", () => {
  const columns = ["id", "name"];
  const few = Array.from({ length: 20 }, (_, i) => [i, `n${i}`]);
  const many = Array.from({ length: 500 }, (_, i) => [i, `n${i}`]);

  it("regular body: sticky thead inside a single bounded scroller", () => {
    // An explicit cap: jsdom cannot parse the min() default, browsers can.
    const { container } = render(<SortableTable columns={columns} rows={few} maxHeight={400} />);
    const thead = container.querySelector("thead");
    expect(thead.style.position).toBe("sticky");
    expect(thead.style.top).toBe("0px");
    const scrollers = scrollContainersAround(thead);
    expect(scrollers).toHaveLength(1);
    expect(scrollers[0].style.overflow).toBe("auto");
    expect(scrollers[0].style.maxHeight).toBe("400px");
    // Cells do not stick vertically on their own (the thead does).
    container.querySelectorAll("thead th").forEach((th) => {
      expect(th.style.top).toBe("");
    });
  });

  it("virtual body: the header TABLE is sticky, inside one bounded scroller", () => {
    const { container } = render(<SortableTable columns={columns} rows={many} />);
    const headerTable = container.querySelector("thead").closest("table");
    expect(headerTable.style.position).toBe("sticky");
    expect(headerTable.style.top).toBe("0px");
    const scrollers = scrollContainersAround(headerTable);
    expect(scrollers).toHaveLength(1);
    // No viewport-height guess: a 100vh-based cap overflows any pane that is
    // shorter than the window and brings back the outer scrollbar.
    expect(scrollers[0].style.maxHeight).not.toMatch(/100vh/);
  });

  it("fill mode: the scroller flexes into a bounded parent instead of capping", () => {
    const { container } = render(<SortableTable fill columns={columns} rows={few} />);
    const scroller = scrollContainersAround(container.querySelector("thead"))[0];
    expect(scroller.style.maxHeight).toBe("");
    expect(scroller.style.minHeight).toBe("0px");
    expect(scroller.style.flex).toMatch(/^1 1 0/);
  });
});

describe("SortableTable keyboard and clipboard", () => {
  const cols = ["name", "n"];
  const rows = [["b", 2], ["a", 1], ["c", 3]];

  function firstColumnValues() {
    return [...document.querySelectorAll("tbody tr")].map((tr) => tr.querySelectorAll("td")[0].textContent);
  }

  it("sorts from the keyboard", () => {
    render(<SortableTable columns={cols} rows={rows} />);
    const header = screen.getByRole("columnheader", { name: /name/ });
    expect(header).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(header, { key: "Enter" });
    expect(firstColumnValues()).toEqual(["a", "b", "c"]);
    expect(header).toHaveAttribute("aria-sort", "ascending");
  });

  it("opens the pin menu from the keyboard and closes it with Escape", () => {
    render(<SortableTable columns={cols} rows={rows} />);
    const header = screen.getByRole("columnheader", { name: /name/ });
    header.focus();
    fireEvent.contextMenu(header);
    const item = screen.getByRole("menuitem", { name: "Pin left" });
    expect(document.activeElement).toBe(item);
    fireEvent.keyDown(document.activeElement, { key: "Escape" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(document.activeElement).toBe(header);
  });

  it("does not throw on a cell click where the clipboard API is missing", () => {
    // Plain http on a LAN address is not a secure context: no navigator.clipboard.
    const original = Object.getOwnPropertyDescriptor(navigator, "clipboard");
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
    try {
      render(<SortableTable columns={cols} rows={rows} />);
      expect(() => fireEvent.click(screen.getByText("b"))).not.toThrow();
    } finally {
      if (original) Object.defineProperty(navigator, "clipboard", original);
      else delete navigator.clipboard;
    }
  });
});

describe("conditional formatting", () => {
  it("shows the colours that were picked, as they are", () => {
    render(
      <SortableTable
        columns={["region", "sales"]}
        rows={[["north", 10], ["south", 900], ["east", 50], ["west", -5]]}
        conditionalRules={[
          { column: "sales", op: ">", value: 100, bgColor: "#e4572e" },
          { column: "sales", op: ">", value: 40, bgColor: "#1e293b" },
          { column: "sales", op: "<", value: 0, bgColor: null, color: "#e4572e" },
        ]}
      />,
    );
    const hit = screen.getByText("900").closest("td");
    expect(hit).toHaveStyle({ backgroundColor: "#e4572e", color: "#000000" });
    expect(screen.getByText("50").closest("td")).toHaveStyle({ backgroundColor: "#1e293b", color: "#ffffff" });
    const own = screen.getByText("-5").closest("td");
    expect(own).toHaveStyle({ color: "#e4572e" });
    expect(own.style.backgroundColor).not.toContain("228");
    expect(screen.getByText("10").closest("td").style.fontWeight).toBe("");
  });
});

describe("the format of a column", () => {
  it("is the same in its cells and its total, and the heading says what the numbers are in", () => {
    render(
      <SortableTable
        columns={["day", "sales", "share"]}
        rows={[["2026-03-05", 1033412, 0.25], ["2026-04-01", 2000400, 0.5]]}
        columnFormats={{ day: { date: "DD.MM.YYYY" }, sales: { units: "thousands", decimals: 1 }, share: { format: "0.0%" } }}
        showSummary
      />,
    );
    for (const text of ["05.03.2026", "1,033.4", "2,000.4", "3,033.8", "25.0%", "sales (in thousands)"]) expect(screen.getByText(text)).toBeInTheDocument();
  });
});

describe("totals", () => {
  it("adds up amounts and leaves out what does not add up", () => {
    expect(totalOf("amount", [0.1, "0.2", null])).toBe(0.3);
    expect(totalOf("year", [2025, 2026])).toBeNull();
    expect(totalOf("sales_last_year", [120000, 90000])).toBe(210000);
    expect(totalOf("margin_pct", [10, 20])).toBeNull();
    expect(totalOf("tom", [null])).toBeNull();
  });

  it("says so when the rows are only the first of more, and follows a filter", () => {
    const rows = Array.from({ length: 300 }, (_, i) => [`k${i}`, 1]);
    render(<SortableTable columns={["name", "n"]} rows={rows} showSummary truncated />);
    expect(screen.getByText("Total of the first 300 rows")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Filters"));
    fireEvent.change(screen.getByLabelText("Filter name"), { target: { value: "k29" } });
    expect(document.querySelector("tfoot").textContent).toBe("Total11");
  });
});
