import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, screen } from "@testing-library/react";
import Chart from "../../charts/Chart";
import { inkOn, ownColor, plainColor, slotColor } from "../../charts/style";
import type { ChartConfig } from "../../charts/types";
import Picture from "../parts/Picture";
import ResultChart from "../parts/ResultChart";
import Tile, { TileRows } from "../parts/Tile";
import type { Tile as TileData } from "../dashboards";
import type { Headline, Picture as PictureData, Table } from "../types";
import { show } from "./helpers";
import recorded from "./dashboard.json";

afterEach(cleanup);

const colours = () => [...new Set([...document.querySelectorAll<SVGElement>(".hv-mark, .hv-line, .hv-slice")].map((m) => (m.style.getPropertyValue("--hv-c") || m.parentElement!.style.getPropertyValue("--hv-c"))))];
const texts = () => [...document.querySelectorAll("svg text")].map((t) => t.textContent?.replace(/[\u00a0\u202f]/g, " "));
const legend = () => [...document.querySelectorAll(".hv-keys li")].map((k) => k.textContent);

const number = (metric: string, label: string) => ({ name: metric, metric, label, unit: null, panel: 0, mark: "column" as const, rest: false });
const both: PictureData = {
  form: "column",
  grain: "month",
  rows: [["2026-10-01", 100, 80], ["2026-11-01", 120, 90]],
  series: [number("ledger_income", "Inntekter"), number("ledger_costs", "Kostnader")],
  names: null,
  shown: null,
  order: "own",
};
const pie: PictureData = {
  form: "pie",
  grain: null,
  rows: [["Verktøy", 60], ["Klær", 40]],
  series: [{ ...number("income", "Salg"), mark: "slice" }],
  names: 2,
  shown: 2,
  order: "desc",
};

