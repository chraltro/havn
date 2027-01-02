import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import PeriodPicker, { OwnChoice } from "../parts/PeriodPicker";
import Picture from "../parts/Picture";
import Change from "../parts/Change";
import ResultChart from "../parts/ResultChart";
import ResultView from "../parts/ResultView";
import Tile from "../parts/Tile";
import { PERIODS, type Period, type Tile as TileData } from "../dashboards";
import { headlineSentence } from "../summary";
import type { Headline, Picture as PictureData, Table } from "../types";
import { show } from "./helpers";
import recorded from "./dashboard.json";

const plain = (s: string | null | undefined) => (s ?? "").replace(/[\u00a0\u202f]/g, " ");
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** A screen as narrow as a phone, where the front page shows fewer rows. */
const onPhone = () =>
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), addEventListener: () => {}, removeEventListener: () => {} }));

const series = (name: string | null, over: object = {}) => ({ name, metric: "income", unit: null, panel: 0, mark: "column" as const, rest: false, ...over });
const both: PictureData = {
  form: "column",
  grain: "month",
  rows: [["2026-10-01", 100, 80, 20], ["2026-11-01", 120, 90, 25]],
  series: [
    series("income", { label: "Inntekter" }),
    series("cost", { metric: "cost", label: "Kostnader" }),
    series("margin", { metric: "margin", label: "Margin", unit: "%", panel: 1, mark: "line" }),
  ],
  names: null,
  shown: null,
  order: "own",
};
const split: PictureData = {
  form: "stacked",
  grain: "month",
  split: "grp",
  split_order: "desc",
  rows: [["2026-10-01", 5, 4, 9], ["2026-11-01", 6, null, 8]],
  series: [series("Verktøy", { mark: "stack" }), series(null, { mark: "stack" }), series(null, { mark: "stack", rest: true })],
  names: 9,
  shown: 2,
  order: "own",
};
const lowest: PictureData = {
  form: "bars",
  grain: null,
  rows: [["Eide", 3.1, 900], ["Lie", 4.25, 50]],
  series: [series("margin", { metric: "margin", label: "Margin", unit: "%" }), series("income", { label: "Salg", panel: 1 })],
  names: 40,
  shown: 2,
  order: "asc",
};
const heads = () => [...document.querySelectorAll(".hv-sr thead th")].map((h) => h.textContent);
const legend = () => [...document.querySelectorAll(".hv-keys li")].map((k) => k.textContent);

