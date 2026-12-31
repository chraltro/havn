import { byValue } from "./byValue";
import { along, analyzeColumns, numberIn } from "./columns";
import type { Drawing, Stop } from "./Frame";
import { cut, inside, insideOf, keysOf, pairs, roles, shareText, wedge, wide, widest, within, type Box, type Input } from "./plot";
import { MOST_PARTS } from "./shared";
import { inkMixed, inkOn, ownColor, restColor, tint } from "./style";
import type { Cell } from "./types";
import { word } from "./words";

/*
 * Parts of a whole, and numbers in a grid.
 */

interface Part {
  name: string;
  value: number;
  raw?: Cell;
}

const percent = (input: Input, v: number, among?: number[] | null) => shareText(input.locale, v, among);

/** What the pointer or a press says of one part of a whole. */
const partOf = (input: Input, p: Part, total: number, folded?: Part[], among?: number[]) => {
  const rest = isRest(input, p);
  const names = folded && { ...input, rest: p.name, left: { names: folded.map((f) => f.name), rows: [folded.map((f) => f.value)], more: 0 } };
  return {
    head: p.name,
    lines: [{ value: input.num.value(p.value), exact: (input.num.exact ?? input.num.value)(p.value), share: percent(input, p.value / total, null) }],
    raw: rest ? undefined : p.raw,
    inside: rest ? insideOf(names ?? input, 0, input.num, total, true) : undefined,
  };
};

/** The piece the names that are not shown are added together in. */
const isRest = (input: Input, p: Part) => p.raw === undefined || (!!input.rest && p.name === input.rest);

/** One number per name, or what is missing. A number below zero is no part of a whole, and is counted instead. */
function parts(input: Input, room = Infinity): { list: Part[]; left: number; label: number; value: number } | string {
  const found = pairs(input);
  if (!found) return word(input.locale, "need", { what: word(input.locale, "need_number") });
  const column = input.cols[found.label];
  const names = within(along(input.locale, column, input.rows, input.config, word(input.locale, "none"), input.rest), column, room, input.text);
  const rows = input.rows.map((r, i) => ({ name: found.label === found.value ? input.columns[found.value] : names.full[i], raw: names.raw[i], value: numberIn(r[found.value]) ?? 0 }));
  // Rows with the same name are one part: two that look the same say nothing apart.
  const byName = new Map<string, Part>();
  for (const r of rows) byName.set(r.name, byName.has(r.name) ? { ...r, value: byName.get(r.name)!.value + r.value } : r);
  const all = [...byName.values()];
  const list = all.filter((p) => p.value > 0);
  if (!list.length) return word(input.locale, all.length ? "none_above" : "no_data");
  return { list, left: all.filter((p) => p.value < 0).length, ...found };
}

