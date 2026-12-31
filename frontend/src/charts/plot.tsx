import type { ReactNode } from "react";
import type { ByValue } from "./byValue";
import { along, type Along, type Column } from "./columns";
import type { Left } from "./fold";
import type { Asked, GeoMap } from "./geo";
import { number, type Locale } from "./format";
import type { Inside, Key } from "./Frame";
import type { Scale } from "./scale";
import type { Numbers } from "./style";
import type { ChartConfig, Row } from "./types";
import { word } from "./words";

/** What a chart is drawn from. Everything in it is settled before the size is known. */
export interface Input {
  columns: string[];
  rows: Row[];
  cols: Column[];
  /** The column along the axis, and those drawn over it. */
  x: number;
  y: number[];
  config: ChartConfig;
  locale: Locale;
  num: Numbers;
  name: string;
  text: number;
  /** Colours for these names, the same for a name from one drawing to the next. */
  paint: (names: string[]) => (name: string) => string;
  /** The word for the piece that holds the names not shown, and what it is made of. */
  rest?: string | null;
  left?: Left | null;
  /** Somebody chose the column along the axis, what the names in it are called elsewhere, and what the numbers are counted in. */
  chosen?: boolean;
  hint?: string | null;
  /** What stands over the drawing already, so that it is not written at the axis too. */
  above?: string | null;
  unit?: string | null;
  /** What a map asks of its places, and the map that came. */
  places?: { asked: Asked | null; map: GeoMap | null | "failed" | undefined };
}

/** What the piece called Other holds at place `at`, with how much of `whole` each name is. `places` when they are names along the axis. */
export function insideOf(input: Pick<Input, "left" | "rest" | "locale">, at: number, num: Numbers, whole?: number | null, places = false): Inside | undefined {
  const { left, rest, locale } = input;
  const row = left?.rows[at];
  if (!left || !rest || !row) return undefined;
  const named = left.names.flatMap((name, i) => (row[i] === null || row[i] === undefined ? [] : [{ name, v: row[i] as number }]));
  // The names are in the order of the whole chart, and at one place of it the largest there comes first.
  if (!places) named.sort((a, b) => b.v - a.v);
  const items = named.map(({ name, v }) => {
    return { name: name === null || name === "" ? word(locale, "none") : String(name), value: (num.exact ?? num.value)(v), share: whole ? shareText(locale, v / whole, null) : undefined, raw: places ? name : undefined };
  });
  items.length = Math.min(items.length, 200);
  return items.length ? { name: rest, items, more: left.more } : undefined;
}

/** Whether a share says too little without a decimal: 4.9% is not 5%. */
const isFine = (v: number) => !!v && Math.abs(v) < 0.1 && (Math.abs(v) < 0.0005 || !Number.isInteger(Math.round(v * 1000) / 10));

/** A share of a whole. The ones in `among` are read together with it, and all have a decimal where one of them needs it. */
export const shareText = (locale: Locale, v: number, among: number[] | null = [v]): string => {
  const digits = !among || among.some(isFine) ? 1 : 0;
  return (v > 0 && v < 0.0005 ? "<" : "") + number(locale, v > 0 && v < 0.0005 ? 0.001 : v, { style: "percent", minimumFractionDigits: digits, maximumFractionDigits: digits });
};

export const wide = (text: string, size: number) => text.length * size * 0.56;
export const widest = (texts: string[], size: number) => texts.reduce((most, t) => Math.max(most, wide(t, size)), 0);

/** As much of a text as fits in `room` pixels. */
export function cut(text: string, room: number, size: number): string {
  const most = Math.floor(room / (size * 0.56) + 1e-6);
  return text.length <= most ? text : most < 2 ? "" : `${text.slice(0, most - 1).trimEnd()}\u2026`;
}

export interface Box {
  left: number;
  top: number;
  w: number;
  h: number;
}

/** From a number to its height in the box. What an axis with limits of its own leaves out stays at the edge. */
export const height = (box: Box, { min, max, log }: Scale) => (v: number) => {
  const part = log ? (v <= min ? 0 : Math.log(v / min) / Math.log(max / min)) : (v - min) / (max - min);
  return box.top + box.h * (1 - Math.max(0, Math.min(1, part)));
};

