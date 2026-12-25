import { useCallback, useMemo } from "react";
import { cartesian } from "./Cartesian";
import type { Along } from "./columns";
import { periodText, tickText, valueText, axisText, type Locale } from "./format";
import Frame from "./Frame";
import type { Input } from "./plot";
import { word } from "./words";

export type Point = [day: string, value: number | null];

export interface TimeChartProps {
  /** Oldest first, as [first day, number]; null where there is no number, which leaves a gap. */
  points: Point[];
  form: "columns" | "line";
  /** What one point covers: "day", "week", "month", "quarter", "year". */
  grain?: string | null;
  /** What the numbers count: "%", "dager". */
  unit?: string | null;
  /** The points the page is about, from `start` up to, not including, `end`. The rest stand back. */
  marked?: { start: string; end: string } | null;
  /** What the numbers are, for a reader who cannot see the chart. */
  name: string;
  caption?: string;
  locale: Locale;
  /** In pixels. With `fill` it is the least, and the chart takes the room its frame has. */
  height?: number;
  fill?: boolean;
  /** Size of the text on the axes in pixels. */
  text?: number;
  /** Width in pixels on paper. An A4 page's text is about 680 wide. */
  print?: number;
}

/** One series over time, for a page that knows its periods and its unit. */
export default function TimeChart({ points, form, grain, unit, marked, name, caption, locale, height = 220, fill = false, text = 12.5, print = 680 }: TimeChartProps) {
  const { start, end } = marked ?? {};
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
      config: {},
      locale,
      num: { value: (v) => valueText(locale, v, unit), axis: (v, step) => axisText(locale, v, step) },
      name,
      text,
      paint: () => () => "var(--havn-accent)",
    }),
    [points, locale, unit, name, text],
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
      // A share of income is read against nothing at all, and not against its lowest month.
      return points.some((p) => p[1] !== null) ? cartesian(input, form === "line" ? "line" : "bar", width, height, { along, about, zero: true }) : word(locale, "no_data");
    },
    [input, points, form, grain, start, end, locale],
  );
  return <Frame draw={draw} name={name} locale={locale} caption={caption} height={height} fill={fill} text={text} print={print} />;
}
