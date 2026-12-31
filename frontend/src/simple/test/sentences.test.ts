import { describe, expect, it } from "vitest";
import { span } from "../format";
import { afterFigure, figureText, headlineSentence, largest, movedText } from "../summary";
import type { Headline, Locale, ReportPeriod } from "../types";
// What tests/test_sentences.py is sent about each ready-made answer, beside what plain SQL says of the same names and months.
import recorded from "./sentences.json";

interface Fact {
  metric: string;
  name?: string | null;
  /** What an account is called in English. */
  named?: string;
  period?: string | null;
  value?: number;
  names?: number;
}
interface Ready {
  title: Record<Locale, string>;
  columns: string[];
  headline: Record<Locale, Headline>;
  section: Record<Locale, any>;
  facts: Fact[];
}
const library = recorded as unknown as Record<string, Ready>;

const plain = (text: string) => text.replace(/[\u00a0\u202f]/g, " ").replace(/−/g, "-");

const MONTHS: Record<Locale, string[]> = {
  nb: ["januar", "februar", "mars", "april", "mai", "juni", "juli", "august", "september", "oktober", "november", "desember"],
  en: ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
};
/** Every month the text names, as its first day, with what names a day or a stretch of months taken out of the text. */
function readMonths(locale: Locale, text: string): { months: string[]; rest: string } {
  const months: string[] = [];
  const rest = text
    .replace(/(per|as of) \d{1,2}\.? \w+\.? \d{4}/gi, "")
    .replace(new RegExp(`(${MONTHS[locale].join("|")}) (\\d{4})`, "gi"), (_, name: string, year: string) => {
      months.push(`${year}-${String(MONTHS[locale].findIndex((m) => m.toLowerCase() === name.toLowerCase()) + 1).padStart(2, "0")}-01`);
      return "";
    });
  return { months, rest };
}

interface Amount {
  value: number;
  digits: number;
  percent: boolean;
}
/** Every number in the text, as it is written there. */
function amounts(locale: Locale, text: string): Amount[] {
  const number = locale === "nb" ? /-?\d{1,3}(?: \d{3})+(?:,\d+)?|-?\d+(?:,\d+)?/g : /-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?/g;
  return [...text.matchAll(number)].map((m) => {
    const written = locale === "nb" ? m[0].replace(/ /g, "").replace(",", ".") : m[0].replace(/,/g, "");
    return { value: Number(written), digits: (written.split(".")[1] ?? "").length, percent: /^ ?%/.test(text.slice(m.index! + m[0].length)) };
  });
}

/** Whether the sentence is about the name, with or without its account number. */
const saysName = (text: string, f: Fact) => !!f.name && [f.name, f.name.replace(/^\d+ /, ""), ...(f.named ? [f.named] : [])].some((n) => text.includes(n));

const near = (a: Amount, v: number) => Math.abs(a.value - v) <= 0.5 * 10 ** -a.digits + 1e-6;

/** The sentences of a text. "30. nov." does not end one. */
const sentences = (text: string) => text.split(/(?<=[^\d\s]{3}\.|%\.|\d\.)\s+(?=\p{Lu}|\d+ til|\d+ to)/u).filter(Boolean);

/**
 * What the books say that a sentence can be about. It is of the names in it, and of all of them when it has none; of the
 * months in it, and of `period` when it has none.
 */
function about(a: Ready, text: string, months: string[], period: string | null): Fact[] {
  const names = [...new Set(a.facts.filter((f) => saysName(text, f)).map((f) => f.name))];
  const when = months.length ? months : [period];
  return a.facts.filter((f) => f.names === undefined && (names.length ? names.includes(f.name!) : f.name === null) && (f.period === null || when.includes(f.period!)));
}

