import { covered, dateText, dayBefore, dayText, difference, figure, figures, lastMonth, measured, measuredAs, percent, period, sentence, whole, within } from "./format";
import { spanText } from "../charts/format";
import { columnLabel, STRINGS, tr, type StringId } from "./strings";
import type { Check, FigureOf, Headline, Lead, Locale, Opening, Picture, Unfinished } from "./types";

/** What happened to the number the question was about, and first of all when it is not what the question took for granted. */
export function comparisonSentence(locale: Locale, h: Headline, short = false): string {
  const c = h.comparison!;
  const words = {
    name: sentence(c.name),
    period: covered(locale, c.period, h.grain, c.spans?.period),
    before: covered(locale, c.previous_period, h.grain, c.spans?.previous_period),
  };
  if (c.uneven) return tr(locale, "compare.uneven", words);
  if (c.missing || c.value === null || c.previous === null || c.change === null) return tr(locale, "compare.missing", words);
  const say = measuredAs(locale, h.look?.amounts, h.unit);
  const all = { ...words, from: say(c.previous), to: say(c.value) };
  const way = c.change > 0 ? "up" : c.change < 0 ? "down" : "same";
  const most = short ? "" : largestMover(locale, h);
  if (c.spans) {
    const not = c.holds === false ? `${tr(locale, c.assumed === "up" ? "compare.not_up" : "compare.not_down", all)} ` : "";
    return `${not}${tr(locale, `compare.${way}_spans`, all)}${most}`;
  }
  if (c.holds !== false) return tr(locale, `compare.${way}`, all) + most;
  return `${tr(locale, c.assumed === "up" ? "compare.not_up" : "compare.not_down", all)} ${tr(locale, `compare.it_${way}`, all)}${most}`;
}

/** The group that moved the number the most, when it moved it the way the number went. */
function largestMover(locale: Locale, h: Headline): string {
  const c = h.comparison!;
  const top = c.groups?.[0];
  if (!top || top.label === null || top.from === null || top.to === null || !c.change || top.effect * c.change <= 0) return "";
  const say = measuredAs(locale, h.look?.amounts, h.unit);
  const said = tr(locale, "compare.most", { label: top.label, from: say(top.from), to: say(top.to) });
  return ` ${said}${top.part ? ` ${tr(locale, "compare.most_part", { part: top.part })}` : ""}`;
}

type Ends = Pick<Picture, "order" | "ends">;

/** Which of the names are shown or added up: "de 3 største og de 3 minste". */
export function whichOf(locale: Locale, order: Picture["order"] | "last", shown: number, ends?: Ends["ends"]): string {
  const some = (way: "asc" | "desc" | "least" | "own" | "last", count: number) => tr(locale, `chart.${count === 1 ? "one" : "some"}_${way}`, { count: whole(locale, count) });
  if (!ends || order === "last") return some(order, shown);
  // "The largest and the smallest" are a pair, and alone the lowest of numbers below zero is no small one.
  const other = { desc: "least", asc: "desc", own: "last" } as const;
  return tr(locale, "list.and", { first: some(order === "asc" ? "least" : order, ends[0]), last: some(other[order], ends[1]) });
}

/** The number that stands large, and what it is of when it stands above a list. Null when the names have no number together. */
export function figureOf(locale: Locale, value: number, of?: FigureOf | null): { value: number; said?: string } | null {
  if (!of) return { value };
  if (of.kind === "none") return null;
  if (of.kind === "listed") return { value: of.value, said: tr(locale, "figure.listed", { which: whichOf(locale, of.order, of.count, of.ends) }) };
  return { value, said: tr(locale, of.adds ? "figure.sum" : "figure.one") };
}

type Counts = { unit?: string | null; called?: string | null };

/** `text`, a number, with what it counts after it where it has no unit: "254 driftsstanser". The highest of a group is said of the figure only. */
export const counted = (text: string, h: Counts): string => (h.called && !h.unit?.trim() ? `${text} ${h.called.split(",")[0]}` : text);

