import { dressed, type Brand } from "../charts/brand";
import type { ChartConfig } from "../charts/types";
import { pivotByColor, splitBy } from "../charts/columns";
import { counts, fold } from "../charts/fold";
import { coloured as settable, standing } from "../charts/settings";
import type { SavedConfig } from "../charts/SavedChart";
import { oneColor, restColor, colorsOf } from "../charts/style";
import { ofOne, ofSeveral } from "./chartLook";
import { columnLabel, tr } from "./strings";
import type { Tile as TileData } from "./dashboards";
import type { Locale } from "./types";

/** The colours that have a name, as engine/dashboards/look.py has them. */
export const COLOURS: Record<string, string> = {
  teal: "var(--hv-1)",
  orange: "var(--hv-2)",
  blue: "var(--hv-3)",
  yellow: "var(--hv-4)",
  pink: "var(--hv-5)",
  green: "var(--hv-6)",
  purple: "var(--hv-7)",
  red: "var(--hv-8)",
  grey: "light-dark(#7b8088, #8b9098)",
  black: "var(--havn-text)",
};

/** The name of a colour a chart has, or the colour itself when it is one the engineer view set. */
export const colourWord = (setting: string | undefined): string =>
  setting ? (Object.entries(COLOURS).find(([, css]) => css === setting)?.[0] ?? setting) : "";

export interface Coloured {
  /** What the colour is of: a number of the answer, or a name in its data. */
  of: string;
  label: string;
  /** Every mark of the chart, where each name can have a colour of its own too. */
  whole?: boolean;
  /** The piece the names not shown are together in: grey, and it answers to its word in either language. */
  rest?: boolean;
}

export interface Counted {
  /** What the number is of, as the words for it begin: tile.rows, tile.names or tile.periods. */
  of: "rows" | "names" | "periods";
  total: number;
  /** The names along the axis, beside those with a colour each. */
  along: number | null;
  chosen: number;
  chosenAlong: number;
  /** What becomes of the names not shown, where there is anything to choose. */
  rest: "together" | "out" | null;
}

const LEAST = 2;
/** How many names of a chart with SQL of its own can be given a colour here. */
const MOST = 20;

/** How much of its names a tile shows, and what there is to choose; null for one that has all there is in it. */
export function counted(tile: TileData, locale: Locale): Counted | null {
  if (tile.problem || !tile.form || tile.form === "text" || tile.form === "figure") return null;
  if (tile.source === "sql") {
    const { result, chart_type: type } = tile;
    if (tile.form !== "chart" || !type || !result?.rows.length) return null;
    const config = tile.config as SavedConfig | undefined;
    const split = pivotByColor(result.columns, result.rows, splitBy(type, result.columns, result.rows, config?.columnEncoding, config?._visual?.readAs, config?.colorNames));
    const [columns, rows] = split ? [split.columns, split.rows] : [result.columns, result.rows];
    const found = counts(type, columns, rows, !!split);
    if (!found || (found.names < LEAST && (found.along ?? 0) < LEAST)) return null;
    const folded = fold(type, columns, rows, !!split, config, locale);
    const fewer = split ? folded.columns.length < columns.length || !!folded.rest : folded.rows.length < rows.length || !!folded.rest;
    return { of: "names", total: found.names, along: found.along, chosen: config?.rows ?? 0, chosenAlong: config?.along ?? 0, rest: fewer ? (folded.rest ? "together" : "out") : null };
  }
  const { rows, along, rest } = tile.chosen ?? { rows: null, along: null, rest: null };
  if (tile.form === "table") return (tile.table?.row_count ?? 0) >= LEAST ? { of: "rows", total: tile.table!.row_count, along: null, chosen: rows ?? tile.rows ?? 0, chosenAlong: 0, rest: null } : null;
  const p = tile.picture;
  if (tile.form === "bars" && p?.form !== "pie") {
    const total = tile.bar_count ?? 0;
    const hidden = total > (p ? (p.shown ?? total) : (tile.bars?.length ?? total));
    return total < LEAST ? null : { of: "names", total, along: null, chosen: rows ?? tile.rows ?? 0, chosenAlong: 0, rest: hidden && (p?.adds ?? tile.adds) ? (rest ?? "out") : null };
  }
  if (!p || (!p.split && p.form !== "pie") || (p.names ?? 0) < LEAST) return null;
  const hidden = (p.names ?? 0) > (p.shown ?? 0);
  return {
    of: p.split_grain ? "periods" : "names",
    total: p.names!,
    along: p.split && !p.grain && (p.along ?? 0) >= LEAST ? p.along! : null,
    chosen: rows ?? (p.split ? 0 : (tile.rows ?? 0)),
    chosenAlong: along ?? 0,
    rest: hidden && p.adds && !p.split_grain ? (rest ?? "together") : null,
  };
}

/** What has a colour in a chart with SQL of its own: the names it shows, or its columns, as the widget editor lists them. */
function colouredHere(tile: TileData, locale: Locale): Coloured[] {
  const { result, chart_type: type } = tile;
  const config = (tile.config ?? {}) as SavedConfig;
  if (tile.form !== "chart" || !type || !result?.rows.length) return [];
  const { columns, rows } = result;
  const asked = [config.columnEncoding, config._visual?.readAs] as const;
  const called = (name: string) => columnLabel(locale, name, config._visual?.columnDisplayNames?.[name]);
  const alone = standing(type, columns, rows, ...asked);
  if (alone) {
    const shown = fold(type, columns, rows, false, config, locale);
    const still = new Set(shown.rows.flat().map(String));
    return [{ of: alone.series, label: called(alone.series), whole: true }, ...alone.names.filter((n) => still.has(n)).slice(0, MOST).map((n) => ({ of: n, label: n }))];
  }
  return settable(type, columns, rows, ...asked)
    .slice(0, MOST)
    .map((n) => ({ of: n, label: columns.includes(n) ? called(n) : n }));
}

