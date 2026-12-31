import type { ReactNode } from "react";
import { byValue } from "./byValue";
import { along, analyzeColumns, numberIn, textOf, type Along } from "./columns";
import { number } from "./format";
import type { Drawing, Key, Stop } from "./Frame";
import { bar, cut, gridStyle, height as heightIn, lying, names, pairs, roles, insideOf, shareText, under, Values, wide, widest, within, type Box, type Input } from "./plot";
import type { Line } from "./Tooltip";
import { logScale, niceScale, zeroScale, type Scale } from "./scale";
import { coin, dot, inkOn, lossColor, named, numbersOf, ownColor, restColor, stepColors, ticksOf, type Numbers, topOf } from "./style";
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
  /** How its numbers are written, when they count something else than the others. */
  num?: Numbers;
  /** Its numbers are percentages already. */
  percent?: boolean;
}

export type Kind = "bar" | "line" | "dots" | "area" | "stacked" | "stacked100" | "stacked_area" | "stacked100_area";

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
const REST = "var(--hv-rest)";

/** Whether `n` places with `each` columns beside each other have room to be told apart. */
export const fits = (n: number, width: number, each = 1): boolean => (width - 60) / Math.max(1, n) >= Math.max(LEAST_BAND, each > 1 ? each * 3.5 : 0);

const numOf = (input: Input, s?: Series): Numbers => s?.num ?? input.num;

export function seriesOf(input: Input): Series[] {
  const paint = input.paint(input.y.map((ci) => input.columns[ci]));
  return input.y.map((ci) => ({ name: input.columns[ci], color: paint(input.columns[ci]), values: input.rows.map((r) => numberIn(r[ci])) }));
}


const share = (input: Input, part: number, whole: number) =>
  whole ? shareText(input.locale, part / whole) : "";

/** For an axis that the limits and lines of the chart are not about. */
export const without = (config: ChartConfig): ChartConfig => ({ ...config, referenceLines: null, referenceBands: null, yMin: null, yMax: null, logScale: null });

/** How many steps a value axis has room for without its labels touching. */
const steps = (height: number) => (height < 55 ? 1 : height < 100 ? 2 : height < 160 ? 3 : 4);

/** A scale over the numbers and what the page draws across them, between the limits it sets. */
export function scaleFor(values: number[], config: ChartConfig, height: number, zero: boolean): Scale {
  const found = around(values, config, height, zero);
  const min = numberIn(config.yMin) ?? found.min;
  const max = numberIn(config.yMax) ?? found.max;
  if (config.logScale && values.length && values.every((v) => v > 0)) return logScale(min > 0 ? min : Math.min(...values), max > 0 ? max : Math.max(...values));
  if ((min === found.min && max === found.max) || min >= max) return found;
  const { step, ticks } = niceScale(min, max, steps(height));
  return { min, max, step, ticks: ticks.filter((v) => v >= min && v <= max) };
}

