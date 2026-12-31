import { cell, headingOf } from "../simple/format";
import { STRINGS, tr, type StringId } from "../simple/strings";
import type { Column, Locale } from "../simple/types";

/** A column on the page: where it stands in a row, and how many decimals its numbers get. */
export type Shown = Column & { i: number; places?: number };

/** A cell in words. What havn's own models call a kind of row has a name in both languages. */
export function wordsOf(locale: Locale, value: unknown, column: Column, places?: number): string {
  const known = `judge.kind.${String(value)}`;
  return known in STRINGS ? tr(locale, known as StringId) : cell(locale, value, column, places);
}

/** What a list is about. The one havn comes with is told in both languages, until somebody describes it anew. */
export const aboutOf = (locale: Locale, about?: string | null) =>
  about?.replace(/, one row for each$/, "") === STRINGS["judge.list.odd_postings"].en ? tr(locale, "judge.list.odd_postings") : about;

export const headOf = (locale: Locale, column: Column) => (column.name === "kind" ? tr(locale, "judge.what_now") : headingOf(locale, column));

export const isDay = (type?: string) => /^(DATE|TIMESTAMP)/.test(type ?? "");

/** The month of the year a day is in, as a number from 1. */
export const monthOf = (day: unknown) => Number(String(day ?? "").slice(5, 7));

export const monthName = (locale: Locale, month: number) =>
  new Intl.DateTimeFormat(locale === "nb" ? "nb-NO" : "en-GB", { month: "long", timeZone: "UTC" }).format(Date.UTC(2025, month - 1, 1));
