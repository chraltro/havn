import { request } from "../api";
import type { Check, Locale, Table } from "./types";

/* Dashboards as the server gives them, and the calls that change them. */

export type Form = "figure" | "line" | "column" | "bars" | "table";
export type Size = "small" | "wide";

export interface DashboardCard {
  id: string;
  title: string;
  updated_at: string | null;
  /** The answers on it, as slugs. */
  answers: string[];
  /** What stands on it, in reading order. */
  contents: string[];
}

export interface DashboardList {
  dashboards: DashboardCard[];
  /** The one the front page shows. */
  front: string | null;
  answers: { slug: string; title: string }[];
  can: { change: boolean; build: boolean };
}

export interface TileChange {
  kind: "last12" | "this_year" | "last_year" | "month" | "before" | "custom";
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
  refresh: { running: boolean; failed: boolean };
}

export interface Tile {
  id: string;
  source: "sql" | "answer" | "metric";
  size: Size;
  /** The answer's slug, for a tile that shows one. */
  answer: string | null;
  /** The tile has a name of its own. */
  named: boolean;
  form: Form | "chart" | "text";
  forms: Form[];
  title: string;
  text?: string;
  chart_type?: string | null;
  config?: Record<string, unknown>;
  result?: { columns: string[]; column_types?: string[]; rows: any[][]; truncated: boolean } | null;
  metric?: string;
  label?: string;
  unit?: string | null;
  /** The answer has a time in it. */
  timed: boolean;
  /** The dashboard's period decides what this tile shows. */
  in_period: boolean;
  value?: number | null;
  change?: TileChange | null;
  points?: [string, number | null][];
  mark?: string | null;
  from?: string | null;
  to?: string | null;
  grain?: string | null;
  bars?: [string | null, number | null][];
  bar_count?: number;
  table?: Table | null;
  problem: null | "empty" | "hidden" | "failed" | "deleted";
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
}

export interface Dashboard {
  id: string;
  title: string;
  /** Questions havn suggested asking next. */
  suggestions: string[];
  period: Period;
  tiles: Tile[];
  can: { change: boolean; ask: boolean };
}

const send = (method: string, data?: unknown) => ({
  method,
  ...(data === undefined ? {} : { body: JSON.stringify(data) }),
  accept: [400, 403, 404],
});
const at = (id: string) => `/simple/dashboards/${encodeURIComponent(id)}`;
const tileAt = (id: string, tile: string) => `${at(id)}/tiles/${encodeURIComponent(tile)}`;

export const dashboards = {
  list: (locale: Locale) => request<DashboardList>(`/simple/dashboards?locale=${locale}`),
  get: (id: string, period: string | null, locale: Locale) =>
    request<Dashboard>(`${at(id)}?${new URLSearchParams({ ...(period ? { period } : {}), locale })}`, { accept: [403, 404] }),
  create: (title: string, answer: string | null, locale: Locale) =>
    request<DashboardCard>(`/simple/dashboards?locale=${locale}`, send("POST", { title, answer })),
  change: (id: string, data: { title?: string; order?: string[]; drop_suggestion?: number }, locale: Locale) =>
    request<DashboardCard>(`${at(id)}?locale=${locale}`, send("PATCH", data)),
  remove: (id: string) => request(at(id), send("DELETE")),
  add: (id: string, tile: { answer: string; form?: string; size?: Size; title?: string; at?: number }, locale: Locale) =>
    request<DashboardCard & { added: string }>(`${at(id)}/tiles?locale=${locale}`, send("POST", tile)),
  changeTile: (id: string, tile: string, data: { form?: Form; size?: Size; title?: string }, locale: Locale) =>
    request<DashboardCard>(`${tileAt(id, tile)}?locale=${locale}`, send("PATCH", data)),
  removeTile: (id: string, tile: string, locale: Locale) =>
    request<DashboardCard>(`${tileAt(id, tile)}?locale=${locale}`, send("DELETE")),
};

export const PERIODS = ["last12", "this_year", "last_year", "all"] as const;

const KEY = "havn_simple_period_";

/** The period this reader last chose, which is theirs alone: the next one to open the dashboard chooses for themselves. */
export function chosenPeriod(id: string): string | null {
  try {
    return localStorage.getItem(KEY + id);
  } catch {
    return null;
  }
}

export function choosePeriod(id: string, period: string) {
  try {
    localStorage.setItem(KEY + id, period);
  } catch {
    /* Private browsing: the choice holds until the page is closed. */
  }
}
