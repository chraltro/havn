import { DASH_STRINGS } from "../simple/dashStrings";
import type { Locale } from "../simple/types";

/** Which choices a card does not follow, and why: one sentence for each reason. Empty when it follows them all. */
export function doesNotFollow(locale: Locale, unfiltered: string[], why: Record<string, string> | null | undefined, name: (column: string) => string): string {
  const by = new Map<string, string[]>();
  for (const column of unfiltered) {
    const reason = why?.[column] ?? "";
    by.set(reason, [...(by.get(reason) ?? []), name(column)]);
  }
  return [...by].map(([reason, names]) =>
    DASH_STRINGS[reason ? "tile.unfiltered_why" : "tile.unfiltered"][locale].replace("{names}", names.join(", ")).replace("{why}", reason)).join(" ");
}
