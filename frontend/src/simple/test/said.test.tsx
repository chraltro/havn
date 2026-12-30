import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { slotsOf } from "../../charts/style";
import { cell, difference, follows } from "../format";
import Shown from "../parts/Shown";
import DataTable from "../parts/DataTable";
import Heading from "../parts/Heading";
import { saysPeriod } from "../parts/ReportBody";
import { askedFirst } from "../parts/ResultView";
import { budgetText, headlineSentence, movedAt, movedText } from "../summary";
import type { Headline, Table } from "../types";
import { show } from "./helpers";

const plain = (s: string | null) => (s ?? "").replace(/[\u00a0\u202f]/g, " ");
const months: Table = {
  columns: [
    { name: "month", type: "DATE", label: "Måned" },
    { name: "country", type: "VARCHAR", label: "Land" },
    { name: "amount", type: "DOUBLE", label: "Beløp", adds: true },
  ],
  rows: [["2026-11-01", "Norge", 3], ["2026-10-01", "Norge", 2], ["2026-09-01", "Norge", 1], ["2026-08-01", "Norge", 4]],
  row_count: 4,
  truncated: false,
};
const head = (over: Partial<Headline>) =>
  ({ value: 120, unit: "kr", metric: "amount", grain: "month", period: "2026-10-01", previous: 100, previous_period: "2026-09-01", periods: [["2025-10-01", 80]], ...over }) as unknown as Headline;

describe("what is said about a number", () => {
  it("holds a month against the one before and the same one a year ago", () => {
    expect(plain(movedText("nb", head({})))).toBe("+20 % mot september 2026, +50 % mot oktober 2025");
    // From a loss there is no percent, only the amount.
    expect(plain(movedText("nb", head({ previous: -100, periods: [] })))).toBe("+220 kr mot september 2026");
    // Neither has one beside it that is said in kroner.
    expect(plain(movedText("nb", head({ previous: -100 })))).toBe("+220 kr mot september 2026, +40 kr mot oktober 2025");
    expect(movedText("nb", head({ so_far: { day: null } }))).toBeNull();
    // A month that is still running says nothing about the one before it.
    expect(plain(movedText("nb", head({ unfinished: { at: "2026-11-01", until: null, day: "2026-11-20" } })))).toBe("+20 % mot september 2026, +50 % mot oktober 2025");
    expect(movedText("nb", head({ unfinished: { at: "2026-10-01", until: null, day: "2026-10-20" } }))).toBeNull();
  });

  it("says what was planned, and does not hold a deviation against another one", () => {
    const budget = { value: 1161000, difference: -264689.64, percent: -22.798, actual: 896310.36, label: "Salg", budget_label: "Budsjett" };
    const apart = head({ value: -264689.64, budget: { ...budget, deviates: true } });
    expect(plain(budgetText("nb", apart))).toBe("Salg: 896 310 kr. Budsjett: 1 161 000 kr. Avviket er \u221222,8 % av budsjettet.");
    expect(movedText("nb", apart)).toBeNull();
    const sold = head({ value: 896310.36, budget: { ...budget, deviates: false } });
    expect(plain(budgetText("nb", sold))).toBe("Budsjett: 1 161 000 kr. Avvik: \u2212264 690 kr, \u221222,8 % av budsjettet.");
    expect(movedText("nb", sold)).not.toBeNull();
    // A page has it on a line of its own.
    expect(headlineSentence("nb", apart, ["month", "amount"])).not.toContain("Budsjett");
    expect(budgetText("nb", head({}))).toBeNull();
  });

  it("holds the month that is pressed in a chart against its neighbours, and one that is running against nothing", () => {
    const points: [string, number | null][] = [["2025-08-01", 50], ["2026-07-01", 80], ["2026-08-01", 100], ["2026-10-01", 120], ["2099-01-01", 5], ["2099-02-01", 6]];
    const at = movedAt("nb", points, "month", "kr")!;
    expect(plain(at("2026-08-01T00:00:00"))).toBe("+25 % mot juli 2026, +100 % mot august 2025");
    // September is not there, and August is not the month before October.
    expect(at("2026-10-01")).toBeNull();
    expect(at("2099-02-01")).toBeNull();
    expect(movedAt("nb", points, "day", "kr")).toBeUndefined();
  });

  it("has the rows of the period that was asked for first, and marks it in a series of periods", () => {
    const two = { ...months, rows: months.rows.flatMap((r) => [r, r]), row_count: 8 };
    expect(askedFirst(two, head({})).rows.map((r) => r[0]).filter((_, i) => i % 2 === 0)).toEqual(["2026-10-01", "2026-11-01", "2026-09-01", "2026-08-01"]);
    expect(askedFirst(months, head({}))).toEqual({ ...months, marked: months.rows.find((r) => r[0] === "2026-10-01") });
    expect(askedFirst(months, head({ period: "2026-11-01" }))).toBe(months);
    expect(askedFirst(months, null)).toBe(months);
  });

  it("changes by the true difference, rounded once", () => {
    // 44 189,44 is 44 189, whatever the two rounded numbers beside it give.
    const [now, then] = [-68698.16, -112887.6];
    expect(plain(difference("nb", now - then, [now, then], "kr"))).toBe("+44 189");
    expect(plain(difference("nb", now - then, [now, then], "kr", "ore"))).toBe("+44 189,44");
    expect(follows(now, then, "kr")).toBe(false);
    expect(follows(now, then, "kr", "ore")).toBe(true);
    expect(plain(difference("nb", 34.474 - 40.706, [34.474, 40.706], "points"))).toBe("−6,2");
  });

  it("names a report's period only where its title does not", () => {
    const period = { id: "2026-10", kind: "month" as const, start: "2026-10-01", end: "2026-11-01" };
    expect(saysPeriod("nb", { title: "Styrerapport Oktober 2026", period })).toBe(true);
    expect(saysPeriod("nb", { title: "Styrerapport", period })).toBe(false);
  });
});

