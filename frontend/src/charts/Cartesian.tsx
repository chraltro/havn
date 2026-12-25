import type { ReactNode } from "react";
import { numberIn, type Along } from "./columns";
import { number } from "./format";
import type { Drawing, Key, Stop } from "./Frame";
import { bar, cut, gridStyle, height as heightIn, lying, names, pairs, roles, under, Values, wide, widest, type Box, type Input } from "./plot";
import { niceScale, zeroScale, type Scale } from "./scale";
import { inkOn } from "./style";
import type { ChartConfig } from "./types";
import { word } from "./words";

/*
 * Charts with a value axis. Each function works one chart out for one size
 * and says in words what it needs when the columns do not fit it.
 */

export interface Series {
  name: string;
  color: string;
  values: (number | null)[];
}

export type Kind = "bar" | "line" | "dots" | "area" | "stacked" | "stacked100" | "stacked_area";

export interface Options {
  /** The axis below, when the page knows its periods better than the column tells. */
  along?: Along;
  /** The places the page is about. The rest stand back. */
  about?: (i: number) => boolean;
  /** Never cut the value axis off above zero. */
  zero?: boolean;
  label?: string;
}

/** Columns closer than this run together. */
const LEAST_BAND = 4;
const THICKEST = 32;

export function seriesOf(input: Input): Series[] {
  const paint = input.paint(input.y.map((ci) => input.columns[ci]));
  return input.y.map((ci) => ({ name: input.columns[ci], color: paint(input.columns[ci]), values: input.rows.map((r) => numberIn(r[ci])) }));
}

const share = (input: Input, part: number, whole: number) =>
  whole ? number(input.locale, part / whole, { style: "percent", maximumFractionDigits: Math.abs(part / whole) < 0.1 ? 1 : 0 }) : "";

/** For an axis that the limits and lines of the chart are not about. */
export const without = (config: ChartConfig): ChartConfig => ({ ...config, referenceLines: null, referenceBands: null, yMin: null, yMax: null });

/** A scale over the numbers and what the page draws across them, between the limits it sets. */
export function scaleFor(values: number[], config: ChartConfig, height: number, zero: boolean): Scale {
  const found = around(values, config, height, zero);
  const min = numberIn(config.yMin) ?? found.min;
  const max = numberIn(config.yMax) ?? found.max;
  if ((min === found.min && max === found.max) || min >= max) return found;
  const { step, ticks } = niceScale(min, max, height < 160 ? 3 : 4);
  return { min, max, step, ticks: ticks.filter((v) => v >= min && v <= max) };
}

function around(values: number[], config: ChartConfig, height: number, zero: boolean): Scale {
  const lines = (config.referenceLines ?? []).map((l) => numberIn(l.value));
  const bands = (config.referenceBands ?? []).flatMap((b) => [numberIn(b.from), numberIn(b.to)]);
  const all = [...values, ...[...lines, ...bands].filter((v) => v !== null)];
  const wanted = height < 160 ? 3 : 4;
  if (zero) return zeroScale(all, wanted);
  let [min, max] = [Infinity, -Infinity];
  for (const v of all) {
    if (v < min) min = v;
    if (v > max) max = v;
  }
  // A line that never leaves a narrow band far from zero is flat on an axis that starts there.
  const flat = min > 0 ? max - min < max * 0.25 : max < 0 && max - min < -min * 0.25;
  return flat ? niceScale(min, max, wanted) : zeroScale(all, wanted);
}

/** Room for the value axis, the names below and the titles. */
function frame(input: Input, width: number, height: number, labels: string[], n: number, a: Along, title?: string) {
  const { text, config } = input;
  const top = Math.ceil(text * 0.6) + 1 + (title ? Math.ceil(text * 1.7) : 0);
  let left = config.hideYLabels ? 2 : Math.ceil(widest(labels, text)) + 12;
  let below = under(a, Math.max(1, width - left - 2) / n, text, height, config.hideXLabels);
  if (below.reach > left) {
    left = Math.ceil(below.reach);
    below = under(a, Math.max(1, width - left - 2) / n, text, height, config.hideXLabels);
  }
  const foot = below.height + (config.xAxisLabel ? Math.ceil(text * 1.4) : 0);
  const box: Box = { left, top, w: Math.max(1, width - left - 2), h: Math.max(1, height - top - foot) };
  const band = box.w / n;
  return { box, band, x: (i: number) => box.left + band * (i + 0.5), below };
}

function Titles({ input, box, width, height, title }: { input: Input; box: Box; width: number; height: number; title?: string }) {
  const { text, config } = input;
  return (
    <>
      {title && (
        <text x={0} y={text} className="hv-title">
          {cut(title, width, text)}
        </text>
      )}
      {config.xAxisLabel && (
        <text x={box.left + box.w / 2} y={height - text * 0.35} textAnchor="middle" className="hv-title">
          {config.xAxisLabel}
        </text>
      )}
    </>
  );
}

