import { figure, figures, measured, period, sentence } from "./format";
import { STRINGS, tr, type StringId } from "./strings";
import type { Check, Headline, Locale } from "./types";

/** What happened to the number the question was about, and first of all when it is not what the question took for granted. */
export function comparisonSentence(locale: Locale, h: Headline, short = false): string {
  const c = h.comparison!;
  const words = {
    name: sentence(c.name),
    period: period(locale, c.period, h.grain),
    before: period(locale, c.previous_period, h.grain),
  };
  if (c.missing || c.value === null || c.previous === null || c.change === null) return tr(locale, "compare.missing", words);
  const all = { ...words, from: measured(locale, c.previous, h.unit), to: measured(locale, c.value, h.unit) };
  const way = c.change > 0 ? "up" : c.change < 0 ? "down" : "same";
  const most = short ? "" : largestMover(locale, h);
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

/** The sentence under a figure. Every part comes from the headline; a missing part is left out. `short` is for a tile. */
export function headlineSentence(locale: Locale, h: Headline, columns: string[], short = false): string {
  const parts: string[] = h.comparison ? [comparisonSentence(locale, h, short)] : [];
  const by = columns.filter((c) => c !== h.metric && c !== h.grain);
  if (h.count !== null && by.length) {
    const id = `count.${by[0]}`;
    // A largest one is named only when the answer has a single dimension; what follows it is more metrics.
    const known = (by.length === 1 || h.top !== null) && id in STRINGS;
    parts.push(tr(locale, known ? (id as StringId) : "count.other", { count: figure(locale, h.count) }));
  }
  if (h.top) parts.push(tr(locale, "figure.largest", { label: h.top.label, value: measured(locale, h.top.value, h.unit) }));
  if (!h.comparison && h.previous !== null && h.previous_period) {
    const before = period(locale, h.previous_period, h.grain);
    parts.push(
      tr(locale, "figure.previous", {
        period: before.charAt(0).toUpperCase() + before.slice(1),
        value: measured(locale, h.previous, h.unit),
      }),
    );
  }
  for (const a of h.also ?? []) {
    const say = figures(locale, a.previous === null ? [a.value] : [a.value, a.previous]);
    const value = say(a.value);
    const before = a.previous !== null && h.previous_period;
    parts.push(
      before
        ? tr(locale, "figure.also", { label: a.label, value, previous: say(a.previous!), period: period(locale, h.previous_period!, h.grain) })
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
}

/**
 * The one line about an answer's checks: the worst news first, else the check against the source.
 * The figure above the line is the first metric. That a second one has no control of its own is said
 * in the list of checks, and is not news about the figure.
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
    return { tone: "pass", text: tr(locale, "checks.agrees", { label: named.map((c) => c.label).join(", ") }) };
  }
  const own = checks.filter((c) => c.status === "pass").pop();
  return own ? { tone: "pass", text: `${own.label}.` } : { tone: "wait", text: tr(locale, "checks.none") };
}

/** The small line on a tile: checked and how old in one, or what is wrong and then how old. */
export function trustLine(locale: Locale, line: CheckLine, updated: string | null): string {
  if (line.tone === "pass") return updated ? tr(locale, "trust.checked", { when: updated }) : tr(locale, "trust.checked_only");
  return updated ? `${line.text} ${tr(locale, "tile.updated", { when: updated })}` : line.text;
}
