import { cell, withUnit } from "../simple/format";
import { STRINGS, tr, type StringId } from "../simple/strings";
import type { Column, Locale } from "../simple/types";
import type { JudgeRow } from "./api";
import { wordsOf, type Shown } from "./cells";

/** One thing to go through, for the page that opens a voucher of it. */
export interface Finding {
  title: string;
  why: string[];
  /** The ids of its rows, the one with the largest amount first. What it is odd beside is found by them. */
  flags: string[];
  /** The vouchers it is about. None when what is odd is that there is none. */
  numbers: string[];
  /** Starts an answer about it, where the reader may give one. */
  judge?: (answer: "fine" | "wrong") => void;
}

export const monthIn = (locale: Locale, day: unknown) =>
  new Intl.DateTimeFormat(locale === "nb" ? "nb-NO" : "en-GB", { month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${String(day).slice(0, 10)}T00:00:00Z`));

export const numbersOf = (rows: JudgeRow[], columns: Column[]): string[] => {
  const at = columns.findIndex((c) => c.name.toLowerCase() === "voucher_numbers");
  return at < 0 ? [] : [...new Set(rows.flatMap((r) => (r.cells[at] ? String(r.cells[at]).split(", ") : [])))];
};

/** What lasts is written off over years from this amount, which is the tax office's limit and the one in the model. */
const ASSET_FROM = 30_000;

/**
 * Why havn's own list has a row, in a sentence. It says what the rule in the model found (gold.odd_postings in the
 * library of sources) and nothing it did not. Null for a kind of row somebody has made themselves.
 */
export function whyOf(locale: Locale, row: JudgeRow, columns: Column[], shown: Shown[], alone: boolean): string | null {
  const at = (name: string) => columns.findIndex((c) => c.name.toLowerCase() === name);
  const value = (name: string) => row.cells[at(name)];
  const id = `judge.because.${String(value("kind"))}`;
  const amount = shown.find((c) => c.name.toLowerCase() === "amount");
  if (!(id in STRINGS) || !amount || at("day") < 0) return null;
  const money = (n: number) => withUnit(locale, cell(locale, n, amount, amount.places), amount.unit);
  const [a = "", b = ""] = numbersOf([row], columns);
  const about = shown.find((c) => c.name.toLowerCase() === "about");
  const sum = Math.abs(Number(value("amount")));
  const said = tr(locale, id as StringId, { a, b, amount: money(sum), limit: money(ASSET_FROM), month: monthIn(locale, value("day")), about: about ? wordsOf(locale, value("about"), about) : "" });
  if (id !== "judge.because.far_above_normal") return said;
  const largest = a ? ` ${tr(locale, "judge.largest", { a })}` : "";
  if (!alone || value("case_amount") == null) return said + largest;
  // What is too much is counted from the highest month before. Together with other findings it is about more than this.
  const highest = sum - Number(value("case_amount"));
  return `${said} ${highest < 1 ? tr(locale, "judge.nothing_before") : tr(locale, "judge.highest_before", { amount: money(highest) })}${largest}`;
}

/** So many reasons are given for what belongs together. The rest is in the findings themselves. */
const REASONS = 2;

/** The reasons for a case, one of each kind. */
export function whysOf(locale: Locale, rows: JudgeRow[], columns: Column[], shown: Shown[]): string[] {
  const kind = columns.findIndex((c) => c.name.toLowerCase() === "kind");
  const one = kind < 0 ? rows : [...new Map([...rows].reverse().map((r) => [String(r.cells[kind]), r])).values()].reverse();
  return one.flatMap((r) => whyOf(locale, r, columns, shown, rows.length === 1) ?? []).slice(0, REASONS);
}
