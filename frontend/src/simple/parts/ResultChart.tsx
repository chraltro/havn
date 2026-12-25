import { useLayoutEffect, useRef, useState, type PointerEvent } from "react";
import { niceScale } from "../../chartUtils";
import { useCopy } from "../context";
import { figures, measured, period, sentence, whole } from "../format";
import { columnLabel } from "../strings";
import type { Chart, Headline, Locale, Table } from "../types";

const HEIGHT = 220;
const PLOT = { left: 72, right: 4, top: 8, bottom: 28 };
const TOP = 10;
const LABEL_PX = 68;

export function axisNumber(locale: Locale, v: number) {
  return new Intl.NumberFormat(locale === "nb" ? "nb-NO" : "en-GB", {
    notation: "compact",
    maximumSignificantDigits: 3,
  }).format(v);
}

/** A period short enough for the axis; the year only where it is news. */
export function tick(locale: Locale, v: string, grain: string | null, before?: string) {
  if (grain !== "month") return period(locale, v, grain === "week" ? "day" : grain);
  const d = new Date(Date.UTC(+v.slice(0, 4), +v.slice(5, 7) - 1, 1));
  const tag = locale === "nb" ? "nb-NO" : "en-GB";
  const year = v.slice(0, 4) !== before?.slice(0, 4) ? ({ year: "numeric" } as const) : {};
  return new Intl.DateTimeFormat(tag, { month: "short", ...year, timeZone: "UTC" }).format(d);
}

export function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => el.clientWidth && setWidth(el.clientWidth);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  return [ref, width] as const;
}

function OverTime({ headline, name, line }: { headline: Headline; name: string; line: boolean }) {
  const { locale, t } = useCopy();
  const [ref, width] = useWidth();
  const [at, setAt] = useState<number | null>(null);
  const points = headline.periods.filter((p): p is [string, number] => p[1] !== null).reverse();
  const values = points.map((p) => p[1]);
  const { min, max, ticks } = niceScale(Math.min(0, ...values), Math.max(0, ...values), 4);
  const inner = { w: width - PLOT.left - PLOT.right, h: HEIGHT - PLOT.top - PLOT.bottom };
  const band = inner.w / points.length;
  const x = (i: number) => PLOT.left + band * (i + 0.5);
  const y = (v: number) => PLOT.top + inner.h * (1 - (v - min) / (max - min));
  const thick = Math.max(2, Math.min(24, band - 2));
  const every = Math.max(1, Math.ceil(LABEL_PX / band));
  const lastIndex = points.length - 1;
  // At rest the chart reads the period the figure above is about.
  const own = points.findIndex((p) => p[0] === headline.period);
  const read = at ?? (own < 0 ? lastIndex : own);
  const highest = values.indexOf(Math.max(...values));

  const move = (e: PointerEvent<SVGSVGElement>) => {
    const px = e.clientX - e.currentTarget.getBoundingClientRect().left - PLOT.left;
    setAt(Math.max(0, Math.min(lastIndex, Math.floor(px / band))));
  };

  // Labels count back from the newest, which is the one most figures are about.
  const labelled = points.map((_, i) => i).filter((i) => (lastIndex - i) % every === 0);

  return (
    <figure className="sv-chart" ref={ref}>
      <figcaption aria-hidden="true">
        {t("chart.at", { period: sentence(period(locale, points[read][0], headline.grain)), value: measured(locale, points[read][1], headline.unit) })}
      </figcaption>
      <svg
        width={width}
        height={HEIGHT}
        role="img"
        aria-label={t("chart.label", {
          name,
          max: measured(locale, values[highest], headline.unit),
          at: period(locale, points[highest][0], headline.grain),
        })}
        onPointerMove={move}
        onPointerDown={move}
        onPointerLeave={() => setAt(null)}
      >
        {ticks.map((v: number) => (
          <g key={v}>
            <line x1={PLOT.left} x2={width - PLOT.right} y1={y(v)} y2={y(v)} className={v === 0 ? "sv-axis" : "sv-grid"} />
            <text x={PLOT.left - 10} y={y(v)} dy="0.32em" textAnchor="end">
              {axisNumber(locale, v)}
            </text>
          </g>
        ))}
        {line ? (
          <>
            <path className="sv-path" d={points.map((p, i) => `${i ? "L" : "M"}${x(i)} ${y(p[1])}`).join("")} />
            <circle className="sv-dot" cx={x(read)} cy={y(points[read][1])} r={5} />
          </>
        ) : (
          points.map((p, i) => (
            <rect
              key={p[0]}
              className={i === read ? "sv-column sv-column-read" : "sv-column"}
              x={x(i) - thick / 2}
              width={thick}
              y={Math.min(y(p[1]), y(0))}
              height={Math.max(1, Math.abs(y(p[1]) - y(0)))}
            />
          ))
        )}
        {labelled.map((i, n) => (
          <text key={i} x={x(i)} y={HEIGHT - 8} textAnchor={i === lastIndex ? "end" : "middle"} dx={i === lastIndex ? band / 2 : 0}>
            {tick(locale, points[i][0], headline.grain, n ? points[labelled[n - 1]][0] : undefined)}
          </text>
        ))}
      </svg>
    </figure>
  );
}

function Largest({ table, chart }: { table: Table; chart: Chart }) {
  const { locale, t } = useCopy();
  const label = table.columns.findIndex((c) => c.name === chart.x);
  const value = table.columns.findIndex((c) => c.name === chart.y);
  if (label < 0 || value < 0) return null;
  const rows = table.rows
    .filter((r) => typeof r[value] === "number")
    .sort((a, b) => b[value] - a[value])
    .slice(0, TOP);
  if (rows.length < 2) return null;
  const write = figures(locale, rows.map((r) => r[value]));
  const most = Math.max(...rows.map((r) => Math.abs(r[value]))) || 1;
  return (
    <figure className="sv-chart">
      {table.row_count > rows.length && (
        <figcaption>{t("chart.top", { shown: rows.length, total: whole(locale, table.row_count) })}</figcaption>
      )}
      <ol className="sv-bars">
        {rows.map((r, i) => (
          <li key={i}>
            <span className="sv-bar-name">{r[label] === null ? t("value.none") : String(r[label])}</span>
            <span className="sv-bar-track" aria-hidden="true">
              <span style={{ width: `${(Math.abs(r[value]) / most) * 100}%` }} />
            </span>
            <span className="sv-num">{write(r[value])}</span>
          </li>
        ))}
      </ol>
    </figure>
  );
}

/** One series: over time when the answer has periods, else the largest rows. */
export default function ResultChart({ headline, table, chart }: { headline: Headline | null; table: Table; chart: Chart | null }) {
  const { locale } = useCopy();
  if (headline && headline.periods.length > 1) {
    if (headline.periods.every((p) => p[1] === null)) return null;
    const label = table.columns.find((c) => c.name === headline.metric)?.label;
    const name = columnLabel(locale, headline.metric, label).toLowerCase();
    return <OverTime headline={headline} name={name} line={chart?.type === "line"} />;
  }
  return chart && !headline?.grain ? <Largest table={table} chart={chart} /> : null;
}
