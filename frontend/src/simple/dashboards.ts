import { request } from "../api";
import type { SavedConfig } from "../charts/SavedChart";
import type { NoteLook } from "../charts/Note";
import type { ChartConfig } from "../charts/types";
import type { WidgetData } from "../charts/WidgetChart";
import { safeGetItem, safeSetItem } from "../safeStorage";
import { seen } from "./seen";
import type { Theme } from "./themes";
import type { Check, FigureOf, Lead, Locale, OneName, Opening, Picture, Table, Unfinished } from "./types";

export { WITH_THIS_MONTH, choosePeriod, chosenPeriod, forgetPeriod } from "../chosenPeriod";

/* Dashboards as the server gives them, and the calls that change them. */

export type Form = "figure" | "line" | "column" | "combo" | "stacked" | "grouped" | "stacked100" | "lines" | "bars" | "pie" | "table";
export type Size = "small" | "wide" | "full";
export type Height = "" | "low" | "high";
/** The length of time one point or bar stands for. */
export type Grain = "day" | "week" | "month" | "quarter" | "year";

export interface DashboardCard {
  id: string;
  title: string;
  updated_at: string | null;
  /** The answers on it, as slugs. */
  answers: string[];
  /** What stands on it, in reading order. */
  contents: string[];
}

/** The jobs that load what is on a dashboard, how many of those running have ended, and the sources that did not get there last. */
export interface Refresh {
  jobs: number;
  running: boolean;
  done: number;
  total: number;
  failed: string[];
}

export interface DeletedBoard {
  id: string;
  title: string;
  by: string | null;
  deleted_at: string | null;
  until: string | null;
}

export interface DashboardList {
  dashboards: DashboardCard[];
  /** The one the front page shows. */
  front: string | null;
  answers: { slug: string; title: string }[];
  /** There is something to make a dashboard of. */
  has_data?: boolean;
  /** Deleted ones that can still be brought back, the last one first. */
  bin?: DeletedBoard[];
  can: { change: boolean; build: boolean };
}

export interface TileChange {
  kind: "last12" | "this_year" | "last_year" | "year" | "quarter" | "month" | "before" | "custom";
  difference: number;
  previous: number;
  /** Null when the number before was zero or below. */
  percent: number | null;
  /** Both from and to, not included. */
  now: [string | null, string | null];
  then: [string | null, string | null];
}

export interface Trust {
  checks: Check[];
  checked_at: string | null;
  /** Built again since its checks were run. */
  stale: boolean;
  updated_at: string | null;
  /** When it was last calculated. */
  built_at?: string | null;
  refresh: { running: boolean; failed: boolean };
}

/** How the names on a tile stand: by the number, or by the name. */
export type Order = "desc" | "asc" | "name";

export interface Made extends WidgetData {
  widget_type: "chart" | "kpi" | "table";
  chart_type: string | null;
  /** The usual chart for its form: only the settings differ. */
  usual: boolean;
  column_types: string[];
  config: SavedConfig;
}

