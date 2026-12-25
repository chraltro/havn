import { useState, type KeyboardEvent, type PointerEvent } from "react";
import { axisText, periodText, tickText, valueText, type Locale } from "./format";
import { zeroScale } from "./scale";
import Tooltip from "./Tooltip";
import { useSize } from "./useSize";
import { word } from "./words";
import "./charts.css";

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

/** One series over time. */
export default function TimeChart({
  points,
  form,
  grain,
  unit,
  marked,
  name,
  caption,
  locale,
  height: least = 220,
  fill = false,
  text = 12.5,
  print = 680,
}: TimeChartProps) {
  const [ref, width, room] = useSize<HTMLDivElement>(print);
  const [at, setAt] = useState<number | null>(null);
  const known = points.flatMap(([, v], i) => (v === null ? [] : [i]));
  if (!known.length) return <p className="hv-chart hv-empty">{word(locale, "no_data")}</p>;

  const height = fill ? Math.max(least, room) : least;
  const values = known.map((i) => points[i][1]!);
  const { min, max, ticks, step } = zeroScale(values, height < 160 ? 3 : 4);
  const labels = ticks.map((v) => axisText(locale, v, step));
  const plot = {
    left: Math.ceil(Math.max(...labels.map((l) => l.length)) * text * 0.6) + 12,
    right: form === "line" ? 6 : 2,
    top: Math.ceil(text * 0.6) + 1,
    bottom: Math.ceil(text * 1.9),
  };
  const inner = { w: Math.max(1, width - plot.left - plot.right), h: Math.max(1, height - plot.top - plot.bottom) };
  const band = inner.w / points.length;
  const x = (i: number) => plot.left + band * (i + 0.5);
  const y = (v: number) => plot.top + inner.h * (1 - (v - min) / (max - min));
  const thick = Math.max(2, Math.min(24 * (text / 12.5), band - 2));
  const last = points.length - 1;
  const every = Math.max(1, Math.ceil((text * 5.4) / band));
  // Labels count back from the newest, which is the one a reader looks for first.
  const labelled = points.map((_, i) => i).filter((i) => (last - i) % every === 0);
  const about = (day: string) => !marked || (day.slice(0, 10) >= marked.start && day.slice(0, 10) < marked.end);
  const highest = known[values.indexOf(Math.max(...values))];
  const newest = known[known.length - 1];

  const point = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - box.left) / (box.width || 1)) * width - plot.left;
    setAt(Math.max(0, Math.min(last, Math.floor(px / band))));
  };
  const keys = (e: KeyboardEvent) => {
    const to = { ArrowLeft: (at ?? last + 1) - 1, ArrowRight: (at ?? last - 1) + 1, Home: 0, End: last }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    e.stopPropagation();
    setAt(Math.max(0, Math.min(last, to)));
  };

  const line = points
    .map(([, v], i) => (v === null ? "" : `${i && points[i - 1][1] !== null ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`))
    .join("");
  const readValue = at === null ? null : points[at][1];
  return (
    <figure className={fill ? "hv-chart hv-fill" : "hv-chart"}>
      {caption && <figcaption>{caption}</figcaption>}
      <div className="hv-plot" ref={ref} style={{ minHeight: least }}>
        <svg
          width={width}
          height={height}
          viewBox={`0 0 ${width} ${height}`}
          style={{ fontSize: text }}
          role="img"
          aria-label={word(locale, "over_time", {
            name,
            from: periodText(locale, points[0][0], grain),
            to: periodText(locale, points[last][0], grain),
            max: valueText(locale, points[highest][1]!, unit),
            at: periodText(locale, points[highest][0], grain),
          })}
          tabIndex={0}
          onPointerMove={point}
          onPointerDown={point}
          onPointerLeave={() => setAt(null)}
          onFocus={(e) => e.currentTarget.matches(":focus-visible") && setAt(newest)}
          onBlur={() => setAt(null)}
          onKeyDown={keys}
        >
          {ticks.map((v, i) => (
            <g key={v}>
              <line x1={plot.left} x2={width} y1={y(v)} y2={y(v)} className={v === 0 ? "hv-axis" : "hv-grid"} />
              <text x={plot.left - 8} y={y(v)} dy="0.32em" textAnchor="end">
                {labels[i]}
              </text>
            </g>
          ))}
          {form === "line" ? (
            <>
              {at !== null && <line className="hv-cross" x1={x(at)} x2={x(at)} y1={plot.top} y2={plot.top + inner.h} />}
              <path className="hv-line" d={line} />
              {points.map(([day, v], i) => {
                if (v === null) return null;
                // A number between two gaps has no line to stand on.
                const alone = (points[i - 1]?.[1] ?? null) === null && (points[i + 1]?.[1] ?? null) === null;
                const shown = at === i || alone || (marked ? about(day) : at === null && i === newest);
                return shown && <circle key={day} className="hv-dot" cx={x(i)} cy={y(v)} r={text * 0.36} />;
              })}
            </>
          ) : (
            points.map(([day, v], i) => {
              if (v === null) return null;
              const top = Math.min(y(v), y(0));
              const tall = Math.max(1, Math.abs(y(v) - y(0)));
              const quiet = at === null ? !about(day) : at !== i;
              return <path key={day} className={quiet ? "hv-mark hv-quiet" : "hv-mark"} d={bar(x(i) - thick / 2, top, thick, tall, v < 0)} />;
            })
          )}
          {labelled.map((i, n) => {
            // The newest label would run out over the edge when its column is narrow.
            const wide = band >= text * 5.4;
            return (
              <text key={i} x={i === last && !wide ? width : x(i)} y={height - text * 0.4} textAnchor={i === last && !wide ? "end" : "middle"}>
                {tickText(locale, points[i][0], grain, n ? points[labelled[n - 1]][0] : undefined)}
              </text>
            );
          })}
        </svg>
        {at !== null && (
          <Tooltip x={x(at)} y={readValue === null ? plot.top : Math.min(y(readValue), y(0))} width={width}>
            <b>{readValue === null ? word(locale, "no_number") : valueText(locale, readValue, unit)}</b>
            <span>{periodText(locale, points[at][0], grain)}</span>
          </Tooltip>
        )}
      </div>
      <table className="hv-sr">
        <caption>{name}</caption>
        <thead>
          <tr>
            <th scope="col">{word(locale, "period")}</th>
            <th scope="col">{word(locale, "value")}</th>
          </tr>
        </thead>
        <tbody>
          {points.map(([day, v]) => (
            <tr key={day}>
              <th scope="row">{periodText(locale, day, grain)}</th>
              <td>{v === null ? word(locale, "no_number") : valueText(locale, v, unit)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}

/** A column with its far end rounded and its foot square on the baseline. */
export function bar(x: number, y: number, w: number, h: number, down = false, round = 4): string {
  const r = Math.min(round, w / 2, h);
  return down
    ? `M${x} ${y}h${w}v${h - r}q0 ${r} ${-r} ${r}h${2 * r - w}q${-r} 0 ${-r} ${-r}z`
    : `M${x} ${y + h}v${r - h}q0 ${-r} ${r} ${-r}h${w - 2 * r}q${r} 0 ${r} ${r}v${h - r}z`;
}