function check(a: Ready, locale: Locale, text: string, period: string | null, before: number[] = []) {
  // "Margin: 40,4 %, mot 35,0 % i oktober 2026": the first of the two is of the figure's own period.
  const parts = sentences(plain(text)).flatMap((s) => {
    const [, now, then] = /^(.*\d.*?), ((?:mot|against) .*)$/.exec(s) ?? [];
    return now && !readMonths(locale, now).months.length ? [now, then] : [s];
  });
  for (const sentence of parts) {
    const { months, rest } = readMonths(locale, sentence);
    const names = a.facts.flatMap((f) => (f.name ? [f.name] : []));
    // A name such as "5000 Wages", and the name of a number such as "31 til 60 dager", are no amounts.
    let left = [...names].sort((x, y) => y.length - x.length).reduce((s, n) => s.split(n).join(""), rest);
    for (const label of (a.headline[locale].also ?? []).map((x) => x.label)) left = left.split(label).join("");
    const known = about(a, sentence, months, period);
    const counts = a.facts.flatMap((f) => (f.names === undefined ? [] : [f.names]));
    for (const found of amounts(locale, left)) {
      const held = known.map((f) => f.value!);
      // "−17,1 % mot oktober 2026": what the figure moved by since the month in the sentence.
      const moved = found.percent && before.length ? known.map((f) => (before[0] / f.value! - 1) * 100) : [];
      const right = [...held, ...moved].some((v) => near(found, v)) || (!found.percent && Number.isInteger(found.value) && counts.some((n) => found.value <= n));
      expect(right, `${a.title[locale]}: ${found.value} in «${sentence}» is none of ${held.slice(0, 8).join(", ")}`).toBe(true);
    }
  }
}

describe.each(Object.entries(library))("%s", (_, a) => {
  it.each(["nb", "en"] as const)("says nothing the books do not say, in %s", (locale) => {
    const h = a.headline[locale];
    const period = h.period?.slice(0, 10) ?? null;
    expect(h.value).not.toBeNull();
    const figure = figureText(locale, h)!;
    check(a, locale, figure, period);
    check(a, locale, headlineSentence(locale, h, a.columns), period);
    check(a, locale, headlineSentence(locale, h, a.columns, true), period);
    for (const part of (movedText(locale, h) ?? "").split(/, (?=-|\+|\d)/).filter(Boolean)) check(a, locale, part, period, [h.value!]);
    // What is of all of them says so, or says that it is an average.
    if (!h.grain) expect(plain(figure)).toMatch(/til sammen|samlet|snitt|in total|overall|average/);
  });

  it.each(["nb", "en"] as const)("names the time the figure is of, in %s", (locale) => {
    const h = a.headline[locale];
    const after = plain(afterFigure(locale, h, largest(locale, h, String)!));
    expect(after).toMatch(/\d{4}/);
    // The difference between two stretches of time names them both.
    if (h.held_before) expect(after).toMatch(/ (mot|against) /);
  });

  it.each(["nb", "en"] as const)("is about October in a report for October, in %s", (locale) => {
    const s = a.section[locale];
    expect(s.problem).toBeNull();
    const facts = a.facts.filter((f) => f.metric === s.metric && f.name === null);
    if (s.kind === "period") {
      expect(s.value).toBeCloseTo(facts.find((f) => f.period === "2026-10-01")!.value!, 2);
      for (const c of s.changes as { period: ReportPeriod; value: number; difference: number }[]) {
        expect(c.value, span(locale, c.period)).toBeCloseTo(facts.find((f) => f.period === c.period.start)!.value!, 2);
        expect(c.difference).toBeCloseTo(s.value - c.value, 2);
      }
    } else if (!s.as_of) {
      // What is added up over the report's own period says that period, and no day.
      expect([s.period.start, s.period.end, s.held]).toEqual(["2026-10-01", "2026-11-01", null]);
    } else {
      // What stands at a moment is taken at the end of the report's period, or has another day beside it.
      expect(s.as_of).toBe(s.period_end ? "2026-10-31" : a.headline[locale].as_of);
      if (s.held) expect([s.held[1], !!s.held_before]).toEqual(["2026-11-01", !!a.headline[locale].held_before]);
    }
  });
});

it("finds a wrong number, a wrong name and a wrong month", () => {
  const a = library["revenue-per-customer-per-month"];
  const facts = a.facts.filter((f) => f.period === "2026-11-01" && f.value !== undefined);
  const [first, second] = facts.filter((f) => f.name);
  const amount = (v: number) => Math.round(v).toLocaleString("en");
  expect(() => check(a, "en", `The largest is ${first.name} with ${amount(first.value!)}.`, "2026-11-01")).not.toThrow();
  expect(() => check(a, "en", `The largest is ${first.name} with ${amount(first.value! + 9)}.`, "2026-11-01")).toThrow();
  if (second) expect(() => check(a, "en", `The largest is ${first.name} with ${amount(second.value!)}.`, "2026-11-01")).toThrow();
  const total = facts.find((f) => f.name === null)!;
  expect(() => check(a, "en", `October 2026 showed ${amount(total.value!)}.`, "2026-11-01")).toThrow();
});
