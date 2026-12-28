import { along, numberIn } from "./columns";
import { number } from "./format";
import type { Drawing } from "./Frame";
import { cut, names, nearest, roles, wedge, wide, widest, type Input } from "./plot";
import { niceScale } from "./scale";
import { word } from "./words";

/*
 * One number, or one row of them, in the room of a card.
 */

const only = (input: Input, value: string, name: string): Pick<Drawing, "stops" | "find" | "label" | "table"> => ({
  stops: [],
  find: () => null,
  label: `${input.name && input.name !== name ? `${input.name}. ` : ""}${name}: ${value}`,
  table: { head: [name], rows: [[value]] },
});

/** The number a card is about: the first there is, in the first row. */
function first(input: Input) {
  const { numeric } = roles(input);
  const column = numeric.find((i) => numberIn(input.rows[0]?.[i]) !== null);
  return column === undefined ? null : { column, value: numberIn(input.rows[0][column])!, all: input.rows.map((r) => numberIn(r[column]) ?? 0) };
}

const need = (input: Input) => word(input.locale, input.rows.length ? "need" : "no_data", { what: word(input.locale, "need_number") });
const within = (v: number) => Math.max(0, Math.min(1, v || 0));

/** A half ring filled to where the number is between the lowest and the highest. */
export function gauge(input: Input, width: number, height: number): Drawing | string {
  const { config, num, text } = input;
  const found = first(input);
  if (!found) return need(input);
  const low = numberIn(config.min) ?? Math.min(0, found.value);
  const most = Math.max(...found.all.map(Math.abs));
  // Left alone, a share goes to one and anything else to a hundred at the least.
  const high = numberIn(config.max) ?? niceScale(low, most && most <= 1 ? 1 : Math.max(100, most)).max;
  const name = input.columns[found.column];
  const color = input.paint([name])(name);
  const ends = [num.axis(low), num.axis(high)];
  // A whole screen for one number would leave the number lost inside it.
  const outer = Math.max(12, Math.min(width / 2 - 4, height - text * 1.8, text * 20));
  const thick = Math.max(6, outer * 0.2);
  const [cx, cy] = [width / 2, (height + outer - text * 1.5) / 2];
  const share = within((found.value - low) / (high - low));
  const said = num.value(found.value);
  return {
    ...only(input, `${said} (${ends.join("\u2013")})`, name),
    body: () => (
      <>
        <path className="hv-track" d={wedge(cx, cy, outer, outer - thick, -0.25, 0.25)} />
        {share > 0 && <path className="hv-slice" style={{ "--hv-c": color } as object} d={wedge(cx, cy, outer, outer - thick, -0.25, -0.25 + share / 2)} />}
        <text x={cx} y={cy - 2} textAnchor="middle" className="hv-big" fontSize={Math.min(Math.max(34, outer * 0.2), ((outer - thick) * 1.7) / Math.max(2.4, said.length * 0.6))}>
          {said}
        </text>
        <text x={cx - outer + thick / 2} y={cy + text * 1.3} textAnchor={wide(ends[0], text) > thick ? "start" : "middle"} dx={wide(ends[0], text) > thick ? -thick / 2 : 0}>
          {ends[0]}
        </text>
        <text x={cx + outer - thick / 2} y={cy + text * 1.3} textAnchor={wide(ends[1], text) > thick ? "end" : "middle"} dx={wide(ends[1], text) > thick ? thick / 2 : 0}>
          {ends[1]}
        </text>
      </>
    ),
  };
}