export const inside = (box: Box, x: number, y: number) => x >= box.left && x <= box.left + box.w && y >= box.top && y <= box.top + box.h;

/** The place whose centre is nearest, within reach. */
export function nearest(points: { x: number; y: number }[], x: number, y: number, reach = 40): number | null {
  let best: number | null = null;
  let least = reach * reach;
  points.forEach((p, i) => {
    const far = (p.x - x) ** 2 + (p.y - y) ** 2;
    if (far <= least) [least, best] = [far, i];
  });
  return best;
}

export const names = (input: Input): Along => along(input.locale, input.cols[input.x], input.rows, input.config, word(input.locale, "none"), input.rest);

/** The columns for a chart that has no use for the choice of `x` and `y`: the first text, and the numbers. */
export function roles(input: Input) {
  const numeric = input.cols.filter((c) => c.isNumeric).map((c) => c.index);
  const other = input.cols.filter((c) => !c.isNumeric).map((c) => c.index);
  return { numeric, other };
}

/** Where a chart of one number per name finds its names and its number: the first two columns, unless the types say otherwise. */
export function pairs(input: Input): { label: number; value: number } | null {
  const { numeric } = roles(input);
  if (!numeric.length) return null;
  return { label: input.x, value: input.y[0] === input.x ? numeric[0] : input.y[0] };
}

/** The names of a column of dates shorter where they do not fit: "Dec 2025" where "December 2025" would lose its year. */
export const within = (a: Along, column: Column | undefined, room: number, text: number): Along =>
  column?.isTemporal && widest(a.full, text) > room ? { ...a, full: a.full.map((_, i) => a.tick(i)) } : a;

const DASH: Record<string, string> = { dashed: "3 3", dotted: "1 3" };

export function gridStyle(config: ChartConfig) {
  return {
    stroke: config.gridlineColor || undefined,
    strokeDasharray: DASH[config.gridlineStyle ?? ""],
    strokeLinecap: config.gridlineStyle === "dotted" ? ("round" as const) : undefined,
  };
}

/** The value axis: a quiet line per step, the baseline a little stronger. */
export function Values({ box, scale, labels, y, config, text }: { box: Box; scale: Scale; labels: string[]; y: (v: number) => number; config: ChartConfig; text: number }) {
  const shown = config.showGridlines !== false;
  const written = !config.hideYLabels;
  // A low panel has room for some of them, counted from zero.
  const gap = scale.ticks.length > 1 ? Math.abs(y(scale.ticks[0]) - y(scale.ticks[1])) : box.h;
  const every = Math.max(1, Math.ceil((text * 1.05) / Math.max(1, gap)));
  const from = Math.max(0, scale.ticks.indexOf(0));
  return (
    <>
      {scale.ticks.map((v, i) => (
        <g key={v}>
          {(shown || v === 0) && (
            <line x1={box.left} x2={box.left + box.w} y1={y(v)} y2={y(v)} className={v === 0 ? "hv-axis" : "hv-grid"} style={v === 0 ? undefined : gridStyle(config)} />
          )}
          {written && (i - from) % every === 0 && (
            <text x={box.left - 8} y={y(v)} dy="0.32em" textAnchor="end" fontSize={text}>
              {labels[i]}
            </text>
          )}
        </g>
      ))}
    </>
  );
}

export interface Under {
  height: number;
  /** How far the first label reaches out to the left of its column. */
  reach: number;
  draw: (x: (i: number) => number, top: number, right: number) => ReactNode;
}

const NOTHING: Under = { height: 8, reach: 0, draw: () => null };

/**
 * Which places in time are named, and how, each name cut into lines by `lines`: as many as there is room for, even
 * steps back from the newest, and the first where it fits.
 */
