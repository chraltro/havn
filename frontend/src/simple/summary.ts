import { covered, figure, figures, lastMonth, measured, period, sentence, whole } from "./format";
import { columnLabel, STRINGS, tr, type StringId } from "./strings";
import type { Check, FigureOf, Headline, Locale, Picture, Unfinished } from "./types";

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
  const all = { ...words, from: measured(locale, c.previous, h.unit), to: measured(locale, c.value, h.unit) };
  const way = c.change > 0 ? "up" : c.change < 0 ? "down" : "same";
  const most = short ? "" : largestMover(locale, h);
  if (c.spans) {
    // "In January to November 2025 to ..." cannot be read, so the periods get a sentence of their own.
    const not = c.holds === false ? `${tr(locale, c.assumed === "up" ? "compare.not_up" : "compare.not_down", all)} ` : "";
    const held = tr(locale, "compare.spans", { period: sentence(words.period), before: words.before });
    return `${not}${tr(locale, `compare.${way}_spans`, all)} ${held}${most}`;
  }
  if (c.holds !== false) return tr(locale, `compare.${way}`, all) + most;
  return `${tr(locale, c.assumed === "up" ? "compare.not_up" : "compare.not_down", all)} ${tr(locale, `compare.it_${way}`, all)}${most}`;
}

/** The group that moved the number the most, when it moved it the way the number went. */
function largestMover(locale: Locale, h: Headline): string {
  const c = h.comparison!;
  const top = c.groups?.[0];
  if (!top || top.label === null || top.from === null || top.to === null || !c.change || top.effect * c.change <= 0) return "";
  const said = tr(locale, "compare.most", {
    label: top.label,
    from: measured(locale, top.from, h.unit),
    to: measured(locale, top.to, h.unit),
  });
  return ` ${said}${top.part ? ` ${tr(locale, "compare.most_part", { part: top.part })}` : ""}`;
}

type Ends = Pick<Picture, "order" | "ends">;

/** Which of the names are shown or added up: "de 3 største og de 3 minste". */
export function whichOf(locale: Locale, order: Picture["order"] | "last", shown: number, ends?: Ends["ends"]): string {
  const some = (way: "asc" | "desc" | "own" | "last", count: number) => tr(locale, `chart.${count === 1 ? "one" : "some"}_${way}`, { count: whole(locale, count) });
  if (!ends || order === "last") return some(order, shown);
  const other = { desc: "asc", asc: "desc", own: "last" } as const;
  return tr(locale, "list.and", { first: some(order, ends[0]), last: some(other[order], ends[1]) });
}

/** The number that stands large, and what it is of when it stands above a list. Null when the names have no number together. */
export function figureOf(locale: Locale, value: number, of?: FigureOf | null): { value: number; said?: string } | null {
  if (!of) return { value };
  if (of.kind === "none") return null;
  if (of.kind === "listed") return { value: of.value, said: tr(locale, "figure.listed", { which: whichOf(locale, of.order, of.count, of.ends) }) };
  if (of.count === null) return { value, said: tr(locale, of.adds ? "figure.sum" : "figure.one") };
  return { value, said: tr(locale, of.adds ? "figure.all_sum" : "figure.all_one", { count: whole(locale, of.count) }) };
}

/** What a figure of a few names leaves unsaid: all of them together. And in words when a share is all or nothing. */
export function besideFigure(locale: Locale, of: FigureOf | null | undefined, value: string, share?: "all" | "none" | null): string {
  if (of?.kind === "listed") return tr(locale, "figure.whole", { count: whole(locale, of.of), value });
  return share ? tr(locale, `figure.share_${share}`) : "";
}

/** "4. kvartal 2026 er ikke ferdig ennå, og går til og med november." */
export function unfinishedText(locale: Locale, u: Unfinished, grain: string | null | undefined): string {
  const words = { period: sentence(period(locale, u.at, grain ?? null)) };
  return u.until ? tr(locale, "chart.unfinished", { ...words, month: lastMonth(locale, u.until) }) : tr(locale, "chart.unfinished_only", words);
}