/** One number as a share of its goal. */
export function progress(input: Input, width: number, height: number): Drawing | string {
  const { config, num, text, locale, rows } = input;
  const found = first(input);
  if (!found) return need(input);
  const second = rows.length === 1 ? roles(input).numeric.find((i) => i > found.column && numberIn(rows[0][i])) : undefined;
  const set = numberIn(config.max) ?? numberIn(config.target);
  const largest = found.all.reduce((m, v) => (Math.abs(v) > Math.abs(m) ? v : m), 0);
  const goal = set ?? (second === undefined ? largest || 100 : numberIn(rows[0][second])!);
  const name = input.columns[found.column];
  const { other } = roles(input);
  const own = other.length && rows[0][other[0]] !== null ? along(locale, input.cols[other[0]], rows, config, name).full[0] : name;
  // The other number of the row is the goal, and says what it is.
  const label = set === null && second !== undefined ? `${own} ${word(locale, "against", { name: input.columns[second] })}` : own;
  // A loss is no progress towards a profit, while costs booked as minus amounts are towards theirs.
  const share = goal ? found.value / goal : 0;
  // It is 100 % when it is there and 0 % when nothing is, and not a little before.
  const begun = share > 0 && share < 0.005;
  const said = (begun ? "<" : "") + number(locale, begun ? 0.01 : share > 0.99 && share < 1 ? 0.99 : share, { style: "percent", maximumFractionDigits: 0 });
  const size = Math.max(text, Math.min(26, height / 4));
  const thick = Math.max(8, Math.min(14, height / 6));
  const y = height / 2 + size * 0.35;
  const of = `${num.value(found.value)} / ${num.value(goal)}`;
  return {
    ...only(input, `${said} (${of})`, label),
    body: () => (
      <>
        <text x={0} y={y - size * 0.5} className="hv-big" textAnchor="start" fontSize={size}>
          {said}
        </text>
        {wide(said, size) + wide(of, text) + 16 < width && (
          <text x={width} y={y - size * 0.5} textAnchor="end">
            {of}
          </text>
        )}
        <rect className="hv-track" x={0} y={y} width={width} height={thick} rx={thick / 2} />
        {share > 0 && <rect className="hv-mark" style={{ "--hv-c": input.paint([name])(name) } as object} x={0} y={y} width={Math.max(thick, width * within(share))} height={thick} rx={thick / 2} />}
        {height - y > thick + text * 2 && (
          <text x={0} y={y + thick + text * 1.5}>
            {cut(label, width, text)}
          </text>
        )}
      </>
    ),
  };
}

/** A number against its target, on a track that goes a little past both. */
export function bullet(input: Input, width: number, height: number): Drawing | string {
  const { config, num, text, locale, columns, rows } = input;
  const found = first(input);
  if (!found) return need(input);
  const second = roles(input).numeric.find((i) => i > found.column);
  const target = numberIn(config.target) ?? (second === undefined ? null : numberIn(rows[0][second]));
  // The bar starts at zero, which is at the right end when all of it is below.
  const [least, most] = [Math.min(0, found.value, target ?? 0) * 1.05, Math.max(0, found.value, target ?? 0) * 1.05];
  const scale = niceScale(least, most || (least ? 0 : 100), 4);
  const low = numberIn(config.min) ?? (least ? scale.min : 0);
  const high = numberIn(config.max) ?? scale.max;
  const name = columns[found.column];
  const size = Math.max(text, Math.min(26, height / 4));
  const thick = Math.max(10, Math.min(22, height / 5));
  const y = height / 2 + size * 0.2;
  const x = (v: number) => width * within((v - low) / (high - low || 1));
  const from = x(Math.max(0, low));
  const whole = num.value(found.value);
  const said = wide(whole, size) > width ? num.axis(found.value) : whole;
  const against = (say: (v: number) => string) => (target === null ? "" : `${numberIn(config.target) !== null || second === undefined ? word(locale, "target") : columns[second]} ${say(target)}`);
  const goal = wide(against(num.value), text) > width ? against(num.axis) : against(num.value);
  return {
    ...only(input, target === null ? whole : `${whole}. ${against(num.value)}`, name),
    body: () => (
      <>
        <text x={0} y={y - size * 0.55} className="hv-big" textAnchor="start" fontSize={size}>
          {said}
        </text>
        <rect className="hv-track" x={0} y={y} width={width} height={thick} rx={3} />
        <rect className="hv-mark" style={{ "--hv-c": input.paint([name])(name) } as object} x={Math.min(from, x(found.value), width - 1)} y={y + thick * 0.25} width={Math.max(1, Math.abs(x(found.value) - from))} height={thick / 2} rx={2} />
        {target !== null && (
          <>
            <line className="hv-target" x1={Math.max(1, Math.min(width - 1, x(target)))} x2={Math.max(1, Math.min(width - 1, x(target)))} y1={y - 4} y2={y + thick + 4} />
            <text x={Math.max(wide(goal, text) / 2, Math.min(width - wide(goal, text) / 2, x(target)))} y={y + thick + text * 1.6} textAnchor="middle">
              {goal}
            </text>
          </>
        )}
      </>
    ),
  };
}