/** What the figure is and when it is of, in one go where the time reads on: "driftsstanser til sammen i november". */
export function readOn(said: string, at: string | null | undefined): string {
  if (!said || !at) return said || at || "";
  return `${said}${/^(i|in|on|fra|from|per|as of|hittil|so far|siden|since) /i.test(at) ? " " : ", "}${at}`;
}

export interface Large {
  /** The number, or the name where the question is which one it is. */
  text: string;
  /** What it is, in the words beside it. */
  said: string[];
  /** They do not read on after it: "de 3 største til sammen". */
  apart?: boolean;
  /** What the names are the largest of. It stands last, after the time. */
  among?: string | null;
}

/**
 * What stands largest: the answer to the question, so that whoever reads nothing else has read it. Null when there is none.
 * `say` writes a number the way the place it stands in does.
 */
export function largest(
  locale: Locale,
  h: Counts & { value?: number | null; of?: FigureOf | null; lead?: Lead | null; among?: string | null; grain?: string | null; count?: number | null },
  say: (value: number) => string,
): Large | null {
  // The largest is the largest of something, which its sentence says.
  if (h.lead) return { text: h.lead.label, said: [h.called && h.unit?.trim() ? `${h.called} ${say(h.lead.value)}` : counted(say(h.lead.value), h)], among: h.among };
  const shown = h.value === null || h.value === undefined ? null : figureOf(locale, h.value, h.of);
  // "4,2 timer snitt ventetid" is of all of them unless it says otherwise.
  const whole = h.called && h.of?.kind === "all" && !h.of.adds ? undefined : shown?.said;
  // "4,31 dager dager for sent i snitt": the unit is after the number.
  const unit = h.unit?.trim();
  const called = unit && h.called?.toLowerCase().startsWith(`${unit.toLowerCase()} `) ? h.called.slice(unit.length).trim() : h.called;
  const said = [called, whole].filter(Boolean).join(h.of?.kind === "listed" ? ", " : " ");
  return shown && { text: say(shown.value), said: said ? [said] : [], apart: h.of?.kind === "listed" && !h.called, among: h.of || h.grain || h.count === 1 ? h.among : undefined };
}

/** What a figure of a few names, or the name that answers the question, leaves unsaid: all of them together. And in words when a share is all or nothing. */
export function besideFigure(locale: Locale, of: FigureOf | null | undefined, value: string, share?: "all" | "none" | null, lead?: Lead | null): string {
  if ((lead && of?.kind === "all" && of.adds && of.count !== null) || of?.kind === "listed") return tr(locale, "figure.whole", { value });
  return share ? tr(locale, `figure.share_${share}`) : "";
}

/** `when`, and how far it has come where it is not over: "desember 2026, hittil til og med 27. desember". */
export function soFar(locale: Locale, when: string, so_far: { day: string | null } | null | undefined): string {
  if (!so_far) return when;
  return so_far.day ? tr(locale, "figure.by", { when, day: dayText(locale, so_far.day, when) }) : tr(locale, "figure.running", { when });
}

/** The dates a figure is added up over, and those it is held against: "juni til november 2026 mot juni til november 2025". */
export function heldText(locale: Locale, h: { held?: [string, string] | null; held_before?: [string, string] | null; so_far?: { day: string | null } | null }): string {
  const at = soFar(locale, spanText(locale, ...h.held!), h.so_far);
  return h.held_before ? tr(locale, "figure.against", { period: at, before: spanText(locale, ...h.held_before) }) : at;
}

/** One of the answer's other numbers. Beside a list it says that it is of all the names, and not of the one that is named. */
export function alsoText(locale: Locale, a: { label: string; of?: string | null }, value: string): string {
  return tr(locale, a.of ? (`figure.also_${a.of}` as StringId) : "figure.also_alone", { label: a.label, value });
}

