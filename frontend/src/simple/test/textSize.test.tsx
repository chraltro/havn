import { afterEach, describe, expect, it } from "vitest";
import { cleanup } from "@testing-library/react";
import Picture from "../parts/Picture";
import Tile from "../parts/Tile";
import type { Tile as TileData } from "../dashboards";
import type { Picture as PictureData } from "../types";
import { show } from "./helpers";
import recorded from "./dashboard.json";

afterEach(cleanup);

/** The size of the text in the drawing, and what the text beside it is scaled by. */
function sizes() {
  const figure = document.querySelector<HTMLElement>("figure.hv-chart")!;
  const svg = figure.querySelector<SVGSVGElement>("svg");
  return { text: svg ? parseFloat(svg.style.fontSize) : null, beside: Number(figure.style.getPropertyValue("--hv-scale") || 1) };
}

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
const names: PictureData = { form: "pie", grain: null, rows: [["Verktøy", 60], ["Klær", 40]], series: [{ ...number("income", "Salg"), mark: "slice" }], names: 2, shown: 2, order: "desc" };
const base = { ...(recorded.dashboard.tiles[0] as unknown as TileData), problem: null, picture: null, metric: "income", grain: "month" };

describe("the size of the text a widget asks for, in the simple view", () => {
  it("is on a chart of several numbers, a pie and lying bars", () => {
    show(<Picture picture={both} name="Resultat" look={{ textSize: "large" }} />);
    expect(sizes()).toEqual({ text: 15.625, beside: 1.25 });
    cleanup();
    show(<Picture picture={both} name="Resultat" />);
    expect(sizes()).toEqual({ text: 12.5, beside: 1 });
    cleanup();
    show(<Picture picture={names} name="Salg" look={{ textSize: "small" }} />);
    expect(sizes()).toEqual({ text: 10.625, beside: 0.85 });
    cleanup();
    show(<Picture picture={{ ...names, form: "bars", series: [number("income", "Salg")] }} name="Salg" look={{ textSize: "large" }} />);
    expect(sizes()).toEqual({ text: null, beside: 1.25 });
  });

  it("is on a tile that shows a saved answer, over time and per name", () => {
    const look = { textSize: "large" as const };
    show(<Tile tile={{ ...base, form: "column", points: [["2026-10-01", 5], ["2026-11-01", 7]], look } as TileData} />);
    expect(sizes()).toEqual({ text: 15.625, beside: 1.25 });
    cleanup();
    show(<Tile tile={{ ...base, form: "bars", bars: [["Verktøy", 60], ["Klær", 40]], look } as TileData} />);
    expect(sizes()).toEqual({ text: null, beside: 1.25 });
    cleanup();
    // On a big screen the page asks for larger text already: the widget's choice is on top of it.
    show(<Tile tile={{ ...base, form: "column", points: [["2026-10-01", 5], ["2026-11-01", 7]], look } as TileData} large={1} />);
    expect(sizes().text).toBe(25);
  });

  it("is on a tile with SQL of its own", () => {
    const tile = { ...base, source: "sql", form: "chart", chart_type: "bar", result: { columns: ["grp", "amount"], rows: [["a", 1], ["b", 2]] } };
    show(<Tile tile={{ ...tile, config: { textSize: "large" } } as unknown as TileData} />);
    expect(sizes()).toEqual({ text: 15.625, beside: 1.25 });
    cleanup();
    show(<Tile tile={{ ...tile, config: {} } as unknown as TileData} />);
    expect(sizes()).toEqual({ text: 12.5, beside: 1 });
  });
});