describe("a chart of several numbers", () => {
  it("draws them all, and gives a percentage an axis of its own", () => {
    show(<Picture picture={both} name="Resultat" />);
    expect(heads().slice(1)).toEqual(["Inntekter", "Kostnader", "Margin"]);
    expect([...document.querySelectorAll(".hv-title")].map((t) => t.textContent)).toEqual(["Inntekter, Kostnader", "Margin (%)"]);
  });

  it.each(["lines", "bars"] as const)("says once what they are all counted in, drawn as %s", (form) => {
    const two = { ...both, form, rows: both.rows.map((r) => r.slice(0, 3)), series: both.series.slice(0, 2).map((s) => ({ ...s, unit: "kr", panel: 0 })) } as typeof both;
    show(<Picture picture={two} name="Resultat" />);
    expect(screen.getByText("Alle tall i kr")).toBeInTheDocument();
  });

  it("says what a split leaves out, and tells the rest from what has no name", () => {
    show(<Picture picture={split} name="Omsetning" />);
    expect(legend()).toEqual(["Verktøy", "uten navn", "Andre"]);
    expect(screen.getByText("De 2 største av 9. Resten er lagt sammen som Andre. Størst regnet over hele tiden diagrammet viser.")).toBeInTheDocument();
  });

  it("keeps the lowest first and says so", () => {
    show(<Picture picture={lowest} name="Margin" />);
    const text = plain(document.body.textContent);
    expect(text.indexOf("Eide")).toBeLessThan(text.indexOf("Lie"));
    expect(text).toContain("De 2 laveste av 40");
    expect(text).toContain("Margin. I grått: Salg.");
    expect(text).toContain("900");
  });

  it("reads a second number against an axis on the right when someone asked for one chart", () => {
    const one = { ...both, form: "combo" as const, series: [both.series[0], { ...both.series[2], panel: 0, axis: "right" as const }], rows: [["2026-10-01", 100, 20], ["2026-11-01", 120, 25]] as PictureData["rows"] };
    show(<Picture picture={one} name="Resultat" />);
    expect([...document.querySelectorAll(".hv-title")].map((t) => t.textContent).sort()).toEqual(["Inntekter", "Margin (%)"]);
    expect(document.querySelectorAll(".hv-chart svg")).toHaveLength(1);
    const ends = [...document.querySelectorAll("svg text")].map((x) => plain(x.textContent));
    expect(ends.filter((x) => x === "0")).toHaveLength(2);
    expect(ends).toEqual(expect.arrayContaining(["120", "25"]));
    expect(legend()).toEqual(["Inntekter", "Margin"]);
  });

  it("draws no amount twice where one number is the sum of the others", () => {
    const money = (name: string, label: string) => series(name, { metric: name, label });
    const owed: PictureData = { ...lowest, names: 2, order: "desc", rows: [["Eide", 100, 60, 40], ["Lie", 30, 30, 0]], series: [money("total", "Skyldig"), money("due", "Ikke forfalt"), money("late", "Forfalt")] };
    show(<Picture picture={owed} name="Skyldig" />);
    // Two pieces per name, the sum past the end, and a key to the pieces only. The table for a screen reader has all three.
    expect(document.querySelectorAll("rect.hv-mark")).toHaveLength(4);
    expect(document.querySelectorAll("path.hv-mark")).toHaveLength(0);
    expect([...document.querySelectorAll("svg text.hv-halo")].map((e) => e.textContent)).toEqual(["100", "30"]);
    expect([...document.querySelectorAll(".hv-legend li, .hv-legend button")].map((e) => e.textContent).join()).not.toContain("Skyldig");
    expect(heads().slice(1)).toEqual(["Skyldig", "Ikke forfalt", "Forfalt"]);
    cleanup();
    show(<Picture picture={{ ...owed, rows: [["Eide", 100, 60, 50], ["Lie", 30, 30, 0]] }} name="Skyldig" />);
    expect(document.querySelectorAll("path.hv-mark").length).toBeGreaterThan(4);
  });

  it("opens the same chart with every name, and is that chart until it is closed", async () => {
    const some: PictureData = { ...lowest, form: "pie", kind: "donut", rows: [["Oslo", 6], ["Moss", 3], [null, 3]], series: [series("income", { mark: "slice", label: "Salg" })], names: 4, order: "desc", rest: true, adds: true, whole: 12 };
    const every: PictureData = { ...some, kind: undefined, rows: [["Oslo", 6], ["Moss", 3], ["Bodø", 2], ["Lom", 1]], shown: 4, rest: false };
    const { container } = show(<Picture picture={{ ...some, all: every }} name="Salg" measure={null} />);
    const slices = () => container.querySelectorAll("svg path[data-mark], svg [data-mark]").length || container.querySelectorAll("svg path").length;
    const before = slices();
    await userEvent.click(screen.getByRole("button", { name: /Vis alle 4/ }));
    expect(slices()).toBeGreaterThan(before);
    expect(document.querySelector(".hv-sr")!.textContent).toContain("Bodø");
    expect(document.querySelector(".hv-sr")!.textContent).not.toContain("Andre");
    await userEvent.click(screen.getByRole("button", { name: /Vis færre/ }));
    expect(slices()).toBe(before);
  });

  it("draws the other charts of the same numbers", () => {
    for (const kind of ["bar", "waterfall", "treemap", "funnel"] as const) {
      const { container } = show(<Picture picture={{ ...lowest, kind, series: lowest.series.slice(0, 1) }} name="Salg" measure={null} />);
      expect(container.querySelector("svg")?.textContent, kind).toContain("Eide");
      cleanup();
    }
    show(<Picture picture={{ ...split, kind: "stacked_area" }} name="Salg" measure={null} />);
    expect(legend()).toHaveLength(3);
  });

  it("says that one slice is all of it, and what a list is sorted by", () => {
    const pie: PictureData = { ...lowest, form: "pie", names: 2, order: "desc", rows: [["Med rabatt", 10], ["Uten rabatt", 0]], series: [series("income", { mark: "slice" })] };
    show(<Picture picture={pie} name="Andel" />);
    expect(screen.getByText("Med rabatt er 100 % av dette, så det er ingenting å sammenligne med.")).toBeInTheDocument();
    show(<Picture picture={{ ...lowest, names: 2, order: "own", sorted_by: "city", sorted_label: "By" }} name="Forfalt" />);
    expect(screen.getByText("Sortert etter by.")).toBeInTheDocument();
  });

  it("shows shares with their amounts", () => {
    show(<Picture picture={{ ...split, form: "pie", grain: null, split: undefined, rest: true, rows: [["A", 75], [null, 25]], series: [series("income", { mark: "slice" })] }} name="Andel" />);
    expect(plain(legend().join("|"))).toBe("A75 (75 %)|Andre25 (25 %)");
  });
});

