import type { Picture } from "../types";
import type { ChartConfig } from "../../charts/types";

const STEPS = ["month", "quarter", "year"];
/** What somebody can have chosen for a chart that bars of this kind still show. Anything else is drawn as it was asked for. */
const SAME = new Set(["amounts", "showFigure", "textSize", "losses"]);

const asUsual = (look?: ChartConfig | null) => !look || Object.entries(look).every(([key, v]) => SAME.has(key) || v === null || v === undefined || v === false);

/** Whether numbers over time are drawn as bars with their numbers on them. */
export const drawsMonths = (of: { way?: string | null; form?: string; grain?: string | null; points?: unknown[] | null; look?: ChartConfig | null }): boolean =>
  ["line", "column", "figure"].includes(of.form ?? "column") && of.way !== "area" && STEPS.includes(of.grain ?? "") && (of.points?.length ?? 0) > 1 && asUsual(of.look);

/** The names and their numbers in a picture that is no more than that, or null. */
export function namesIn(picture: Picture | null | undefined, look?: ChartConfig | null): [string | null, number | null][] | null {
  if (picture?.form !== "bars" || picture.kind || picture.split || picture.series.length !== 1 || picture.sorted_by || picture.ends || picture.beside || !asUsual(look)) return null;
  return picture.rows.map((r) => [r[0], r[1]]);
}

export const drawsNames = (look?: ChartConfig | null, ends?: unknown): boolean => asUsual(look) && !ends;