/** Shares of a whole. The names stand beside the ring with their numbers, so no slice has to hold text. */
export function pie(input: Input, width: number, height: number, hole: boolean): Drawing | string {
  const { locale, num, text, config } = input;
  const found = parts(input);
  if (typeof found === "string") return found;
  let { list } = found;
  let folded: Part[] | undefined;
  if (list.length > MOST_PARTS + 1 && !config.settled) {
    const large = [...list].sort((p, q) => q.value - p.value).slice(0, MOST_PARTS);
    const rest = list.filter((p) => !large.includes(p));
    list = [...large, { name: word(locale, "other"), value: rest.reduce((t, p) => t + p.value, 0) }];
    folded = rest.sort((p, q) => q.value - p.value);
  }
  const total = list.reduce((t, p) => t + p.value, 0);
  const shares = list.map((p) => p.value / total);
  const paint = input.paint(list.filter((p) => !isRest(input, p)).map((p) => p.name));
  // Past the colours there are, the same again and lighter. Grey is for what the rest come to.
  let past = 0;
  const own = (name: string) => {
    const color = paint(name);
    return color === "var(--hv-rest)" && !ownColor(config, name) ? tint(past++, config.branded ? config.palette : null) : color;
  };
  const scaled = byValue(config, list.filter((p) => !isRest(input, p)).map((p) => p.value));
  const colors = list.map((p) =>
    isRest(input, p) ? restColor(config, p.name) : scaled ? (ownColor(config, p.name) ?? scaled.color(p.value)) : own(p.name),
  );
  const outer = Math.max(8, Math.min(width, height) / 2 - 4);
  const inner = hole ? outer * 0.64 : 0;
  const [cx, cy] = [width / 2, height / 2];
  let turn = 0;
  const slices = list.map((p) => ({ from: turn, to: (turn += p.value / total) }));
  const middle = (i: number, r: number) => {
    const t = ((slices[i].from + slices[i].to) / 2) * 2 * Math.PI;
    return { x: cx + r * Math.sin(t), y: cy - r * Math.cos(t) };
  };
  const label = (p: Part) => {
    if (config.dataLabelFormat === "value") return num.value(p.value);
    if (config.dataLabelFormat === "percent") return percent(input, p.value / total, shares);
    return `${num.value(p.value)} (${percent(input, p.value / total, shares)})`;
  };
  const sum = num.axis(total);
  // The number in the hole is as large as fits there, and never smaller than the word under it.
  const big = Math.min(text * 2.1, (inner * 1.5) / Math.max(3, sum.length * 0.6));
  return {
    body: (at) => (
      <>
        {list.map((p, i) => (
          <path key={i} className={at !== null && at !== i ? "hv-slice hv-dim" : "hv-slice"} style={{ "--hv-c": colors[i] } as object} d={wedge(cx, cy, outer, inner, slices[i].from, slices[i].to)} />
        ))}
        {config.showDataLabels &&
          list.map((p, i) => {
            const at = middle(i, hole ? (outer + inner) / 2 : outer * 0.68);
            // Only where the slice is wide enough at that distance.
            const room = (p.value / total) * 2 * Math.PI * (hole ? (outer + inner) / 2 : outer * 0.68);
            // The share alone where the amount does not fit: the key beside the pie has both.
            const deep = hole ? outer - inner : Infinity;
            const said = room < wide(label(p), text) * 1.25 || deep < wide(label(p), text) ? percent(input, p.value / total, shares) : label(p);
            if (room < wide(said, text) * 0.9 || deep < wide(said, text)) return null;
            return (
              <text key={i} x={at.x} y={at.y} dy="0.32em" textAnchor="middle" style={{ fill: inkOn(colors[i]) }}>
                {said}
              </text>
            );
          })}
        {hole && inner > text * 2 && (
          <>
            <text x={cx} y={cy + text * 0.1} textAnchor="middle" className="hv-big" fontSize={big}>
              {sum}
            </text>
            <text x={cx} y={cy + text * 1.6} textAnchor="middle" fontSize={Math.min(text, big * 0.85)}>
              {word(locale, "total")}
            </text>
          </>
        )}
      </>
    ),
    stops: list.map((p, i) => ({ ...middle(i, (outer + inner) / 2), ...partOf(input, p, total, folded, shares) })),
    find: (px, py) => {
      const [dx, dy] = [px - cx, py - cy];
      const far = Math.hypot(dx, dy);
      if (far > outer + 2 || far < inner - 2) return null;
      const t = (Math.atan2(dx, -dy) / (2 * Math.PI) + 1) % 1;
      return Math.max(0, slices.findIndex((s) => t < s.to));
    },
    label: word(locale, "several", { name: input.name || input.columns[found.value], series: list.slice(0, 5).map((p) => `${p.name} ${percent(input, p.value / total, shares)}`).join(", ") }),
    table: { head: [input.columns[found.label], input.columns[found.value], word(locale, "share")], rows: list.map((p) => [p.name, num.value(p.value), percent(input, p.value / total, shares)]) },
    keys: list.map((p, i) => ({ name: p.name, color: colors[i], value: label(p) })),
    beside: true,
    note: found.left ? word(locale, "left_out", { count: found.left }) : undefined,
  };
}