/** Which time an answer's figure is of, in the words beside it. Null when nothing says it. `brief` leaves the last day to the answer's page. */
export function timeOf(locale: Locale, h: Headline, brief = false): string | null {
  if (brief && h.so_far && h.period && !h.stands && h.grain !== "day") return tr(locale, "figure.so_far", { when: within(locale, covered(locale, h.period, h.grain, h.span)) });
  if (h.period && h.stands) return tr(locale, "report.as_of", { when: h.so_far?.day ? dateText(locale, h.so_far.day) : dayBefore(locale, h.stands) });
  if (h.period) {
    const at = covered(locale, h.period, h.grain, h.span);
    return soFar(locale, h.grain === "day" ? tr(locale, "figure.on", { period: at }) : within(locale, at), h.so_far);
  }
  if (h.about) return within(locale, period(locale, h.about[1], h.about[0]));
  if (h.held) {
    const [from, day] = [h.held[0], h.so_far?.day];
    if (!h.held_before && day && from.slice(8, 10) === "01" && from.slice(0, 7) !== day.slice(0, 7)) {
      const since = period(locale, from, "month");
      return tr(locale, "figure.since", { from: since, day: dayText(locale, day, since) });
    }
    return heldText(locale, h);
  }
  return h.as_of ? tr(locale, "report.as_of", { when: dateText(locale, h.as_of) }) : null;
}

/** Whether a number is named after its own period: "Oktober 2026 (kr)" is in October 2026. */
export const saidAlready = (said: string[], at: string): boolean => said.some((s) => s.toLowerCase().includes(at.replace(/^(i|in|on|per) /, "").toLowerCase()));

/** What stands small after a figure: what it is called, when it is of and what it is taken from. */
export function afterFigure(locale: Locale, h: Headline, shown: NonNullable<ReturnType<typeof largest>>, brief = false): string {
  // "64 939 kr i oktober" reads on. A stretch of time without a word before it stands on its own.
  const apart = !h.period && !h.about;
  const at = timeOf(locale, h, brief);
  return [[shown.said.join(", "), at && !saidAlready(shown.said, at) ? at : null].filter(Boolean).join(apart ? ", " : " "), shown.among].filter(Boolean).join(", ");
}

/** The figure and what stands after it, in one line for a file. */
export function figureText(locale: Locale, h: Headline): string | null {
  const shown = h.value === null || h.impossible ? null : largest(locale, h, measuredAs(locale, h.look?.amounts, h.unit));
  return shown && [shown.text, afterFigure(locale, h, shown)].filter(Boolean).join(shown.apart || h.lead || (!shown.said.length && !h.period) ? ", " : " ");
}

/** What the answer opens with. A single name has no chart under it, so the other number of its row stands beside it. */
export function openedWith(locale: Locale, h: Headline | null | undefined): Opening | null {
  const of = h && !h.impossible ? h.opening ?? null : null;
  if (!h || !of || of.rows.length !== 1 || h.count !== 1 || of.rest || h.value == null || !h.top?.metric || h.top.metric === h.metric) return of;
  const said = measuredAs(locale, h.look?.amounts, h.unit)(h.value);
  return { ...of, rest: h.called && !h.unit?.trim() ? `${counted(said, h)}.` : h.label ? `${h.label}: ${said}.` : null };
}

/** Whether the chart has a mark for each of the names an answer opens with. The list would say them, and their numbers, once more. */
export const drawsNames = (opening: Opening, picture?: Picture | null): boolean =>
  opening.rows.length > 1 && !!picture && !picture.grain && !picture.split_grain && opening.rows.every((r) => picture.rows.some((p) => p[0] === r.label));

/** Whether the first rows of a table are the names an answer opens with, or some of them when there are no more rows. */
export const beginsWith = (rows: unknown[][], opening: Opening): boolean =>
  rows.length > 0 && rows.slice(0, opening.rows.length).every((row, i) => row.includes(opening.rows[i].label));

/** What an answer to who or which opens with, line by line, for a file. */
export const openingLines = (of: Opening): string[] =>
  [of.about, ...of.rows.map((r) => `${r.label}: ${r.text}`), [of.rest, of.where].filter(Boolean).join(" ")].filter((x): x is string => !!x);