/** Bands behind the marks and lines over them, at values the page chose. */
function References({ config, box, y, text, lines }: { config: ChartConfig; box: Box; y: (v: number) => number; text: number; lines: boolean }) {
  if (!lines) {
    return (config.referenceBands ?? []).map((b, i) => {
      const [from, to] = [numberIn(b.from), numberIn(b.to)];
      if (from === null || to === null) return null;
      const top = y(Math.max(from, to));
      return (
        <g key={i} style={{ color: b.color || "var(--hv-ink)" }}>
          <rect x={box.left} y={top} width={box.w} height={Math.max(1, y(Math.min(from, to)) - top)} fill="currentColor" opacity={0.12} />
          {b.label && (
            <text x={box.left + 6} y={top + text * 1.15}>
              {b.label}
            </text>
          )}
        </g>
      );
    });
  }
  return (config.referenceLines ?? []).map((l, i) => {
    const v = numberIn(l.value);
    if (v === null) return null;
    return (
      <g key={i}>
        <line x1={box.left} x2={box.left + box.w} y1={y(v)} y2={y(v)} stroke={l.color || "var(--hv-ink)"} strokeWidth={1.5} strokeDasharray={l.style === "solid" ? undefined : "6 4"} />
        {l.label && (
          <text x={box.left + box.w - 4} y={y(v) - 5} textAnchor="end" className="hv-halo">
            {l.label}
          </text>
        )}
      </g>
    );
  });
}

interface Marks {
  series: Series[];
  box: Box;
  band: number;
  x: (i: number) => number;
  y: (v: number) => number;
  at: number | null;
  about?: (i: number) => boolean;
  text: number;
}

function Columns({ series, band, x, y, at, about, text }: Marks) {
  const thick = Math.max(1, Math.min((THICKEST * text) / 12.5 / (series.length > 2 ? 1.6 : 1), (band * (series.length > 1 ? 0.84 : 0.72)) / series.length, band - 2));
  return series.map((s, si) =>
    s.values.map((v, i) => {
      if (v === null) return null;
      const top = Math.min(y(v), y(0));
      const left = x(i) + thick * (si - series.length / 2);
      const quiet = at === null ? about && !about(i) : at !== i;
      return (
        <path
          key={`${si} ${i}`}
          className={quiet ? "hv-mark hv-quiet" : "hv-mark"}
          style={{ "--hv-c": s.color } as object}
          d={bar(left, top, series.length > 1 ? Math.max(1, thick - 1.5) : thick, Math.max(1, Math.abs(y(v) - y(0))), v < 0)}
        />
      );
    }),
  );
}

/** Lines with gaps where there is no number. */
function Lines({ series, x, y, at, about, text, box }: Marks) {
  return (
    <>
      {at !== null && <line className="hv-cross" x1={x(at)} x2={x(at)} y1={box.top} y2={box.top + box.h} />}
      {series.map((s, si) => {
        const d = s.values.map((v, i) => (v === null ? "" : `${i && s.values[i - 1] !== null ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`)).join("");
        const newest = s.values.reduce((l, v, i) => (v === null ? l : i), -1);
        return (
          <g key={si} style={{ "--hv-c": s.color } as object}>
            <path className="hv-line" d={d} />
            {s.values.map((v, i) => {
              if (v === null) return null;
              // A number between two gaps has no line to stand on.
              const alone = (s.values[i - 1] ?? null) === null && (s.values[i + 1] ?? null) === null;
              const shown = at === i || alone || (about ? about(i) : at === null && i === newest);
              return shown && <circle key={i} className="hv-dot" cx={x(i)} cy={y(v)} r={text * 0.36} />;
            })}
          </g>
        );
      })}
    </>
  );
}

/** Numbers written at the marks, when the page asks for them and there is room. */
function dataLabels(input: Input, series: Series[], band: number, place: (si: number, i: number) => { x: number; y: number; room?: number } | null, ink?: (s: Series) => string): ReactNode {
  const { config, num, text } = input;
  if (!config.showDataLabels) return null;
  const size = text * 0.9;
  return series.map((s, si) =>
    s.values.map((v, i) => {
      if (v === null) return null;
      const sum = series.reduce((t, o) => t + Math.abs(o.values[i] ?? 0), 0);
      const part = share(input, Math.abs(v), sum);
      const label = config.dataLabelFormat === "percent" ? part : config.dataLabelFormat === "both" ? `${num.axis(v)} (${part})` : num.axis(v);
      const spot = place(si, i);
      if (!spot || (spot.room ?? size * 1.5) < size * 1.3 || (ink && wide(label, size) + 4 > band)) return null;
      return (
        <text key={`${si} ${i}`} x={spot.x} y={spot.y} textAnchor="middle" fontSize={size} className={ink ? undefined : "hv-halo"} style={{ fill: ink ? ink(s) : "var(--havn-text)" }}>
          {label}
        </text>
      );
    }),
  );
}

