import { ownColor } from "../charts/style";
import type { ChartConfig } from "../charts/types";
import type { Chart } from "./types";

type Look = ChartConfig | null | undefined;

/** Amounts in this view are whole from a thousand up, until somebody chooses otherwise. */
const WHOLE = { amounts: "whole" } as const;

/** How one number over time is drawn, as somebody chose for the answer. */
export const overTime = (chart: Chart | null | undefined) => (chart?.type !== "line" ? "columns" : chart.kind === "area" ? "area" : "line");

/** The look of a chart of one number, whatever the chart calls it. */
export function ofOne(look: Look, metric: string | null | undefined): ChartConfig | null {
  const own = look && ownColor(look, metric ?? undefined);
  return { ...WHOLE, ...look, ...(own ? { palette: [own] } : {}) };
}

/** The look of a chart of several, with colours by the words the page has for them; of a split of `metric`, without words. */
export function ofSeveral(look: Look, words: [metric: string, word: string][], metric?: string): ChartConfig | null {
  if (!look?.seriesColors) return { ...WHOLE, ...look };
  const own = { ...look.seriesColors };
  // A split has names from the data. The one colour of its number is then for all of them, in shades.
  const whole = words.length ? undefined : (metric && own[metric]) || undefined;
  if (whole && metric) {
    delete own[metric];
    return { ...WHOLE, ...look, palette: look.palette ?? [whole], seriesColors: own };
  }
  for (const [metric, word] of words) if (own[metric]) own[word] = own[metric];
  return { ...WHOLE, ...look, seriesColors: own };
}