describe("numbers that are names", () => {
  it("writes an organisation number in one way", () => {
    for (const v of ["881975216", "881 975 216", 881975216]) expect(cell("nb", v, { name: "org_number", type: "VARCHAR" })).toBe("881 975 216");
    expect(cell("nb", "881975216", { name: "voucher", type: "VARCHAR" })).toBe("881975216");
  });

  it("does not write an account in a file as if it were an amount", () => {
    show(<Shown child={{ kind: "table", title: "kostnader.xlsx", columns: ["Konto", "Kontonr", "Beløp"], rows: [[6540, 6540, 6540], [6800, 6800, 6800.5]] }} label="x" />);
    const cells = screen.getAllByRole("cell").slice(0, 3).map((x) => plain(x.textContent));
    expect(cells.slice(0, 2)).toEqual(["6540", "6540"]);
    expect(cells[2]).toMatch(/^6 540/);
  });
});

describe("a page", () => {
  it("says once what is the same on every row", () => {
    show(<DataTable table={months} label="Salg" />);
    expect(screen.queryByRole("columnheader", { name: /Land/ })).toBeNull();
    expect(screen.getByText(/Land: Norge/)).toBeInTheDocument();
  });

  it("keeps such a column where there are too few rows to say it is always so", () => {
    show(<DataTable table={{ ...months, rows: months.rows.slice(0, 3), row_count: 3 }} label="Salg" />);
    expect(screen.getByRole("columnheader", { name: /Land/ })).toBeInTheDocument();
  });

  it("gives an account the same colour in every chart", () => {
    const first = slotsOf("account-test", ["Lønn", "Leie", "Varer"]);
    const second = slotsOf("account-test", ["Varer", "Strøm", "Lønn"]);
    expect([second.get("Varer"), second.get("Lønn")]).toEqual([first.get("Varer"), first.get("Lønn")]);
    expect([...first.values()]).not.toContain(second.get("Strøm"));
  });

  it("shows where one is after a tab, and not after a press", () => {
    fireEvent.keyDown(document, { key: "Tab" });
    const { unmount } = render(<Heading name="Svar">Svar</Heading>);
    expect(screen.getByRole("heading")).toHaveAttribute("data-here");
    unmount();
    fireEvent.pointerDown(document);
    render(<Heading name="Svar">Svar</Heading>);
    expect(screen.getByRole("heading")).not.toHaveAttribute("data-here");
  });
});

describe("a table with the numbers of a chart", () => {
  const rows = Array.from({ length: 55 }, (_, i) => ["2026-01-01", i === 0 ? 214280 : 1000]);
  const table = {
    columns: [{ name: "invoice_month", type: "DATE" }, { name: "revenue", type: "DOUBLE", adds: true }],
    rows, row_count: 55, truncated: false, written: { numberFormat: "#,##0," },
  };

  it("writes them as the chart does, and has every row and one total on paper", () => {
    const { container } = show(<DataTable still printed table={table} label="Salg" />);
    const said = [...container.querySelectorAll("tbody tr")].map((r) => (r.textContent ?? "").replace(/\s/g, " "));
    expect(said).toHaveLength(55);
    expect(said[0]).toBe("januar 2026214");
    expect(container.querySelector("tfoot")).toHaveTextContent("Samlet, 55 rader268");
    // What is there for the screen alone.
    expect(container.querySelector(".sv-table-foot")).toHaveClass("sv-noprint");
  });
});