describe("the look someone asked for", () => {
  it("gives a number its colour by its own name, and leaves the others theirs", () => {
    show(<Picture picture={both} name="Resultat" look={{ seriesColors: { ledger_costs: "var(--hv-8)" } }} />);
    expect(colours()).toEqual(["var(--hv-1)", "var(--hv-8)"]);
    expect(legend()).toEqual(["Inntekter", "Kostnader"]);
  });

  it("writes the numbers, draws a line, names the axes and takes the grid and the key away", () => {
    const look: ChartConfig = { showDataLabels: true, showGridlines: false, showLegend: false, xAxisLabel: "Måned", yAxisLabel: "Kroner", yMax: 200, referenceLines: [{ value: 150, label: "Mål" }] };
    show(<Picture picture={both} name="Resultat" look={look} />);
    expect(texts()).toEqual(expect.arrayContaining(["100", "80", "120", "90", "Mål", "Måned", "Kroner", "200"]));
    expect(document.querySelectorAll(".hv-grid")).toHaveLength(0);
    expect(legend()).toEqual([]);
  });

  it("has a sum for each name in a table, with the number moved next to the names", () => {
    const table = {
      columns: [{ name: "kind", type: "VARCHAR", label: "Gruppe" }, { name: "account", type: "VARCHAR" }, { name: "count", type: "BIGINT" }, { name: "spend", type: "DOUBLE", adds: true }],
      rows: [["Lønn", "Lønn", 1, 30], ["Lønn", "Ferie", 1, 5], ["Husleie", "Kontor", 1, 20]], row_count: 3, truncated: false,
      per: { by: "kind", sums: [["Lønn", [null, null, null, 35]], ["Husleie", [null, null, null, 20]]] },
    };
    const tile = { ...(recorded.dashboard.tiles[0] as unknown as TileData), problem: null, form: "table", picture: null, metric: "spend", value: null, points: [], table } as unknown as TileData;
    show(<Tile tile={tile} />);
    expect([...document.querySelectorAll(".sv-subtotal")].map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent))).toEqual([["Sum Lønn", "", "35", ""], ["Sum Husleie", "", "20", ""]]);
  });

  it("opens the rows behind a number in a table, by everything that names its line", async () => {
    const table = {
      columns: [{ name: "kind", type: "VARCHAR" }, { name: "month", type: "DATE" }, { name: "spend", type: "DOUBLE", adds: true }],
      rows: [["Lønn", "2026-10-01", 30]], row_count: 1, truncated: false,
    };
    const tile = { ...(recorded.dashboard.tiles[0] as unknown as TileData), problem: null, form: "table", picture: null, metric: "spend", value: null, points: [], table } as unknown as TileData;
    const open = vi.fn();
    show(<TileRows.Provider value={open}><Tile tile={tile} /></TileRows.Provider>);
    screen.getByRole("button", { name: /^30.*vis radene bak/ }).click();
    expect(open).toHaveBeenCalledWith(tile, { column: "kind", value: "Lønn", also: [{ column: "month", value: "2026-10-01" }], name: "Lønn, oktober 2026" });
    cleanup();
    // Where nobody can open them, the number is only read, and so where the name is hidden.
    show(<Tile tile={tile} />);
    expect(screen.queryByRole("button", { name: /vis radene bak/ })).toBeNull();
    cleanup();
    show(<TileRows.Provider value={open}><Tile tile={{ ...tile, table: { ...table, columns: [{ ...table.columns[0], hidden: true }, ...table.columns.slice(1)] } }} /></TileRows.Provider>);
    expect(screen.queryByRole("button", { name: /vis radene bak/ })).toBeNull();
  });

  it("puts the key where it was asked for, and the number over the chart can be taken away", () => {
    show(<Picture picture={both} name="Resultat" look={{ legendPosition: "right" }} />);
    expect(document.querySelector(".hv-in")).toHaveAttribute("data-keys", "right");
    cleanup();
    const tile = { ...(recorded.dashboard.tiles[0] as unknown as TileData), problem: null, form: "column", picture: null, metric: "income", grain: "month", value: 7, points: [["2026-10-01", 5], ["2026-11-01", 7]] } as TileData;
    show(<Tile tile={tile} />);
    expect(document.querySelector(".sv-tile-figure")).not.toBeNull();
    cleanup();
    show(<Tile tile={{ ...tile, look: { showFigure: false } }} />);
    expect(document.querySelector(".sv-tile-figure")).toBeNull();
  });

  it("finds a name in the data however it was written", () => {
    show(<Picture picture={pie} name="Salg" look={{ seriesColors: { klær: "#123456" } }} />);
    expect(colours()).toEqual(["var(--hv-1)", "#123456"]);
  });

  it("colours bars, one or all, and marks a goal on each", () => {
    const bars: PictureData = { ...pie, form: "bars", series: [number("income", "Salg")] };
    show(<Picture picture={bars} name="Salg" look={{ seriesColors: { income: "#ff8800", klær: "#0000ff" }, referenceLines: [{ value: 50, label: "Mål" }] }} />);
    const drawn = [...document.querySelectorAll<HTMLElement>(".hv-bar-track > span:first-child")].map((b) => b.style.background);
    expect(drawn).toEqual(["rgb(255, 136, 0)", "rgb(0, 0, 255)"]);
    expect(document.querySelectorAll(".hv-bar-track .hv-bar-line")).toHaveLength(2);
    expect(legend()).toEqual(["Mål: 50"]);
  });

  it("is on a tile and on the answer's own page alike", () => {
    const look = { seriesColors: { income: "var(--hv-8)" }, showDataLabels: true };
    const tile = { ...(recorded.dashboard.tiles[0] as unknown as TileData), problem: null, form: "column", picture: null, metric: "income", grain: "month", points: [["2026-10-01", 5], ["2026-11-01", 7]], look } as TileData;
    show(<Tile tile={tile} />);
    expect(colours()).toEqual(["var(--hv-8)"]);
    cleanup();
    const headline = { value: 7, metric: "income", grain: "month", period: "2026-11-01", periods: [["2026-11-01", 7], ["2026-10-01", 5]], look } as unknown as Headline;
    show(<ResultChart headline={headline} table={{ columns: [], rows: [], row_count: 0 } as unknown as Table} chart={null} />);
    expect(colours()).toEqual(["var(--hv-8)"]);
    expect(texts()).toEqual(expect.arrayContaining(["5", "7"]));
  });

  it("is drawn the same by the engineer view", () => {
    show(<Chart type="bar" columns={["month", "Kostnader"]} rows={[["2026-10-01", 5], ["2026-11-01", 7]]} config={{ seriesColors: { kostnader: "var(--hv-8)" } }} />);
    expect(colours()).toEqual(["var(--hv-8)"]);
  });
});

describe("colours", () => {
  it("takes a list, and goes on with darker and lighter ones of it where the list ends", () => {
    const config = { palette: ["#111111", "#222222"] };
    expect([0, 1, 2].map((i) => slotColor(config, i))).toEqual(["#111111", "#222222", "color-mix(in srgb, #111111 62%, var(--havn-text))"]);
    // The look of the page goes on with the usual ones.
    expect(slotColor({ ...config, branded: true }, 2)).toBe("var(--hv-3)");
    expect(ownColor({ seriesColors: { A: "#1" } }, "b")).toBeUndefined();
  });

  it("puts text that can be read on a colour with one for each page", () => {
    expect(inkOn("light-dark(#0b1f4b, #ffff00)")).toBe("light-dark(#fff, #000)");
  });

  it("has one value for a control that only knows hex", () => {
    document.documentElement.style.colorScheme = "light";
    expect(plainColor("var(--hv-8)")).toBe("#c93a3a");
    expect(plainColor("light-dark(#0b1f4b, #546281)")).toBe("#0b1f4b");
    document.documentElement.style.colorScheme = "dark";
    expect(plainColor("light-dark(#0b1f4b, #546281)")).toBe("#546281");
    expect(plainColor(null)).toBeUndefined();
  });
});