function namedPlaces(a: Along, band: number, text: number, lines: (s: string) => string[]): { every: number; at: number[]; shown: string[][] } {
  const n = a.full.length;
  const gap = text * 0.5;
  const label = (list: number[]) => list.map((i, k) => lines(a.tick(i, k ? list[k - 1] : undefined)));
  for (let every = Math.max(1, Math.ceil((text * 1.6) / band)); ; every++) {
    let at = a.full.map((_, i) => i).filter((i) => (n - 1 - i) % every === 0);
    let shown = label(at);
    const half = (k: number) => widest(shown[k], text) / 2;
    // The newest is drawn further in where it would run out over the edge.
    const moved = (k: number) => (k === shown.length - 1 ? Math.max(0, half(k) - band / 2) : 0);
    const clear = (k: number) => half(k) + half(k - 1) + gap + moved(k) <= band * (at[k] - at[k - 1]);
    /** The first would stand out under the numbers of the axis. */
    const out = () => half(0) > band * (at[0] + 0.5) + text * 2.3;
    if (at.length > 1 && !at.every((_, k) => !k || clear(k))) continue;
    if (at[0] !== 0) {
      const even = { at, shown };
      at = [0, ...at];
      shown = label(at);
      if (at.length > 2 && !clear(1)) {
        at = [0, ...at.slice(2)];
        shown = label(at);
      }
      if (at.length > 1 && (!clear(1) || out())) ({ at, shown } = even);
    }
    if (at.length > 2 && out()) {
      at = at.slice(1);
      shown = label(at);
      if (!clear(1)) continue;
    }
    return { every, at, shown };
  }
}

/** What the colours of a scale stand for: the number each is the colour of, or the stretch it is for. */
export const keysOf = ({ locale, num }: Input, scaled: ByValue): Key[] =>
  scaled.marks.map(({ color, at, from }, i) => {
    const value = num.axis(at);
    return { color, name: from ? word(locale, "from_value", { value }) : scaled.marks[i + 1]?.from ? word(locale, "below_value", { value }) : value };
  });

/**
 * The names under the columns. Dates and numbers keep level and leave some
 * out, counting back from the newest; names are all wanted, so they fold to two
 * lines, and lean when that is not enough.
 */
export function under(a: Along, band: number, text: number, tall: number, hidden?: boolean | null, angle?: ChartConfig["labelAngle"]): Under {
  if (hidden) return NOTHING;
  const n = a.full.length;
  const line = text * 1.25;
  const flat = Math.ceil(text * 1.9);
  const turned = angle === "lean" || angle === "upright";
  if (angle === "level" && !a.ordered) {
    const said = a.full.map((_, i) => cut(a.tick(i), band - text * 0.5, text));
    return {
      height: flat,
      reach: 0,
      draw: (x, top) =>
        said.map((s, i) => (
          <text key={i} x={x(i)} y={top + text * 1.35} textAnchor="middle">
            {s !== a.tick(i) && <title>{a.full[i]}</title>}
            {s}
          </text>
        )),
    };
  }
  if (a.ordered && !turned) {
    const flatly = namedPlaces(a, band, text, (s) => [s]);
    // With the year under the month there is room for more of the names.
    const folded = flatly.at.length < n ? namedPlaces(a, band, text, (s) => s.match(/^(\D+|\d\. kv\.|Q\d) (\d{4})$/)?.slice(1) ?? [s]) : flatly;
    const { at, shown } = folded.at.length > flatly.at.length ? folded : flatly;
    return {
      height: flat + (shown.some((s) => s.length > 1) ? line : 0),
      reach: 0,
      draw: (x, top, right) =>
        at.map((i, k) => {
          // The newest name must not run out over the edge.
          const to = Math.min(x(i), right - widest(shown[k], text) / 2);
          return (
            <text key={i} x={to} y={top + text * 1.35} textAnchor="middle">
              {shown[k].length === 1
                ? shown[k][0]
                : shown[k].map((part, l) => (
                    <tspan key={l} x={to} dy={l ? line : 0}>
                      {part}
                    </tspan>
                  ))}
            </text>
          );
        }),
    };
  }
  const all = a.full.map((_, i) => a.tick(i));
  const room = band - text * 0.5;
  if (!turned && widest(all, text) <= room) {
    return {
      height: flat,
      reach: 0,
      draw: (x, top) =>
        all.map((s, i) => (
          <text key={i} x={x(i)} y={top + text * 1.35} textAnchor="middle">
            {s}
          </text>
        )),
    };
  }
  const folded = all.map((s) => fold(s, room, text));
  if (!turned && folded.every((f) => f !== null)) {
    return {
      height: flat + line,
      reach: 0,
      draw: (x, top) =>
        folded.map((parts, i) => (
          <text key={i} y={top + text * 1.35} textAnchor="middle">
            {parts!.map((p, k) => (
              <tspan key={k} x={x(i)} dy={k ? line : 0}>
                {p}
              </tspan>
            ))}
          </text>
        )),
    };
  }
  const every = Math.max(1, Math.ceil((text * 1.25) / band));
  // Long names may take a third of the height, and no more.
  const most = Math.max(text * 4, Math.min(text * 14, (tall * 0.36) / 0.71));
  const long = Math.min(widest(all, text), most);
  const lean = angle === "upright" ? long : long * 0.71;
  return {
    height: Math.ceil(lean + text * 1.6),
    reach: angle === "upright" ? 0 : Math.max(0, lean - band / 2),
    draw: (x, top) =>
      all.map((s, i) =>
        i % every ? null : (
          <text key={i} transform={`translate(${x(i) + text * 0.3} ${top + text * 0.9}) rotate(${angle === "upright" ? -90 : -45})`} textAnchor="end">
            {wide(s, text) > most && <title>{s}</title>}
            {cut(s, most, text)}
          </text>
        ),
      ),
  };
}