/** The shape of a series with no axes: the newest number is written, the rest are read off with the pointer. */
export function sparkline(input: Input, width: number, height: number): Drawing | string {
  const { config, num, text, locale } = input;
  const { numeric } = roles(input);
  // The second column where it is a number, which leaves the first for the period.
  const column = numeric.includes(1) ? 1 : numeric[0];
  if (column === undefined) return need(input);
  const values = input.rows.map((r) => numberIn(r[column]));
  const known = values.flatMap((v, i) => (v === null ? [] : [i]));
  if (!known.length) return word(locale, "no_data");
  const name = input.columns[column];
  const color = config.color || input.paint([name])(name);
  const newest = known[known.length - 1];
  const whole = num.value(values[newest]!);
  // Short, as on an axis, which leaves the currency out.
  const said = config.numberFormat === "currency" && wide(whole, text) < width * 0.4 ? whole : num.axis(values[newest]!);
  const right = wide(said, text) + 14;
  const [low, high] = known.reduce(([a, b], i) => [Math.min(a, values[i]!), Math.max(b, values[i]!)], [Infinity, -Infinity]);
  const [top, foot] = [text, height - 8];
  const x = (i: number) => 5 + ((width - 5 - right) * i) / Math.max(1, values.length - 1);
  const y = (v: number) => (high === low ? (top + foot) / 2 : foot - ((v - low) / (high - low)) * (foot - top));
  const a = names({ ...input, x: column === 0 ? -1 : 0 });
  const where = known.map((i) => ({ x: x(i), y: y(values[i]!) }));
  const d = values.map((v, i) => (v === null ? "" : `${i && values[i - 1] !== null ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`)).join("");
  return {
    body: (at) => {
      const dot = where[at ?? where.length - 1];
      return (
        <g style={{ "--hv-c": color } as object}>
          <path className="hv-line" d={d} />
          <circle className="hv-dot" cx={dot.x} cy={dot.y} r={text * 0.36} />
          <text x={x(newest) + 9} y={y(values[newest]!)} dy="0.32em" className="hv-strong">
            {said}
          </text>
        </g>
      );
    },
    stops: known.map((i, k) => ({ ...where[k], head: column === 0 ? "" : a.full[i], lines: [{ value: num.value(values[i]!) }], raw: column === 0 ? undefined : a.raw[i] })),
    find: (px) => nearest(where.map((p) => ({ x: p.x, y: 0 })), px, 0, Infinity),
    label: `${input.name || name}: ${said}`,
    table: { head: [column === 0 ? "" : input.columns[0], name], rows: known.map((i) => [column === 0 ? String(i + 1) : a.full[i], num.value(values[i]!)]) },
  };
}