/** Where a number goes: over a mark, under its end, or in the middle of it. */
function labelAt(config: ChartConfig, v: number, y: (v: number) => number, text: number) {
  const place = config.dataLabelPosition || "above";
  if (place === "center") return (y(v) + y(0)) / 2 + text * 0.32;
  return (place === "above") === v >= 0 ? y(v) - text * 0.4 : y(v) + text * 1.1;
}

const fills = (series: Series[], form?: Key["form"]): Key[] | undefined => {
  if (series.length < 2) return undefined;
  const own = series.filter((s) => s.color !== "var(--hv-rest)");
  return own.map(({ name, color }) => ({ name, color, form }));
};

/** Series past the palette share one grey, and one line in the legend. */
const withRest = (input: Input, series: Series[], keys: Key[] | undefined): Key[] | undefined => {
  const rest = series.length - (keys?.length ?? series.length);
  return keys && rest > 0 ? [...keys, { name: word(input.locale, "others", { count: rest }), color: "var(--hv-rest)", form: keys[0]?.form }] : keys;
};

function describe(input: Input, a: Along, series: Series[], given?: string): string {
  const { locale, name, num, cols, x } = input;
  if (series.length > 1) return word(locale, "several", { name, series: series.map((s) => s.name).join(", ") });
  const { values } = series[0];
  const top = values.reduce<number>((best, v, i) => (v !== null && (best < 0 || v > values[best]!) ? i : best), -1);
  const said = given ?? (name || series[0].name);
  if (cols[x]?.isTemporal)
    return word(locale, "over_time", { name: said, from: a.full[0], to: a.full[a.full.length - 1], max: num.value(values[top]!), at: a.full[top] });
  return word(locale, "bars", { name: said, first: a.full[top], max: num.value(values[top]!) });
}

const tableOf = (input: Input, a: Along, series: Series[]) => ({
  head: [input.cols[input.x]?.isTemporal ? word(input.locale, "period") : (input.columns[input.x] ?? ""), ...series.map((s) => s.name)],
  rows: a.full.map((full, i) => [full, ...series.map((s) => (s.values[i] === null ? word(input.locale, "no_number") : input.num.value(s.values[i]!)))]),
});

/** What is read at place `i`. */
function reading(input: Input, series: Series[], i: number) {
  const { num, locale } = input;
  const text = (v: number | null) => (v === null ? word(locale, "no_number") : num.value(v));
  if (series.length === 1) return [{ value: text(series[0].values[i]) }];
  return series.map((s) => ({ name: s.name, value: text(s.values[i]), color: s.color }));
}