const head = (over: Partial<Headline> = {}): Headline => ({
  value: 3.5, metric: "margin", grain: null, period: null, previous: null, previous_period: null, count: 40, top: null,
  unit: "%", impossible: false, periods: [], ...over,
});
const table = { columns: [{ name: "grp", type: "VARCHAR" }, { name: "margin", type: "DOUBLE" }], rows: [], row_count: 0, truncated: false } as unknown as Table;

describe("an answer", () => {
  it("is drawn from what the server worked out", () => {
    show(<ResultChart headline={head({ picture: lowest })} table={table} chart={null} />);
    expect(screen.getByText("De 2 laveste av 40")).toBeInTheDocument();
  });

  it("names the lowest, and which number that is", () => {
    const top = { label: "Eide", value: 3.1, lowest: true, metric: "margin" };
    expect(plain(headlineSentence("nb", head({ top }), ["customer_name", "margin"]))).toBe("40 kunder. Lavest er Eide med 3,1 %.");
    const other = head({ top: { ...top, metric: "income", value: 50, lowest: false }, picture: lowest });
    expect(plain(headlineSentence("nb", other, ["customer_name", "margin"]))).toContain("Salg: størst er Eide med 50.");
    // A table has no picture that knows the number: its name and its unit come with it.
    const listed = head({ unit: "kr", top: { ...top, metric: "margin_percent", called: "Dekningsgrad", unit: "%", value: 12.5 } });
    expect(plain(headlineSentence("nb", listed, ["customer_name", "margin", "margin_percent"]))).toContain("Dekningsgrad: lavest er Eide med 12,5 %.");
  });

  it("says that a period has no numbers instead of showing another", () => {
    const h = head({ value: null, grain: "month", period: "2023-03-01", count: null, periods: [["2026-11-01", 1], ["2024-12-01", 2]] });
    expect(headlineSentence("nb", h, [])).toBe("Det finnes ingen tall for mars 2023. Tallene går fra desember 2024 til november 2026.");
  });
});