function around(values: number[], config: ChartConfig, height: number, zero: boolean): Scale {
  const lines = (config.referenceLines ?? []).map((l) => numberIn(l.value));
  const bands = (config.referenceBands ?? []).flatMap((b) => [numberIn(b.from), numberIn(b.to)]);
  const all = [...values, ...[...lines, ...bands].filter((v) => v !== null)];
  const wanted = steps(height);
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

/** Room to the right of the plot for the names of the lines across it, where they are short enough to stand there. */
function besidePlot(config: ChartConfig, width: number, text: number): number {
  const most = widest((config.referenceLines ?? []).flatMap((l) => (l.label && numberIn(l.value) !== null ? [l.label] : [])), text);
  return most && most < width * 0.2 ? Math.ceil(most) + 6 : 0;
}

const ticksFor = (input: Input, s: Series, scale: Scale) => ticksOf(input.locale, input.config, numOf(input, s), scale, !!s.percent);

/** Room for the value axis, the names below and the titles. */
function frame(input: Input, width: number, height: number, labels: string[], n: number, a: Along, title?: string, over = 0, aside = 0, tall = height) {
  const { text, config } = input;
  const top = Math.ceil(text * 0.6) + 1 + (title ? Math.ceil(text * 1.7) : 0) + over;
  let left = config.hideYLabels ? 2 : Math.ceil(widest(labels, text)) + 12;
  const right = aside || besidePlot(config, width, text) + 2;
  let below = under(a, Math.max(1, width - left - right) / n, text, tall, config.hideXLabels, config.labelAngle);
  if (below.reach > left) {
    left = Math.ceil(below.reach);
    below = under(a, Math.max(1, width - left - right) / n, text, tall, config.hideXLabels, config.labelAngle);
  }
  const foot = below.height + (config.xAxisLabel ? Math.ceil(text * 1.4) : 0);
  const box: Box = { left, top, w: Math.max(1, width - left - right), h: Math.max(1, height - top - foot) };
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
export function References({ config, box, y, text, lines, width = 0 }: { config: ChartConfig; box: Box; y: (v: number) => number; text: number; lines: boolean; width?: number }) {
  if (!lines) {
    return (config.referenceBands ?? []).map((b, i) => {
      const [from, to] = [numberIn(b.from), numberIn(b.to)];
      if (from === null || to === null) return null;
      const top = y(Math.max(from, to));
      return (
        <g key={i} style={{ color: b.color || "var(--hv-ink)" }}>
          <rect x={box.left} y={top} width={box.w} height={Math.max(1, y(Math.min(from, to)) - top)} fill="currentColor" opacity={0.2} />
        </g>
      );
    });
  }
  const beside = besidePlot(config, width, text) > 0;
  // What a band is called stands over the marks: behind the columns nobody can read it.
  const bands = (config.referenceBands ?? []).map((b, i) => {
    const [from, to] = [numberIn(b.from), numberIn(b.to)];
    if (!b.label || from === null || to === null) return null;
    return (
      <text key={`band ${i}`} x={box.left + 6} y={y(Math.max(from, to)) + text * 1.15} className="hv-halo">
        {b.label}
      </text>
    );
  });
  const across = (config.referenceLines ?? []).map((l, i) => {
    const v = numberIn(l.value);
    if (v === null) return null;
    return (
      <g key={i}>
        <line x1={box.left} x2={box.left + box.w} y1={y(v)} y2={y(v)} stroke={l.color || "var(--hv-ink)"} strokeWidth={1.5} strokeDasharray={l.style === "solid" ? undefined : "6 4"} />
        {l.label && (
          <text {...(beside ? { x: box.left + box.w + 6, y: y(v), dy: "0.32em" } : { x: box.left + box.w - 4, y: y(v) - 5, textAnchor: "end" })} className="hv-halo">
            {l.label}
          </text>
        )}
      </g>
    );
  });
  return [...bands, ...across];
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

function Columns({ series, band, x, y, at, about, text, tone, only }: Marks & { only?: (name: string) => boolean; tone?: (i: number) => string | undefined }) {
  const { thick } = thickness(series.length, band, text);
  return series.map((s, si) =>
    s.values.map((v, i) => {
      if (v === null) return null;
      const top = Math.min(y(v), y(0));
      const left = x(i) + thick * (si - series.length / 2);
      // The places the page is about stay marked while another is read.
      const quiet = at === i ? !!only && !only(s.name) : about ? !about(i) : at !== null;
      return (
        <path
          key={`${si} ${i}`}
          className={quiet ? "hv-mark hv-quiet" : "hv-mark"}
          style={{ "--hv-c": tone?.(i) ?? s.color } as object}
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

const labelSize = (text: number) => text * 0.9;
/** The smallest a number over a column gets before it is left out. */
const LEAST_LABEL = 8;

/** The size of the numbers over marks with `each` pixels for one: upright ones shrink a little to stand side by side. */
function sizeOver(input: Input, long: (size: number) => number, each: number, turns: boolean): { size: number; upright: boolean } | null {
  const size = labelSize(input.text);
  if (!turns || long(size) <= each) return { size, upright: false };
  const fits = Math.min(size, each / 0.9);
  return fits < LEAST_LABEL ? null : { size: fits, upright: true };
}

const totals = new WeakMap<Series["values"], number>();
const totalOf = ({ values }: Series): number => {
  if (!totals.has(values)) totals.set(values, values.reduce<number>((t, v) => t + Math.abs(v ?? 0), 0));
  return totals.get(values)!;
};

/** What is written at mark `i` of `s`, short, as on the axis. A percentage is of the marks at the same place, or of all marks where there is one at each. */
function labelOf(input: Input, series: Series[], s: Series, i: number): string {
  const { config } = input;
  const v = s.values[i]!;
  const num = numOf(input, s);
  if (s.percent) return num.value(v);
  // Short, unless someone has said how many decimals there are to be.
  const said = config.decimalPrecision == null ? num.axis(Math.abs(v) < 1000 ? Number(v.toPrecision(3)) : v) : num.value(v);
  const part = share(input, Math.abs(v), series.length > 1 ? series.reduce((t, o) => t + Math.abs(o.values[i] ?? 0), 0) : totalOf(s));
  return config.dataLabelFormat === "percent" ? part : config.dataLabelFormat === "both" ? `${said} (${part})` : said;
}

/** Whether the numbers of `s` are written on it: all of them, or those somebody has picked. */
const told = (input: Input, s: Series) => !input.config.labelSeries?.length || input.config.labelSeries.includes(s.name);

const written = (input: Input, series: Series[]) => series.filter((s) => told(input, s)).flatMap((s) => s.values.flatMap((v, i) => (v === null ? [] : [labelOf(input, series, s, i)])));

/** Where the numbers go: over the columns when they are too narrow to hold them. */
function placeOf(input: Input, each: number, long: number, turns: boolean): string {
  const place = input.config.dataLabelPosition || "above";
  return turns && place !== "above" && each * 0.72 < Math.min(labelSize(input.text), long) ? "above" : place;
}

/** How much of the top the numbers over the marks take. Upright ones on narrow columns reach further. */
function overhead(input: Input, series: Series[], each: number, turns: boolean): number {
  if (!input.config.showDataLabels) return 0;
  const all = written(input, series);
  if (placeOf(input, each, widest(all, labelSize(input.text)) + 4, turns) !== "above") return 0;
  const as = sizeOver(input, (size) => widest(all, size) + 4, each, turns);
  return !as ? 0 : as.upright ? widest(all, as.size) + 4 : Math.ceil(as.size * 0.6);
}

/** Where a number is written already. */
type Taken = Record<"left" | "right" | "top" | "bottom", number>;
const meet = (a: Taken, b: Taken) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

/** Numbers inside columns and the pieces of a stack, when the page asks for them and there is room. */
function dataLabels(input: Input, series: Series[], band: number, place: (si: number, i: number) => { x: number; y: number; room: number }, taken: Taken[] = []): ReactNode {
  if (!input.config.showDataLabels) return null;
  const size = labelSize(input.text);
  return series.map((s, si) => told(input, s) &&
    s.values.map((v, i) => {
      if (v === null) return null;
      const label = labelOf(input, series, s, i);
      const { x, y, room } = place(si, i);
      const long = wide(label, size) + 4;
      const flat = long <= band && room >= size * 1.15;
      // Upright in a narrow column, where the piece is tall enough for it.
      if (!flat && (band < size * 1.1 || room < long)) return null;
      const [across, tall] = flat ? [long, size] : [size, long];
      taken.push({ left: x - across / 2, right: x + across / 2, top: y - tall / 2, bottom: y + tall / 2 });
      return (
        <text key={`${si} ${i}`} x={x} y={y} dy="0.34em" textAnchor="middle" fontSize={size} transform={flat ? undefined : `rotate(-90 ${x} ${y})`} style={{ fill: inkOn(s.color) }}>
          {label}
        </text>
      );
    }),
  );
}

/**
 * Numbers over columns and lines, `each` pixels for one. Columns that are too
 * narrow get theirs upright; a line keeps every so many, counted from the newest.
 * Two never lie on top of each other: that of a line goes to its other side, or is left to the press on it.
 */
function numbersOver({ input, series, each, x, y, turns, end, foot, taken, tone }: { /** The colour of column `i`, where it has one of its own. */ tone?: (i: number) => string | undefined; input: Input; series: Series[]; each: number; /** Where the drawing stops: the newest number must not run out over it. */ end: number; foot: number; taken: Taken[]; x: (si: number, i: number) => number; y: (v: number) => number; turns: boolean }) {
  if (!input.config.showDataLabels) return null;
  const all = written(input, series);
  const place = placeOf(input, each, widest(all, labelSize(input.text)) + 4, turns);
  const as = sizeOver(input, (size) => widest(all, size) + 4, each, turns);
  if (!as) return null;
  const { size, upright } = as;
  const every = upright ? 1 : Math.max(1, Math.ceil((widest(all, size) + 4) / each));
  return series.map((s, si) => told(input, s) &&
    s.values.map((v, i) => {
      if (v === null || (s.values.length - 1 - i) % every) return null;
      const half = wide(labelOf(input, series, s, i), size) / 2;
      const usual = (place === "above") === v >= 0;
      let up = usual;
      if (!turns && place !== "center") {
        const middle = Math.min(x(si, i), end - half);
        const box = (over: boolean): Taken => {
          const base = over ? y(v) - size * 0.35 : y(v) + size * 1.1;
          return { left: middle - half - 1, right: middle + half + 1, top: base - size * 0.8, bottom: base + size * 0.15 };
        };
        // Of two lines close together, the lower one has its number under it.
        const under = series.some((o) => o !== s && o.values[i] !== null && o.values[i]! > v && y(v) - y(o.values[i]!) < size * 2.2);
        const free = (under ? [false, true] : [usual, !usual]).find((over) => (over || box(over).bottom <= foot) && !taken.some((b) => meet(b, box(over))));
        if (free === undefined) return null;
        up = free;
        taken.push(box(up));
      }
      // Inside its column a number is written in what reads best on the colour, where there is room for all of it.
      const inside = turns && place !== "above" && !up && Math.abs(y(v) - y(0)) > (upright ? half * 2 + 6 : size * 1.4) && (upright ? each * 0.72 >= size : each * 0.72 >= half * 2);
      const at = { x: upright ? x(si, i) : Math.min(x(si, i), end - half), y: place === "center" ? (y(v) + y(0)) / 2 : up ? y(v) - size * 0.35 : y(v) + size * (upright ? 0.35 : 1.1) };
      return (
        <text
          key={`${si} ${i}`}
          {...at}
          dy={upright ? "0.34em" : place === "center" ? "0.32em" : undefined}
          textAnchor={upright && place !== "center" ? (up ? "start" : "end") : "middle"}
          transform={upright ? `rotate(-90 ${at.x} ${at.y})` : undefined}
          fontSize={size}
          className={inside ? undefined : "hv-halo"}
          style={{ fill: inside ? inkOn(tone?.(i) ?? s.color) : "var(--havn-text)" }}
        >
          {labelOf(input, series, s, i)}
        </text>
      );
    }),
  );
}

/** How thick a column is, and where the one of series `si` has its middle. */
function thickness(n: number, band: number, text: number) {
  const thick = Math.max(1, Math.min((THICKEST * text) / 12.5 / (n > 2 ? 1.6 : 1), (band * (n > 1 ? 0.84 : 0.72)) / n, band - 2));
  return { thick, middle: (si: number) => thick * (si - (n - 1) / 2) };
}

const fills = (series: Series[], form?: Key["form"]): Key[] | undefined => {
  if (series.length < 2) return undefined;
  const own = series.filter((s) => s.color !== REST);
  return own.map(({ name, color }) => ({ name, color, form }));
};

/** Series past the palette share one grey, and one line in the legend. One alone has its own name there. */
const withRest = (input: Input, series: Series[], keys: Key[] | undefined): Key[] | undefined => {
  const rest = series.length - (keys?.length ?? series.length);
  if (!keys || rest < 1) return keys;
  const name = rest === 1 ? series.find((s) => s.color === REST)!.name : word(input.locale, "others", { count: rest });
  return [...keys, { name, color: REST, form: keys[0]?.form }];
};

/** Beside a stack its names stand as the pieces do, the lowest one last. */
const standing = (input: Input, stacks: boolean, keys: Key[] | undefined) => (stacks && ["left", "right"].includes(input.config.legendPosition ?? "") ? keys?.slice().reverse() : keys);

function describe(input: Input, a: Along, series: Series[], given?: string): string {
  const { locale, name, cols, x } = input;
  const num = numOf(input, series[0]);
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
  rows: a.full.map((full, i) => [full, ...series.map((s) => (s.values[i] === null ? word(input.locale, "no_number") : numOf(input, s).value(s.values[i]!)))]),
});

/** What is read at place `i`. */
function reading(input: Input, series: Series[], i: number): Line[] {
  const { locale, config } = input;
  const of = (s: Series) => {
    const v = s.values[i];
    if (v === null) return { value: word(locale, "no_number"), none: true };
    const num = numOf(input, s);
    return { value: num.value(v), exact: (num.exact ?? num.value)(v) };
  };
  if (series.length === 1) {
    const [{ values }] = series;
    // One name of several, of a number that can be added up.
    const whole = config.adds ? (config.whole ?? values.reduce<number>((t, v) => t + (v ?? 0), 0)) : 0;
    return [{ ...of(series[0]), ...(whole && values[i] !== null ? { share: shareText(locale, values[i]! / whole, null) } : {}) }];
  }
  return series.map((s) => ({ name: s.name, ...of(s), color: s.color }));
}

/** What the rest is made of at place `i`: a series of its own, or the last place along the axis. */
function restAt(input: Input, a: Along, series: Series[], i: number, whole?: number): Pick<Stop, "inside" | "raw"> {
  const own = !!input.rest && !series.some((s) => s.name === input.rest) && a.full[i] === input.rest;
  if (own) return { raw: undefined, inside: insideOf(input, 0, numOf(input, series[0]), input.config.adds ? input.config.whole : null, true) };
  const held = series.find((s) => s.name === input.rest);
  return { raw: a.raw[i], inside: held ? insideOf(input, i, numOf(input, held), whole) : undefined };
}

/** Columns, lines and areas, side by side or on top of each other. */
export function cartesian(input: Input, kind: Kind, width: number, height: number, options: Options = {}): Drawing | string {
  const { locale, num, config, text } = input;
  const whole = kind === "stacked100" || kind === "stacked100_area";
  const area = kind === "stacked_area" || kind === "stacked100_area";
  const stacks = whole || area || kind === "stacked";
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
        const v = whole ? (sums[i] ? ((s.values[i] ?? 0) / sums[i]) * 100 : 0) : (s.values[i] ?? 0);
        if (v < 0) pieces[si][i] = [down, (down += v)];
        else pieces[si][i] = [up, (up += v)];
      });
    });

  const spread = stacks ? pieces.flatMap((p) => p.flat()) : known;
  const scale = whole
    ? zeroScale(spread.some((v) => v) ? spread.map((v) => Math.round(v * 1e6) / 1e6) : [100], 4)
    : scaleFor(spread, config, height, (kind !== "line" && kind !== "dots") || !!options.zero || !!config.overTime);
  const labels = whole ? scale.ticks.map((v) => number(locale, v / 100, { style: "percent" })) : ticksOf(locale, config, num, scale);
  const byItself = series.length === 1 && !options.along;
  const title = config.yAxisLabel || unlessAbove(input, byItself ? series[0].name : coin(config), byItself ? named(config, series[0].name) : coin(config));
  /** The width one number over a mark has. */
  const room = (band: number) => (kind === "bar" && series.length > 1 ? thickness(series.length, band, text).thick : band);
  const framed = (over: number) => frame(input, width, height, labels, n, a, title, over);
  // How wide each column gets says whether the numbers over them stand upright, and so what they take of the top.
  // What a stack comes to, over it. One with pieces below zero has no top that is its total.
  const tops: Series[] = kind === "stacked" && series.length > 1 && config.stackTotals ? [{ name: "", color: "var(--hv-ink)", values: a.full.map((_, i) => (pieces.some((p) => p[i][1] < 0) || !sums[i] ? null : sums[i])) }] : [];
  const summed = { ...input, config: { ...config, showDataLabels: true, labelSeries: null, dataLabelPosition: null, dataLabelFormat: null } };
  const over = tops.length ? overhead(summed, tops, framed(0).band, true) : stacks ? 0 : overhead(input, series, room(framed(0).band), kind === "bar");
  const { box, band, x, below } = framed(over);
  const y = heightIn(box, scale);
  const thick = Math.max(1, Math.min(((config.showDataLabels ? 1.5 : 1) * THICKEST * text) / 12.5, band * 0.72));

  const stops: Stop[] = a.full.map((head, i) => {
    const lines = reading(input, series, i);
    if (whole) lines.forEach((l, si) => series[si].values[i] !== null && (l.value = `${share(input, series[si].values[i]!, sums[i])} (${l.value})`));
    // Pieces below zero are no part of a whole.
    const parts = stacks && series.length > 1 && !!sums[i] && series.every((s) => (s.values[i] ?? 0) >= 0);
    if (parts && whole) lines.forEach((l, si) => series[si].values[i] !== null && (l.of = share(input, series[si].values[i]!, sums[i])));
    else if (parts) lines.forEach((l, si) => series[si].values[i] !== null && (l.share = share(input, series[si].values[i]!, sums[i])));
    if (stacks && !whole && series.length > 1) lines.push({ name: word(locale, "total"), value: num.value(series.reduce((t, s) => t + (s.values[i] ?? 0), 0)), exact: (num.exact ?? num.value)(series.reduce((t, s) => t + (s.values[i] ?? 0), 0)), color: "", total: true });
    const tops = stacks ? pieces.map((p) => p[i][1]) : series.flatMap((s) => s.values[i] ?? []);
    const high = tops.length ? Math.max(...tops) : scale.max;
    return { x: x(i), y: tops.length ? Math.min(y(high), columns ? y(0) : Infinity) : box.top, head, lines, ...restAt(input, a, series, i, parts ? sums[i] : undefined) };
  });

  const marks = { series, box, band, x, y, about: options.about, text };
  const alone = series.length === 1 && !config.byName;
  const scaled = alone ? byValue(config, series[0].values.filter((_, i) => a.full[i] !== input.rest)) : null;
  const follows = (i: number) => (series[0].values[i] === null ? undefined : scaled?.color(series[0].values[i]!));
  const tone = (i: number) => (series.length > 1 || config.byName ? undefined : input.rest && a.full[i] === input.rest ? restColor(config, input.rest) : (ownColor(config, a.full[i]) ?? follows(i) ?? lossColor(config, series[0].values[i])));
  const body = (at: number | null, only?: (name: string) => boolean) => (
    <>
      <References config={config} box={box} y={y} text={text} lines={false} />
      <Values box={box} scale={scale} labels={labels} y={y} config={config} text={text} />
      {below.draw(x, box.top + box.h, width)}
      <Titles input={input} box={box} width={width} height={height} title={title} />
      {kind === "bar" && <Columns {...marks} at={at} only={only} tone={tone} />}
      {kind === "area" &&
        series.map((s, si) => (
          <path key={si} className="hv-area" style={{ "--hv-c": s.color } as object} d={areas(s.values, x, (_, v) => [y(v), y(0)])} />
        ))}
      {(kind === "line" || kind === "area") && <Lines {...marks} at={at} />}
      {kind === "dots" &&
        series.map((s, si) =>
          s.values.map((v, i) => v !== null && <circle key={`${si} ${i}`} {...dot(config, s.color, at === i)} cx={x(i)} cy={y(v)} r={4} />),
        )}
      {area && (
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
                className={(at === i ? only && !only(series[si].name) : options.about ? !options.about(i) : at !== null) ? "hv-mark hv-quiet" : "hv-mark"}
                style={{ "--hv-c": series[si].color } as object}
                d={bar(x(i) - thick / 2, Math.min(y(from), y(to)) + (down ? 0 : gap), thick, Math.max(0.5, tall - gap), down, outer ? 4 : 0)}
              />
            );
          });
        })}
      <References config={config} box={box} y={y} text={text} lines width={width} />
      {tops.length > 0 && numbersOver({ input: summed, series: tops, y, end: width, foot: box.top + box.h, taken: [], each: band, turns: true, x: (_, i) => x(i) })}
      {stacks
        ? columns &&
          dataLabels(input, series, thick, (si, i) => {
            const [from, to] = pieces[si][i];
            return { x: x(i), y: (y(from) + y(to)) / 2, room: Math.abs(y(from) - y(to)) };
          })
        : numbersOver({ input, series, y, end: width, foot: box.top + box.h, taken: [], each: room(band), turns: kind === "bar", tone: kind === "bar" ? tone : undefined, x: (si, i) => x(i) + (columns ? thickness(series.length, band, text).middle(si) : 0) })}
    </>
  );
  return {
    body,
    stops,
    find: (px) => (n ? Math.max(0, Math.min(n - 1, Math.floor((px - box.left) / band))) : null),
    part: series.length < 2 || !n ? undefined : (px, py) => {
      const i = Math.max(0, Math.min(n - 1, Math.floor((px - box.left) / band)));
      if (stacks) return series.find((_, si) => py >= Math.min(...pieces[si][i].map(y)) && py <= Math.max(...pieces[si][i].map(y)) && pieces[si][i][0] !== pieces[si][i][1])?.name;
      const { thick } = thickness(series.length, band, text);
      return kind === "bar" ? series[Math.floor((px - x(i)) / thick + series.length / 2)]?.name : undefined;
    },
    label: describe(input, a, series, options.label),
    table: tableOf(input, a, series),
    keys: standing(input, stacks, withRest(input, series, fills(series, kind === "line" || kind === "area" ? "line" : undefined))),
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

/** One value axis: the columns and lines read against it, and how much of the height it gets. */
export interface Panel {
  bars: Series[];
  lines: Series[];
  /** The room below its lines is filled. */
  area?: boolean;
  title?: string;
  /** Never cut the axis off above zero. */
  zero?: boolean;
  /** Against the other panels; the same for all when left out. */
  room?: number;
  config: ChartConfig;
  /** Lines read against a scale of their own on the right, when someone has asked for one chart. */
  right?: { lines: Series[]; title: string };
}

/** A colour of a series for the words and numbers of its axis: dark enough to read, and still the series'. */
const tint = (color: string) => `color-mix(in srgb, ${color} 62%, var(--havn-text))`;

/** `scale` with zero as far up as `below`, a share of the height, so that two scales stand on one baseline. */
function onBaseline(scale: Scale, below: number): Scale {
  const own = -Math.min(0, scale.min) / (scale.max - scale.min || 1);
  return scale.max > 0 && scale.min <= 0 && below > own && below < 1 ? { ...scale, min: (-below / (1 - below)) * scale.max } : scale;
}

/** The numbers of the axis on the right, and its name above it, in the colour of what is read there. */
function RightAxis({ box, width, scale, labels, y, color, title, text, config }: { box: Box; width: number; scale: Scale; labels: string[]; y: (v: number) => number; color: string; title: string; text: number; config: ChartConfig }) {
  return (
    <>
      <text x={width} y={box.top - text * 0.85} textAnchor="end" className="hv-title" style={{ fill: tint(color) }}>
        {title}
      </text>
      {!config.hideYLabels &&
        scale.ticks.map((v, i) => (
          <text key={v} x={box.left + box.w + 8} y={y(v)} dy="0.32em" fontSize={text} style={{ fill: tint(color) }}>
            {labels[i]}
          </text>
        ))}
    </>
  );
}

/**
 * Panels under each other over the same places along the axis. Numbers of
 * different size or kind get one each: a second axis lets the reader compare
 * heights that have nothing to do with each other, so a panel only has one
 * when it was asked for.
 */
export function panelled(input: Input, panels: Panel[], width: number, height: number, options: Options = {}): Drawing | string {
  const { locale, text } = input;
  const all = panels.flatMap((p) => [...p.bars, ...p.lines, ...(p.right?.lines ?? [])]);
  const known = (list: Series[]) => list.flatMap((s) => s.values.filter((v) => v !== null));
  if (!known(all).length) return word(locale, "need", { what: word(locale, "need_number") });
  const a = options.along ?? names(input);
  const n = a.full.length;
  const whole = panels.reduce((sum, p) => sum + (p.room ?? 1), 0);
  const parts = panels.map((p) => (p.room ?? 1) / whole);
  // The names, the space between and the axis below are not the panels' own.
  const own = ((height - text * 3.4 * panels.length) * 12.5) / text;
  const below0 = (s: Scale) => -Math.min(0, s.min) / (s.max - s.min || 1);
  const rights = panels.map((p, i) => p.right && scaleFor(known(p.right.lines), without(p.config), own * parts[i], true));
  const scales = panels.map((p, i) => {
    const scale = scaleFor(known([...p.bars, ...p.lines]), p.config, own * parts[i], !!p.zero || p.bars.length > 0);
    return rights[i] ? onBaseline(scale, below0(rights[i]!)) : scale;
  });
  rights.forEach((s, i) => s && (rights[i] = onBaseline(s, below0(scales[i]))));
  const rightLabels = rights.map((s, i) => (s ? ticksFor(input, panels[i].right!.lines[0], s) : []));
  const aside = rights.some(Boolean) ? (input.config.hideYLabels ? 2 : Math.ceil(widest(rightLabels.flat(), text)) + 10) : 0;
  const labels = scales.map((s, i) => ticksFor(input, [...panels[i].bars, ...panels[i].lines][0], s));
  const heads = panels.map((p) => (p.title ? Math.ceil(text * 1.7) : 0));
  const framed = frame(input, width, height, labels.flat(), n, a, undefined, 0, aside, height / panels.length);
  const about = framed.band;
  // Where a line runs over the columns, their numbers stand in their feet unless somebody has chosen another place.
  const feet = (p: Panel) => (p.lines.length > 0 || !!p.right) && !input.config.dataLabelPosition;
  const overs = panels.map((p) => Math.max(feet(p) ? 0 : overhead(input, p.bars, p.bars.length > 1 ? thickness(p.bars.length, about, text).thick : about, true), overhead(input, [...p.lines, ...(p.right?.lines ?? [])], about, false)));
  const { box, band, x, below } = framed;
  const between = text * 1.7 * (panels.length - 1) + [...heads, ...overs].reduce((sum, h) => sum + h, 0);
  let top = box.top;
  const boxes: Box[] = panels.map((_, i) => {
    top += heads[i] + overs[i];
    const own = { ...box, top, h: Math.max(1, (box.h - between) * parts[i]) };
    top += own.h + text * 1.7;
    return own;
  });
  const ys = boxes.map((b, i) => heightIn(b, scales[i]));
  const first = panels[0].bars.length ? panels[0].bars : panels[0].lines;
  // A panel with one number and its name above needs no legend for it.
  const named = panels.every((p) => p.title && !p.right && p.bars.length + p.lines.length === 1);
  const yr = boxes.map((b, i) => (rights[i] ? heightIn(b, rights[i]!) : null));
  return {
    body: (at) => (
      <>
        {below.draw(x, box.top + box.h, width)}
        <Titles input={input} box={box} width={width} height={height} />
        {panels.map((p, i) => {
          const marks = { box: boxes[i], band, x, y: ys[i], at, about: options.about, text };
          const alone = p.right && p.bars.length + p.lines.length === 1 ? (p.bars[0] ?? p.lines[0]) : undefined;
          const head = p.right ? width - wide(p.right.title, text) - text : width;
          const taken: Taken[] = [];
          const over = { input, end: width, foot: boxes[i].top + boxes[i].h, taken };
          return (
            <g key={i}>
              {p.title && (
                <text x={0} y={boxes[i].top - overs[i] - text * 0.85} className="hv-title" style={alone && { fill: tint(alone.color) }}>
                  {cut(p.title, head, text)}
                </text>
              )}
              <References config={p.config} box={boxes[i]} y={ys[i]} text={text} lines={false} />
              <Values box={boxes[i]} scale={scales[i]} labels={labels[i]} y={ys[i]} config={p.config} text={text} />
              <Columns {...marks} series={p.bars} />
              {p.area &&
                p.lines.map((s, si) => (
                  <path key={si} className="hv-area" style={{ "--hv-c": s.color } as object} d={areas(s.values, x, (_, v) => [ys[i](v), ys[i](Math.max(0, scales[i].min))])} />
                ))}
              {p.lines.length > 0 && <Lines {...marks} series={p.lines} />}
              {p.right && (
                <>
                  <RightAxis box={{ ...boxes[i], top: boxes[i].top - overs[i] }} width={width} scale={rights[i]!} labels={rightLabels[i]} y={yr[i]!} color={p.right.lines.length === 1 ? p.right.lines[0].color : "var(--havn-text)"} title={p.right.title} text={text} config={p.config} />
                  <Lines {...marks} y={yr[i]!} series={p.right.lines} />
                </>
              )}
              <References config={p.config} box={boxes[i]} y={ys[i]} text={text} lines width={p.right ? 0 : width} />
              {feet(p) ? (
                dataLabels(input, p.bars, thickness(p.bars.length, band, text).thick, (si, at) => {
                  const long = Math.abs(ys[i](p.bars[si].values[at]!) - ys[i](0));
                  const deep = Math.min(long, wide(labelOf(input, p.bars, p.bars[si], at), labelSize(text)) + 12);
                  return { x: x(at) + thickness(p.bars.length, band, text).middle(si), y: ys[i](0) - (Math.sign(p.bars[si].values[at]!) * deep) / 2, room: long };
                }, taken)
              ) : (
                numbersOver({ ...over, series: p.bars, each: p.bars.length > 1 ? thickness(p.bars.length, band, text).thick : band, turns: true, x: (si, at) => x(at) + thickness(p.bars.length, band, text).middle(si), y: ys[i] })
              )}
              {numbersOver({ ...over, series: p.lines, each: band, turns: false, x: (_, at) => x(at), y: ys[i] })}
              {p.right && numbersOver({ ...over, series: p.right.lines, each: band, turns: false, x: (_, at) => x(at), y: yr[i]! })}
            </g>
          );
        })}
      </>
    ),
    stops: a.full.map((head, i) => ({
      x: x(i),
      y: Math.min(ys[0](Math.max(0, scales[0].min)), ...first.flatMap((s) => (s.values[i] === null ? [] : [ys[0](s.values[i]!)]))),
      head,
      lines: reading(input, all, i),
      ...restAt(input, a, all, i),
    })),
    find: (px) => (n ? Math.max(0, Math.min(n - 1, Math.floor((px - box.left) / band))) : null),
    label: describe(input, a, all, options.label),
    table: tableOf(input, a, all),
    keys: named
      ? undefined
      : withRest(
          input,
          all,
          all.filter((s) => s.color !== REST).map((s) => ({ name: s.name, color: s.color, ...(panels.some((p) => p.lines.includes(s) || p.right?.lines.includes(s)) ? { form: "line" as const } : {}) })),
        ),
  };
}

/** One panel with two scales, when someone has said which of the lines are read on the right. */
function twoScales(input: Input, bars: Series[], lines: Series[]): Panel | undefined {
  const { config, locale } = input;
  const asked = lines.filter((s) => config.rightColumns?.includes(s.name));
  if (!asked.length || asked.length === bars.length + lines.length) return undefined;
  // An amount and a percentage are not written the same way.
  const share = (s: Series) => (s.name.includes("%") ? { ...s, num: numbersOf(locale, config, "%"), percent: true } : s);
  const code = coin(config);
  const said = (list: Series[]) => list.map((s) => (code && !s.percent && !s.name.includes(code) ? `${s.name} (${code})` : s.name)).join(", ");
  const own = lines.filter((s) => !asked.includes(s)).map(share);
  const right = asked.map(share);
  return { bars, lines: own, config, zero: true, title: config.yAxisLabel || said([...bars, ...own]), right: { lines: right, title: said(right) } };
}

/** The words for the axis, where what stands over the chart does not have the name in it. */
const unlessAbove = (input: Input, name: string | undefined, words: string | undefined) => (name && input.above?.includes(name) ? undefined : words);

/** Lines, with those on the right against a scale of their own. */
export function lines(input: Input, width: number, height: number): Drawing | string {
  const two = twoScales(input, [], input.config.rightColumns?.length ? seriesOf(input) : []);
  return two ? panelled(input, [two], width, height) : cartesian(input, "line", width, height);
}

/** Columns with a line, in a panel each when their sizes have nothing to do with each other. */
export function combo(input: Input, width: number, height: number): Drawing | string {
  const { locale, config } = input;
  const numeric = roles(input).numeric.filter((i) => i !== input.x);
  if (numeric.length < 2) return word(locale, "need", { what: word(locale, "need_two") });
  const all = seriesOf({ ...input, y: numeric });
  const chosen = all.filter((s) => config.comboBarColumns?.includes(s.name));
  const bars = chosen.length && chosen.length < all.length ? chosen : [all[0]];
  const lines = all.filter((s) => !bars.includes(s));
  const size = (list: Series[]) => list.reduce((m, s) => s.values.reduce<number>((n, v) => Math.max(n, Math.abs(v ?? 0)), m), 0);
  const [big, small] = [Math.max(size(bars), size(lines)), Math.min(size(bars), size(lines))];
  const title = config.yAxisLabel || coin(config);
  const two = twoScales(input, bars, lines);
  if (two) return panelled(input, [two], width, height);
  const panels: Panel[] =
    big > small * 4
      ? [
          { bars, lines: [], config, room: 3, title },
          { bars: [], lines, config: without(config), room: 2 },
        ]
      : [{ bars, lines, config, title }];
  return panelled(input, panels, width, height);
}

const ROW = 22;

/** Where a text `long` pixels wide with its middle at `at` stays within the drawing. */
const inside = (at: number, long: number, width: number) => ({ x: Math.max(long / 2, Math.min(width - long / 2, at)), textAnchor: "middle" as const });

/** The height bars that lie down want, or with `close` the least they can be read in. */
export const lyingHeight = (input: Input, close = false): number => {
  const rows = input.config.summed ? 1 : input.y.length;
  const each = close ? Math.max(input.text * 1.15, rows * 7 + 4) : Math.max(ROW, rows * 9 + 8);
  const { xAxisLabel, yAxisLabel, referenceLines, referenceBands } = input.config;
  const told = [xAxisLabel, yAxisLabel, referenceLines?.length || referenceBands?.length].filter(Boolean).length;
  return input.rows.length * each + (input.y.length > 1 ? 30 : 8) + told * input.text * 1.5;
};

/** Bars that lie down where nobody can scroll: the rows there is height for, and how many there are. */
export function lyingStill(input: Input, width: number, height: number): Drawing | string {
  const total = input.rows.length;
  let shown = total;
  while (shown > 1 && lyingHeight({ ...input, rows: input.rows.slice(0, shown) }, true) > height) shown--;
  if (shown === total) return lyingBars(input, width, height);
  const drawing = lyingBars({ ...input, rows: input.rows.slice(0, shown) }, width, height);
  return typeof drawing === "string" ? drawing : { ...drawing, note: word(input.locale, "more_rows", { shown, total }) };
}

/** Bars that lie down, a row per name, so long names can be read. One series has its numbers at the bars and needs no axis. */
export function lyingBars(input: Input, width: number, height: number): Drawing | string {
  const { locale, num, text, config } = input;
  const a = within(names(input), input.cols[input.x], width * 0.44, text);
  // Painted first, so the parts have the first colours: the sum has none.
  const parts = config.summed ? seriesOf({ ...input, y: input.y.slice(1) }) : [];
  const all = seriesOf(input);
  const series = parts.length ? all.slice(0, 1) : all;
  const known = series.flatMap((s) => s.values.filter((v) => v !== null));
  if (!known.length) return a.full.length ? word(locale, "need", { what: word(locale, "need_number") }) : word(locale, "no_data");
  const one = series.length === 1;
  const scaled = one ? byValue(config, series[0].values.filter((_, i) => a.full[i] !== input.rest)) : null;
  // One number per name is written at its bar, and then there is no need for an axis.
  const bare = one && config.showDataLabels !== false;
  const saying = (say: (v: number) => string) => (bare ? series[0].values.map((v) => (v === null ? word(locale, "no_number") : say(v))) : []);
  const whole = saying(num.value);
  // Numbers so long that they leave no room for the bars are written short; the pointer gives them in full.
  const values = widest(whole, text) > width * 0.3 ? saying(num.axis) : whole;
  const marks = [
    ...(config.referenceBands ?? []).map((b) => ({ from: numberIn(b.from), to: numberIn(b.to), label: b.label, color: b.color, style: "band" })),
    ...(config.referenceLines ?? []).map((l) => ({ from: numberIn(l.value), to: numberIn(l.value), label: l.label, color: l.color, style: l.style })),
  ].flatMap((m) => (m.from === null || m.to === null ? [] : [{ ...m, from: Math.min(m.from, m.to), to: Math.max(m.from, m.to) }]));
  const reached = [...known, ...marks.flatMap((m) => [m.from, m.to])];
  const scale = zeroScale(reached, 4);
  const labels = ticksOf(locale, input.config, num, scale);
  const min = bare ? Math.min(0, ...reached) : scale.min;
  const max = bare ? Math.max(0, ...reached) : scale.max;
  const left = Math.min(widest(a.full, text), width * 0.36) + 12;
  // A number stands past the end of its bar, on the side the bar points to: the bars are as long as leaves room for every one.
  const ends = bare ? [...series[0].values.map((v, i) => ({ v: v ?? 0, past: wide(values[i], text) + 10 })), ...marks.flatMap((m) => [m.from, m.to]).map((v) => ({ v, past: 4 }))] : [];
  const reach = (per: number, side: number) => ends.reduce((m, e) => (e.v * side > 0 || (!e.v && side > 0) ? Math.max(m, Math.abs(e.v) * per + e.past) : m), 0);
  let [low, high] = [0, (width - left) / (max - min || 1)];
  for (let i = 0; i < 30; i++) {
    const per = (low + high) / 2;
    if (Math.max(4, reach(per, -1)) + Math.max(4, reach(per, 1)) > width - left) high = per;
    else low = per;
  }
  const before = bare && min < 0 ? reach(low, -1) + min * low : 0;
  const below = config.xAxisLabel || (bare ? undefined : coin(config));
  // Names over the lines and bands, and what the names and the numbers are.
  const top = 4 + (config.yAxisLabel ? text * 1.7 : 0) + (marks.some((m) => m.label) ? text * 1.4 : 0);
  const foot = (bare ? 4 : text * 2) + (below ? text * 1.4 : 0);
  const box: Box = { left: left + before, top, w: Math.max(1, bare ? (max - min) * low : width - left - Math.max(14, Math.ceil(wide(labels[labels.length - 1], text) / 2) + 2)), h: Math.max(1, height - top - foot) };
  const x = (v: number) => box.left + (box.w * (v - min)) / (max - min || 1);
  // A narrow chart writes some of the numbers under it, counted from zero.
  const every = Math.max(1, Math.ceil((widest(labels, text) + text * 0.6) / (box.w / Math.max(1, scale.ticks.length - 1))));
  const zero = Math.max(0, scale.ticks.indexOf(0));
  const band = box.h / a.full.length;
  const each = Math.min(16, (band * (one ? 0.6 : 0.8)) / series.length);
  const added = (i: number) => {
    const [sum, ...lines] = reading(input, [all[0], ...parts], i);
    parts.forEach((p, k) => all[0].values[i] && p.values[i] !== null && (lines[k].share = share(input, p.values[i]!, all[0].values[i]!)));
    return [...lines, { ...sum, color: "" }];
  };
  return {
    body: (at) => (
      <>
        {!bare &&
          scale.ticks.map((v, i) => (
            <g key={v}>
              {config.showGridlines !== false && <line className="hv-grid" style={gridStyle(config)} x1={x(v)} x2={x(v)} y1={box.top} y2={box.top + box.h} />}
              {(i - zero) % every === 0 && (
                <text x={x(v)} y={box.top + box.h + text * 1.35} textAnchor="middle">
                  {labels[i]}
                </text>
              )}
            </g>
          ))}
        {marks.map((m, i) => m.style === "band" && <rect key={`band ${i}`} x={x(m.from)} y={box.top} width={Math.max(1, x(m.to) - x(m.from))} height={box.h} fill={m.color || "var(--hv-ink)"} opacity={0.2} />)}
        {config.yAxisLabel && (
          <text x={0} y={text} className="hv-title">
            {cut(config.yAxisLabel, width, text)}
          </text>
        )}
        {below && (
          <text x={box.left + box.w} y={height - text * 0.35} textAnchor="end" className="hv-title">
            {cut(below, width, text)}
          </text>
        )}
        {a.full.map((name, i) => {
          const middle = box.top + band * (i + 0.5);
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
                if (parts.length) {
                  let sum = 0;
                  return parts.map((p) => {
                    const start = x(sum);
                    sum += p.values[i] ?? 0;
                    // A hair between two parts, so that neighbours in the same tone are two.
                    return <rect key={p.name} className={at !== null && at !== i ? "hv-mark hv-quiet" : "hv-mark"} style={{ "--hv-c": p.color } as object} x={start} y={middle - each / 2} width={Math.max(0, x(sum) - start - 1)} height={each} />;
                  });
                }
                return (
                  <path
                    key={si}
                    className={at !== null && at !== i ? "hv-mark hv-quiet" : "hv-mark"}
                    style={{ "--hv-c": (one && (ownColor(config, name) ?? (name === input.rest ? undefined : scaled?.color(to)))) || s.color } as object}
                    d={lying(from, middle + each * (si - series.length / 2), Math.max(1, Math.abs(x(to) - x(0))), one ? each : Math.max(1, each - 1.5), to < 0)}
                  />
                );
              })}
            </g>
          );
        })}
        <line className="hv-axis" x1={x(0)} x2={x(0)} y1={box.top} y2={box.top + box.h} />
        {marks.map((m, i) => (
          <g key={i}>
            {m.style !== "band" && <line x1={x(m.from)} x2={x(m.from)} y1={box.top} y2={box.top + box.h} stroke={m.color || "var(--hv-ink)"} strokeWidth={1.5} strokeDasharray={m.style === "solid" ? undefined : "6 4"} />}
            {m.label && (
              <text {...inside((x(m.from) + x(m.to)) / 2, wide(m.label, text), width)} y={box.top - text * 0.4} className="hv-halo">
                {m.label}
              </text>
            )}
          </g>
        ))}
        {/* Over the lines, which would strike the numbers through. */}
        {bare &&
          series[0].values.map((v, i) => (
            <text key={i} x={v !== null && v < 0 ? x(v) - 6 : x(v ?? 0) + 6} y={box.top + band * (i + 0.5)} dy="0.32em" textAnchor={v !== null && v < 0 ? "end" : "start"} className="hv-name hv-halo">
              {values[i]}
            </text>
          ))}
      </>
    ),
    stops: a.full.map((head, i) => ({ x: (x(0) + x(Math.max(...series.map((s) => s.values[i] ?? 0)))) / 2, y: box.top + band * i + 2, head, lines: parts.length ? added(i) : reading(input, series, i), ...restAt(input, a, series, i) })),
    find: (_, py) => Math.max(0, Math.min(a.full.length - 1, Math.floor((py - box.top) / band))),
    label: describe({ ...input, cols: input.cols.map((c) => ({ ...c, isTemporal: false })) }, a, all),
    table: tableOf(input, a, all),
    keys: withRest(input, parts.length ? parts : series, fills(parts.length ? parts : series)),
  };
}

