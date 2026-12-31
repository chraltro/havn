import { whole } from "../simple/format";
import { tr } from "../simple/strings";
import type { Locale } from "../simple/types";
import type { Group } from "./api";

/** a, b and c. */
export function listed(locale: Locale, names: string[]): string {
  if (names.length < 2) return names.join("");
  return `${names.slice(0, -1).join(", ")} ${tr(locale, "tidy.and")} ${names[names.length - 1]}`;
}

/** The pairs that say something: not two that are both, whole, in a third. */
export function telling(pairs: Group["pairs"]): Group["pairs"] {
  const holds = (a: string, b: string) => pairs.some((p) => p.models.includes(a) && p.models.includes(b) && p.only[b] === 0 && p.only[a] > 0);
  const names = [...new Set(pairs.flatMap((p) => p.models))];
  return pairs.filter(({ models: [a, b] }) => !names.some((n) => holds(n, a) && holds(n, b)));
}

/** How the rows of two models go together, in sentences. */
export function together(locale: Locale, pair: Group["pairs"][number]): string {
  let [a, b] = pair.models;
  if (pair.only[a] === 0 && pair.only[b] > 0) [a, b] = [b, a];
  const said = [
    pair.only[a] === 0 && pair.only[b] === 0
      ? tr(locale, "tidy.same_rows", { a, b })
      : pair.only[b] === 0
        ? tr(locale, "tidy.all_in", { a, b })
        : tr(locale, "tidy.some_in", { a, b, both: whole(locale, pair.both), only_a: whole(locale, pair.only[a]), only_b: whole(locale, pair.only[b]) }),
  ];
  for (const [column, count] of Object.entries(pair.differ)) said.push(tr(locale, "tidy.differ", { column, count: whole(locale, count) }));
  return said.join(" ");
}