/** Rectangles as near to squares as they come, the largest first. */
function squares(values: number[], box: Box): Box[] {
  const total = values.reduce((t, v) => t + v, 0) || 1;
  const areas = values.map((v) => (v / total) * box.w * box.h);
  const placed: Box[] = [];
  let { left, top, w, h } = box;
  const worst = (row: number[], side: number) => {
    const sum = row.reduce((t, a) => t + a, 0);
    return Math.max((side * side * row[0]) / (sum * sum), (sum * sum) / (side * side * row[row.length - 1]));
  };
  for (let i = 0; i < areas.length; ) {
    const side = Math.min(w, h);
    const row = [areas[i++]];
    while (i < areas.length && worst([...row, areas[i]], side) <= worst(row, side)) row.push(areas[i++]);
    const thick = row.reduce((t, a) => t + a, 0) / (side || 1);
    let along = 0;
    for (const a of row) {
      const long = a / (thick || 1);
      placed.push(w >= h ? { left, top: top + along, w: thick, h: long } : { left: left + along, top, w: long, h: thick });
      along += long;
    }
    if (w >= h) [left, w] = [left + thick, w - thick];
    else [top, h] = [top + thick, h - thick];
  }
  return placed;
}

/** One step of a single colour, `share` of the way from the page. */
export const shade = (color: string, share: number) => `color-mix(in oklab, ${color} ${Math.round(12 + share * 88)}%, var(--hv-page))`;

export function treemap(input: Input, width: number, height: number): Drawing | string {
  const { locale, num, text, config } = input;
  const found = parts(input);
  if (typeof found === "string") return found;
  const list = [...found.list].sort((p, q) => q.value - p.value);
  const total = list.reduce((t, p) => t + p.value, 0);
  const boxes = squares(list.map((p) => p.value), { left: 0, top: 0, w: width, h: height });
  // The size says how much and the name says what: a colour for each would only add noise.
  const one = input.paint([input.columns[found.value]])(input.columns[found.value]);
  const named = config.palette && config.palette !== "default" ? input.paint(list.map((p) => p.name)) : null;
  const scaled = byValue(config, list.map((p) => (isRest(input, p) ? null : p.value)));
  const color = (i: number) => config.seriesColors?.[list[i].name] ?? (scaled ? (isRest(input, list[i]) ? restColor(config) : scaled.color(list[i].value)) : named ? named(list[i].name) : shade(one, 0.35 + 0.65 * Math.sqrt(list[i].value / list[0].value)));
  const ink = (i: number) => (config.seriesColors?.[list[i].name] || named || scaled ? inkOn(color(i)) : inkMixed(0.35 + 0.65 * Math.sqrt(list[i].value / list[0].value), one));
  return {
    body: (at) =>
      list.map((p, i) => {
        const b = boxes[i];
        const room = b.w - 14;
        const name = cut(p.name, room, text);
        return (
          <g key={i} className={at !== null && at !== i ? "hv-dim" : undefined}>
            <rect className="hv-cell" x={b.left + 1} y={b.top + 1} width={Math.max(0, b.w - 2)} height={Math.max(0, b.h - 2)} rx={3} style={{ fill: color(i) }} />
            {b.h > text * 1.8 && (name === p.name || name.length > 4) && wide(name, text) <= b.w - 9 && (
              <text x={b.left + 8} y={b.top + text * 1.45} style={{ fill: ink(i) }}>
                {name}
              </text>
            )}
            {b.h > text * 3.2 && wide(num.axis(p.value), text) < room && (
              <text x={b.left + 8} y={b.top + text * 2.8} style={{ fill: ink(i) }} className="hv-strong">
                {num.axis(p.value)}
              </text>
            )}
          </g>
        );
      }),
    stops: list.map((p, i) => ({ x: boxes[i].left + boxes[i].w / 2, y: boxes[i].top + boxes[i].h / 2, ...partOf(input, p, total) })),
    find: (px, py) => {
      const i = boxes.findIndex((b) => inside(b, px, py));
      return i < 0 ? null : i;
    },
    label: word(locale, "bars", { name: input.name || input.columns[found.value], first: list[0].name, max: num.value(list[0].value) }),
    table: { head: [input.columns[found.label], input.columns[found.value], word(locale, "share")], rows: list.map((p) => [p.name, num.value(p.value), percent(input, p.value / total)]) },
    note: found.left ? word(locale, "left_out", { count: found.left }) : undefined,
  };
}