/** "4. kvartal 2026 er ikke ferdig ennå, og går til og med november." */
export function unfinishedText(locale: Locale, u: Unfinished, grain: string | null | undefined): string {
  const words = { period: sentence(period(locale, u.at, grain ?? null)) };
  const last = u.until ? lastMonth(locale, u.until) : u.day && dayText(locale, u.day, u.at);
  return last ? tr(locale, "chart.unfinished", { ...words, month: last }) : tr(locale, "chart.unfinished_only", words);
}

/** What the chart holds where the figure is of only a part of each period: "Diagrammet viser hele 2025. 2026 er ikke ferdig ennå ..." */
export function chartHolds(locale: Locale, h: Headline): string | null {
  const c = h.comparison;
  const unfinished = h.unfinished && !h.so_far ? unfinishedText(locale, h.unfinished, h.grain) : null;
  return c?.spans && unfinished ? tr(locale, "chart.all_of_it", { before: period(locale, c.previous_period, h.grain), unfinished }) : unfinished;
}

/** How one month or quarter stands against the one before and the same one a year ago. Null when neither is known, or the page says it. */
export function movedText(locale: Locale, h: Headline): string | null {
  if (h.budget?.deviates) return null;
  if (h.than_usual) return h.than_usual;
  if (h.value === null || h.impossible || h.comparison || h.lead || !h.period || h.so_far || h.span || !["month", "quarter"].includes(h.grain ?? "")) return null;
  const at = h.period.slice(0, 10);
  if (h.unfinished?.at.slice(0, 10) === at) return null;
  const ago = `${Number(at.slice(0, 4)) - 1}${at.slice(4)}`;
  const then = [
    h.previous !== null && h.previous_period ? { when: h.previous_period, value: h.previous } : null,
    ...h.periods.filter(([when, value]) => when.slice(0, 10) === ago && value !== null).map(([when, value]) => ({ when, value: value as number })),
  ].filter((x) => x !== null);
  // From a loss a percentage says nothing, and one in kroner beside one in percent cannot be compared.
  const shares = then.every(({ value }) => value > 0 && h.value! >= 0 && (h.value! - value) / value <= 1);
  const said = then.map(({ when, value }, i) => {
    const moved = h.value! - value;
    const share = (moved / value) * 100;
    const change =
      moved === 0
        ? tr(locale, "tile.same")
        : h.unit === "%"
          ? tr(locale, "tile.points", { value: difference(locale, moved, [moved], "points") })
          : shares
            ? percent(locale, share)
            : `${moved > 0 ? "+" : ""}${measuredAs(locale, h.look?.amounts, h.unit)(moved)}`;
    return tr(locale, "tile.change", { change: i ? change.toLowerCase() : change, period: period(locale, when, h.grain) });
  });
  return said.length ? said.join(", ") : null;
}

const STEPS: Record<string, number> = { month: 1, quarter: 3 };

/** `movedText` for each month or quarter of a chart, for a press on it. One that is still running is held against nothing. */
export function movedAt(locale: Locale, points: [string, number | null][], grain: string | null | undefined, unit?: string | null): ((day: string) => string | null) | undefined {
  const step = STEPS[grain ?? ""];
  if (!step) return undefined;
  const held = new Map(points.map(([day, value]) => [day.slice(0, 10), value]));
  const moved = (day: string, by: number) => {
    const [y, m] = day.split("-").map(Number);
    return new Date(Date.UTC(y, m - 1 + by, 1)).toISOString().slice(0, 10);
  };
  return (given) => {
    const day = given.slice(0, 10);
    const value = held.get(day) ?? null;
    if (value === null || moved(day, step) > new Date().toISOString().slice(0, 10)) return null;
    const before = moved(day, -step);
    return movedText(locale, { value, unit, grain, period: day, previous: held.get(before) ?? null, previous_period: before, periods: points } as unknown as Headline);
  };
}

