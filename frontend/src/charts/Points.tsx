import { along, numberIn } from "./columns";
import { cartesian, References, scaleFor, without } from "./Cartesian";
import type { Drawing, Key } from "./Frame";
import { cut, gridStyle, height as heightIn, nearest, roles, Values, wide, widest, type Box, type Input } from "./plot";
import type { Scale } from "./scale";
import { named, topOf } from "./style";
import { word } from "./words";

/*
 * Rows as points between two number axes.
 */

export interface Dot {
  x: number;
  y: number;
  size?: number;
  name?: string;
  color: string;
  lines: { name: string; value: string }[];
}

interface Plane {
  box: Box;
  x: (v: number) => number;
  y: (v: number) => number;
  /** Axes, grid and titles. */
  under: React.ReactNode;
}

/** Two number axes. Neither has to start at zero: the reader compares places, not lengths. */
function plane(input: Input, width: number, height: number, dots: Dot[], xName: string, yName: string, pad: number): Plane {
  const { config, text, num } = input;
  const xs: Scale = scaleFor(dots.map((d) => d.x), without(config), width * 0.6, false);
  const ys: Scale = scaleFor(dots.map((d) => d.y), config, height, false);
  const xLabels = xs.ticks.map((v) => num.axis(v, xs.step, topOf(xs.ticks)));
  const yLabels = ys.ticks.map((v) => num.axis(v, ys.step, topOf(ys.ticks)));
  const left = config.hideYLabels ? 2 : Math.ceil(widest(yLabels, text)) + 12;
  const top = Math.ceil(text * 2.2);
  const right = Math.ceil(wide(xLabels[xLabels.length - 1], text) / 2) + 2;
  const box: Box = { left, top, w: Math.max(1, width - left - right), h: Math.max(1, height - top - text * 3.4) };
  const x = (v: number) => box.left + pad + (box.w - 2 * pad) * ((v - xs.min) / (xs.max - xs.min));
  const y = heightIn({ ...box, top: box.top + pad, h: Math.max(1, box.h - 2 * pad) }, ys);
  const every = Math.max(1, Math.ceil((widest(xLabels, text) + text) / (box.w / Math.max(1, xs.ticks.length - 1))));
  return {
    box,
    x,
    y,
    under: (
      <>
        <References config={config} box={box} y={y} text={text} lines={false} />
        <Values box={box} scale={ys} labels={yLabels} y={y} config={config} text={text} />
        {xs.ticks.map((v, i) => (
          <g key={v}>
            {config.showGridlines !== false && <line className="hv-grid" style={gridStyle(config)} x1={x(v)} x2={x(v)} y1={box.top} y2={box.top + box.h} />}
            {i % every === 0 && !config.hideXLabels && (
              <text x={x(v)} y={box.top + box.h + text * 1.35} textAnchor="middle">
                {xLabels[i]}
              </text>
            )}
          </g>
        ))}
        <text x={0} y={text} className="hv-title">
          {cut(config.yAxisLabel || named(config, yName), width, text)}
        </text>
        <text x={box.left + box.w} y={height - text * 0.35} textAnchor="end" className="hv-title">
          {config.xAxisLabel || named(config, xName)}
        </text>
        <References config={config} box={box} y={y} text={text} lines />
      </>
    ),
  };
}

const MOST = 5000;

/** A point per row: one number along, one or more up. */
export function scatter(input: Input, width: number, height: number): Drawing | string {
  const { columns, cols, rows, num, locale } = input;
  const { numeric, other } = roles(input);
  // Names or dates along the axis: the points stand over them.
  if (!cols[input.x]?.isNumeric && input.y.some((i) => cols[i]?.isNumeric)) return cartesian(input, "dots", width, height);
  if (numeric.length < 2) return word(locale, "need", { what: word(locale, "need_two") });
  const x = input.x;
  const ys = input.y.filter((i) => i !== x && cols[i]?.isNumeric);
  if (!ys.length) return word(locale, "need", { what: word(locale, "need_two") });
  const paint = input.paint(ys.map((i) => columns[i]));
  const names = namesIn(input, other[0]);
  const all: Dot[] = ys.flatMap((yi) =>
    rows.flatMap((r, i) => {
      const [vx, vy] = [numberIn(r[x]), numberIn(r[yi])];
      if (vx === null || vy === null) return [];
      return {
        x: vx,
        y: vy,
        name: names?.[i] ?? columns[yi],
        color: paint(columns[yi]),
        lines: [
          { name: columns[x], value: num.value(vx), exact: (num.exact ?? num.value)(vx) },
          { name: columns[yi], value: num.value(vy), exact: (num.exact ?? num.value)(vy) },
        ],
      };
    }),
  );
  if (!all.length) return word(locale, "no_data");
  const dots = all.slice(0, MOST);
  const radius = dots.length > 400 ? 3 : 4;
  const p = plane(input, width, height, dots, columns[x], columns[ys[0]], radius + 2);
  const keys: Key[] | undefined = ys.length > 1 ? ys.map((i) => ({ name: columns[i], color: paint(columns[i]) })) : undefined;
  return finish(input, p, dots, () => radius, all.length, rows.length * ys.length, keys, [columns[x], ...ys.map((i) => columns[i])], rows.map((r) => [x, ...ys].map((i) => said(input, r[i]))));
}