/** What is left after each step, in the order of the rows. */
export function funnel(input: Input, width: number, height: number): Drawing | string {
  const { locale, num, text, config } = input;
  const found = parts(input, width * 0.4);
  if (typeof found === "string") return found;
  // Steps with less room than their name takes would be written on top of each other.
  const list = found.list.slice(0, Math.max(1, Math.floor(height / (text * 1.25))));
  const most = Math.max(...list.map((p) => p.value));
  const color = input.paint([input.columns[found.value]])(input.columns[found.value]);
  const scaled = byValue(config, list.map((p) => (isRest(input, p) ? null : p.value)));
  const left = Math.min(widest(list.map((p) => p.name), text), width * 0.4) + 12;
  const parted = list.map((p) => p.value / list[0].value);
  const shares = parted.map((v) => percent(input, v, parted));
  const whole = list.map((p) => num.value(p.value));
  // Twenty digits beside every bar leave no room for the bars; the pointer gives the number in full.
  const numbers = widest(whole, text) > (width - left) * 0.3 ? list.map((p) => num.axis(p.value)) : whole;
  const lengths = (room: number) => list.map((p) => Math.max(2, (p.value / most) * room));
  let right = widest(shares, text) + 12;
  let room = Math.max(1, width - left - right);
  let long = lengths(room);
  // A number that fits neither in its bar nor beside it takes the place of the shares, which the pointer still gives.
  const crowded = numbers.some((n, i) => wide(n, text) + 10 >= long[i] && wide(n, text) + 12 > (room - long[i]) / 2);
  if (crowded) {
    right = widest(numbers, text) + 12;
    room = Math.max(1, width - left - right);
    long = lengths(room);
  }
  const band = height / list.length;
  const thick = Math.min(44, band * 0.72);
  const x = (i: number) => left + (room - long[i]) / 2;
  const y = (i: number) => band * (i + 0.5) - thick / 2;
  return {
    body: (at) => (
      <>
        {list.slice(1).map((_, i) => (
          <path key={i} className="hv-between" d={`M${x(i)} ${y(i) + thick}h${long[i]}L${x(i + 1) + long[i + 1]} ${y(i + 1)}h${-long[i + 1]}z`} />
        ))}
        {list.map((p, i) => {
          const own = config.seriesColors?.[p.name] ?? (isRest(input, p) ? undefined : scaled?.color(p.value)) ?? color;
          const said = numbers[i];
          const fits = !crowded && wide(said, text) + 10 < long[i];
          return (
            <g key={i}>
              <text x={left - 12} y={band * (i + 0.5)} dy="0.32em" textAnchor="end" className="hv-name">
                {cut(p.name, left - 12, text)}
              </text>
              <rect className={at !== null && at !== i ? "hv-mark hv-quiet" : "hv-mark"} style={{ "--hv-c": own } as object} x={x(i)} y={y(i)} width={long[i]} height={thick} rx={3} />
              <text x={fits ? left + room / 2 : crowded ? width : x(i) + long[i] + 6} y={band * (i + 0.5)} dy="0.32em" textAnchor={fits ? "middle" : crowded ? "end" : "start"} className="hv-strong" style={{ fill: fits ? inkOn(own) : "var(--havn-text)" }}>
                {said}
              </text>
              {!crowded && (
                <text x={width} y={band * (i + 0.5)} dy="0.32em" textAnchor="end">
                  {shares[i]}
                </text>
              )}
            </g>
          );
        })}
      </>
    ),
    stops: list.map((p, i) => ({ x: left + room / 2, y: y(i), head: p.name, lines: [{ value: num.value(p.value), exact: (num.exact ?? num.value)(p.value) }, ...(i ? [{ name: word(locale, "of_first"), value: shares[i] }] : [])].map((l, _, all) => (all.length > 1 && !("name" in l) ? { ...l, name: input.columns[found.value] } : l)), raw: p.raw })),
    find: (_, py) => Math.max(0, Math.min(list.length - 1, Math.floor(py / band))),
    label: word(locale, "several", { name: input.name || input.columns[found.value], series: list.map((p, i) => `${p.name} ${num.value(p.value)} (${shares[i]})`).join(", ") }),
    table: { head: [input.columns[found.label], input.columns[found.value], word(locale, "of_first")], rows: list.map((p, i) => [p.name, num.value(p.value), shares[i]]) },
    note:
      [found.left && word(locale, "left_out", { count: found.left }), list.length < found.list.length && word(locale, "more_rows", { shown: list.length, total: found.list.length })].filter(Boolean).join(" ") ||
      undefined,
  };
}