/** What a figure is held against in its budget: both amounts, and how far apart they are, each said once. */
export function budgetText(locale: Locale, h: Headline): string | null {
  const b = h.budget;
  if (!b || h.value === null || h.impossible) return null;
  const actual = b.actual ?? h.value;
  const both = [actual, b.value];
  const say = (v: number) => measured(locale, v, h.unit, both, h.look?.amounts);
  const parts = b.deviates ? [tr(locale, "figure.actual", { name: b.label ?? tr(locale, "report.value"), value: say(actual) })] : [];
  parts.push(tr(locale, "figure.budget", { value: say(b.value) }));
  const share = b.percent === null ? null : percent(locale, b.percent, [b.percent], h.look?.amounts);
  if (!b.deviates) parts.push(tr(locale, share ? "figure.apart" : "figure.apart_only", { value: `${actual > b.value ? "+" : ""}${say(actual - b.value)}`, share: share ?? "" }));
  else if (share) parts.push(tr(locale, "figure.apart_share", { share }));
  if (b.note) parts.push(b.note);
  return parts.join(" ");
}

/** The sentence under a figure. Every part comes from the headline; a missing part is left out. `short` is for a tile. */
export function headlineSentence(locale: Locale, h: Headline, columns: string[], short = false): string {
  if (h.few && h.value === null) return tr(locale, "tile.few");
  if (h.yours && h.value === null && !h.count && !h.period) return h.yours;
  const measured = measuredAs(locale, h.look?.amounts, h.unit);
  const parts: string[] = h.comparison ? [comparisonSentence(locale, h, short)] : [];
  if (h.value !== null && !h.comparison) parts.push(...[besideFigure(locale, h.of, counted(measured(h.value), h), h.share, h.lead)].filter(Boolean));
  if (h.value === null && !h.comparison && h.period && h.periods.length) {
    const [from, to] = [h.periods[h.periods.length - 1][0], h.periods[0][0]].map((p) => period(locale, p, h.grain));
    return tr(locale, "figure.no_period", { period: period(locale, h.period, h.grain), from, to });
  }
  // On a page it has a line of its own.
  const budget = short ? budgetText(locale, h) : null;
  if (budget) parts.push(budget);
  const by = columns.filter((c) => c !== h.metric && c !== h.grain);
  // "Alle 20 til sammen", here or beside the figure, has said how many there are.
  const told = h.value !== null && !h.comparison && (h.of?.kind === "listed" ? h.of.of : h.of?.kind === "all" ? h.of.count : null);
  // One line is not the largest of anything: it is what the figure is of, which the title says.
  const alone = h.count === 1 && h.value !== null && !h.comparison && !h.period;
  const known = by.length > 0 && (by.length === 1 || h.top !== null) && `count.${by[0]}` in STRINGS;
  // "10 rader" says nothing beside a figure: rows of what is only known for a few names.
  if ((known || (h.value === null && !h.top)) && h.count !== null && by.length && told !== h.count && !alone) {
    // A largest one is named only when the answer has a single dimension; what follows it is more metrics.
    parts.push(tr(locale, known ? (`count.${by[0]}` as StringId) : "count.other", { count: figure(locale, h.count) }));
  }
  const all = h.top && !h.lead && !alone ? parts.length : Infinity;
  if (h.top && !h.lead && !alone) {
    const way = h.top.lowest ? "lowest" : "largest";
    const by = h.top.metric && h.top.metric !== h.metric ? h.top.metric : null;
    // In order by another number than the figure, the sentence says which.
    const of = by ? h.picture?.series.find((s) => s.metric === by) : undefined;
    // The rows that say nothing there are a group too, and it has no name.
    const named = h.top.label !== null && String(h.top.label).trim() !== "";
    const said = { label: named ? h.top.label : tr(locale, "value.none"), value: by ? measured(h.top.value, of?.unit ?? h.top.unit ?? null) : counted(measured(h.top.value, h.unit), h) };
    parts.push(
      !named && !by
        ? tr(locale, `figure.${way}_none`, { value: said.value })
        : by
        ? tr(locale, `figure.${way}_in`, { ...said, name: of?.label ?? columnLabel(locale, by, h.top.called ?? undefined) })
        : h.among
          ? tr(locale, `figure.${way}_among`, { ...said, among: h.among })
          : tr(locale, `figure.${way}`, said),
    );
  }
  // On a page the line right under the figure has it.
  if (h.than_usual && short) parts.push(h.than_usual);
  else if (!h.comparison && h.previous !== null && h.previous_period && (short || !movedText(locale, h))) {
    const before = covered(locale, h.previous_period, h.grain, h.previous_span);
    parts.push(
      tr(locale, "figure.previous", {
        period: before.charAt(0).toUpperCase() + before.slice(1),
        value: counted(measured(h.previous), h),
      }),
    );
  }
  const beside: string[] = [];
  // The budget and what it is a budget of are already said.
  const said = h.budget ? [h.budget.label, h.budget.budget_label] : [];
  for (const a of (h.also ?? []).filter((x) => !said.includes(x.label))) {
    const say = typeof a.unit === "string" || h.look?.amounts ? (v: number) => measured(v, a.unit ?? null, a.previous === null ? [v] : [a.value, a.previous]) : figures(locale, a.previous === null ? [a.value] : [a.value, a.previous]);
    const value = say(a.value);
    const before = a.previous !== null && h.previous_period;
    beside.push(
      before
        ? tr(locale, "figure.also", { label: a.label, value, previous: say(a.previous!), period: covered(locale, h.previous_period!, h.grain, h.previous_span) })
        : alsoText(locale, a, value),
    );
  }
  beside.push(...(h.told?.lines ?? []));
  // What is of all of them stands before the one that is named.
  parts.splice(all, 0, ...beside);
  return parts.join(" ");
}

