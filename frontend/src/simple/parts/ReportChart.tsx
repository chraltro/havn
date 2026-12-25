import { useEffect, useState } from "react";
import { flushSync } from "react-dom";
import { niceScale } from "../../chartUtils";
import { useCopy } from "../context";
import { measured, period } from "../format";
import { axisNumber, tick, useWidth } from "./ResultChart";

const HEIGHT = 200;
const PLOT = { left: 72, right: 4, top: 8, bottom: 28 };
const LABEL_PX = 68;

/** The width to draw at: the page's own, and `print` while it is printed. */
function useDrawnWidth(print: number) {
  const [ref, width] = useWidth();
  const [printing, setPrinting] = useState(false);
  useEffect(() => {
    // The browser takes its picture of the page as soon as these return.
    const before = () => flushSync(() => setPrinting(true));
    const after = () => setPrinting(false);
    window.addEventListener("beforeprint", before);
    window.addEventListener("afterprint", after);
    return () => {
      window.removeEventListener("beforeprint", before);
      window.removeEventListener("afterprint", after);
    };
  }, []);
  return [ref, printing ? print : width] as const;
}

interface Props {
  /** Oldest first, as [first day, number]; null where there is no number, which leaves a gap. */
  points: [string, number | null][];
  form: "columns" | "line";
  /** What one point covers: "month", "quarter", "year". */
  grain: string;
  /** What the numbers count: "%", "dager". */
  unit?: string | null;
  /** The points in colour: from `start` up to, and without, `end`. */
  marked: { start: string; end: string };
  /** What the numbers are, for a reader who cannot see the chart. */
  name: string;
  caption?: string;
  /** Width in pixels on paper; the default is about the text width of an A4 page. */
  print?: number;
}

/** One series over time with a stretch of it marked. */
export default function ReportChart({ points, form, grain, unit, marked, name, caption, print = 680 }: Props) {
  const { locale, t } = useCopy();
  const [ref, width] = useDrawnWidth(print);
  const values = points.map((p) => p[1]).filter((v): v is number => v !== null);
  const { min, max, ticks } = niceScale(Math.min(0, ...values), Math.max(0, ...values), 4);
  const inner = { w: width - PLOT.left - PLOT.right, h: HEIGHT - PLOT.top - PLOT.bottom };
  const band = inner.w / points.length;
  const x = (i: number) => PLOT.left + band * (i + 0.5);
  const y = (v: number) => PLOT.top + inner.h * (1 - (v - min) / (max - min));
  const thick = Math.max(2, Math.min(24, band - 2));
  const every = Math.max(1, Math.ceil(LABEL_PX / band));
  const last = points.length - 1;
  const inPeriod = (day: string) => day.slice(0, 10) >= marked.start && day.slice(0, 10) < marked.end;
  const highest = points.findIndex((p) => p[1] === Math.max(...values));
  const labelled = points.map((_, i) => i).filter((i) => (last - i) % every === 0);

  return (
    <figure className="sv-chart" ref={ref}>
      {caption && <figcaption>{caption}</figcaption>}
      <svg
        width={width}
        height={HEIGHT}
        viewBox={`0 0 ${width} ${HEIGHT}`}
        role="img"
        aria-label={t("report.chart_label", {
          name,
          from: period(locale, points[0][0], grain),
          to: period(locale, points[last][0], grain),
          max: measured(locale, points[highest][1]!, unit),
          at: period(locale, points[highest][0], grain),
        })}
      >
        {ticks.map((v: number) => (
          <g key={v}>
            <line x1={PLOT.left} x2={width - PLOT.right} y1={y(v)} y2={y(v)} className={v === 0 ? "sv-axis" : "sv-grid"} />
            <text x={PLOT.left - 10} y={y(v)} dy="0.32em" textAnchor="end">
              {axisNumber(locale, v)}
            </text>
          </g>
        ))}
        {form === "line" && (
          <path
            className="sv-path"
            d={points.map(([, v], i) => (v === null ? "" : `${i && points[i - 1][1] !== null ? "L" : "M"}${x(i)} ${y(v)}`)).join("")}
          />
        )}
        {points.map(([day, v], i) => {
          if (v === null) return null;
          if (form === "line") {
            // A number between two gaps has no line to stand on.
            const alone = (points[i - 1]?.[1] ?? null) === null && (points[i + 1]?.[1] ?? null) === null;
            return inPeriod(day) || alone ? <circle key={day} className="sv-dot" cx={x(i)} cy={y(v)} r={5} /> : null;
          }
          return (
            <rect
              key={day}
              className={inPeriod(day) ? "sv-column sv-column-read" : "sv-column"}
              x={x(i) - thick / 2}
              width={thick}
              y={Math.min(y(v), y(0))}
              height={Math.max(1, Math.abs(y(v) - y(0)))}
            />
          );
        })}
        {labelled.map((i, n) => (
          <text key={i} x={x(i)} y={HEIGHT - 8} textAnchor={i === last ? "end" : "middle"} dx={i === last ? band / 2 : 0}>
            {tick(locale, points[i][0], grain, n ? points[labelled[n - 1]][0] : undefined)}
          </text>
        ))}
      </svg>
    </figure>
  );
}
