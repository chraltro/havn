import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import Method from "../parts/Method";
import Picture from "../parts/Picture";
import { WithTime } from "../parts/Over";
import Way, { rowsOf } from "../parts/Way";
import { countedWord, numbered, within as inTime, withUnit } from "../format";
import { counted, readOn } from "../summary";
import type { Drill, Over, Picture as PictureData } from "../types";
import { show } from "./helpers";

const plain = (text: string | null | undefined) => (text ?? "").replace(/\u00a0/g, " ");

describe("what a number counts", () => {
  it("is said after it, by its unit or by the name of the column", () => {
    expect(countedWord("Antall stopp")).toBe("stopp");
    expect(countedWord("Number of stops")).toBe("stops");
    expect(countedWord("Snitt ventetid (timer)")).toBe("snitt ventetid");
    expect(countedWord("Antall")).toBeNull();
    expect(countedWord("Omsetning", "DECIMAL(38,2)"), "an amount is not a count").toBeNull();
    expect(countedWord("Driftsstanser", "BIGINT")).toBe("driftsstanser");
    expect(plain(withUnit("nb", "1 200", "kr", "salg"))).toBe("1 200 kr");
    expect(plain(withUnit("nb", "27", null, "stopp"))).toBe("27 stopp");
    expect(plain(withUnit("en", "27", "%"))).toBe("27%");
    expect(counted("27", { called: "stopp" })).toBe("27 stopp");
    expect(counted("27 kr", { called: "salg", unit: "kr" })).toBe("27 kr");
  });

  it("is said of a number that stands for something too, and not of a year", () => {
    const column = { name: "customer_no", label: "Kundenummer", type: "VARCHAR" };
    expect(numbered("nb", "21753", column)).toBe("Kundenummer 21753");
    expect(numbered("nb", "Aasen", column)).toBe("Aasen");
    expect(numbered("nb", "2026", { name: "year", type: "INTEGER" })).toBe("2026");
  });

  it("reads on into the time", () => {
    expect(readOn("stopp til sammen", "i november")).toBe("stopp til sammen i november");
    expect(readOn("stopp", inTime("nb", "januar til november 2026"))).toBe("stopp fra januar til november 2026");
    expect(inTime("en", "January to November 2026")).toBe("from January to November 2026");
    expect(readOn("stopp", "1. jan. til 3. jan.")).toBe("stopp, 1. jan. til 3. jan.");
  });
});

describe("a name and its time", () => {
  const time = { id: "y", label: "I år", choices: [{ id: "y", label: "I år" }] } as Over;
  it("is one sentence", () => {
    expect(show(<h1><WithTime name="Heiser med flest stopp" time={time} /></h1>).container.textContent).toBe("Heiser med flest stopp i år");
    expect(show(<h2><WithTime name="Hvilke heiser stopper?" time={time} /></h2>).container.querySelector("h2")!.textContent).toBe("Hvilke heiser stopper i år?");
  });
});

describe("a chart with room for some of the names", () => {
  const rows = (n: number): [string, number][] => Array.from({ length: n }, (_, i) => [`H-${i + 1}`, 50 - i]);
  const bars = { form: "bars", grain: null, rows: rows(2), all: rows(12), beside: { "H-1": "Tjørnevegen 99, Sandnes" }, series: [{ name: null, metric: "stops", label: "Antall stopp", unit: null, panel: 0, mark: "column", rest: false }], names: 12, shown: 2, order: "desc" } as unknown as PictureData;

  it("shows all of them when asked, and what else is known of each", async () => {
    show(<Picture picture={bars} name="Antall stopp" />);
    expect(screen.getByText("Tjørnevegen 99, Sandnes")).toBeInTheDocument();
    expect(screen.queryByText("H-12")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Vis alle 12" }));
    expect(screen.getByText("H-12")).toBeInTheDocument();
    expect(screen.queryByText(/De 2 største/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Vis færre" }));
    expect(screen.queryByText("H-12")).toBeNull();
  });

  it("does so for a pie, as a list of bars", async () => {
    const pie = { ...bars, form: "pie", rest: true, rows: [...rows(2), [null, 400]], beside: undefined, series: [{ ...bars.series[0], mark: "slice" }], adds: true } as unknown as PictureData;
    show(<Picture picture={pie} name="Antall stopp" />);
    await userEvent.click(screen.getByRole("button", { name: "Vis alle 12" }));
    expect(screen.getByText("H-12")).toBeInTheDocument();
    expect(screen.queryByText("Andre")).toBeNull();
    expect(screen.getByRole("button", { name: "Vis diagrammet igjen" })).toBeInTheDocument();
  });

  it("says what is counted on the label of a mark", async () => {
    show(<Picture picture={{ ...bars, all: null }} name="Antall stopp" />);
    await userEvent.click(screen.getByText("H-1"));
    expect(plain(screen.getByRole("group", { name: "H-1" }).textContent)).toContain("50 stopp");
  });
});

describe("the way from the source", () => {
  const node = (name: string, from: string[] = []) => ({ name, kind: "table", label: name, short: name, from, row_count: 3, last_built_at: null });
  const chain = [node("a"), node("b"), node("both", ["a", "b"]), node("late", ["both", "a"])] as Drill["chain"];

  it("puts each table under all that it is made from", () => {
    expect(rowsOf(chain).rows.slice(0, 3)).toEqual([["a", "b"], ["both"], ["late"]]);
  });

  it("is drawn as boxes with an arrow for each step, and the number last", () => {
    const { container } = show(<Way chain={chain} number="H-1: 27 stopp" />);
    const boxes = within(screen.getByRole("list")).getAllByRole("listitem").map((x) => x.textContent);
    expect(boxes[0]).toContain("a");
    expect(boxes[boxes.length - 1]).toContain("H-1: 27 stopp");
    expect(container.querySelectorAll("path")).toHaveLength(5);
  });
});

describe("how it is worked out", () => {
  it("is one plain sentence and its SQL where there is one step", () => {
    const { container } = show(<Method of={{ summary: "Teller stopp per heis.", steps: ["Teller stoppene per heis."], sql: "COUNT(*)" } as never} />);
    expect(screen.queryByRole("list")).toBeNull();
    expect(container).toHaveTextContent("Teller stoppene per heis.");
    expect(container).not.toHaveTextContent("Teller stopp per heis.");
    expect(screen.getByLabelText("SQL")).toHaveTextContent("COUNT(*)");
  });
});