/** What a check says. One that found nothing wrong and nothing to compare with says only that: its name claims more. */
export function checkSaid(check: Check): { label: string; detail: string | null } {
  const { label, detail, left } = check;
  // Which of the numbers it is about, and then why.
  if (check.id.startsWith("metric_") && check.status === "warn" && detail && !left) return { label, detail: sentence(detail) };
  if (check.status !== "warn" || !detail || left !== undefined && left !== null) return { label, detail: detail ?? null };
  return { label: detail[0].toUpperCase() + detail.slice(1), detail: null };
}

/** How a check went, to somebody who may not read why. Only one that compares two amounts can be said to differ. */
const unsaid = (locale: Locale, check: Check): string =>
  tr(locale, check.status === "warn" && !/^(control|metric)_/.test(check.id) ? "check.not_all" : `check.${check.status}`);

/** The checks a reader is shown: that there is an answer at all, the page says already. */
export const worthSaying = (checks: Check[]): Check[] => checks.filter((c) => c.id !== "answer_runs" || c.status !== "pass");

const RANK = { fail: 0, warn: 1, pass: 2 };

/** The one that needs a look first, then those where a few rows are missing. */
export const worstFirst = (checks: Check[]): Check[] => [...checks].sort((a, b) => RANK[a.status] - RANK[b.status] || Number(!!b.missing) - Number(!!a.missing));

/** What the checks add up to: what the number was compared with, and how many of them agree. */
/** `part` when the number on the page is of one stretch of time: the checks hold the whole tables against each other. */
export function checksSummary(locale: Locale, checks: Check[], against: string[], part = false): string {
  const passed = checks.filter((c) => c.status === "pass").length;
  const failed = checks.filter((c) => c.status === "fail").length;
  const noted = checks.length - passed - failed;
  const missing = checks.reduce((sum, c) => sum + (c.missing ?? 0), 0);
  const said = failed || noted
    ? `${[
        !!passed && tr(locale, "checks.passed", { count: passed }),
        !!failed && tr(locale, "checks.failed", { count: failed }),
        !!noted && tr(locale, "checks.noted", { count: noted }),
        !!missing && tr(locale, "checks.missing", { count: missing }),
      ].filter(Boolean).join(", ")}.`
    : [tr(locale, passed === 1 ? "checks.one" : passed === 2 ? "checks.both" : "checks.all", { count: passed }), !!missing && `${tr(locale, "checks.missing", { count: missing })}.`]
        .filter(Boolean)
        .join(" ");
  const all = part ? ` ${tr(locale, "checks.all_dates")}` : "";
  if (!against.length) return said + all;
  const last = against[against.length - 1];
  const names = against.length === 1 ? last : tr(locale, "list.and", { first: against.slice(0, -1).join(", "), last });
  return `${tr(locale, "checks.against", { names })} ${said}${all}`;
}