export interface Tile {
  id: string;
  source: "sql" | "answer" | "metric";
  size: Size;
  /** How high its chart is, where that can be chosen; an empty one is the usual. */
  height?: Height | null;
  /** The answer's slug, for a tile that shows one. */
  answer: string | null;
  /** The tile has a name of its own. */
  named: boolean;
  form: Form | "chart" | "text";
  forms: Form[];
  /** How long each point is, and what it can be; none for an answer without a time. */
  step?: Grain | null;
  steps?: Grain[];
  /** Which months of the period the figure is without, and why. */
  left_out?: string;
  /** The order someone chose for its names, and the ones there are to choose between. */
  order?: Order | null;
  orders?: Order[];
  title: string;
  text?: string;
  /** A picture in the place of a text. */
  image?: { src: string; fit: string } | null;
  /** How a text is written, and whether it stands on the page without a box. */
  note?: (NoteLook & { plain?: boolean }) | null;
  chart_type?: string | null;
  config?: Record<string, unknown>;
  /** The colour someone gave the tile in the engineer view, and what it says when it has no numbers. */
  background?: string | null;
  empty_text?: string | null;
  /** How the engineer view draws it, where that is another chart or by settings this view has no words for. */
  made?: Made | null;
  result?: { columns: string[]; column_types?: string[]; rows: any[][]; row_count?: number; truncated: boolean; adds?: string[] } | null;
  metric?: string;
  label?: string;
  /** What the largest name is the largest of, as in `Headline`. */
  among?: string | null;
  /** What the figure is called, where the answer has several and the title does not say which one it is. */
  called?: string | null;
  /** The question is which of them it is: the name that answers it, and its number. */
  lead?: Lead | null;
  /** As in `Headline`. */
  opening?: Opening | null;
  unit?: string | null;
  /** How the number differs from what was asked. */
  caveat?: string | null;
  /** Which of the periods shown the data has only a part of. */
  covers?: string | null;
  /** The answer has a time in it. */
  timed: boolean;
  /** The dashboard's period decides what this tile shows. */
  in_period: boolean;
  /** The stretch of time the numbers are of by themselves, said beside the name. */
  time?: string | null;
  /** Its name says which time it is of, so it stays at that whatever the page's period is. */
  fixed?: boolean;
  /** The day a figure with no time in it stands at, or the period its name gives. */
  as_of?: string | null;
  /** The dates such a figure is added up over, and those it is held against. */
  held?: [string, string] | null;
  held_before?: [string, string] | null;
  /** It stands as it did at the end of the period chosen for the page. */
  followed?: boolean;
  /** A period is chosen for the page, and this figure cannot follow it. */
  apart?: boolean;
  /** The dates chosen are a part of a longer stretch the numbers cannot be cut in: `from` and `to` are then all of it. */
  whole_only?: "month" | "quarter" | "year" | null;
  about?: [string, string] | null;
  /** The period of the figure is not over; `day` is the last one it holds, when that is known. */
  so_far?: { day: string | null } | null;
  /** Its name says "per month" and the figure is of several: what it then is of all of them. */
  over?: "sum" | "one" | "last" | null;
  value?: number | null;
  change?: TileChange | null;
  /** As in `Headline`. */
  than_usual?: string | null;
  left?: string | null;
  /** The same against the year before, for a month or a quarter. */
  year_change?: TileChange | null;
  /** The figure is how far something is from its budget, which is not held against how far it was before. */
  deviates?: boolean;
  /** The numbers begin here, too late for the period to be held against the one before. */
  begins?: string | null;
  points?: [string, number | null][];
  mark?: string | null;
  from?: string | null;
  to?: string | null;
  grain?: string | null;
  bars?: [string | null, number | null][];
  bar_count?: number;
  bar_order?: Picture["order"];
  bar_ends?: [number, number] | null;
  /** The figures of the bars are parts of a whole, and what that is. */
  adds?: boolean;
  whole?: number | null;
  /** What someone chose of how much is shown, whatever the question said. */
  chosen?: { rows: number | null; along: number | null; rest: "together" | "out" | null };
  /** What the figure is of when it stands above a list, and whether it is all or nothing of a whole. */
  of?: FigureOf | null;
  share?: "all" | "none" | null;
  unfinished?: Unfinished | null;
  /** How many rows or bars the question or someone on this page asked for. */
  rows?: number | null;
  /** The answer's other numbers over the same dates. */
  /** `when`, `first` and `own` where one of the two has months without the other: the figure over the months both have. */
  also?: { label: string; value: number; unit: string | null; of?: "all" | "one" | "highest" | "lowest" | null; when?: string; first?: string; own?: number }[];
  /** What `form` is drawn from when it takes more than `points` and `bars`. */
  picture?: Picture | null;
  look?: ChartConfig | null;
  table?: Table | null;
  problem: null | "empty" | "few" | "hidden" | "failed" | "deleted";
  trust: Trust | null;
}

export interface Period {
  id: string;
  kind: string;
  start: string | null;
  end: string | null;
  first: string | null;
  last: string | null;
  /** Newest first, as "2026-11". */
  months: string[];
  /** The same, as "2026-Q3" and "2026". */
  quarters: string[];
  years: string[];
}

export interface Dashboard {
  id: string;
  title: string;
  /** Questions havn suggested asking next. */
  suggestions: string[];
  /** Names that stand for more than one number on it. */
  names?: OneName[];
  /** The sources with invented data it is made of. */
  samples?: string[];
  /** How many things this person can take back, and do again. */
  steps?: { undo: number; redo: number };
  /** The tiles lie in another way here than in the engineer view. */
  own_places?: boolean;
  /** Colours somebody has mixed for a tile here, to choose again. */
  own_colours?: string[];
  theme?: Theme | null;
  /** The first and the last day it is on the front page instead of the usual one. */
  front_dates?: [string, string] | null;
  /** The period of the dashboard itself, whatever this reader has chosen. */
  usual_period?: string;
  /** Nobody has chosen a period: an answer without a step of time is then of the time it was asked about. */
  own_periods?: boolean;
  period: Period;
  tiles: Tile[];
  /** The front page shows this one. */
  front: boolean;
  refresh: Refresh;
  can: { change: boolean; ask: boolean; refresh: boolean; share?: boolean };
}

const send = (method: string, data?: unknown) => ({
  method,
  ...(data === undefined ? {} : { body: JSON.stringify(data) }),
  accept: [400, 403, 404, 409],
});
const at = (id: string) => `/simple/dashboards/${encodeURIComponent(id)}`;
const tileAt = (id: string, tile: string) => `${at(id)}/tiles/${encodeURIComponent(tile)}`;