describe("an answer someone asked to have as a table", () => {
  const rows = Array.from({ length: 38 }, (_, i) => [`${i < 3 ? "1 Topp" : "2 Andre"} ${i + 1}`, 100 - i]);
  const list = { columns: [{ name: "grp", type: "VARCHAR", label: "Kunde", numbered: true }, { name: "margin", type: "DOUBLE", label: "Margin" }], rows, row_count: 38, truncated: false } as unknown as Table;
  const view = (chart: object) => (
    <ResultView title="Kunder" headline={head({ value: 3.5, count: 38 })} table={list} chart={{ type: "table", x: "grp", y: "margin", series: null, ...chart }} checks={[]} method={{} as never} drillParams={null} loadDrill={vi.fn()} />
  );

  it("has the table where the chart would stand, and not once more", () => {
    show(view({}));
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.queryByText("Vis tallene")).not.toBeInTheDocument();
    // The number a name begins with to be sorted by is not for reading.
    expect(screen.getByText("Topp 1")).toBeInTheDocument();
  });

  it("takes what was worked out about it into the Excel file", async () => {
    const saved: BlobPart[] = [];
    vi.stubGlobal("Blob", function (parts: BlobPart[]) { saved.push(...parts); });
    vi.stubGlobal("URL", Object.assign(() => {}, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }));
    show(<ResultView title="Kunder" headline={head({ opening: { rows: [{ label: "Drill 18 V", value: -101482, text: "−101 482 kr" }], about: null, rest: "16 andre går i pluss.", where: null } })} table={list} chart={{ type: "table", x: "grp", y: "margin", series: null } as never} checks={[]} method={{} as never} drillParams={null} loadDrill={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Last ned som Excel" }));
    const file = new TextDecoder().decode(saved[0] as Uint8Array);
    for (const line of ["Drill 18 V: −101 482 kr", "16 andre går i pluss."]) expect(file).toContain(line);
  });

  it("writes the currency with the name of a number beside the bars", () => {
    const series = [{ name: "units", label: "Solgte", metric: "units", unit: "stk", type: "BIGINT", panel: 0, mark: "column" }, { name: "amount", label: "Beløp", metric: "amount", unit: "kr", type: "DOUBLE", panel: 1, mark: "column" }];
    const picture = { form: "bars", series, rows: [["Lykt", 325, 81192], ["Hansker", 235, 22910]], shown: 2, names: 2, order: "desc" } as unknown as PictureData;
    show(<Picture picture={picture} name="Solgte per produkt" />);
    expect(screen.getByText("Beløp (kr)")).toBeInTheDocument();
  });

  it("lists the names once, where a short table has them all", () => {
    const opening = { rows: [{ label: "4437", value: 49000, text: "49 000" }, { label: "4423", value: 26950, text: "26 950" }], about: "Beløp", rest: "Til sammen 75 950.", total: "Til sammen 75 950.", where: null };
    const orders = { columns: [{ name: "o", type: "VARCHAR", label: "Ordre" }, { name: "c", type: "VARCHAR", label: "Kunde" }, { name: "m", type: "DOUBLE", label: "Beløp" }], rows: [["4437", "Nord", 49000], ["4423", "Sør", 26950]], row_count: 2, truncated: false } as unknown as Table;
    show(<ResultView title="Store ordrer" headline={head({ opening })} table={orders} chart={{ type: "table", x: "o", y: "m", series: null } as never} checks={[]} method={{} as never} drillParams={null} loadDrill={vi.fn()} />);
    expect(screen.getAllByText("4437")).toHaveLength(1);
    expect(screen.getByText("Til sammen 75 950.")).toBeInTheDocument();
  });

  it("begins with the ends the question named, and has the rest on request", async () => {
    show(view({ top: 3, bottom: 2 }));
    expect(screen.getAllByRole("row")).toHaveLength(6);
    expect(screen.getByText("Andre 38")).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Vis alle 38" }));
    expect(screen.getAllByRole("row")).toHaveLength(39);
  });
});