/** The column that counts, and the two before it that say what. */
function flow(input: Input): { from: number; to: number; value: number } | null {
  const { numeric } = roles(input);
  if (input.columns.length < 3 || !numeric.length) return null;
  const value = numeric.includes(2) ? 2 : numeric[numeric.length - 1];
  const [from, to] = input.columns.map((_, i) => i).filter((i) => i !== value);
  // An amount says how much, and never which.
  const amount = (i: number) => numeric.includes(i) && input.rows.some((r) => !Number.isInteger(numberIn(r[i]) ?? 0));
  if (amount(from) || amount(to)) return null;
  return { from, to, value };
}

/** Two categories as a grid. Darker is more; numbers on both sides of zero get a colour each. */
export function heatmap(input: Input, width: number, height: number): Drawing | string {
  const { locale, num, text, config, rows } = input;
  const found = flow(input);
  if (!found) return word(locale, "need", { what: word(locale, "need_grid") });
  const axis = (column: number) => {
    const list = [...new Map(rows.map((r) => [String(r[column] ?? ""), r[column]])).entries()];
    const cells = list.map(([, v]) => [v]);
    const shape = analyzeColumns([input.columns[column]], cells)[0];
    const a = within(along(locale, shape, cells, config, word(locale, "none")), shape, width * 0.3, text);
    return { at: new Map(list.map(([k], i) => [k, i])), full: a.full, tick: (i: number) => a.tick(i, i ? i - 1 : undefined) };
  };
  const [up, over] = [axis(found.from), axis(found.to)];
  const grid = up.full.map(() => over.full.map(() => null as number | null));
  for (const r of rows) {
    const v = numberIn(r[found.value]);
    if (v !== null) grid[up.at.get(String(r[found.from] ?? ""))!][over.at.get(String(r[found.to] ?? ""))!] = v;
  }
  const known = grid.flat().filter((v) => v !== null);
  if (!known.length) return word(locale, "no_data");
  const [min, max] = known.reduce(([a, b], v) => [Math.min(a, v), Math.max(b, v)], [Infinity, -Infinity]);
  const both = min < 0 && max > 0;
  const far = Math.max(Math.abs(min), Math.abs(max));
  const share = (v: number) => (both ? Math.abs(v) / far : max === min ? 1 : (v - min) / (max - min));
  const one = input.paint([input.columns[found.value]])(input.columns[found.value]);
  const scaled = byValue(config, known);
  const color = (v: number) => scaled?.color(v) ?? shade(both && v < 0 ? "var(--hv-2)" : one, share(v));
  const left = Math.min(widest(up.full, text), width * 0.3) + 10;
  const top = Math.ceil(text * 1.9);
  const [w, h] = [Math.max(1, (width - left) / over.full.length), Math.max(1, (height - top) / up.full.length)];
  const ticks = over.full.map((_, i) => over.tick(i));
  const every = Math.max(1, Math.ceil(Math.min(widest(ticks, text), text * 6) / w));
  const written = h > text * 1.6 && widest(known.map((v) => num.axis(v)), text) + 6 < w;
  // Where the numbers have no room, the ends of the scale say what a shade is.
  const keys = written ? undefined : scaled ? keysOf(input, scaled) :
    [...new Set(both ? [min, 0, max] : [min, max])].map((v) => ({ name: num.axis(v), color: color(v) }));
  const cells: (Stop & { row: number; col: number })[] = [];
  grid.forEach((line, row) =>
    line.forEach((v, col) => {
      cells.push({
        row,
        col,
        x: left + w * (col + 0.5),
        y: top + h * row + 2,
        head: `${up.full[row]}, ${over.full[col]}`,
        lines: [v === null ? { value: word(locale, "no_number") } : { value: num.value(v), exact: (num.exact ?? num.value)(v) }],
      });
    }),
  );
  return {
    body: (at) => (
      <>
        {ticks.map((t, i) =>
          i % every ? null : (
            <text key={i} x={Math.min(left + w * (i + 0.5), width - wide(cut(t, w * every, text), text) / 2)} y={top - text * 0.6} textAnchor="middle">
              {cut(t, w * every, text)}
            </text>
          ),
        )}
        {up.full.map((t, i) =>
          i % Math.max(1, Math.ceil((text * 1.1) / h)) ? null : (
            <text key={i} x={left - 10} y={top + h * (i + 0.5)} dy="0.32em" textAnchor="end">
              {cut(t, left - 10, text)}
            </text>
          ),
        )}
        {cells.map((c, i) => {
          const v = grid[c.row][c.col];
          return (
            <g key={i}>
              <rect
                className={v === null ? "hv-cell hv-none" : at === i ? "hv-cell hv-read" : "hv-cell"}
                style={v === null ? undefined : { fill: color(v) }}
                x={left + w * c.col + 1}
                y={top + h * c.row + 1}
                width={Math.max(0.5, w - 2)}
                height={Math.max(0.5, h - 2)}
                rx={2}
              />
              {written && v !== null && (
                <text x={left + w * (c.col + 0.5)} y={top + h * (c.row + 0.5)} dy="0.32em" textAnchor="middle" style={{ fill: scaled ? inkOn(color(v)) : inkMixed(share(v)) }}>
                  {num.axis(v)}
                </text>
              )}
            </g>
          );
        })}
      </>
    ),
    keys,
    stops: cells,
    find: (px, py) => {
      const [col, row] = [Math.floor((px - left) / w), Math.floor((py - top) / h)];
      return col < 0 || row < 0 || col >= over.full.length || row >= up.full.length ? null : row * over.full.length + col;
    },
    label: word(locale, "bars", { name: input.name || input.columns[found.value], first: cells[grid.flat().indexOf(max)].head, max: num.value(max) }),
    table: {
      head: [input.columns[found.from], ...over.full],
      rows: up.full.map((t, i) => [t, ...grid[i].map((v) => (v === null ? word(locale, "no_number") : num.value(v)))]),
    },
  };
}