export interface CheckLine {
  tone: "pass" | "warn" | "fail" | "wait";
  text: string;
  /** The figure agrees, and another number shown with it was not checked, or not all the way. */
  partly?: boolean;
}

/**
 * The one line about an answer's checks: the worst news first, else the check against the source.
 * The figure above the line is the first metric. That a further one was not checked is said after it.
 */
export function checksLine(locale: Locale, checks: Check[], status: string, checking: boolean): CheckLine {
  if (checking) return { tone: "wait", text: tr(locale, "checks.running") };
  // What a check found before the last build is about another number. What the build itself says is not.
  const now = status === "stale" ? checks.filter((c) => c.id.startsWith("lost_")) : checks;
  const bad = now.find((c) => c.status === "fail") ?? now.find((c) => c.status === "warn" && !c.id.startsWith("metric_"));
  if (!bad && status === "stale" && checks.some((c) => c.status === "fail")) return { tone: "warn", text: tr(locale, "checks.stale_failed") };
  if (bad) {
    const tone = bad.status as "warn" | "fail";
    const said = checkSaid(bad);
    const detail = said.label === bad.label ? (said.detail ?? unsaid(locale, bad)) : null;
    return { tone, text: `${[said.label, detail].filter(Boolean).join(": ")}.`.replace(/\.\.$/, ".") };
  }
  if (status === "stale") return { tone: "wait", text: tr(locale, "checks.stale") };
  if (!checks.length) return { tone: "wait", text: tr(locale, "checks.none") };
  const controls = checks.filter((c) => c.id.startsWith("control_"));
  if (controls.length) {
    // Controls of the parts of a number only say something together.
    const named = checks.some((c) => c.id === "parts") ? controls : controls.slice(0, 1);
    const agrees = tr(locale, "checks.agrees", { label: named.map((c) => c.label).join(", ") });
    const rest = checks.filter((c) => c.status === "warn");
    if (!rest.length) return { tone: "pass", text: agrees };
    const byDetail = new Map<string, string[]>();
    for (const c of rest) {
      const detail = c.detail ?? unsaid(locale, c);
      byDetail.set(detail, [...(byDetail.get(detail) ?? []), c.label]);
    }
    const said = [...byDetail].map(([detail, labels]) => `${labels.join(", ")}: ${detail}.`);
    return { tone: "pass", text: [agrees, ...said].join(" "), partly: true };
  }
  const own = checks.filter((c) => c.status === "pass").pop();
  return own ? { tone: "pass", text: `${own.label}.` } : { tone: "wait", text: tr(locale, "checks.none") };
}

/** The small line on a tile: checked and how old in one, or what is wrong and then how old. */
export function trustLine(locale: Locale, line: CheckLine, updated: string | null): string {
  if (line.tone === "pass" && line.partly) return updated ? tr(locale, "trust.partly", { when: updated }) : tr(locale, "trust.partly_only");
  if (line.tone === "pass") return updated ? tr(locale, "trust.checked", { when: updated }) : tr(locale, "trust.checked_only");
  return updated ? `${line.text} ${tr(locale, "tile.updated", { when: updated })}` : line.text;
}

/** How many checks of a figure there are when every one of them agrees, and 0 when something has to be said about it. */
export function agreed(checks: Check[]): number {
  const said = worthSaying(checks);
  return said.every((c) => c.status === "pass") ? said.length : 0;
}
