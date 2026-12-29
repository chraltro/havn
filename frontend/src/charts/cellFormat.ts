import { dateWriter, numberIn } from "./columns";
import { formatNumber, isPattern, unitsNote } from "./style";
import type { Locale } from "./format";
import type { Cell } from "./types";

/** How somebody has asked for one column of a table to be written. */
export interface ColumnFormat {
  /** The names a chart has for its number format, or a pattern such as "#,##0.0". */
  format?: string | null;
  decimals?: number | null;
  units?: string | null;
  /** For a column of dates. */
  date?: string | null;
}

/** The cells of a column in words, or null for a cell the format has nothing to say about. Null where nobody has chosen anything. */
export function cellWriter(asked: ColumnFormat | null | undefined, locale: Locale, currency?: string | null): ((v: unknown) => string | null) | null {
  if (!asked) return null;
  const { format, decimals = null, units, date } = asked;
  const written = dateWriter(locale, date);
  if (written) return (v) => written(v as Cell);
  if (!(format && format !== "auto") && decimals === null && !units) return null;
  return (v) => (numberIn(v as Cell) === null ? null : formatNumber(v, format && format !== "auto" ? format : "plain", decimals, currency, locale, units));
}

/** What a heading has to add for a column that is written in thousands. */
export const headingNote = (asked: ColumnFormat | null | undefined, heading: string, locale: Locale): string | null =>
  asked?.units && !isPattern(asked.format) ? unitsNote({ numberFormat: asked.format, displayUnits: asked.units }, heading, locale) : null;