/** Three or more numbers of the same kind, each on its own axis out from the middle. A row is a shape. */
export function radar(input: Input, width: number, height: number): Drawing | string {
  const { num, text, locale, columns } = input;
  const { numeric, other } = roles(input);
  if (numeric.length < 3) return input.rows.length ? word(locale, "need", { what: word(locale, "need_three") }) : word(locale, "no_data");
  const rows = input.rows.slice(0, other.length ? 5 : 1);
  const names = other.length ? along(locale, input.cols[other[0]], rows, input.config, word(locale, "none")).full : [];
  const label = (i: number) => (other.length ? names[i] : input.name || columns[numeric[0]]);
  const list = rows.map((r, i) => ({ name: label(i), values: numeric.map((c) => numberIn(r[c]) ?? 0) }));
  const paint = input.paint(list.map((s) => s.name));
  const scale = niceScale(0, Math.max(...list.flatMap((s) => s.values)) || 1, 4);
  // The middle is nothing, so there is no place for less than that.
  const left = list.reduce((t, s) => t + s.values.filter((v) => v < 0).length, 0);
  const titles = numeric.map((c) => columns[c]);
  const n = numeric.length;
  const beside = Math.min(widest(titles, text), width * 0.24) + 8;
  const radius = Math.max(10, Math.min(width / 2 - beside, height / 2 - text * 1.8));
  const [cx, cy] = [width / 2, height / 2];
  const at = (i: number, share: number) => {
    const t = (i / n) * 2 * Math.PI;
    return { x: cx + radius * share * Math.sin(t), y: cy - radius * share * Math.cos(t) };
  };
  const ring = (share: (i: number) => number) => `M${numeric.map((_, i) => at(i, share(i))).map((p) => `${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join("L")}z`;
  const spots = numeric.map((_, i) => at(i, Math.max(0, list[0].values[i]) / scale.max));
  return {
    body: (read) => (
      <>
        {scale.ticks.slice(1).map((v) => (
          <path key={v} className="hv-web" d={ring(() => v / scale.max)} />
        ))}
        {numeric.map((_, i) => {
          const end = at(i, 1);
          const out = { x: end.x + (end.x - cx) * (8 / radius), y: end.y + (end.y - cy) * (8 / radius) };
          const side = Math.abs(end.x - cx) < 1 ? "middle" : end.x > cx ? "start" : "end";
          return (
            <g key={i}>
              <line className="hv-web" x1={cx} y1={cy} x2={end.x} y2={end.y} />
              <text x={out.x} y={out.y + (side === "middle" ? (end.y > cy ? text : 0) : text * 0.32)} textAnchor={side} className="hv-name">
                {cut(titles[i], side === "middle" ? width : beside, text)}
              </text>
            </g>
          );
        })}
        {list.map((s, k) => (
          <path key={k} className="hv-shape" style={{ "--hv-c": paint(s.name) } as object} d={ring((i) => Math.max(0, s.values[i]) / scale.max)} />
        ))}
        {list.length === 1 &&
          spots.map((p, i) => <circle key={i} className="hv-dot" style={{ "--hv-c": paint(list[0].name) } as object} cx={p.x} cy={p.y} r={read === i ? text * 0.45 : text * 0.32} />)}
      </>
    ),
    stops: spots.map((p, i) => ({ ...p, head: titles[i], lines: list.length === 1 ? [{ value: num.value(list[0].values[i]) }] : list.map((s) => ({ name: s.name, value: num.value(s.values[i]), color: paint(s.name) })) })),
    find: (px, py) => {
      const t = (Math.atan2(px - cx, cy - py) / (2 * Math.PI) + 1) % 1;
      return Math.hypot(px - cx, py - cy) > radius + 20 ? null : Math.round(t * n) % n;
    },
    label: word(locale, "several", { name: input.name, series: titles.map((t, i) => `${t} ${num.value(list[0].values[i])}`).join(", ") }),
    table: { head: [other.length ? columns[other[0]] : "", ...titles], rows: list.map((s) => [other.length ? s.name : "", ...s.values.map(num.value)]) },
    keys: list.length > 1 ? list.map((s) => ({ name: s.name, color: paint(s.name) })) : undefined,
    note:
      [left && word(locale, "left_out", { count: left }), rows.length < input.rows.length && word(locale, "more_rows", { shown: rows.length, total: input.rows.length })].filter(Boolean).join(" ") || undefined,
  };
}