/** A scatter where the area of a point is a third number, and a fourth column names it. */
export function bubble(input: Input, width: number, height: number): Drawing | string {
  const { columns, rows, locale } = input;
  const { numeric, other } = roles(input);
  if (numeric.length < 3) return numeric.length === 2 ? scatter({ ...input, x: numeric[0], y: [numeric[1]] }, width, height) : word(locale, "need", { what: word(locale, "need_three") });
  const [xi, yi, si] = input.y.length === 2 && ![input.x, ...input.y].some((i) => !numeric.includes(i)) && input.y[0] !== input.x && input.y[1] !== input.x ? [input.x, ...input.y] : numeric;
  const label = other[0] ?? numeric[3];
  const color = input.paint([columns[yi]])(columns[yi]);
  const names = namesIn(input, label);
  const all: Dot[] = rows.flatMap((r, i) => {
    const [x, y, size] = [xi, yi, si].map((i) => numberIn(r[i]));
    if (x === null || y === null) return [];
    const name = names?.[i];
    const shown = [xi, yi, si].map((i) => ({ name: columns[i], value: said(input, r[i]) }));
    return { x, y, size: Math.abs(size ?? 0), name, color: (name && input.config.seriesColors?.[name]) || color, lines: shown };
  });
  if (!all.length) return word(locale, "no_data");
  // The largest first, so a small one is not hidden behind it.
  const dots = all.slice(0, MOST).sort((p, q) => q.size! - p.size!);
  const most = dots[0].size || 1;
  const largest = Math.max(8, Math.min(28, Math.min(width, height) / 11));
  const radius = (d: Dot) => 3 + (largest - 3) * Math.sqrt(d.size! / most);
  const p = plane(input, width, height, dots, columns[xi], columns[yi], largest + 2);
  const head = [xi, yi, si, ...(label === undefined ? [] : [label])];
  return finish(input, p, dots, radius, all.length, rows.length, undefined, head.map((i) => columns[i]), rows.map((r) => head.map((i) => said(input, r[i]))), dots.length <= 15);
}

/** What each point is called: the cells of a column, written for a reader. */
const namesIn = ({ locale, cols, rows, config }: Input, column?: number) =>
  column === undefined ? undefined : along(locale, cols[column], rows, config, word(locale, "none")).full;

const said = (input: Input, v: unknown) => {
  const n = numberIn(v);
  return n === null ? (v === null || v === undefined || v === "" ? word(input.locale, "no_number") : String(v)) : input.num.value(n);
};

type Tag = { i: number; x: number; y: number; end: "start" | "end" | "middle" };

/**
 * A place beside each named point, the largest first, and one whose name would stand over another's is named by its card
 * alone. `how` is "over" for a name on the point itself, and "apart" for one that keeps off the other points.
 */
export function tagged(dots: Pick<Dot, "name">[], spots: { x: number; y: number }[], radius: (i: number) => number, box: Plane["box"], text: number, how?: "over" | "apart"): Tag[] {
  const taken: [number, number, number, number][] = [];
  const out: Tag[] = [];
  dots.forEach((d, i) => {
    if (!d.name) return;
    const { x, y } = spots[i];
    const r = radius(i) + 5;
    const long = wide(d.name, text);
    const tries: (Omit<Tag, "i"> & { left: number })[] = how === "over" ? [{ x, y, end: "middle", left: x - long / 2 }] : [
      { x: x + r, y, end: "start", left: x + r },
      { x: x - r, y, end: "end", left: x - r - long },
      { x, y: y - r - text * 0.4, end: "middle", left: x - long / 2 },
      { x, y: y + r + text * 0.4, end: "middle", left: x - long / 2 },
    ];
    const free = tries.find(({ left, y: at }) => {
      const [top, bottom] = [at - text * 0.55, at + text * 0.55];
      if (left < box.left || left + long > box.left + box.w || top < box.top || bottom > box.top + box.h) return false;
      if (how === "apart" && spots.some((s, n) => n !== i && Math.abs(s.y - at) < radius(n) + text * 0.4 && s.x + radius(n) > left && s.x - radius(n) < left + long)) return false;
      return !taken.some(([l, t, w, b]) => left < w && left + long > l && top < b && bottom > t);
    });
    if (!free) return;
    taken.push([free.left, free.y - text * 0.55, free.left + long, free.y + text * 0.55]);
    out.push({ i, x: free.x, y: free.y, end: free.end });
  });
  return out;
}

function finish(input: Input, p: Plane, dots: Dot[], radius: (d: Dot) => number, total: number, asked: number, keys: Key[] | undefined, head: string[], table: string[][], named = false): Drawing {
  const { text, locale, name } = input;
  const spots = dots.map((d) => ({ x: p.x(d.x), y: p.y(d.y) }));
  // From left to right for the arrow keys.
  const order = dots.map((_, i) => i).sort((a, b) => spots[a].x - spots[b].x);
  const place = new Map(order.map((i, k) => [i, k]));
  return {
    body: (at) => (
      <>
        {p.under}
        {dots.map((d, i) => (
          <circle key={i} className={at !== null && order[at] === i ? "hv-point hv-on" : "hv-point"} style={{ "--hv-c": d.color } as object} cx={spots[i].x} cy={spots[i].y} r={radius(d)} />
        ))}
        {named &&
          tagged(dots, spots, (i) => radius(dots[i]), p.box, text).map(({ i, x, y, end }) => (
            <text key={i} x={x} y={y} dy="0.32em" textAnchor={end} className="hv-name hv-halo">
              {dots[i].name}
            </text>
          ))}
      </>
    ),
    stops: order.map((i) => ({ x: spots[i].x, y: spots[i].y - radius(dots[i]), head: dots[i].name ?? "", lines: dots[i].lines })),
    find: (px, py) => {
      const i = nearest(spots, px, py);
      return i === null ? null : place.get(i)!;
    },
    label: word(locale, "several", { name, series: head.join(", ") }),
    table: { head, rows: table },
    keys,
    note: dots.length < total ? word(locale, "more_rows", { shown: dots.length, total }) : total < asked ? word(locale, "no_place", { count: asked - total }) : undefined,
  };
}
