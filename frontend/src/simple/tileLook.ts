import type { ChartConfig } from "../charts/types";
import { columnLabel } from "./strings";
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
}

/** What on a tile can be given a colour by hand; nothing on a figure, a table or a tile with SQL of its own. */
export function coloured(tile: TileData, locale: Locale): Coloured[] {
  const form = tile.form;
  if (tile.source === "sql" || tile.problem || !tile.metric || !form || form === "figure" || form === "table") return [];
  const whole: Coloured = { of: tile.metric, label: columnLabel(locale, tile.metric, tile.label ?? undefined), whole: true };
  const p = tile.picture?.form === form ? tile.picture : null;
  if (p && (p.split || form === "pie")) {
    // Years beside each other are told apart by shade.
    if (p.split_grain) return [whole];
    const names = form === "pie" ? p.rows.slice(0, p.rest ? -1 : undefined).map((r) => r[0]) : p.series.filter((s) => !s.rest).map((s) => s.name);
    return [...(form === "pie" ? [] : [whole]), ...names.filter((n): n is string => !!n).map((n) => ({ of: n, label: n }))];
  }
  if (p && p.series.length > 1) return p.series.map((s) => ({ of: s.metric, label: columnLabel(locale, s.metric, s.label) }));
  if (form === "bars") return [whole, ...(tile.bars ?? []).map(([n]) => n).filter((n): n is string => !!n).map((n) => ({ of: n, label: n }))];
  return [{ ...whole, whole: false }];
}

/** The colour `of` has now: its own, or the one the whole chart was given. */
export function colourNow(look: ChartConfig | null | undefined, item: Coloured): string {
  const own = look?.seriesColors?.[item.of];
  if (own) return colourWord(own);
  return item.whole && Array.isArray(look?.palette) && look.palette.length === 1 ? colourWord(look.palette[0]) : "";
}

/** What has no text of a chart to make larger or smaller. */
export const UNSIZED = ["figure", "table", "text", "chart"];

/** Forms where the numbers can be written at the marks; bars have them always. */
export const VALUES_ON = ["line", "column", "combo", "stacked", "grouped", "stacked100", "lines", "pie"];

/**
 * What to say to the server (engine/dashboards/look.py `read`) so that `item` has `word` and everything else is as it
 * was. The colours are said again from the start: that is the only way one of them is taken away.
 */
export function colourChange(tile: TileData, items: Coloured[], item: Coloured, word: string) {
  const colors = items
    .map((i) => ({ of: i.of, color: i === item ? word : colourNow(tile.look, i) }))
    .filter((c) => c.color);
  return { auto: ["colors", "palette"], colors };
}
