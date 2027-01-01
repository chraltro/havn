/*
 * How a number is rounded: once, from all its decimals, when it is shown.
 * Every page, sentence and drawing that writes a number asks here how many
 * decimals it gets and what is left of it. A difference is the true
 * difference, rounded, and never one rounded number taken from another. What
 * does not add up on the page because of that is said under it (`addsUp`).
 *
 * engine/rounding.py is the same rule for text, files and paper, and
 * tests/rounding.json holds what the tests of both read.
 */

/** From here on an amount is written without its decimals. */
const WHOLE_FROM = 1000;
const MONEY = /^(kr|[A-Z]{3}|[€$£])$/;
/** What somebody can ask to have amounts written in. */
const SIZES: Record<string, number> = { thousand: 1e3, million: 1e6 };

/** What one of the numbers stands for: a thousand where amounts are written in thousands, and never more than one for a percentage. */
export const sizeOf = (how?: string | null, unit?: string | null): number => (unit === "%" || unit === "points" ? 1 : (SIZES[how ?? ""] ?? 1));

/** `v` with `places` decimals, halves away from zero. What a sum of floats leaves behind is not read: 1.005 is no less than it says. */
export function rounded(v: number, places = 0): number {
  if (!Number.isFinite(v) || !v) return v || 0;
  const [front, back] = Math.abs(v).toExponential(14).split("e");
  const moved = Number(`${front}e${Number(back) + places}`);
  // Past fifteen digits there is nothing left to round.
  if (moved >= 1e15) return v;
  const whole = Math.round(moved);
  return whole ? Math.sign(v) * Number(`${whole}e-${places}`) : 0;
}

/** The fewest decimals that show every one of `values` as `most` decimals do. */
function needed(values: number[], most: number): number {
  for (let n = 0; n < most; n++) if (values.every((v) => rounded(v, n) === rounded(v, most))) return n;
  return most;
}

/**
 * The decimals numbers read together get, the same for each of them. An amount has two, and none when one of them is a
 * thousand or more or all are whole. A percentage has one, or two when all of them are less than one. A count of
 * something else has as many as it needs, and so has one with an empty unit. An average goes on for ever, and has one
 * where a number is ten or more. `how` is "ore" where somebody asked for every decimal.
 * In thousands or millions a number has one, and none from ten thousand and from a milliard up.
 */
export function places(values: (number | null | undefined)[], unit?: string | null, how?: string | null): 0 | 1 | 2 {
  const known = values.filter((v): v is number => v !== null && v !== undefined && Number.isFinite(v));
  const size = sizeOf(how, unit);
  if (size > 1) return !known.some((v) => v) || known.some((v) => Math.abs(v) >= (size === 1e3 ? 1e4 : 1e9)) ? 0 : 1;
  const large = known.some((v) => Math.abs(v) >= WHOLE_FROM);
  const least = needed(known, 2) as 0 | 1 | 2;
  if (unit === "%" || unit === "points") {
    if (how === "ore") return least;
    return large || !least ? 0 : known.every((v) => Math.abs(v) < 1) ? least : 1;
  }
  const money = unit === null || unit === undefined || MONEY.test(unit);
  if (how === "ore") return money ? 2 : least;
  if (large || !least || money) return large || !least ? 0 : 2;
  // 47.25 hours are what somebody wrote down. 40.333 days are an average, and its hundredths say nothing.
  const endless = known.some((v) => rounded(v, 2) !== rounded(v, 9));
  return endless && known.some((v) => Math.abs(v) >= 10) ? 1 : least;
}

/** A unit that stands somewhere else on the page, to go by when the number is written: 47.5 hours are no amount of money. */
export const unsaid = (unit?: string | null): "%" | "" | null => (unit === null || unit === undefined || MONEY.test(unit) ? null : unit === "%" ? "%" : "");

/** The most decimals a sum or an average of numbers that stand for `size` each has: one where that is a thousand or more, or a hundredth. */
export const placesOf = (v: number, size: number): 0 | 1 | 2 => (size === 1 ? places([v], "", "ore") : (needed([v / size], 1) as 0 | 1));

/** Whether `parts` as they are written come to `total` as it is written. `size` is what one of the written numbers stands for. */
export function addsUp(parts: (number | null | undefined)[], total: number, digits: number, size = 1): boolean {
  const sum = parts.reduce<number>((n, v) => n + (typeof v === "number" ? rounded(v / size, digits) : 0), 0);
  return rounded(sum, digits) === rounded(total / size, digits);
}