const TOTAL = /^(total|totalt|sum|i alt|result|resultat)\b/i;

/**
 * Additions and deductions one after the other, and what they come to: the last row where it says that, else a column of
 * its own. A row in `totalBars`, and a first one that is called a result or a total, stands on the ground and is what the
 * next ones are added to.
 */
export function waterfall(input: Input, width: number, height: number): Drawing | string {
  const { locale, num, text, config } = input;
  const found = pairs(input);
  if (!found) return word(locale, "need", { what: word(locale, "need_number") });
  const given = names({ ...input, x: found.label });
  const own = input.rows.map((r) => numberIn(r[found.value]) ?? 0);
  const last = own[own.length - 1];
  const marked = input.rows.map((r) => (config.totalBars ?? []).includes(String(r[found.label])));
  const total = own.map((_, i) => own.length > 1 && (marked[i] || ((i === 0 || i === own.length - 1) && TOTAL.test(given.full[i].trim()))));
  const before = own.slice(0, -1).reduce((t, v, i) => (total[i] ? v : t + v), 0);
  const summed = own.length > 1 && (total[own.length - 1] || Math.abs(last - before) <= Math.abs(before) * 0.005);
  const whole = word(locale, "total");
  const a: Along = summed ? given : { ...given, full: [...given.full, whole], tick: (i, k) => (i < own.length ? given.tick(i, k) : whole) };
  const values = summed ? own : [...own, before + last];
  const n = values.length;
  const stands = values.map((_, i) => i === n - 1 || total[i]);
  let sum = 0;
  const steps = values.map((v, i) => (stands[i] ? [0, (sum = v)] : [sum, (sum += v)]));
  const scale = scaleFor(steps.flat(), config, height, true);
  const labels = ticksOf(locale, input.config, num, scale);
  const { box, band, x, below } = frame(input, width, height, labels, n, a);
  // Room over the tallest column for its number.
  const y = heightIn({ ...box, top: box.top + text, h: Math.max(1, box.h - text) }, scale);
  const thick = Math.max(1, Math.min(48, band * 0.7));
  const usual = stepColors(config);
  const color = (i: number) => (stands[i] ? usual.total : values[i] < 0 ? usual.down : usual.up);
  const signed = values.map((v, i) => (!stands[i] && v > 0 ? "+" : "") + num.value(v));
  const written = widest(signed, text) < band;
  return {
    body: (at) => (
      <>
        <References config={config} box={box} y={y} text={text} lines={false} />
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
        <References config={config} box={box} y={y} text={text} lines width={width} />
      </>
    ),
    stops: a.full.map((head, i) => ({ x: x(i), y: Math.min(y(steps[i][0]), y(steps[i][1])), head, lines: [{ value: signed[i], exact: (!stands[i] && values[i] > 0 ? "+" : "") + (num.exact ?? num.value)(values[i]) }], raw: a.raw[i] })),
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
  const edges = bins.ticks.map((v) => num.axis(v, lowest === highest ? 0.5 : bins.step, topOf(bins.ticks)));
  const own = { ...input, config: { ...without(config), xAxisLabel: config.xAxisLabel || named(config, input.columns[column]) } };
  const color = input.paint([input.columns[column]])(input.columns[column]);
  const n = count.length;
  // Forty-six of what: a name each, or rows.
  const names = input.cols.filter((c) => c.index !== column);
  const each = names.length === 1 && new Set(input.rows.map((r) => r[names[0].index])).size === input.rows.length;
  const counted = each ? word(locale, "count_of", { what: names[0].name }) : word(locale, "count");
  const title = config.yAxisLabel || counted;
  const plain: Along = { raw: [], full: edges, tick: (i) => edges[i], ordered: true };
  const { box } = frame(own, width - widest(edges.slice(-1), text) / 2, height, labels, n, plain, title);
  const band = box.w / n;
  const y = heightIn(box, scale);
  const every = Math.max(1, Math.ceil((widest(edges, text) + text) / band));
  const range = (i: number) => word(locale, "zero_to", { from: edges[i], to: edges[i + 1] });
  return {
    body: (at) => (
      <>
        <Values box={box} scale={{ ...scale, ticks }} labels={labels} y={y} config={config} text={text} />
        <Titles input={own} box={box} width={width} height={height} title={title} />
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
    table: { head: [input.columns[column], counted], rows: count.map((c, i) => [range(i), number(locale, c)]) },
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
    const key = other.length ? textOf(r[other[0]] ?? word(locale, "none"), locale) : input.columns[column];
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
  const labels = ticksOf(locale, input.config, num, scale);
  const cells = groups.map((g) => [g.name]);
  const a = along(locale, analyzeColumns([""], cells)[0], cells, config, word(locale, "none"));
  const title = config.yAxisLabel || unlessAbove(input, input.columns[column], named(config, input.columns[column]));
  const { box, band, x, below } = frame(input, width, height, labels, n, a, title);
  const y = heightIn(box, scale);
  const half = Math.min(20, band * 0.3);
  const color = input.paint([input.columns[column]])(input.columns[column]);
  return {
    body: (at) => (
      <>
        <References config={config} box={box} y={y} text={text} lines={false} />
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
        <References config={config} box={box} y={y} text={text} lines width={width} />
      </>
    ),
    stops: groups.map((g, i) => ({
      x: x(i),
      y: y(g.high),
      head: a.full[i],
      lines: [
        { name: word(locale, "median"), value: num.value(g.median), exact: (num.exact ?? num.value)(g.median) },
        { name: word(locale, "middle_half"), value: word(locale, "zero_to", { from: num.value(g.q1), to: num.value(g.q3) }) },
        { name: word(locale, "range"), value: word(locale, "zero_to", { from: num.value(g.low), to: num.value(g.high) }) },
      ],
      raw: other.length ? g.name : undefined,
    })),
    find: (px) => Math.max(0, Math.min(n - 1, Math.floor((px - box.left) / band))),
    label: word(locale, "several", { name: input.name || input.columns[column], series: groups.map((g, i) => `${a.full[i]} ${num.value(g.median)}`).join(", ") }),
    table: {
      head: [other.length ? input.columns[other[0]] : "", word(locale, "median"), word(locale, "middle_half"), word(locale, "range")],
      rows: groups.map((g, i) => [
        a.full[i],
        num.value(g.median),
        word(locale, "zero_to", { from: num.value(g.q1), to: num.value(g.q3) }),
        word(locale, "zero_to", { from: num.value(g.low), to: num.value(g.high) }),
      ]),
    },
  };
}
