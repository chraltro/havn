import type { ReactNode } from "react";
import { byValue } from "./byValue";
import type { Drawing, Inside, Key, Stop } from "./Frame";
import type { Locale } from "./format";
import { sumOf, type GeoMap, type Named } from "./geo";
import { keysOf, shareText, wide, type Input } from "./plot";
import { tagged } from "./Points";
import { shade } from "./Shares";
import { dot } from "./style";
import type { Cell } from "./types";
import { word } from "./words";

/** One circle or one coloured area, with the names it stands for. */
interface Spot {
  name: string;
  value: number | null;
  names: Named[];
  /** Where it is on the drawing. */
  x: number;
  y: number;
  area: string | null;
}

/** Names that stand on a map before there are only more of them than anybody reads. */
const LABELS = 60;
/** How far the largest number has to be from the middle one before the small ones are told apart by their square root. */
const FAR = 6;

const outline = (rings: number[][]) => rings.map((r) => `M${r.reduce<string[]>((all, v, i) => (i % 2 ? all : [...all, `${v} ${r[i + 1]}`]), []).join("L")}Z`).join("");

const eastOf = (ring: number[]) => ring.filter((_, i) => i % 2 === 0);
const spanOf = (ring: number[]) => Math.max(...eastOf(ring)) - Math.min(...eastOf(ring));

function holds(rings: number[][], x: number, y: number): boolean {
  let within = false;
  for (const r of rings)
    for (let i = 0, j = r.length - 2; i < r.length; j = i, i += 2) {
      const [ax, ay, bx, by] = [r[i], r[i + 1], r[j], r[j + 1]];
      if (ay > y !== by > y && x < ((bx - ax) * (y - ay)) / (by - ay) + ax) within = !within;
    }
  return within;
}

/** What a place is called: as the data has it, and by its name where that is a code. */
function called(text: string | null, mark: GeoMap["marks"][number], own: boolean, locale: Locale): string {
  const name = (locale === "nb" && mark.nb) || mark.name || word(locale, "map_place");
  return !own || !text || /^[A-Z]{2,3}$|^\d+(\.0)?$/.test(text) ? name : text;
}

/** The spots of a map, each with its number. A string says why there are none. */
function spotsOf(input: Input, map: GeoMap, at: (x: number, y: number) => { x: number; y: number }): Spot[] | string {
  const { rows, locale, places, columns } = input;
  const { names, value, adds } = places!.asked!;
  const held = new Map<string, Spot & { marks: GeoMap["marks"] }>();
  for (const mark of map.marks) {
    const key = mark.area ?? `at ${mark.at}`;
    const there = held.get(key);
    if (there) {
      there.names.push(names[mark.at]);
      there.marks.push(mark);
    } else held.set(key, { name: "", value: null, names: [names[mark.at]], marks: [mark], area: mark.area, ...at(mark.x, mark.y) });
  }
  const spots = [...held.values()];
  if (!adds && spots.some((s) => s.names.flatMap((n) => n.rows).length > 1)) return word(locale, "map_apart", { name: columns[value] ?? input.name });
  // Counted in a larger area, a place is no longer what the spot is called.
  const counted = ["continent", "country", "region", "municipality"].includes(String(input.config.mapBy));
  return spots.map(({ marks, ...s }) => ({
    ...s,
    name: called(s.names[0].text, marks[0], !counted && s.names.length === 1, locale),
    value: value < 0 ? s.names.reduce((n, one) => n + one.rows.length, 0) : sumOf(rows, s.names.flatMap((n) => n.rows), value),
  }));
}

/** How far a number is along the scale of colours, 0 to 1. One that towers over the others does not leave them all pale. */
function scaleOf(values: number[]) {
  const sizes = values.map(Math.abs).sort((a, b) => a - b);
  const both = values.some((v) => v < 0) && values.some((v) => v > 0);
  const [least, most] = [both ? 0 : sizes[0], sizes[sizes.length - 1]];
  const bent = most > FAR * (sizes[Math.floor(sizes.length / 2)] || most) ? 2 : 1;
  const share = (v: number) => (most === least ? 1 : ((Math.abs(v) - least) / (most - least)) ** (1 / bent));
  // Where the scale is bent, a number in the middle of it says so.
  const between = bent > 1 ? [least + (most - least) / 4] : [];
  const ends = [...new Set([...(both ? [Math.min(...values), 0, Math.max(...values)] : [values.some((v) => v < 0) ? -least : least, ...between.map((v) => (values.some((n) => n < 0) ? -v : v)), values.some((v) => v < 0) ? -most : most])])];
  return { share, ends };
}