/** Columns, lines and areas, side by side or on top of each other. */
export function cartesian(input: Input, kind: Kind, width: number, height: number, options: Options = {}): Drawing | string {
  const { locale, num, config, text } = input;
  const stacks = kind === "stacked" || kind === "stacked100" || kind === "stacked_area";
  const columns = kind === "bar" || kind === "stacked" || kind === "stacked100";
  const all = options.along ?? names(input);
  const total = all.full.length;
  const n = columns ? Math.min(total, Math.max(1, Math.floor((width - 60) / LEAST_BAND))) : total;
  const a: Along = n < total ? { ...all, full: all.full.slice(0, n), raw: all.raw.slice(0, n) } : all;
  const series = seriesOf(input).map((s) => (n < total ? { ...s, values: s.values.slice(0, n) } : s));
  const known = series.flatMap((s) => s.values.filter((v) => v !== null));
  if (!known.length) return total ? word(locale, "need", { what: word(locale, "need_number") }) : word(locale, "no_data");

  // From where to where each piece of a stack goes. What is below zero is stacked downwards.
  const sums = a.full.map((_, i) => series.reduce((t, s) => t + Math.abs(s.values[i] ?? 0), 0));
  const pieces = series.map((s) => s.values.map(() => [0, 0] as [number, number]));
  if (stacks)
    a.full.forEach((_, i) => {
      let [up, down] = [0, 0];
      series.forEach((s, si) => {
        const v = kind === "stacked100" ? (sums[i] ? ((s.values[i] ?? 0) / sums[i]) * 100 : 0) : (s.values[i] ?? 0);
        if (v < 0) pieces[si][i] = [down, (down += v)];
        else pieces[si][i] = [up, (up += v)];
      });
    });

  const whole = kind === "stacked100";
  const spread = stacks ? pieces.flatMap((p) => p.flat()) : known;
  const scale = whole
    ? zeroScale([...spread.map((v) => Math.round(v * 1e6) / 1e6)], 4)
    : scaleFor(spread, config, height, (kind !== "line" && kind !== "dots") || !!options.zero);
  const labels = scale.ticks.map((v) => (whole ? number(locale, v / 100, { style: "percent" }) : num.axis(v, scale.step)));
  const title = config.yAxisLabel || (series.length === 1 && !options.along ? series[0].name : undefined);
  const { box, band, x, below } = frame(input, width, height, labels, n, a, title);
  const y = heightIn(box, scale);
  const thick = Math.max(1, Math.min(((config.showDataLabels ? 1.5 : 1) * THICKEST * text) / 12.5, band * 0.72));

  const stops: Stop[] = a.full.map((head, i) => {
    const lines = reading(input, series, i);
    if (whole) lines.forEach((l, si) => series[si].values[i] !== null && (l.value = `${share(input, series[si].values[i]!, sums[i])} (${l.value})`));
    if (stacks && !whole && series.length > 1) lines.push({ name: word(locale, "total"), value: num.value(series.reduce((t, s) => t + (s.values[i] ?? 0), 0)), color: "" });
    const tops = stacks ? pieces.map((p) => p[i][1]) : series.flatMap((s) => s.values[i] ?? []);
    const high = tops.length ? Math.max(...tops) : scale.max;
    return { x: x(i), y: tops.length ? Math.min(y(high), columns ? y(0) : Infinity) : box.top, head, lines, raw: a.raw[i] };
  });

  const marks = { series, box, band, x, y, about: options.about, text };
  const body = (at: number | null) => (
    <>
      <References config={config} box={box} y={y} text={text} lines={false} />
      <Values box={box} scale={scale} labels={labels} y={y} config={config} text={text} />
      {below.draw(x, box.top + box.h, width)}
      <Titles input={input} box={box} width={width} height={height} title={title} />
      {kind === "bar" && <Columns {...marks} at={at} />}
      {kind === "area" &&
        series.map((s, si) => (
          <path key={si} className="hv-area" style={{ "--hv-c": s.color } as object} d={areas(s.values, x, (_, v) => [y(v), y(0)])} />
        ))}
      {(kind === "line" || kind === "area") && <Lines {...marks} at={at} />}
      {kind === "dots" &&
        series.map((s, si) =>
          s.values.map((v, i) => v !== null && <circle key={`${si} ${i}`} className={at === i ? "hv-point hv-on" : "hv-point"} style={{ "--hv-c": s.color } as object} cx={x(i)} cy={y(v)} r={4} />),
        )}
      {kind === "stacked_area" && (
        <>
          {series.map((s, si) => (
            <path key={si} className="hv-piece" style={{ "--hv-c": s.color } as object} d={areas(s.values.map((v) => v ?? 0), x, (i) => [y(pieces[si][i][1]), y(pieces[si][i][0])])} />
          ))}
          {at !== null && <line className="hv-cross" x1={x(at)} x2={x(at)} y1={box.top} y2={box.top + box.h} />}
        </>
      )}
      {(kind === "stacked" || kind === "stacked100") &&
        a.full.map((_, i) => {
          const drawn = series.map((_, si) => si).filter((si) => pieces[si][i][0] !== pieces[si][i][1]);
          return drawn.map((si) => {
            const [from, to] = pieces[si][i];
            const tall = Math.abs(y(from) - y(to));
            const outer = !drawn.some((o) => o > si && Math.sign(pieces[o][i][1]) === Math.sign(to));
            // A hair of the page between the pieces, where they are tall enough to spare it.
            const gap = !outer && tall > 4 ? 1.5 : 0;
            const down = to < 0;
            return (
              <path
                key={`${si} ${i}`}
                className={at !== null && at !== i ? "hv-mark hv-quiet" : "hv-mark"}
                style={{ "--hv-c": series[si].color } as object}
                d={bar(x(i) - thick / 2, Math.min(y(from), y(to)) + (down ? 0 : gap), thick, Math.max(0.5, tall - gap), down, outer ? 4 : 0)}
              />
            );
          });
        })}
      <References config={config} box={box} y={y} text={text} lines />
      {stacks
        ? columns &&
          dataLabels(
            input,
            series,
            thick,
            (si, i) => {
              const [from, to] = pieces[si][i];
              return { x: x(i), y: (y(from) + y(to)) / 2 + text * 0.32, room: Math.abs(y(from) - y(to)) };
            },
            (s) => inkOn(s.color),
          )
        : dataLabels(input, series, band, (si, i) => {
            const each = columns ? Math.min((THICKEST * text) / 12.5 / (series.length > 2 ? 1.6 : 1), (band * 0.84) / series.length) : 0;
            return band / (columns ? series.length : 1) < text * 1.8 ? null : { x: x(i) + each * (si - (series.length - 1) / 2), y: labelAt(config, series[si].values[i]!, y, text) };
          })}
    </>
  );
  return {
    body,
    stops,
    find: (px) => (n ? Math.max(0, Math.min(n - 1, Math.floor((px - box.left) / band))) : null),
    label: describe(input, a, series, options.label),
    table: tableOf(input, a, series),
    keys: withRest(input, series, fills(series, kind === "line" || kind === "area" ? "line" : undefined)),
    note: n < total ? word(locale, "more_rows", { shown: n, total }) : undefined,
  };
}