export const dashboards = {
  list: (locale: Locale) => request<DashboardList>(`/simple/dashboards?locale=${locale}`),
  get: (id: string, period: string | null, locale: Locale) =>
    request<Dashboard>(`${at(id)}?${new URLSearchParams({ ...(period ? { period } : {}), locale })}`, { accept: [403, 404] }),
  create: (title: string, answer: string | null, locale: Locale) =>
    request<DashboardCard>(`/simple/dashboards?locale=${locale}`, send("POST", { title, answer })),
  change: (id: string, data: { title?: string; order?: string[]; drop_suggestion?: string; front?: boolean; as_engineer?: boolean; front_dates?: string[]; period?: string; theme?: Theme }, locale: Locale) =>
    request<DashboardCard>(`${at(id)}?locale=${locale}`, send("PATCH", data)),
  remove: (id: string, answers = false) => request(`${at(id)}${answers ? "?answers=true" : ""}`, send("DELETE")),
  /** The titles of the answers that are on this dashboard only. */
  onlyHere: (id: string) => request<{ answers: string[] }>(`${at(id)}/only-here`),
  copy: (id: string, locale: Locale) => request<DashboardCard>(`${at(id)}/copy?locale=${locale}`, send("POST", {})),
  takeOut: (id: string, locale: Locale) => request<DashboardCard>(`${at(id)}/take-out?locale=${locale}`, send("POST")),
  progress: (id: string) => request<Refresh>(`${at(id)}/refresh`),
  refresh: (id: string) => request(`${at(id)}/refresh`, { method: "POST", accept: [409] }),
  add: (id: string, tile: { answer?: string; text?: string; picture?: string; form?: string; step?: Grain | null; size?: Size; title?: string; at?: number }, locale: Locale) =>
    request<DashboardCard & { added: string }>(`${at(id)}/tiles?locale=${locale}`, send("POST", tile)),
  changeTile: (id: string, tile: string, data: { form?: Form; step?: Grain; size?: Size; height?: Height; text?: string; rows?: number; along?: number; rest?: "together" | "out" | ""; title?: string; order?: Order | ""; look?: Record<string, unknown> }, locale: Locale) =>
    request<DashboardCard>(`${tileAt(id, tile)}?locale=${locale}`, send("PATCH", data)),
  back: (id: string, way: "undo" | "redo", locale: Locale) => request<DashboardCard>(`${at(id)}/${way}?locale=${locale}`, send("POST", {})),
  removeTile: (id: string, tile: string, locale: Locale) =>
    request<DashboardCard>(`${tileAt(id, tile)}?locale=${locale}`, send("DELETE")),
};

/** Nobody has chosen a period, and no tile follows the page's. */
export const itsOwnPeriods = (d: Pick<Dashboard, "id" | "own_periods" | "tiles">, chosen: string | null): boolean =>
  !!d.own_periods && !chosen && d.tiles.some((x) => x.answer) && !d.tiles.some((x) => x.in_period);

export const PERIODS = ["last12", "this_year", "last_year", "all"] as const;
/** Named by where today is; engine/dashboards/windows.py says their dates. */
export const DAYS = ["today", "yesterday", "this_week", "last_week", "last7"] as const;
export const ROLLING = [...DAYS, "this_month", "last_month"] as const;

/** What a dashboard read in one period is kept under, on every page that shows it. */
export const dashboardKey = (id: string, period: string | null, locale: Locale) => `dashboard\n${id}\n${period ?? ""}\n${locale}`;
/** Forget the other periods of a dashboard that is being changed; they show it as it was. */
export const dropOthers = (id: string, period: string | null, locale: Locale) => seen.drop(`dashboard\n${id}\n`, dashboardKey(id, period, locale));
export const listKey = (locale: Locale) => `dashboards\n${locale}`;

const FRONT = "havn_simple_front";

/** The dashboard the front page showed last, so that it can be asked for before the list has said which it is. */
export const lastFront = (): string | null => safeGetItem(FRONT) || null;
export const rememberFront = (id: string | null) => safeSetItem(FRONT, id ?? "");

/**
 * Reads the other usual periods behind the one on the screen, one at a time, so
 * that choosing one shows its numbers at once. Returns what stops it.
 */
export function readAhead(shown: Dashboard, locale: Locale): () => void {
  const { id } = shown;
  // Read without a period, it is also what choosing the period it came back with shows.
  const own = dashboardKey(id, shown.period.id, locale);
  if (!seen.has(own)) seen.put(own, shown);
  let stopped = false;
  const next = async () => {
    for (const period of PERIODS) {
      if (stopped || document.hidden) return;
      const key = dashboardKey(id, period, locale);
      if (seen.has(key)) continue;
      const turn = seen.turn();
      const got = await dashboards.get(id, period, locale).catch(() => null);
      if (got && turn === seen.turn() && !seen.has(key)) seen.put(key, got);
    }
  };
  const timer = setTimeout(next, 400);
  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}
