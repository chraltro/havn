import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render } from "@testing-library/react";
import WidgetContent from "../WidgetContent";
import { describedBy } from "../widgetSource";
import type { Tile } from "../simple/dashboards";
import { TileBody } from "../simple/parts/Tile";
import { show } from "../simple/test/helpers";
import recorded from "./two-views.json";

/*
 * One dashboard is read in two views. Every chart type and setting, with what
 * the server gave each view for it (tests/test_two_views.py), is drawn here
 * with the components of both, and has to come out as the same picture.
 */

interface Pair {
  widget: { title: string; widget_type: string; chart_type: string | null; config: Record<string, unknown> };
  engineer: { columns: string[]; rows: unknown[][]; tile?: Record<string, unknown> };
  simple: Tile;
}
const pairs = recorded as unknown as Pair[];

// Both get the same room, or one would have fewer grid lines and labels than the other.
const was = ["clientWidth", "clientHeight"].map((side) => Object.getOwnPropertyDescriptor(Element.prototype, side));
beforeAll(() => {
  Object.defineProperty(Element.prototype, "clientWidth", { configurable: true, get: () => 520 });
  Object.defineProperty(Element.prototype, "clientHeight", { configurable: true, get: () => 320 });
});
afterAll(() => ["clientWidth", "clientHeight"].forEach((side, i) => was[i] && Object.defineProperty(Element.prototype, side, was[i]!)));
afterEach(cleanup);

/** A mark in these stands for several names, or for none. */
const OF_NO_NAME = ["gauge", "progress", "bullet", "histogram", "heatmap", "sankey", "bubble", "radar"];

/** What is seen of the charts in `el`: the marks with their colours, the lines behind them, the key, and how text is written. */
function picture(el: Element) {
  const count: Record<string, number> = {};
  const add = (what: string) => (count[what] = (count[what] ?? 0) + 1);
  for (const m of el.querySelectorAll<SVGElement>("svg path, svg rect, svg circle, svg polygon, svg line")) {
    if (m.closest("button") || m.closest("defs")) continue;
    let colour = "";
    for (let e: SVGElement | null = m; e && !colour && e.tagName !== "svg"; e = e.parentElement as SVGElement | null) colour = e.style.getPropertyValue("--hv-c") || e.style.fill || e.style.stroke || e.style.color;
    add(`${m.tagName} ${m.getAttribute("class") ?? ""} ${colour}`.trim());
  }
  for (const b of el.querySelectorAll<HTMLElement>(".hv-bar-track > span")) add(`bar ${b.className} ${b.style.left} ${b.style.width} ${b.style.background}`);
  for (const k of el.querySelectorAll(".hv-keys li")) add(`key ${k.querySelector(".hv-key-name")?.textContent}`);
  return count;
}
/** How many texts a chart has, how large they are, and those that are no number and no date. */
function texts(el: Element) {
  const all = [...el.querySelectorAll("svg text")].map((t) => t.textContent ?? "");
  return { size: [...new Set([...el.querySelectorAll<SVGElement>("svg")].map((s) => s.style.fontSize))].length, words: all.filter((t) => t && !/\d/.test(t)).sort() };
}

describe.each(pairs.map((p) => [`${p.widget.title} ${JSON.stringify(p.widget.config)}`, p] as const))("%s", (_, pair) => {
  const both = () => {
    const widget = describedBy(pair.widget, pair.engineer.tile);
    const { container } = render(<WidgetContent widget={widget as never} data={pair.engineer as never} onPick={undefined as never} />);
    const engineer = { drawn: picture(container), texts: texts(container), whole: container.textContent };
    cleanup();
    show(<TileBody tile={pair.simple} />, "en");
    return { engineer, simple: { drawn: picture(document.body), texts: texts(document.body), whole: document.body.textContent } };
  };

  it("is the same picture in both views", () => {
    const { engineer, simple } = both();
    expect(simple.drawn).toEqual(engineer.drawn);
    expect(simple.texts.size).toBe(engineer.texts.size);
    // The simple view has said what the one number is in the figure over the chart.
    const measure = Object.values((pair.engineer.tile?.labels ?? {}) as Record<string, string>);
    expect(engineer.texts.words.filter((w) => !simple.texts.words.includes(w) && !measure.includes(w))).toEqual([]);
    expect(simple.texts.words.filter((w) => !engineer.texts.words.includes(w))).toEqual([]);
  });

  it("filters by the name that was clicked", () => {
    const pick = vi.fn();
    const { container } = render(<WidgetContent widget={describedBy(pair.widget, pair.engineer.tile) as never} data={pair.engineer as never} onPick={pick as never} />);
    const bar = container.querySelector<HTMLElement>(".hv-bar-name button");
    const chart = container.querySelector(".hv-plot > svg");
    if (bar) fireEvent.click(bar);
    else if (chart) for (const key of ["Home", "Enter"]) fireEvent.keyDown(chart, { key });
    if (!pick.mock.calls.length && ((!bar && !chart) || OF_NO_NAME.includes(pair.widget.chart_type ?? ""))) return;
    const [column, value] = pick.mock.calls[0] ?? [];
    expect(pair.engineer.columns).toContain(column);
    expect(pair.engineer.rows.map((r) => r[pair.engineer.columns.indexOf(column)])).toContainEqual(value);
  });

  it("says no name a computer gave a column", () => {
    const { engineer, simple } = both();
    const [own, theirs] = [engineer.whole, simple.whole].map((t) => t!.split(pair.widget.title).join(""));
    expect(own).not.toMatch(/[a-z]_[a-z]/);
    expect(theirs).not.toMatch(/[a-z]_[a-z]/);
  });
});