/** A name on one or two lines, or null when it takes more. */
function fold(name: string, room: number, size: number): string[] | null {
  if (wide(name, size) <= room) return [name];
  const words = name.split(/(?<=[\s/-])/);
  let first = "";
  while (words.length && wide((first + words[0]).trimEnd(), size) <= room) first += words.shift();
  const rest = words.join("");
  return first && wide(rest, size) <= room ? [first.trimEnd(), rest] : null;
}

/** A column with its far end rounded and its foot square on the baseline. */
export function bar(x: number, y: number, w: number, h: number, down = false, round = 4): string {
  const r = Math.max(0, Math.min(round, w / 2, h));
  return down
    ? `M${x} ${y}h${w}v${h - r}q0 ${r} ${-r} ${r}h${2 * r - w}q${-r} 0 ${-r} ${-r}z`
    : `M${x} ${y + h}v${r - h}q0 ${-r} ${r} ${-r}h${w - 2 * r}q${r} 0 ${r} ${r}v${h - r}z`;
}

/** The same lying down. */
export function lying(x: number, y: number, w: number, h: number, back = false, round = 4): string {
  const r = Math.max(0, Math.min(round, h / 2, w));
  return back
    ? `M${x + w} ${y}v${h}h${r - w}q${-r} 0 ${-r} ${-r}v${2 * r - h}q0 ${-r} ${r} ${-r}z`
    : `M${x} ${y}h${w - r}q${r} 0 ${r} ${r}v${h - 2 * r}q0 ${r} ${-r} ${r}h${r - w}z`;
}

/** A piece of a ring; of a disc with `inner` 0. Angles in turns, from the top. */
export function wedge(cx: number, cy: number, outer: number, inner: number, from: number, to: number): string {
  // Fine enough that a slice of nearly all starts and ends in different places.
  const at = (r: number, t: number) => `${+(cx + r * Math.sin(t * 2 * Math.PI)).toFixed(4)} ${+(cy - r * Math.cos(t * 2 * Math.PI)).toFixed(4)}`;
  // An arc that ends where it starts draws nothing, so a whole turn is two halves.
  const whole = (r: number, way: number) => `M${at(r, 0)}A${r} ${r} 0 1 ${way} ${at(r, 0.5)}A${r} ${r} 0 1 ${way} ${at(r, 0)}z`;
  if (to - from > 0.999999) return whole(outer, 1) + (inner > 0 ? whole(inner, 0) : "");
  const long = to - from > 0.5 ? 1 : 0;
  const back = inner > 0 ? `L${at(inner, to)}A${inner} ${inner} 0 ${long} 0 ${at(inner, from)}` : `L${cx} ${cy}`;
  return `M${at(outer, from)}A${outer} ${outer} 0 ${long} 1 ${at(outer, to)}${back}z`;
}