/** The room between two edges, once for every run of numbers without a gap. */
function areas(values: (number | null)[], x: (i: number) => number, edges: (i: number, v: number) => [number, number]): string {
  const runs: number[][] = [];
  values.forEach((v, i) => {
    if (v === null) return;
    if (i && values[i - 1] !== null) runs[runs.length - 1].push(i);
    else runs.push([i]);
  });
  const point = (i: number, side: 0 | 1) => `${x(i).toFixed(1)} ${edges(i, values[i]!)[side].toFixed(1)}`;
  return runs.map((run) => `M${run.map((i) => point(i, 0)).join("L")}L${[...run].reverse().map((i) => point(i, 1)).join("L")}z`).join("");
}

/**
 * Columns with a line. Two numbers of different size get a panel each, one
 * above the other: a second axis would let the reader compare heights that
 * have nothing to do with each other.
 */
export function combo(input: Input, width: number, height: number): Drawing | string {
  const { locale, config, text, num } = input;
  const numeric = roles(input).numeric.filter((i) => i !== input.x);
  if (numeric.length < 2) return word(locale, "need", { what: word(locale, "need_two") });
  const all = seriesOf({ ...input, y: numeric });
  const chosen = all.filter((s) => config.comboBarColumns?.includes(s.name));
  const bars = chosen.length && chosen.length < all.length ? chosen : [all[0]];
  const lines = all.filter((s) => !bars.includes(s));
  const size = (list: Series[]) => list.reduce((m, s) => s.values.reduce<number>((n, v) => Math.max(n, Math.abs(v ?? 0)), m), 0);
  const [big, small] = [Math.max(size(bars), size(lines)), Math.min(size(bars), size(lines))];
  if (!big) return word(locale, "need", { what: word(locale, "need_number") });
  const apart = big > small * 4;
  const a = names(input);
  const n = a.full.length;

  const known = (list: Series[]) => list.flatMap((s) => s.values.filter((v) => v !== null));
  const scales = apart
    ? [scaleFor(known(bars), config, height * 0.55, true), scaleFor(known(lines), without(config), height * 0.3, false)]
    : [scaleFor(known(all), config, height, true)];
  const labels = scales.map((s) => s.ticks.map((v) => num.axis(v, s.step)));
  const { box, band, x, below } = frame(input, width, height, labels.flat(), n, a);
  const between = text * 1.7;
  const upper: Box = apart ? { ...box, h: (box.h - between) * 0.6 } : box;
  const lower: Box = apart ? { ...box, top: upper.top + upper.h + between, h: (box.h - between) * 0.4 } : box;
  const yBars = heightIn(upper, scales[0]);
  const yLines = apart ? heightIn(lower, scales[1]) : yBars;
  return {
    body: (at) => (
      <>
        <References config={config} box={upper} y={yBars} text={text} lines={false} />
        <Values box={upper} scale={scales[0]} labels={labels[0]} y={yBars} config={config} text={text} />
        {apart && <Values box={lower} scale={scales[1]} labels={labels[1]} y={yLines} config={config} text={text} />}
        {below.draw(x, box.top + box.h, width)}
        <Titles input={input} box={box} width={width} height={height} />
        <Columns series={bars} box={upper} band={band} x={x} y={yBars} at={at} text={text} />
        <Lines series={lines} box={lower} band={band} x={x} y={yLines} at={at} text={text} />
        <References config={config} box={upper} y={yBars} text={text} lines />
      </>
    ),
    stops: a.full.map((head, i) => ({
      x: x(i),
      y: Math.min(yBars(0), ...bars.flatMap((s) => (s.values[i] === null ? [] : [yBars(s.values[i]!)]))),
      head,
      lines: reading(input, [...bars, ...lines], i),
      raw: a.raw[i],
    })),
    find: (px) => (n ? Math.max(0, Math.min(n - 1, Math.floor((px - box.left) / band))) : null),
    label: describe(input, a, all),
    table: tableOf(input, a, all),
    keys: [...bars.map(({ name, color }) => ({ name, color })), ...lines.map(({ name, color }) => ({ name, color, form: "line" as const }))],
  };
}

const ROW = 22;

/** The height the bars need before they run together. */
export const lyingHeight = (input: Input): number => {
  const each = Math.max(ROW, input.y.length * 9 + 8);
  return input.rows.length * each + (input.y.length > 1 ? 30 : 8);
};