/** Places on a map: an area coloured by its number, and a town as a circle as large as its number. */
export function placesOnMap(input: Input, width: number, height: number): Drawing | string {
  const { locale, num, text, config, places, rows, columns } = input;
  const asked = places?.asked;
  if (!asked) return word(locale, "need", { what: word(locale, "need_place") });
  if (!asked.names.length) return word(locale, "no_data");
  const map = places!.map;
  if (map === undefined) return word(locale, "map_coming");
  if (map === "failed") return word(locale, "map_failed");
  const list = (all: string[]) => (all.length > 4 ? `${all.slice(0, 3).join(", ")}, ${word(locale, "others", { count: all.length - 3 })}` : all.join(", "));
  if (!map) return word(locale, "map_none", { names: list(asked.names.flatMap((n) => n.text ?? [])) });

  const largest = Math.max(8, Math.min(30, Math.min(width, height) / 11));
  // A circle at the edge of the map is as whole as the others.
  const air = map.marks.some((m) => m.area) ? 2 : largest + 3;
  const size = Math.min((width - 2 * air) / map.width, (height - 2 * air) / map.height);
  const [left, top] = [(width - map.width * size) / 2, (height - map.height * size) / 2];
  const found = spotsOf(input, map, (x, y) => ({ x: left + x * size, y: top + y * size }));
  if (typeof found === "string") return found;
  const spots = found.filter((s) => s.value !== null).sort((a, b) => Math.abs(b.value!) - Math.abs(a.value!));
  if (!spots.length) return word(locale, "no_data");

  const of = asked.value < 0 ? (input.name || word(locale, "count")) : columns[asked.value];
  const one = input.paint([of])(of);
  const own = (s: Spot) => config.seriesColors?.[s.name] ?? (s.names.length === 1 && s.names[0].text ? config.seriesColors?.[s.names[0].text] : undefined);
  const hue = (v: number) => (v < 0 ? "var(--hv-2)" : one);
  const filled = spots.filter((s) => s.area);
  const { share, ends } = scaleOf((filled.length ? filled : spots).map((s) => s.value!));
  // The least of them is still another colour than the land.
  const tone = (v: number) => shade(hue(v), 0.1 + 0.9 * share(v));
  const alike = spots.every((s) => s.value === spots[0].value);
  const most = Math.abs(spots[0].value!) || 1;
  const radius = (s: Spot) => (s.area ? 0 : alike ? 5 : 3 + (largest - 3) * Math.sqrt(Math.abs(s.value!) / most));
  const scaled = byValue(config, spots.map((s) => s.value));
  const color = (s: Spot) => own(s) ?? scaled?.color(s.value!) ?? (s.area ? tone(s.value!) : hue(s.value!));
  const whole = asked.adds && asked.value >= 0 && !spots.some((s) => s.value! < 0) ? (config.whole ?? spots.reduce((t, s) => t + s.value!, 0)) : null;

  const stops: Stop[] = spots.map((s) => ({
    x: s.x,
    y: s.y - radius(s),
    head: s.name,
    raw: s.names.length === 1 ? rawOf(input, s.names[0]) : undefined,
    lines: [{ value: num.value(s.value!), exact: (num.exact ?? num.value)(s.value!), share: whole && spots.length > 1 ? shareText(locale, s.value! / whole) : undefined}],
    inside: s.names.length > 1 ? insideOfArea(input, s, asked.value) : undefined,
  }));

  const written = (s: Spot) => (config.showDataLabels ? `${s.name} ${num.axis(s.value!)}` : s.name);
  const box = { left: 2, top: 2, w: width - 4, h: height - 4 - text };
  const roomy = (s: Spot) => {
    const xs = map.areas[s.area!].flatMap(eastOf);
    return (Math.max(...xs) - Math.min(...xs)) * size > Math.max(text * 2, wide(written(s), text) * 0.6);
  };
  const names = config.mapNames === false ? [] : spots.slice(0, LABELS).map((s) => ({ name: s.area && !roomy(s) ? undefined : written(s) }));
  const tags = tagged(names, spots, (i) => radius(spots[i]), box, text, filled.length ? "over" : "apart");
  const flat = `translate(${left} ${top}) scale(${size})`;
  // The Nordics lie on top of Europe, and are what is under the pointer there.
  const reach = (s: Spot) => map.areas[s.area!].reduce((most, r) => Math.max(most, spanOf(r)), 0);
  const layers = spots.flatMap((s, i) => (s.area ? { i, d: outline(map.areas[s.area]), of: reach(s) } : [])).sort((a, b) => b.of - a.of);

  const body = (at: number | null): ReactNode => (
    <>
      {/* There is more land than the chart has room for, and none of it is drawn outside. */}
      <svg className="hv-cut" width={width} height={height}>
      <g transform={flat}>
        <path className="hv-land" d={map.land} />
        {map.lines && <path className="hv-borders" d={map.lines} />}
        {layers.map(({ i, d }) => <path key={i} className="hv-place" fill={color(spots[i])} d={d} />)}
        {/* The outline of the one that is read lies over its neighbours. */}
        {at !== null && spots[at]?.area && <path className="hv-place hv-read" fill="none" d={layers.find((l) => l.i === at)?.d} />}
      </g>
      </svg>
      {spots.map((s, i) => !s.area && <circle key={i} {...dot(config, color(s), at === i)} cx={s.x} cy={s.y} r={radius(s)} />)}
      {tags.map(({ i, x, y, end }) => (
        <text key={i} x={x} y={y} dy="0.32em" textAnchor={end} className="hv-name hv-halo">
          {names[i].name}
        </text>
      ))}
      <text x={width - 4} y={height - 4} textAnchor="end" className="hv-credit hv-halo">
        {map.credit}
      </text>
    </>
  );
  const keys: Key[] | undefined = scaled
    ? keysOf(input, scaled)
    : filled.length > 1 && !alike ? ends.map((v) => ({ name: num.axis(v), color: tone(v) })) : undefined;
  const nowhere: Named[] = asked.nowhere.length ? [{ text: word(locale, "none"), rows: asked.nowhere }] : [];
  const left_ = [...nowhere, ...map.unknown.map((i) => asked.names[i])];
  const missing = left_.map((n) => {
    const v = asked.value < 0 ? null : sumOf(rows, n.rows, asked.value);
    return v === null ? String(n.text) : `${n.text} (${num.value(v)})`;
  });
  const note = [
    missing.length ? word(locale, "map_without", { names: list(missing) }) : "",
    found.length > spots.length ? word(locale, "no_place", { count: found.length - spots.length }) : "",
    asked.over ? word(locale, "more_rows", { shown: asked.names.length, total: asked.names.length + asked.over }) : "",
  ].filter(Boolean);
  return {
    body,
    stops,
    keys,
    find: (px, py) => {
      const [x, y] = [(px - left) / size, (py - top) / size];
      // The smallest circle under the pointer lies on top of the larger ones.
      for (let i = spots.length - 1; i >= 0; i--) if (!spots[i].area && Math.hypot(spots[i].x - px, spots[i].y - py) <= radius(spots[i])) return i;
      const under = layers.filter(({ i }) => holds(map.areas[spots[i].area!], x, y));
      if (under.length) return under[under.length - 1].i;
      const far = spots.map((s) => Math.hypot(s.x - px, s.y - py) - radius(s));
      const near = far.indexOf(Math.min(...far));
      return far[near] <= 18 ? near : null;
    },
    label: word(locale, "bars", { name: input.name || of, first: spots[0].name, max: num.value(spots[0].value!) }),
    table: { head: [word(locale, "map_place"), of], rows: [...spots.map((s) => [s.name, num.value(s.value!)]), ...left_.map((n) => [String(n.text), num.value(asked.value < 0 ? n.rows.length : (sumOf(rows, n.rows, asked.value) ?? 0))])] },
    note: note.length ? note.join(" ") : undefined,
  };
}

const rawOf = ({ rows, places }: Input, name: Named) => (places!.asked!.column < 0 ? undefined : (rows[name.rows[0]][places!.asked!.column] as Cell));

/** The places counted in an area, the largest first. */
function insideOfArea(input: Input, s: Spot, value: number): Inside {
  const { rows, num } = input;
  const all = s.names.map((n) => ({ n, v: value < 0 ? n.rows.length : sumOf(rows, n.rows, value) })).sort((a, b) => Math.abs(b.v ?? 0) - Math.abs(a.v ?? 0));
  return {
    name: s.name,
    items: all.slice(0, 200).map(({ n, v }) => ({ name: n.text ?? "", value: v === null ? word(input.locale, "no_number") : (num.exact ?? num.value)(v), raw: rawOf(input, n) })),
    more: Math.max(0, all.length - 200),
  };
}