/** What the look of a tile is read from: an answer's own, or the settings of a widget with SQL of its own. */
export const lookOf = (tile: TileData): ChartConfig | null | undefined => (tile.source === "sql" ? (tile.config as ChartConfig | undefined) : tile.look);

/** What on a tile can be given a colour by hand; nothing on a figure or a table. */
export function coloured(tile: TileData, locale: Locale): Coloured[] {
  const form = tile.form;
  if (tile.source === "sql") return tile.problem ? [] : colouredHere(tile, locale);
  if (tile.problem || !tile.metric || !form || form === "figure" || form === "table") return [];
  const whole: Coloured = { of: tile.metric, label: columnLabel(locale, tile.metric, tile.label ?? undefined), whole: true };
  const p = tile.picture?.form === form ? tile.picture : null;
  const word = tr(locale, "chart.other");
  const others: Coloured[] = p?.rest || p?.series.some((s) => s.rest) ? [{ of: word, label: word, rest: true }] : [];
  const named = (name: unknown): Coloured => {
    const said = name === null || name === undefined || name === "" ? tr(locale, "value.none") : String(name);
    return { of: said, label: said };
  };
  if (p && (p.split || form === "pie")) {
    // Years beside each other are told apart by shade.
    if (p.split_grain) return [whole];
    const names = form === "pie" ? p.rows.slice(0, p.rest ? -1 : undefined).map((r) => r[0]) : p.series.filter((s) => !s.rest).map((s) => s.name);
    return [...(form === "pie" ? [] : [whole]), ...names.map(named), ...others];
  }
  if (p && p.series.length > 1) return p.series.map((s) => ({ of: s.metric, label: columnLabel(locale, s.metric, s.label) }));
  if (form === "bars") return [whole, ...(p ? p.rows.slice(0, p.rest ? -1 : undefined).map((r) => r[0]) : (tile.bars ?? []).map(([n]) => n)).map(named), ...others];
  return [{ ...whole, whole: false }];
}

/** The colour `of` has now: its own, or the one the whole chart was given. */
export function colourNow(look: ChartConfig | null | undefined, item: Coloured): string {
  const own = look?.seriesColors?.[item.of];
  if (own) return colourWord(own);
  if (item.rest) {
    const now = restColor(look ?? {}, item.of);
    return now === restColor({}) ? "" : colourWord(now);
  }
  return item.whole && Array.isArray(look?.palette) && look.palette.length === 1 ? colourWord(look.palette[0]) : "";
}

/** The colour `item` is drawn in: chosen, or the one it has by its place. */
export function colourShown(tile: TileData, items: Coloured[], item: Coloured, brand?: Brand | null): string {
  // The chart reads its look the same way: what the whole of it was given goes for every name without its own.
  if (tile.source === "sql") {
    const look = dressed(lookOf(tile) ?? {}, brand)!;
    if (items.some((i) => i.whole)) return oneColor(look, item.whole ? item.of : look.seriesColors?.[item.of] ? item.of : items[0].of);
    return tile.chart_type === "waterfall" && !look.seriesColors?.[item.of] ? "" : colorsOf(look, new Map(), items.map((i) => i.of)).get(item.of)!;
  }
  const several = !!tile.picture && (!!tile.picture.split || tile.picture.form === "pie");
  const look = dressed((several ? ofSeveral(tile.look, [], tile.metric ?? undefined) : ofOne(tile.look, tile.metric)) ?? {}, brand)!;
  if (item.rest) return restColor(tile.look ?? {}, item.of);
  const names = items.filter((i) => !i.whole && !i.rest);
  const own = item.whole ? undefined : item.of;
  const alone = item.whole || names.length < 2 || (tile.form === "bars" && !tile.picture?.split);
  return alone ? oneColor(look, own) : colorsOf({ ...look, settled: !!tile.chosen?.rows }, new Map(), names.map((i) => i.of)).get(item.of)!;
}

/** What has no text of a chart to make larger or smaller. */
export const UNSIZED = ["table", "text", "chart"];

/** Forms where the numbers can be written at the marks; bars have them always. */
export const VALUES_ON = ["line", "column", "combo", "stacked", "grouped", "stacked100", "lines", "pie"];

/**
 * What to say to the server (engine/dashboards/look.py `read`) so that `item` has `word` and everything else is as it
 * was. The colours are said again from the start: that is the only way one of them is taken away. For SQL of its own only
 * the one is said, as the widget can have colours for names that are not on the page now.
 */
export function colourChange(tile: TileData, items: Coloured[], item: Coloured, word: string) {
  if (tile.source === "sql") return { colors: [{ of: item.of, color: word }] };
  const colors = items
    .map((i) => ({ of: i.of, color: i === item ? word : colourNow(tile.look, i) }))
    .filter((c) => c.color);
  return { auto: ["colors", "palette"], colors };
}