/** Bars that lie down, a row per name, so long names can be read. One series has its numbers at the bars and needs no axis. */
export function lyingBars(input: Input, width: number, height: number): Drawing | string {
  const { locale, num, text, config } = input;
  const a = names(input);
  const series = seriesOf(input);
  const known = series.flatMap((s) => s.values.filter((v) => v !== null));
  if (!known.length) return a.full.length ? word(locale, "need", { what: word(locale, "need_number") }) : word(locale, "no_data");
  const one = series.length === 1;
  const values = one ? series[0].values.map((v) => (v === null ? word(locale, "no_number") : num.value(v))) : [];
  const scale = zeroScale(known, 4);
  const labels = scale.ticks.map((v) => num.axis(v, scale.step));
  const min = one ? Math.min(0, ...known) : scale.min;
  const max = one ? Math.max(0, ...known) : scale.max;
  const left = Math.min(widest(a.full, text), width * 0.36) + 12;
  // A number stands past the end of its bar, on the side the bar points to.
  const past = one ? widest(values, text) + 10 : 14;
  const before = min < 0 && one ? past : 0;
  const box: Box = { left: left + before, top: 4, w: Math.max(1, width - left - before - (max > 0 || !one ? past : 4)), h: Math.max(1, height - 4 - (one ? 4 : text * 2)) };
  const x = (v: number) => box.left + (box.w * (v - min)) / (max - min || 1);
  const band = box.h / a.full.length;
  const each = Math.min(16, (band * (one ? 0.6 : 0.8)) / series.length);
  return {
    body: (at) => (
      <>
        {!one &&
          scale.ticks.map((v, i) => (
            <g key={v}>
              {config.showGridlines !== false && <line className="hv-grid" style={gridStyle(config)} x1={x(v)} x2={x(v)} y1={box.top} y2={box.top + box.h} />}
              <text x={x(v)} y={box.top + box.h + text * 1.35} textAnchor="middle">
                {labels[i]}
              </text>
            </g>
          ))}
        {a.full.map((name, i) => {
          const middle = box.top + band * (i + 0.5);
          const v = series[0].values[i];
          return (
            <g key={i}>
              <text x={left - 10} y={middle} dy="0.32em" textAnchor="end" className="hv-name">
                {wide(name, text) > left - 10 && <title>{name}</title>}
                {cut(name, left - 10, text)}
              </text>
              {series.map((s, si) => {
                const to = s.values[i];
                if (to === null) return null;
                const from = Math.min(x(0), x(to));
                return (
                  <path
                    key={si}
                    className={at !== null && at !== i ? "hv-mark hv-quiet" : "hv-mark"}
                    style={{ "--hv-c": s.color } as object}
                    d={lying(from, middle + each * (si - series.length / 2), Math.max(1, Math.abs(x(to) - x(0))), one ? each : Math.max(1, each - 1.5), to < 0)}
                  />
                );
              })}
              {one && (
                <text x={v !== null && v < 0 ? x(v) - 6 : x(v ?? 0) + 6} y={middle} dy="0.32em" textAnchor={v !== null && v < 0 ? "end" : "start"} className="hv-name">
                  {values[i]}
                </text>
              )}
            </g>
          );
        })}
        <line className="hv-axis" x1={x(0)} x2={x(0)} y1={box.top} y2={box.top + box.h} />
      </>
    ),
    stops: a.full.map((head, i) => ({ x: (x(0) + x(Math.max(...series.map((s) => s.values[i] ?? 0)))) / 2, y: box.top + band * i + 2, head, lines: reading(input, series, i), raw: a.raw[i] })),
    find: (_, py) => Math.max(0, Math.min(a.full.length - 1, Math.floor((py - box.top) / band))),
    label: describe({ ...input, cols: input.cols.map((c) => ({ ...c, isTemporal: false })) }, a, series),
    table: tableOf(input, a, series),
    keys: withRest(input, series, fills(series)),
  };
}