/** The sentence under a figure. Every part comes from the headline; a missing part is left out. `short` is for a tile. */
export function headlineSentence(locale: Locale, h: Headline, columns: string[], short = false): string {
  const parts: string[] = h.comparison ? [comparisonSentence(locale, h, short)] : [];
  if (h.value !== null && !h.comparison) parts.push(...[besideFigure(locale, h.of, measured(locale, h.value, h.unit), h.share)].filter(Boolean));
  if (h.value === null && !h.comparison && h.period && h.periods.length) {
    const [from, to] = [h.periods[h.periods.length - 1][0], h.periods[0][0]].map((p) => period(locale, p, h.grain));
    return tr(locale, "figure.no_period", { period: period(locale, h.period, h.grain), from, to });
  }
  const by = columns.filter((c) => c !== h.metric && c !== h.grain);
  if (h.count !== null && by.length) {
    const id = `count.${by[0]}`;
    // A largest one is named only when the answer has a single dimension; what follows it is more metrics.
    const known = (by.length === 1 || h.top !== null) && id in STRINGS;
    parts.push(tr(locale, known ? (id as StringId) : "count.other", { count: figure(locale, h.count) }));
  }
  if (h.top) {
    const way = h.top.lowest ? "lowest" : "largest";
    const by = h.top.metric && h.top.metric !== h.metric ? h.top.metric : null;
    // In order by another number than the figure, the sentence says which.
    const of = by ? h.picture?.series.find((s) => s.metric === by) : undefined;
    const said = { label: h.top.label, value: measured(locale, h.top.value, by ? of?.unit : h.unit) };
    parts.push(by ? tr(locale, `figure.${way}_in`, { ...said, name: of?.label ?? columnLabel(locale, by) }) : tr(locale, `figure.${way}`, said));
  }
  if (!h.comparison && h.previous !== null && h.previous_period) {
    const before = covered(locale, h.previous_period, h.grain, h.previous_span);
    parts.push(
      tr(locale, "figure.previous", {
        period: before.charAt(0).toUpperCase() + before.slice(1),
        value: measured(locale, h.previous, h.unit),
      }),
    );
  }
  for (const a of h.also ?? []) {
    const say = a.unit ? (v: number) => measured(locale, v, a.unit) : figures(locale, a.previous === null ? [a.value] : [a.value, a.previous]);
    const value = say(a.value);
    const before = a.previous !== null && h.previous_period;
    parts.push(
      before
        ? tr(locale, "figure.also", { label: a.label, value, previous: say(a.previous!), period: covered(locale, h.previous_period!, h.grain, h.previous_span) })
        : tr(locale, "figure.also_alone", { label: a.label, value }),
    );
  }
  return parts.join(" ");
}

/** What the checks add up to: what the number was compared with, and how many of them agree. */
export function checksSummary(locale: Locale, checks: Check[], against: string[]): string {
  const passed = checks.filter((c) => c.status === "pass").length;
  const all = passed === checks.length;
  const count = all ? (passed === 1 ? "checks.one" : "checks.all") : "checks.some";
  const said = tr(locale, count, { passed, count: checks.length });
  if (!against.length) return said;
  const last = against[against.length - 1];
  const names = against.length === 1 ? last : tr(locale, "list.and", { first: against.slice(0, -1).join(", "), last });
  return `${tr(locale, "checks.against", { names })} ${said}`;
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
  const bad = checks.find((c) => c.status === "fail") ?? checks.find((c) => c.status === "warn" && !c.id.startsWith("metric_"));
  if (bad) {
    const tone = bad.status as "warn" | "fail";
    return { tone, text: `${bad.label}: ${bad.detail ?? tr(locale, `check.${tone}`)}.`.replace(/\.\.$/, ".") };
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
      const detail = c.detail ?? tr(locale, "check.warn");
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