describe("what changed a number", () => {
  const lines = (over: object) => ({
    ...head({ metric: "cost", unit: null, grain: "year", period: "2026-01-01" }),
    comparison: {
      name: "Kostnadene", period: "2026-01-01", previous_period: "2025-01-01", value: 30, previous: 20, change: 10, assumed: null, holds: null, missing: false, by: "Kostnadstype",
      parts: [{ label: "Husleie", from: 12, to: 20, effect: 8 }, { label: "Strøm", from: 8, to: 10, effect: 2 }],
      groups: [{ label: "Husleie", from: 12, to: 20, effect: 8, part: null }, { label: "strøm", from: 8, to: 10, effect: 2, part: null }],
      ...over,
    },
  }) as Headline;

  it("is one table when the groups are the parts", () => {
    const { rerender } = show(<Change headline={lines({})} />);
    expect(screen.getAllByRole("table")).toHaveLength(1);
    rerender(<Change headline={lines({ groups: [{ label: "Oslo", from: 20, to: 30, effect: 10, part: null }] })} />);
    expect(screen.getAllByRole("table")).toHaveLength(2);
  });
});

describe("a tile", () => {
  const tile = (over: Partial<TileData>) => ({ ...(structuredClone(recorded.dashboard.tiles[0]) as unknown as TileData), ...over });

  it("shows every number of its answer", () => {
    show(<Tile tile={tile({ picture: both, also: [{ label: "Kostnader", value: 170, unit: null }] })} />);
    expect(screen.getByText("Kostnader: 170.")).toBeInTheDocument();
    expect(heads().slice(1)).toEqual(["Inntekter", "Kostnader", "Margin"]);
  });

  it("draws a number per month as one bar for each name", () => {
    const rows = [[null, 402085], ["1", 346418], ["3", 317279]] as Table["rows"];
    for (const chart_type of ["bar", "waterfall", "treemap", "funnel", "donut"]) {
      const made = { widget_type: "chart", chart_type, columns: ["rating", "margin"], rows, labels: { rating: "Karakter", margin: "Margin" }, grain: "month" };
      show(<Tile tile={tile({ form: "bars", grain: "month", points: undefined, chart_type, made } as unknown as Partial<TileData>)} />);
      expect(document.querySelector(".hv-sr tbody")).toHaveTextContent("tom");
      cleanup();
    }
  });

  it("says why it is not the chart that was picked", () => {
    show(<Tile tile={tile({ form: "bars", points: undefined, picture: { ...lowest, not_as: "treemap" } })} />);
    expect(screen.getByText(/^Et trekart/)).toBeInTheDocument();
  });

  it("puts the grades the rows are split by at the left, as names", () => {
    const table = { columns: [{ name: "rating", type: "INTEGER", label: "Karakter" }, { name: "margin", type: "DOUBLE", label: "Margin" }], rows: [[null, 5], [1, 7]], row_count: 2 } as unknown as Table;
    show(<Tile tile={tile({ form: "table", points: undefined, table, metric: "margin" } as unknown as Partial<TileData>)} />);
    const [name, number] = screen.getAllByRole("columnheader");
    expect([name.className, number.className]).toEqual(["", "sv-num"]);
  });

  it("shows as many rows as were asked for, and says how many are left out", () => {
    const bars = Array.from({ length: 30 }, (_, i) => [`Kunde ${i + 1}`, i + 1] as [string, number]);
    const asked = tile({ form: "bars", points: undefined, bars, bar_count: 40, bar_order: "asc", rows: 20 });
    const { rerender } = show(<Tile tile={asked} />);
    expect(screen.getByText("De 20 laveste av 40")).toBeInTheDocument();
    expect(screen.getByText("Kunde 20")).toBeInTheDocument();
    // What the server sent is what there is room for; the front page has less, and never leaves out one or two.
    rerender(<Tile tile={{ ...asked, bars: bars.slice(0, 8), rows: null }} />);
    expect(screen.getByText("De 8 laveste av 40")).toBeInTheDocument();
    rerender(<Tile plain tile={{ ...asked, bars: bars.slice(0, 12), rows: null }} />);
    expect(screen.getByText("De 6 laveste av 40")).toBeInTheDocument();
    // Unless somebody chose how many.
    rerender(<Tile plain tile={{ ...asked, chosen: { rows: 20, along: null, rest: null } }} />);
    expect(screen.getByText("De 20 laveste av 40")).toBeInTheDocument();
    rerender(<Tile plain tile={{ ...asked, bars: bars.slice(0, 5), bar_count: 5, rows: null }} />);
    expect(screen.getByText("Kunde 5")).toBeInTheDocument();
    expect(screen.queryByText(/av 5/)).not.toBeInTheDocument();
  });

  it("shows three on the front page of a phone, where six would not fit in one look", () => {
    onPhone();
    const bars = Array.from({ length: 8 }, (_, i) => [`Kunde ${i + 1}`, i + 1] as [string, number]);
    show(<Tile plain tile={tile({ form: "bars", points: undefined, bars, bar_count: 40, bar_order: "asc" })} />);
    expect(screen.getByText("De 3 laveste av 40")).toBeInTheDocument();
    expect(screen.queryByText("Kunde 4")).not.toBeInTheDocument();
  });

  it("says why a pie was drawn as bars", () => {
    const below = tile({ form: "pie", points: undefined, value: 5, picture: { ...lowest, rows: [["Eide", 9, 900], ["Lie", -4, 50]] } });
    const { rerender } = show(<Tile tile={below} />);
    expect(screen.getByText(/Et kakediagram kan bare vise tall over null/)).toBeInTheDocument();
    expect(screen.getByText("Eide")).toBeInTheDocument();
    rerender(<Tile tile={{ ...below, form: "bars" }} />);
    expect(screen.queryByText(/kakediagram/)).toBeNull();
  });

  it("goes empty with the period and comes back", () => {
    const bars: [string, number][] = [["Oslo", 30], ["Molde", 20]];
    const list = tile({ form: "bars", points: undefined, bars, bar_count: 2, value: 50, in_period: true });
    const { rerender } = show(<Tile tile={list} />);
    expect(screen.getByText("Molde")).toBeInTheDocument();
    rerender(<Tile tile={{ ...list, bars: [], bar_count: 0, value: null, problem: "empty" }} />);
    expect(screen.getByText("Ingen tall i denne perioden.")).toBeInTheDocument();
    rerender(<Tile tile={list} />);
    expect(screen.getByText("Molde")).toBeInTheDocument();
  });

  it("shows both ends where both were asked for", () => {
    const bars = [["Stor", 9], ["Nest", 8], ["Tredje", 7], ["C", 3], ["B", 2], ["Liten", 1]] as [string, number][];
    const asked = tile({ form: "bars", points: undefined, bars, bar_count: 38, bar_order: "desc", bar_ends: [3, 3], rows: 6 });
    show(<Tile tile={asked} />);
    expect(screen.getByText("De 3 største og de 3 minste av 38")).toBeInTheDocument();
    cleanup();
    onPhone();
    show(<Tile plain tile={asked} />);
    expect(screen.getByText("De 2 største og den minste av 38")).toBeInTheDocument();
    expect(screen.getByText("Stor")).toBeInTheDocument();
    expect(screen.getByText("Liten")).toBeInTheDocument();
  });

  it("says what the number above a list is of, and shows none where it would mean nothing", () => {
    const list = { form: "bars" as const, points: undefined, bars: [["A", 5], ["B", 3]] as [string, number][], bar_count: 40, bar_order: "desc" as const, in_period: false, mark: null, change: null, value: 100, unit: null };
    const figure = () => plain(document.querySelector(".sv-tile-figure")?.textContent);
    const { rerender } = show(<Tile tile={tile({ ...list, of: { kind: "all", count: 40, adds: true } })} />);
    expect(figure()).toBe("100til sammen");
    rerender(<Tile tile={tile({ ...list, of: { kind: "all", count: 40, adds: false } })} />);
    expect(figure()).toBe("100samlet");
    rerender(<Tile tile={tile({ ...list, of: { kind: "listed", count: 2, value: 8, of: 40, order: "desc", ends: null } })} />);
    expect(figure()).toBe("8de 2 største til sammen");
    expect(screen.getByText("I alt: 100.")).toBeInTheDocument();
    rerender(<Tile tile={tile({ ...list, of: { kind: "none" } })} />);
    expect(figure()).toBe("");
  });

  it("says which dates it shows when they are not the period above, and that a quarter is still running", () => {
    show(<Tile plain tile={tile({ in_period: false, grain: "quarter", mark: "2026-10-01", form: "column", unfinished: { at: "2026-10-01", until: "2026-12-01" } })} />);
    expect(screen.getByText("4. kvartal 2026, uansett periode")).toBeInTheDocument();
    expect(screen.getByText("4. kvartal 2026 er ikke ferdig ennå, og går til og med november.")).toBeInTheDocument();
  });

  it("says it on a line of its own where no number stands beside it", () => {
    show(<Tile plain tile={tile({ in_period: false, grain: "quarter", mark: "2026-10-01", form: "column", value: null, change: null })} />);
    expect(screen.getByText("Viser 4. kvartal 2026, ikke perioden du har valgt.")).toBeInTheDocument();
  });

  it("says in words that a share is all there is", () => {
    show(<Tile tile={tile({ form: "figure", value: 100, unit: "%", change: null, share: "all" })} />);
    expect(screen.getByText("Det er alt: delen er like stor som helheten.")).toBeInTheDocument();
  });

  it("names the periods the data has only a part of", () => {
    show(<Tile tile={tile({ covers: "Derfor er bare en del av 2024 med.", unfiltered: ["customer"] })} />);
    // Under the chart and not in it: a low tile cuts off what is in the part that scrolls.
    for (const line of [/Derfor er bare/, /customer/i]) expect(screen.getByText(line).closest(".sv-tile-foot")).not.toBeNull();
    expect(screen.getByText("Derfor er bare en del av 2024 med.")).toBeInTheDocument();
  });

  it("says beside a number that cannot be cut to the dates chosen how long a time it is of", () => {
    show(<Tile tile={tile({ in_period: true, whole_only: "month", from: "2026-12-01", to: "2027-01-01" })} />);
    expect(screen.getByText("Tallet finnes bare per måned, og gjelder hele desember 2026.")).toBeInTheDocument();
  });

  it("says how far a month has come where today was chosen and the number is the month's", () => {
    show(<Tile tile={tile({ in_period: true, whole_only: "month", grain: "month", from: "2026-12-01", to: "2027-01-01", so_far: { day: "2026-12-27" }, unfinished: { at: "2026-12-01", until: null, day: "2026-12-27" } })} />);
    expect(screen.getByText("Tallet finnes bare per måned, og gjelder desember 2026, hittil til og med 27. desember.")).toBeInTheDocument();
    expect(screen.queryByText(/hele desember|ikke ferdig ennå/)).toBeNull();
  });
});