/** Additions and deductions one after the other. The last row is what they come to. */
export function waterfall(input: Input, width: number, height: number): Drawing | string {
  const { locale, num, text, config } = input;
  const found = pairs(input);
  if (!found) return word(locale, "need", { what: word(locale, "need_number") });
  const a = names({ ...input, x: found.label });
  const values = input.rows.map((r) => numberIn(r[found.value]) ?? 0);
  const n = values.length;
  let sum = 0;
  const steps = values.map((v, i) => (i === n - 1 ? [0, v] : [sum, (sum += v)]));
  const scale = scaleFor(steps.flat(), config, height, true);
  const labels = scale.ticks.map((v) => num.axis(v, scale.step));
  const { box, band, x, below } = frame(input, width, height, labels, n, a);
  // Room over the tallest column for its number.
  const y = heightIn({ ...box, top: box.top + text, h: Math.max(1, box.h - text) }, scale);
  const thick = Math.max(1, Math.min(48, band * 0.7));
  const color = (i: number) => (i === n - 1 ? "var(--hv-ink)" : values[i] < 0 ? "var(--hv-2)" : "var(--havn-accent)");
  const signed = values.map((v, i) => (i < n - 1 && v > 0 ? "+" : "") + num.value(v));
  const written = widest(signed, text) < band;
  return {
    body: (at) => (
      <>
        <Values box={box} scale={scale} labels={labels} y={y} config={config} text={text} />
        {below.draw(x, box.top + box.h, width)}
        <Titles input={input} box={box} width={width} height={height} title={config.yAxisLabel ?? undefined} />
        {steps.map(([from, to], i) => (
          <g key={i}>
            {i < n - 1 && <line className="hv-link" x1={x(i) - thick / 2} x2={x(i + 1) + thick / 2} y1={y(to)} y2={y(to)} />}
            <path
              className={at !== null && at !== i ? "hv-mark hv-quiet" : "hv-mark"}
              style={{ "--hv-c": config.seriesColors?.[a.full[i]] ?? color(i) } as object}
              d={bar(x(i) - thick / 2, Math.min(y(from), y(to)), thick, Math.max(1.5, Math.abs(y(from) - y(to))), to < from, 3)}
            />
            {written && (
              <text x={x(i)} y={Math.min(y(from), y(to)) - text * 0.4} textAnchor="middle" className="hv-name hv-halo">
                {signed[i]}
              </text>
            )}
          </g>
        ))}
      </>
    ),
    stops: a.full.map((head, i) => ({ x: x(i), y: Math.min(y(steps[i][0]), y(steps[i][1])), head, lines: [{ value: signed[i] }], raw: a.raw[i] })),
    find: (px) => Math.max(0, Math.min(n - 1, Math.floor((px - box.left) / band))),
    label: word(locale, "several", { name: input.name || input.columns[found.value], series: a.full.map((s, i) => `${s} ${signed[i]}`).join(", ") }),
    table: { head: [input.columns[found.label], input.columns[found.value]], rows: a.full.map((s, i) => [s, signed[i]]) },
  };
}

/** How many rows fall in each of a few round intervals. */
export function histogram(input: Input, width: number, height: number): Drawing | string {
  const { locale, num, text, config } = input;
  const { numeric } = roles(input);
  if (!numeric.length) return word(locale, "need", { what: word(locale, "need_number") });
  const column = numeric[0];
  const values = input.rows.flatMap((r) => numberIn(r[column]) ?? []);
  const lowest = values.reduce((m, v) => Math.min(m, v), Infinity);
  const highest = values.reduce((m, v) => Math.max(m, v), -Infinity);
  const bins = lowest === highest ? { min: lowest - 0.5, step: 1, ticks: [lowest - 0.5, lowest + 0.5] } : niceScale(lowest, highest, Math.max(5, Math.min(24, Math.ceil(Math.sqrt(values.length)))));
  const count = Array(bins.ticks.length - 1).fill(0) as number[];
  for (const v of values) count[Math.min(count.length - 1, Math.max(0, Math.floor((v - bins.min) / bins.step + 1e-9)))]++;
  const scale = scaleFor(count, without(config), height, true);
  // A count comes in whole numbers.
  const ticks = scale.ticks.filter(Number.isInteger);
  const labels = ticks.map((v) => number(locale, v));
  const edges = bins.ticks.map((v) => num.axis(v, bins.step));
  const color = input.paint([input.columns[column]])(input.columns[column]);
  const n = count.length;
  const title = config.yAxisLabel || word(locale, "count");
  const plain: Along = { raw: [], full: edges, tick: (i) => edges[i], ordered: true };
  const { box } = frame(input, width - widest(edges.slice(-1), text) / 2, height, labels, n, plain, title);
  const band = box.w / n;
  const y = heightIn(box, scale);
  const every = Math.max(1, Math.ceil((widest(edges, text) + text) / band));
  const range = (i: number) => word(locale, "zero_to", { from: edges[i], to: edges[i + 1] });
  return {
    body: (at) => (
      <>
        <Values box={box} scale={{ ...scale, ticks }} labels={labels} y={y} config={config} text={text} />
        <Titles input={input} box={box} width={width} height={height} title={title} />
        {count.map((c, i) => c > 0 && <path key={i} className={at !== null && at !== i ? "hv-mark hv-quiet" : "hv-mark"} style={{ "--hv-c": color } as object} d={bar(box.left + band * i + 0.75, y(c), Math.max(1, band - 1.5), Math.max(1, box.top + box.h - y(c)), false, 2)} />)}
        {edges.map((e, i) =>
          i % every ? null : (
            <text key={i} x={box.left + band * i} y={box.top + box.h + text * 1.35} textAnchor="middle">
              {e}
            </text>
          ),
        )}
      </>
    ),
    stops: count.map((c, i) => ({ x: box.left + band * (i + 0.5), y: y(c), head: range(i), lines: [{ value: number(locale, c) }] })),
    find: (px) => Math.max(0, Math.min(n - 1, Math.floor((px - box.left) / band))),
    label: word(locale, "bars", { name: input.name || input.columns[column], first: range(count.indexOf(Math.max(...count))), max: number(locale, Math.max(...count)) }),
    table: { head: [input.columns[column], word(locale, "count")], rows: count.map((c, i) => [range(i), number(locale, c)]) },
  };
}

