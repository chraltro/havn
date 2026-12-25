import { figure, measured, period } from "./format";
import { STRINGS, tr, type StringId } from "./strings";
import type { Check, Headline, Locale } from "./types";

/** The sentence under a figure. Every part comes from the headline; a missing part is left out. */
export function headlineSentence(locale: Locale, h: Headline, columns: string[]): string {
  const parts: string[] = [];
  const by = columns.filter((c) => c !== h.metric && c !== h.grain);
  if (h.count !== null && by.length) {
    const id = `count.${by[0]}`;
    // A largest one is named only when the answer has a single dimension; what follows it is more metrics.
    const known = (by.length === 1 || h.top !== null) && id in STRINGS;
    parts.push(tr(locale, known ? (id as StringId) : "count.other", { count: figure(locale, h.count) }));
  }
  if (h.top) parts.push(tr(locale, "figure.largest", { label: h.top.label, value: measured(locale, h.top.value, h.unit) }));
  if (h.previous !== null && h.previous_period) {
    const before = period(locale, h.previous_period, h.grain);
    parts.push(
      tr(locale, "figure.previous", {
        period: before.charAt(0).toUpperCase() + before.slice(1),
        value: measured(locale, h.previous, h.unit),
      }),
    );
  }
  return parts.join(" ");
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
  const control = checks.find((c) => c.id.startsWith("control_"));
  if (control) return { tone: "pass", text: tr(locale, "checks.agrees", { label: control.label }) };
  return { tone: "pass", text: `${checks[checks.length - 1].label}.` };
}
