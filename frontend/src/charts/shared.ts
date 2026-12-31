import rules from "../../../src/havn/engine/report_charts/rules.json";
import type { Locale } from "./format";

/*
 * What the charts here and those of a report have in common: the colours, which
 * types belong together, the words both write and the units of amounts. It is
 * written once, in the file a report reads too (engine/report_charts/rules.py).
 */

type Said = Record<Locale, string>;

/** Those that can be divided by a name in the data. */
export const BY_NAME: string[] = rules.by_name;
/** Charts of one number per place. Of an answer with an amount and a percentage they draw the first. */
export const OF_ONE: string[] = rules.of_one;
/** Shares of a whole: what is not shown has to be somewhere. */
export const WHOLE: string[] = rules.whole;
export const PILED: string[] = rules.piled;
/** Charts with a mark or a place per name. */
export const COUNTED: string[] = rules.counted;
/** Drawn from the rows as the query gives them: a column that gave another type its series is one of theirs here. */
export const AS_THEY_ARE: string[] = rules.as_they_are;
/** These write the name of their one number at its axis. */
export const TITLED: string[] = rules.titled;
/** Names the parts of a whole have before the rest are added together: a slice per month of a year. */
export const MOST_PARTS: number = rules.most_parts;

/** The colours in the order they are given out. charts.css has the pairs as --hv-1 to --hv-8. */
export const LIGHT: string[] = rules.light;
export const DARK: string[] = rules.dark;
export const NAMED_PALETTES: Record<string, string[]> = rules.palettes;

/** How the columns of a map are known by their names. */
export const PLACES: Record<keyof typeof rules.places, string> = rules.places;

/** Words that stand in a report too. */
export const WORDS_OF_BOTH: Record<keyof typeof rules.words, Said> = rules.words;
/** What is written behind a number cut to thousands, millions and so on: 12.3K. */
export const SIZES: Record<Locale, string[]> = rules.sizes;
/** What amounts can be written in: how much, with how many decimals, what a title adds, and when it says it already. */
export const UNITS: Record<string, Said & { size: number; digits: number; said: string }> = rules.units;
