import { amount, cell, isNumeric, measured, period } from "./format";
import { columnLabel, tr } from "./strings";
import type { Locale, ReportContent, Table } from "./types";

/** One figure with what stands under it, as it was at one time. */
export interface Standing {
  id: string;
  title: string;
  value?: number | null;
  unit?: string | null;
  table?: Table | null;
  points?: [string, number | null][] | null;
  grain?: string | null;
}

/** So many numbers are named for each figure. The rest are counted. */
const NAMED = 3;

const same = (a: number, b: number) => Math.abs(a - b) < 0.005;

/** The names in a row, which are the same before and after: its words and dates. */
const nameOf = (locale: Locale, table: Table, row: any[]): string =>
  table.columns.flatMap((c, j) => (isNumeric(c.type) || c.hidden || row[j] === null ? [] : [cell(locale, row[j], c)])).join(", ");

const total = (table: Table): number[] => table.columns.map((c, j) => (c.adds ? table.rows.reduce((sum, r) => sum + (typeof r[j] === "number" ? r[j] : 0), 0) : 0));

/** The two of a number, with øre only when they look alike without. */
function pair(locale: Locale, before: number, after: number, say: (v: number) => string): { before: string; after: string } {
  const [a, b] = [say(before), say(after)];
  return a === b ? { before: amount(locale, before, "DECIMAL", 2), after: amount(locale, after, "DECIMAL", 2) } : { before: a, after: b };
}

function inTable(locale: Locale, title: string, before: Table, after: Table): string[] {
  const rows = new Map(before.rows.map((r) => [nameOf(locale, before, r), r]));
  const said: string[] = [];
  if (before.rows.length === after.rows.length || rows.size === before.rows.length) {
    for (const row of after.rows) {
      const name = nameOf(locale, after, row);
      const was = rows.get(name);
      if (!was) continue;
      after.columns.forEach((c, j) => {
        const i = before.columns.findIndex((x) => x.name === c.name);
        if (!isNumeric(c.type) || c.hidden || typeof row[j] !== "number" || typeof was[i] !== "number" || same(row[j], was[i])) return;
        const more = after.columns.filter((x) => isNumeric(x.type) && !x.hidden).length > 1;
        const what = [title, name, more && columnLabel(locale, c.name, c.label)].filter(Boolean).join(", ");
        said.push(tr(locale, "changed.number", { what, ...pair(locale, was[i], row[j], (v) => cell(locale, v, c)) }));
      });
    }
  }
  const [then, now] = [before.row_count || before.rows.length, after.row_count || after.rows.length];
  if (then === now) return said;
  const [a, b] = [total(before), total(after)];
  const kept = before.columns.some((c) => c.adds) && before.columns.every((c, i) => a[i] === 0 || same(a[i], b[after.columns.findIndex((x) => x.name === c.name)] ?? NaN));
  return [tr(locale, kept ? "changed.rows_same" : "changed.rows", { what: title, before: String(then), after: String(now) }), ...said];
}

/** What is another number in `now` than it was in `before`, one sentence each, under the figure it belongs to. */
export function numbersMoved(locale: Locale, before: Standing[], now: Standing[]): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  for (const s of now) {
    const was = before.find((x) => x.id === s.id);
    if (!was) {
      out[s.id] = [tr(locale, "changed.added", { what: s.title })];
      continue;
    }
    const said: string[] = [];
    if (typeof was.value === "number" && typeof s.value === "number" && !same(was.value, s.value))
      said.push(tr(locale, "changed.number", { what: s.title, ...pair(locale, was.value, s.value, (v) => measured(locale, v, s.unit)) }));
    if (was.table && s.table) said.push(...inTable(locale, s.title, was.table, s.table));
    if (!said.length)
      for (const [day, v] of s.points ?? []) {
        const then = was.points?.find(([d]) => d === day)?.[1];
        if (typeof v === "number" && typeof then === "number" && !same(v, then))
          said.push(tr(locale, "changed.number", { what: `${s.title}, ${period(locale, day, s.grain ?? "month")}`, ...pair(locale, then, v, (x) => measured(locale, x, s.unit)) }));
      }
    if (said.length) out[s.id] = said.length > NAMED ? [...said.slice(0, NAMED), tr(locale, "changed.more", { count: said.length - NAMED, what: s.title })] : said;
  }
  for (const s of before) if (!now.some((x) => x.id === s.id)) out[s.id] = [tr(locale, "changed.gone", { what: s.title })];
  return out;
}

export const ofReport = (r: Pick<ReportContent, "sections">): Standing[] =>
  r.sections
    .filter((s) => !s.problem)
    .map((s) => ({ id: s.slug, title: s.title, value: s.value, unit: s.unit, table: s.table, points: s.chart?.points, grain: s.chart?.grain }));
