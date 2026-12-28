import { periodText, spanText } from "./charts/format";
import { safeGetItem, safeSetItem } from "./safeStorage";

const KEY = "havn_simple_period_";

/**
 * The period this reader last chose for a dashboard, in either view. It is theirs alone: the next one to open the
 * dashboard chooses for themselves.
 */
export const chosenPeriod = (id: string): string | null => safeGetItem(KEY + id);
export const choosePeriod = (id: string, period: string) => safeSetItem(KEY + id, period);

/** A period that is dates and not a name, as the engineer view says it: "2025", "Q1 2026", "May 2026", "3 Jan 2026 to 9 Feb 2026". */
export function datesOf(id: string): string {
  const [from, to] = id.split("_");
  if (to) return spanText("en", from, new Date(Date.parse(to) + 86_400_000).toISOString().slice(0, 10));
  const quarter = /^(\d{4})-Q([1-4])$/.exec(id);
  if (quarter) return `Q${quarter[2]} ${quarter[1]}`;
  return /^\d{4}-\d{2}$/.test(id) ? periodText("en", `${id}-01`, "month") : id;
}