interface Node {
  name: string;
  depth: number;
  size: number;
  y: number;
  h: number;
  x: number;
  out: number;
  in: number;
}

/** What goes from where to where. A name that both sends and receives stands between the two. */
export function sankey(input: Input, width: number, height: number): Drawing | string {
  const { locale, num, text, rows } = input;
  const found = flow(input);
  if (!found) return word(locale, "need", { what: word(locale, "need_flow") });
  const [from, to] = [found.from, found.to].map((c) => within(along(locale, input.cols[c], rows, input.config, word(locale, "none")), input.cols[c], width * 0.24, text));
  const links = rows.flatMap((r, i) => {
    const value = numberIn(r[found.value]) ?? 0;
    return value > 0 ? { from: from.full[i], to: to.full[i], value } : [];
  });
  if (!links.length) return word(locale, rows.length ? "none_above" : "no_data");
  const steps = new Map<string, number>();
  for (const l of links) for (const n of [l.from, l.to]) steps.set(n, 0);
  let circle = false;
  for (let round = 0, moved = true; moved; round++) {
    moved = false;
    for (const l of links)
      if (steps.get(l.to)! <= steps.get(l.from)!) {
        steps.set(l.to, steps.get(l.from)! + 1);
        moved = true;
      }
    if (round > steps.size) {
      circle = true;
      break;
    }
  }
  // Going round in a circle has no first step, so each name stands on both sides.
  const nodes = new Map<string, Node>();
  const node = (name: string, side: 0 | 1) => {
    const key = circle ? `${side} ${name}` : name;
    if (!nodes.has(key)) nodes.set(key, { name, depth: circle ? side : steps.get(name)!, size: 0, x: 0, y: 0, h: 0, out: 0, in: 0 });
    return nodes.get(key)!;
  };
  const drawn = links.map((l) => ({ ...l, a: node(l.from, 0), b: node(l.to, 1), color: "", y1: 0, y2: 0, h: 0 }));
  for (const l of drawn) {
    l.a.out += l.value;
    l.b.in += l.value;
  }
  const all = [...nodes.values()];
  for (const n of all) n.size = Math.max(n.out, n.in);
  const last = Math.max(...all.map((n) => n.depth));
  const layers = Array.from({ length: last + 1 }, (_, d) => all.filter((n) => n.depth === d));
  const gap = Math.min(12, height / (3 * Math.max(...layers.map((l) => l.length))));
  // Half a line above and below, for the name of a thin one at the edge.
  const scale = Math.min(...layers.map((l) => (height - text - gap * (l.length - 1)) / l.reduce((t, n) => t + n.size, 0)));
  const side = (d: number) => Math.min(widest(layers[d].map((n) => n.name), text), width * 0.24) + 8;
  const [before, after] = [side(0), side(last)];
  const thick = 10;
  layers.forEach((layer, d) => {
    let y = (height - layer.reduce((t, n) => t + n.size * scale, 0) - gap * (layer.length - 1)) / 2;
    for (const n of layer) {
      n.x = before + ((width - before - after - thick) * d) / (last || 1);
      n.y = y;
      n.h = n.size * scale;
      y += n.h + gap;
    }
  });
  // The largest are named first; one that would be written across another is left to the pointer.
  const written = new Set<Node>();
  for (const layer of layers)
    for (const n of [...layer].sort((p, q) => q.size - p.size))
      if (!layer.some((m) => written.has(m) && Math.abs(m.y + m.h / 2 - n.y - n.h / 2) < text * 1.1)) written.add(n);
  const paint = input.paint([...new Set(drawn.map((l) => l.from))]);
  const used = new Map<string, number>();
  const take = (key: string, h: number) => {
    const y = used.get(key) ?? 0;
    used.set(key, y + h);
    return y;
  };
  // In the order the other ends stand, so ribbons cross as little as they can.
  for (const l of [...drawn].sort((p, q) => p.b.y - q.b.y)) {
    l.h = l.value * scale;
    l.color = paint(l.from);
    l.y1 = l.a.y + take(`out ${l.a.depth} ${l.from}`, l.h);
  }
  for (const l of [...drawn].sort((p, q) => p.a.y - q.a.y)) l.y2 = l.b.y + take(`in ${l.b.depth} ${l.to}`, l.h);
  const start = (l: (typeof drawn)[number]) => l.a.x + thick;
  const said = (l: { from: string; to: string }) => word(locale, "zero_to", l);
  return {
    body: (at) => (
      <>
        {drawn.map((l, i) => {
          const mid = (start(l) + l.b.x) / 2;
          return (
            <path
              key={i}
              className={at === i ? "hv-flow hv-on" : "hv-flow"}
              style={{ "--hv-c": l.color } as object}
              d={`M${start(l)} ${l.y1}C${mid} ${l.y1} ${mid} ${l.y2} ${l.b.x} ${l.y2}v${l.h}C${mid} ${l.y2 + l.h} ${mid} ${l.y1 + l.h} ${start(l)} ${l.y1 + l.h}z`}
            />
          );
        })}
        {all.map((n, i) => {
          const end = n.depth === last && last > 0;
          return (
            <g key={i}>
              <rect x={n.x} y={n.y} width={thick} height={Math.max(1, n.h)} rx={2} style={{ fill: n.out ? paint(n.name) : "var(--hv-ink)" }} />
              {written.has(n) && (
                <text x={end || n.depth ? n.x + thick + 6 : n.x - 6} y={n.y + n.h / 2} dy="0.32em" textAnchor={n.depth ? "start" : "end"} className={n.depth && !end ? "hv-name hv-halo" : "hv-name"}>
                  {cut(n.name, end ? after - 6 : n.depth ? width : before - 6, text)}
                </text>
              )}
            </g>
          );
        })}
      </>
    ),
    stops: drawn.map((l) => ({ x: (start(l) + l.b.x) / 2, y: (l.y1 + l.y2) / 2, head: said(l), lines: [{ value: num.value(l.value), exact: (num.exact ?? num.value)(l.value) }] })),
    find: (px, py) => {
      const i = drawn.findIndex((l) => {
        const t = (px - start(l)) / (l.b.x - start(l));
        if (t < 0 || t > 1) return false;
        // Close to the curve the ribbon is drawn with.
        const y = l.y1 + (l.y2 - l.y1) * t * t * (3 - 2 * t);
        return py >= y && py <= y + l.h;
      });
      return i < 0 ? null : i;
    },
    label: word(locale, "several", { name: input.name || input.columns[found.value], series: drawn.slice(0, 5).map((l) => `${said(l)} ${num.value(l.value)}`).join(", ") }),
    table: { head: [found.from, found.to, found.value].map((i) => input.columns[i]), rows: drawn.map((l) => [l.from, l.to, num.value(l.value)]) },
  };
}
