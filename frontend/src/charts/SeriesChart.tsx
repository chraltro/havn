import { useCallback, useMemo, useRef } from "react";
import { cartesian, fits, panelled, without, type Panel, type Series } from "./Cartesian";
import type { Along } from "./columns";
import { periodText, tickText, type Locale } from "./format";
import type { Left } from "./fold";
import Frame from "./Frame";
import { useScale, useSteadyOrder } from "./onPage";
import type { Input } from "./plot";
import { isShare } from "../table/totals";
import { useDressed } from "./brand";
import { coin, colorsOf, slotsOf, numbersOf, restColor, usualText } from "./style";
import type { ChartConfig } from "./types";
import { word } from "./words";

export interface SeriesOf {
  name: string;
  /** What it counts: "%", "dager". */
  unit?: string | null;
  /** Series that can be read against one axis share a panel. */
  panel: number;
  mark: "column" | "line" | "area" | "stack";
  /** Read against a scale of its own on the right of its panel. */
  axis?: "right";
  /** What is left when the others are taken away: grey, and never one of them. */
  rest?: boolean;
}

export interface SeriesChartProps {
  /** Oldest first over time. What stands along the axis, and a number per series; null where there is none. */
  rows: [string, ...(number | null)[]][];
  series: SeriesOf[];
  /** What one place along the axis covers. Without it the places are names. */
  grain?: string | null;
  /** Pieces as shares of their whole. */
  shares?: boolean;
  /** Stacks as areas, also where there is room for columns. */
  areas?: boolean;
  /** What the series are names of, when other charts on the page may have the same ones: each keeps its colour. */
  kind?: string | null;
  /** The places the page is about, from `start` up to, not including, `end`. */
  marked?: { start: string; end: string } | null;
  name: string;
  /** What someone has said of its colours, lines and axes. Colours are by the name of the series. */
  config?: ChartConfig | null;
  /** What the series called the rest is made of, with a row per place. */
  left?: Left | null;
  caption?: string;
  /** What the numbers are, where the title does not say it and the series are names. */
  measure?: string | null;
  locale: Locale;
  height?: number;
  fill?: boolean;
  text?: number;
  print?: number;
  /** Called with the place along the axis that was clicked, as it stands in `rows`. */
  onPick?: (place: string, part?: string) => void;
}

const NOTHING: ChartConfig = {};

