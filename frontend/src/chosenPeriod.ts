import { $locale } from "./words";
import { periodText, spanText } from "./charts/format";
import { safeGetItem, safeSetItem } from "./safeStorage";

/** The last twelve months and the one that is running, which "last12" leaves out. */
export const WITH_THIS_MONTH = "last12_now";

const KEY = "havn_simple_period_";

/**
 * The period this reader last chose for a dashboard, in either view. It is theirs alone: the next one to open the
 * dashboard chooses for themselves.
 */
export const chosenPeriod = (id: string): string | null => safeGetItem(KEY + id) || null;
export const choosePeriod = (id: string, period: string) => safeSetItem(KEY + id, period);
/** Back to the dashboard's own period. */
export const forgetPeriod = (id: string) => safeSetItem(KEY + id, "");

/** Named by where today is; the dates are engine/dashboards/windows.py's. */
const ROLLING: Record<string, string> = {
  [WITH_THIS_MONTH]: "Last 12 months and this one",
  today: "Today",
  yesterday: "Yesterday",
  this_week: "This week",
  last_week: "Last week",
  last7: "Last 7 days",
  this_month: "This month",
  last_month: "Last month",
};

/** A period that is dates and not a name, as the engineer view says it: "2025", "Q1 2026", "May 2026", "3 Jan 2026 to 9 Feb 2026". */
export function datesOf(id: string): string {
  if (ROLLING[id]) return ROLLING[id];
  const [from, to] = id.split("_");
  if (to) return spanText($locale(), from, new Date(Date.parse(to) + 86_400_000).toISOString().slice(0, 10));
  const quarter = /^(\d{4})-Q([1-4])$/.exec(id);
  if (quarter) return `Q${quarter[2]} ${quarter[1]}`;
  return /^\d{4}-\d{2}$/.test(id) ? periodText($locale(), `${id}-01`, "month") : id;
}
