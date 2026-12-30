import { useCallback, useMemo } from "react";
import { cartesian, fits } from "./Cartesian";
import type { Along } from "./columns";
import { periodText, tickText, valueText, axisText, type Locale } from "./format";
import Frame from "./Frame";
import { useScale } from "./onPage";
import type { Input } from "./plot";
import { useDressed } from "./brand";
import { amountsOf, exactText, oneColor, usualText } from "./style";
import type { ChartConfig } from "./types";
import { word } from "./words";

export type Point = [day: string, value: number | null];

export interface TimeChartProps {
  /** Oldest first, as [first day, number]; null where there is no number, which leaves a gap. */
  points: Point[];
  form: "columns" | "line" | "area";
  /** What one point covers: "day", "week", "month", "quarter", "year". */
  grain?: string | null;
  /** What the numbers count: "%", "dager". */
  unit?: string | null;
  /** The points the page is about, from `start` up to, not including, `end`. The rest stand back. */
  marked?: { start: string; end: string } | null;
  /** What the numbers are, for a reader who cannot see the chart. */
  name: string;
  /** What someone has said of its colour, lines and axes. */
  config?: ChartConfig | null;
  caption?: string;
  /** What the numbers are, where the title does not say it. */
  measure?: string | null;
  /** What the number of a day is held against, said when its mark is pressed. */
  against?: (day: string) => string | null;
  locale: Locale;
  /** In pixels. With `fill` it is the least, and the chart takes the room its frame has. */
  height?: number;
  fill?: boolean;
  /** Size of the text on the axes in pixels, before `config.textSize` makes it smaller or larger. */
  text?: number;
  /** Width in pixels on paper. An A4 page's text is about 680 wide. */
  print?: number;
}

const MONTHS: Record<string, number> = { month: 1, quarter: 3, year: 12 };
const DAYS: Record<string, number> = { day: 1, week: 7 };
const MOST_ADDED = 1000;

/** The periods without a number too, so that a month nothing was booked in is a gap and not a month that was never there. */
export function everyPeriod(points: Point[], grain?: string | null): Point[] {
  const months = MONTHS[grain ?? ""];
  const days = DAYS[grain ?? ""];
  if (points.length < 2 || (!months && !days)) return points;
  const key = (p: string) => p.slice(0, 10);
  const end = key(points[points.length - 1][0]);
  const held = new Map(points.map((p) => [key(p[0]), p]));
  const [y, m, d] = key(points[0][0]).split("-").map(Number);
  const out: Point[] = [];
  let found = 0;
  for (let i = 0; i < points.length + MOST_ADDED; i++) {
    const day = new Date(Date.UTC(y, m - 1 + i * (months ?? 0), d + i * (days ?? 0))).toISOString().slice(0, 10);
    if (day > end) break;
    const own = held.get(day);
    if (own) found++;
    out.push(own ?? [day, null]);
  }
  // Dates that do not follow one another in steps of the grain are drawn as they came.
  return found === points.length ? out : points;
}

/** One series over time, for a page that knows its periods and its unit. */
export default function TimeChart({ points: given, form, grain, unit, marked, name, config: chosen, caption, measure, against, locale, height = 220, fill = false, text: usual = usualText(), print = 680 }: TimeChartProps) {
  const config = useDressed(chosen);
  const { start, end } = marked ?? {};
  const scale = useScale(config?.textSize);
  const text = usual * scale;
  const points = useMemo(() => everyPeriod(given, grain), [given, grain]);
  const input = useMemo<Input>(
    () => ({
      columns: [word(locale, "period"), word(locale, "value")],
      rows: points,
      cols: [
        { name: "", index: 0, isNumeric: false, isTemporal: true, isText: false, uniqueValues: points.length },
        { name: "", index: 1, isNumeric: true, isTemporal: false, isText: false, uniqueValues: points.length },
      ],
      x: 0,
      y: [1],
      config: config ?? {},
      locale,
      num: config?.amounts
        ? amountsOf(locale, config.amounts, unit)
        : { value: (v) => valueText(locale, v, unit), axis: (v, step, top) => axisText(locale, v, step, false, top), exact: (v) => exactText(locale, v, unit) },
      name,
      text,
      paint: () => () => oneColor(config ?? {}),
    }),
    [points, locale, unit, name, text, config],
  );
  const draw = useCallback(
    (width: number, height: number) => {
      const days = points.map((p) => p[0]);
      const along: Along = {
        raw: days,
        full: days.map((d) => periodText(locale, d, grain)),
        tick: (i, before) => tickText(locale, days[i], grain, before === undefined ? undefined : days[before]),
        ordered: true,
      };
      const about = start && end ? (i: number) => days[i].slice(0, 10) >= start && days[i].slice(0, 10) < end : undefined;
      // Columns that there is no room for become a line: every period is there either way.
      // A share of income is read against nothing at all, and not against its lowest month.
      const drawn = points.some((p) => p[1] !== null) ? cartesian(input, form === "area" ? "area" : form === "line" || !fits(points.length, width) ? "line" : "bar", width, height, { along, about, zero: true }) : word(locale, "no_data");
      if (typeof drawn === "string" || !against) return drawn;
      return { ...drawn, stops: drawn.stops.map((s, i) => (points[i] ? { ...s, against: against(points[i][0]) } : s)) };
    },
    [input, points, form, grain, start, end, against, locale],
  );
  return <Frame draw={draw} name={name} locale={locale} caption={caption} measure={config?.yAxisLabel ? null : measure} height={height} fill={fill} text={text} scale={scale} print={print} />;
}