/** Several series over time or per name, for a page that knows their units. A panel for each kind of number. */
export default function SeriesChart({ rows: asked, series: parts, kind, grain, shares, areas, marked, name, config: given, left, caption, measure, locale, height = 240, fill = false, text: usual = usualText(), print = 680, onPick }: SeriesChartProps) {
  const slots = useRef(new Map<string, number>());
  const order = useSteadyOrder(parts.map((s) => s.name), parts.find((s) => s.rest)?.name);
  const [rows, series] = useMemo(
    () => [asked.map((r) => [r[0], ...order.map((i) => r[i + 1])] as typeof r), order.map((i) => parts[i])],
    [asked, parts, order],
  );
  const { start, end } = marked ?? {};
  const look = useDressed(given) ?? NOTHING;
  const scale = useScale(look.textSize);
  const text = usual * scale;
  const drawn = useMemo<Series[]>(() => {
    const own = series.filter((s) => !s.rest).map((s) => s.name);
    const colors = colorsOf(look, kind ? slotsOf(kind, own) : slots.current, own);
    return series.map((s, i) => ({
      name: s.name,
      color: s.rest ? restColor(look, s.name) : colors.get(s.name)!,
      values: rows.map((r) => (r[i + 1] as number | null) ?? null),
      num: numbersOf(locale, look, s.unit),
      percent: s.unit === "%",
    }));
  }, [rows, series, locale, look, kind]);
  const input = useMemo<Input>(
    () => ({
      columns: [grain ? word(locale, "period") : "", ...drawn.map((s) => s.name)],
      rows,
      cols: ["", ...drawn].map((_, index) => ({ name: "", index, isNumeric: index > 0, isTemporal: !index && !!grain, isText: !index && !grain, uniqueValues: rows.length })),
      x: 0,
      y: drawn.map((_, i) => i + 1),
      config: look,
      locale,
      num: numbersOf(locale, look, series[0]?.unit),
      name,
      text,
      rest: series.find((s) => s.rest)?.name,
      left,
      paint: () => (n) => drawn.find((s) => s.name === n)!.color,
    }),
    [rows, drawn, series, grain, locale, name, text, look, left],
  );
  const draw = useCallback(
    (width: number, tall: number) => {
      if (!drawn.some((s) => s.values.some((v) => v !== null))) return word(locale, "no_data");
      const places = rows.map((r) => r[0]);
      const names = places.map((p) => p || word(locale, "none"));
      const along: Along = grain
        ? {
            raw: places,
            full: places.map((d) => periodText(locale, d, grain)),
            tick: (i, before) => tickText(locale, places[i], grain, before === undefined ? undefined : places[before]),
            ordered: true,
          }
        : { raw: places.map((p) => p || null), full: names, tick: (i) => names[i], ordered: false };
      const about = grain && start && end ? (i: number) => places[i].slice(0, 10) >= start && places[i].slice(0, 10) < end : undefined;
      const beside = Math.max(...drawn.map((_, i) => series.filter((s) => s.panel === series[i].panel && s.mark === "column").length));
      // Columns that there is no room for become lines, and stacks an area: every period is there either way.
      const room = !grain || fits(rows.length, width, beside);
      const line = (i: number) => series[i].mark === "line" || series[i].mark === "area" || !room;
      const area = series.every((s) => s.mark === "area");
      const panels = [...new Set(series.map((s) => s.panel))];
      const right = series.some((s) => s.axis === "right");
      if (series.every((s) => s.mark === "stack")) return cartesian(input, room && !areas ? (shares ? "stacked100" : "stacked") : shares ? "stacked100_area" : "stacked_area", width, tall, { along, about });
      if (!right && panels.length === 1 && series.every((_, i) => line(i) === line(0))) {
        const made = cartesian(input, area ? "area" : line(0) ? "line" : "bar", width, tall, { along, about, zero: true });
        // Somebody chose columns beside each other and gets lines: it says why.
        return !room && beside > 1 && typeof made !== "string" ? { ...made, note: [made.note, word(locale, "no_room")].filter(Boolean).join(" ") } : made;
      }
      return panelled(
        input,
        panels.map<Panel>((p, at) => {
          const all = drawn.filter((_, i) => series[i].panel === p);
          const aside = all.filter((s) => series[drawn.indexOf(s)].axis === "right");
          const own = all.filter((s) => !aside.includes(s));
          // Two scales beside each other: each says what it counts in.
          const named = (list: typeof drawn) =>
            list
              .map((s) => {
                const { unit } = series[drawn.indexOf(s)];
                const said = unit === "%" ? unit : (coin(look) ?? unit);
                const has = said && (s.name.includes(said) || (said === "%" && isShare(s.name)));
                return s.name + (said && !has ? ` (${said})` : "");
              })
              .join(", ");
          return {
            bars: own.filter((s) => !line(drawn.indexOf(s))),
            lines: own.filter((s) => line(drawn.indexOf(s))),
            area,
            title: panels.length > 1 || aside.length ? named(own) : look.yAxisLabel || coin(look),
            right: aside.length ? { lines: aside, title: named(aside) } : undefined,
            zero: true,
            room: at ? 2 : 3,
            // A line at a value and an end of the axis are about the first kind of number.
            config: at ? without(look) : look,
          };
        }),
        width,
        tall,
        { along, about },
      );
    },
    [input, drawn, series, rows, grain, shares, start, end, locale, look, areas],
  );
  return <Frame draw={draw} name={name} locale={locale} caption={caption} measure={look.yAxisLabel ? null : measure} legend={look.showLegend} legendAt={look.legendPosition} height={height} fill={fill} text={text} scale={scale} print={print} onPick={onPick && ((raw, part) => onPick(String(raw ?? ""), part))} />;
}