describe("the period", () => {
  const period = { ...(recorded.dashboard.period as unknown as Period) };
  const open = (chosen = "last12") => {
    const pick = vi.fn();
    show(<PeriodPicker period={period} chosen={chosen} onPick={pick} />);
    return { pick, user: userEvent.setup(), more: screen.getByLabelText<HTMLSelectElement>("Annen periode") };
  };

  it("is any year, quarter or month there is data for", async () => {
    const { pick, user, more } = open();
    expect([...more.querySelectorAll("optgroup")].map((g) => g.label)).toEqual(["Dager og uker", "År", "Kvartaler", "Måneder"]);
    await user.selectOptions(more, "2024");
    await user.selectOptions(more, "2026-Q3");
    await user.selectOptions(more, "I går");
    expect(pick.mock.calls).toEqual([["2024"], ["2026-Q3"], ["yesterday"]]);
  });

  it("is the financial year, and says its dates, only where that is not the calendar year", async () => {
    expect([...open().more.options].map((o) => o.value)).not.toContain("book_year");
    cleanup();
    const pick = vi.fn();
    const own = { ...period, id: "book_year", book_years: ["book_year", "last_book_year"], start: "2026-07-01", end: "2027-07-01" };
    show(<PeriodPicker period={own} chosen="book_year" onPick={pick} />);
    expect(screen.getByLabelText("Annen periode")).toHaveDisplayValue("Dette regnskapsåret");
    await userEvent.setup().selectOptions(screen.getByLabelText("Annen periode"), "Forrige regnskapsår");
    expect(pick).toHaveBeenCalledWith("last_book_year");
    show(<OwnChoice period={own} usual="book_year" mine={false} onPick={pick} onBack={vi.fn()} />);
    expect(document.querySelector(".sv-own-choice")).toHaveTextContent("Juli 2026 til juni 2027.");
  });

  it("is two dates of one's own, in the right order", async () => {
    const { pick, user, more } = open();
    await user.selectOptions(more, "Egne datoer");
    const [from, to] = [screen.getByLabelText("Fra og med"), screen.getByLabelText("Til og med")];
    expect(from).toHaveValue("2025-12-01");
    expect(to).toHaveValue("2026-11-30");
    await user.clear(from);
    await user.type(from, "2026-12-15");
    expect(screen.getByRole("alert")).toHaveTextContent("Den siste datoen");
    expect(screen.getByRole("button", { name: "Vis perioden" })).toBeDisabled();
    await user.clear(from);
    await user.type(from, "2026-01-15");
    await user.click(screen.getByRole("button", { name: "Vis perioden" }));
    expect(pick).toHaveBeenCalledWith("2026-01-15_2026-11-30");
  });

  it("starts and ends on days there are numbers for, written as on the rest of the page", async () => {
    show(<PeriodPicker period={{ ...period, id: "2026", start: "2026-01-01", end: "2027-01-01", last: "2026-12-27" }} chosen="2026" onPick={vi.fn()} />);
    await userEvent.setup().selectOptions(screen.getByLabelText("Annen periode"), "Egne datoer");
    expect(screen.getByLabelText("Til og med")).toHaveValue("2026-12-27");
    expect(screen.getByText("27. des. 2026")).toBeInTheDocument();
  });

  it("says yesterday by its name, whatever day that is", () => {
    expect(open("yesterday").more).toHaveDisplayValue("I går");
  });

  it("keeps showing one that has left the data", () => {
    expect(open("2019").more).toHaveDisplayValue("2019");
  });

  it("is one choice that names the period on a phone, with the dates under it when they are one's own", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), addEventListener: () => {}, removeEventListener: () => {} }));
    try {
      const pick = vi.fn();
      const shown = show(<PeriodPicker period={period} chosen="last12" onPick={pick} />);
      const user = userEvent.setup();
      const one = screen.getByLabelText<HTMLSelectElement>("Periode");
      expect(one).toHaveDisplayValue("Siste 12 måneder");
      expect(screen.queryAllByRole("button")).toHaveLength(0);
      expect([...one.options].slice(0, 5).map((o) => o.textContent)).toEqual(["Siste 12 måneder", "I år", "I fjor", "Alt", "Egne datoer"]);
      await user.selectOptions(one, "I år");
      await user.selectOptions(one, "2026-Q3");
      expect(pick.mock.calls).toEqual([[PERIODS[1]], ["2026-Q3"]]);
      await user.selectOptions(one, "Egne datoer");
      expect(one).toHaveDisplayValue("Egne datoer");
      await user.click(screen.getByRole("button", { name: "Vis" }));
      expect(pick).toHaveBeenLastCalledWith("2025-12-01_2026-11-30");
      shown.unmount();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