/** The value a share of the way through a sorted list. */
function quantile(sorted: number[], p: number): number {
  const at = (sorted.length - 1) * p;
  const low = Math.floor(at);
  return sorted[low] + ((sorted[low + 1] ?? sorted[low]) - sorted[low]) * (at - low);
}

/** Median, middle half, range and what falls far outside it, for each name. */
export function boxes(input: Input, width: number, height: number): Drawing | string {
  const { locale, num, text, config } = input;
  const { numeric, other } = roles(input);
  if (!numeric.length) return word(locale, "need", { what: word(locale, "need_number") });
  const column = numeric[0];
  const found = new Map<string, number[]>();
  for (const r of input.rows) {
    const v = numberIn(r[column]);
    if (v === null) continue;
    const key = other.length ? String(r[other[0]] ?? word(locale, "none")) : input.columns[column];
    if (!found.has(key)) found.set(key, []);
    found.get(key)!.push(v);
  }
  const groups = [...found].map(([name, values]) => {
    values.sort((p, q) => p - q);
    const [q1, median, q3] = [0.25, 0.5, 0.75].map((p) => quantile(values, p));
    const reach = 1.5 * (q3 - q1);
    const near = values.filter((v) => v >= q1 - reach && v <= q3 + reach);
    return { name, q1, median, q3, low: near[0], high: near[near.length - 1], far: values.filter((v) => v < q1 - reach || v > q3 + reach) };
  });
  const n = groups.length;
  const scale = scaleFor(groups.flatMap((g) => [g.low, g.high, ...g.far]), config, height, false);
  const labels = scale.ticks.map((v) => num.axis(v, scale.step));
  const list = groups.map((g) => g.name);
  const a: Along = { raw: list, full: list, tick: (i) => list[i], ordered: false };
  const title = config.yAxisLabel || input.columns[column];
  const { box, band, x, below } = frame(input, width, height, labels, n, a, title);
  const y = heightIn(box, scale);
  const half = Math.min(20, band * 0.3);
  const color = input.paint([input.columns[column]])(input.columns[column]);
  return {
    body: (at) => (
      <>
        <Values box={box} scale={scale} labels={labels} y={y} config={config} text={text} />
        {below.draw(x, box.top + box.h, width)}
        <Titles input={input} box={box} width={width} height={height} title={title} />
        {groups.map((g, i) => (
          <g key={i} className={at !== null && at !== i ? "hv-box hv-dim" : "hv-box"} style={{ "--hv-c": config.seriesColors?.[g.name] ?? color } as object}>
            <line x1={x(i)} x2={x(i)} y1={y(g.high)} y2={y(g.q3)} />
            <line x1={x(i)} x2={x(i)} y1={y(g.q1)} y2={y(g.low)} />
            <rect x={x(i) - half} width={half * 2} y={y(g.q3)} height={Math.max(1, y(g.q1) - y(g.q3))} rx={2} />
            <line className="hv-median" x1={x(i) - half} x2={x(i) + half} y1={y(g.median)} y2={y(g.median)} />
            {g.far.map((v, k) => (
              <circle key={k} cx={x(i)} cy={y(v)} r={2.5} />
            ))}
          </g>
        ))}
      </>
    ),
    stops: groups.map((g, i) => ({
      x: x(i),
      y: y(g.high),
      head: g.name,
      lines: [
        { name: word(locale, "median"), value: num.value(g.median) },
        { name: word(locale, "middle_half"), value: word(locale, "zero_to", { from: num.value(g.q1), to: num.value(g.q3) }) },
        { name: word(locale, "range"), value: word(locale, "zero_to", { from: num.value(g.low), to: num.value(g.high) }) },
      ],
      raw: other.length ? g.name : undefined,
    })),
    find: (px) => Math.max(0, Math.min(n - 1, Math.floor((px - box.left) / band))),
    label: word(locale, "several", { name: input.name || input.columns[column], series: groups.map((g) => `${g.name} ${num.value(g.median)}`).join(", ") }),
    table: {
      head: [other.length ? input.columns[other[0]] : "", word(locale, "median"), word(locale, "middle_half"), word(locale, "range")],
      rows: groups.map((g) => [
        g.name,
        num.value(g.median),
        word(locale, "zero_to", { from: num.value(g.q1), to: num.value(g.q3) }),
        word(locale, "zero_to", { from: num.value(g.low), to: num.value(g.high) }),
      ]),
    },
  };
}
