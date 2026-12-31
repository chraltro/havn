import { useEffect, useState } from "react";
import { isShare } from "../table/totals";
import { numberIn } from "./columns";
import type { Input } from "./plot";
import { PLACES } from "./shared";
import type { Row } from "./types";

/*
 * Where the names of a chart are in the world. The server knows the places
 * and sends the coastline around them (src/havn/geo); a map that has been
 * asked for once is kept.
 */

/** Outlines are flat rows of x and y, in the units `width` and `height` are in. */
export interface GeoMap {
  width: number;
  height: number;
  land: string;
  lines: string;
  marks: { at: number; name: string; nb?: string; x: number; y: number; area: string | null }[];
  areas: Record<string, number[][]>;
  /** The names that are no place. */
  unknown: number[];
  level: string;
  credit: string;
}

/** The names of a map, each once, with the rows it stands in. */
export interface Named {
  text: string | null;
  rows: number[];
}

export interface Asked {
  names: Named[];
  /** The rows that do not say where they are. */
  nowhere: number[];
  /** The column the names are in, -1 where there are only points. */
  column: number;
  /** The column the numbers are in, -1 where each place only is one. */
  value: number;
  /** Whether several numbers can be added together. */
  adds: boolean;
  /** How many names there was no room for. */
  over: number;
  body: string;
}

/** What the server takes at once. */
const MOST = 1000;
/** What a column is called that holds places, the country they are in, or how far north and east they are. */
const [LAT, LON, COUNTRY, PLACE, AVERAGE] = (["lat", "lon", "country", "place", "average"] as const).map((what) => new RegExp(PLACES[what], "i"));

const said = (v: unknown) => (typeof v === "string" && v ? v : undefined);

/** What to ask of the places in the rows, or null where there is no column with any. */
export function askOf(input: Input): Asked | null {
  const { columns, rows, cols, config } = input;
  const numeric = cols.filter((c) => c.isNumeric).map((c) => c.index);
  const [lat, lon] = [LAT, LON].map((is) => numeric.find((i) => is.test(columns[i])) ?? -1);
  const placed = lat >= 0 && lon >= 0;
  const left = cols.filter((c) => !placed || (c.index !== lat && c.index !== lon));
  // A date is no place, and a code of numbers is one only where its column says so.
  const name = input.chosen ? input.x : (left.find((c) => !c.isTemporal && PLACE.test(columns[c.index])) ?? left.find((c) => c.isText && !c.isTemporal))?.index ?? -1;
  if (name < 0 && !placed) return null;
  const free = left.filter((c) => c.isNumeric && c.index !== name).map((c) => c.index);
  const value = free.find((i) => input.y.includes(i)) ?? free[0] ?? -1;
  const within = left.find((c) => c.isText && c.index !== name && COUNTRY.test(columns[c.index]))?.index ?? -1;
  const called = input.hint ?? columns[name];
  const below = value >= 0 && rows.some((r) => (numberIn(r[value]) ?? 0) < 0);
  const adds = config.adds || ((config.adds === undefined || below) && value >= 0 ? !isShare(columns[value]) && !AVERAGE.test(columns[value]) && input.unit?.trim() !== "%" : value < 0);

  const held = new Map<string, Named & { point: [number, number] | null; within: string | null }>();
  const nowhere: number[] = [];
  rows.forEach((r, i) => {
    const text = name < 0 || r[name] === null || r[name] === undefined || r[name] === "" ? null : String(r[name]);
    const at = placed ? [numberIn(r[lat]), numberIn(r[lon])] : null;
    const point = at && at[0] !== null && at[1] !== null ? (at as [number, number]) : null;
    if (input.rest && text === input.rest) return;
    if (text === null && !point) {
      nowhere.push(i);
      return;
    }
    const home = within < 0 || !r[within] ? null : String(r[within]);
    const key = JSON.stringify([text, point, home]);
    const there = held.get(key);
    if (there) there.rows.push(i);
    else held.set(key, { text, rows: [i], point, within: home });
  });
  const size = (n: Named) => (value < 0 ? n.rows.length : Math.abs(sumOf(rows, n.rows, value) ?? 0));
  const all = [...held.values()];
  const names = all.length > MOST ? [...all].sort((a, b) => size(b) - size(a)).slice(0, MOST) : all;
  return {
    names,
    nowhere,
    column: name,
    value,
    adds,
    over: all.length - names.length,
    body: JSON.stringify({
      names: names.map((n) => n.text),
      ...(placed ? { points: names.map((n) => n.point) } : {}),
      ...(within >= 0 ? { within: names.map((n) => n.within) } : {}),
      column: called || undefined,
      level: said(config.mapLevel),
      country: said(config.mapCountry),
      by: said(config.mapBy),
      view: said(config.mapView),
    }),
  };
}

/** The numbers of these rows added together. Nothing when none of them has one. */
export function sumOf(rows: Row[], at: number[], column: number): number | null {
  const found = at.flatMap((i) => numberIn(rows[i][column]) ?? []);
  return found.length ? found.reduce((t, v) => t + v, 0) : null;
}

type Answer = GeoMap | null | "failed";
const known = new Map<string, Answer>();
const coming = new Map<string, Promise<Answer>>();
/** Maps kept. The oldest goes first. */
const KEPT = 60;

/** Whether two of the names lie in the same area. */
const shared = (map: GeoMap) => new Set(map.marks.map((m) => m.area ?? m.at)).size < map.marks.length;

async function ask(body: string, adds: boolean): Promise<Answer> {
  try {
    // Open to everybody, and no change of anything: it goes past what the page does after a save.
    const post = async (what: string) => {
      const got = await fetch("/api/geo/map", { method: "POST", headers: { "Content-Type": "application/json" }, body: what });
      if (!got.ok) throw new Error(String(got.status));
      return ((await got.json()) as { map: GeoMap | null }).map;
    };
    const map = await post(body);
    // What cannot be added up has no number for an area with several of the places in it: they are shown one by one.
    return map && !adds && shared(map) ? await post(JSON.stringify({ ...JSON.parse(body), by: "circles" })) : map;
  } catch {
    return "failed";
  }
}

/** The map as soon as it is there: the one that is on its way, or a new one. */
function fetched(key: string, body: string, adds: boolean): Promise<Answer> {
  let there = coming.get(key);
  if (!there) {
    there = ask(body, adds).then((map) => {
      coming.delete(key);
      if (map !== "failed") {
        known.set(key, map);
        if (known.size > KEPT) known.delete(known.keys().next().value as string);
      }
      return map;
    });
    coming.set(key, there);
  }
  return there;
}

/** The map for what is asked, undefined until it has come. */
export function useMapOf(asked: Asked | null): Answer | undefined {
  const key = asked ? `${asked.adds}${asked.body}` : null;
  const [got, setGot] = useState<{ key: string; map: Answer } | null>(null);
  const kept = key ? known.get(key) : undefined;
  const has = key === null || kept !== undefined;
  useEffect(() => {
    if (has || !key || !asked) return;
    let here = true;
    void fetched(key, asked.body, asked.adds).then((map) => here && setGot({ key, map }));
    return () => {
      here = false;
    };
    // The key holds all that is asked.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, has]);
  return kept !== undefined ? kept : got && got.key === key ? got.map : undefined;
}
