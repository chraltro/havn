import { $locale } from "../words";
import DashboardWidget from "../DashboardWidget";
import { hasQuery } from "../widgetSource";
import { spanText } from "../charts/format";
import { at } from "../gridLayout";
import { choicesText } from "./onPaper";

/** A dashboard of the engineer view, or a published one, for paper. `standing` is its widgets with the places they have on the screen. */
export function engineerBoard({ dashboard, standing, pages, open, widgetData, filters, parameters, clicks = [], foot = [] }) {
  // The dates themselves: "last 12 months" says nothing in a month's time.
  const dated = Object.values(widgetData).map((d) => d?.tile).find((t) => t?.in_period && t.from && t.to);
  const all = pages.length ? pages : [{ id: "", name: "" }];
  return {
    title: dashboard.name,
    said: [
      dated && spanText($locale(), dated.from, dated.to),
      ...choicesText($locale(), {
        filters: dashboard.filters,
        parameters: dashboard.settings?.parameters,
        values: filters,
        given: parameters,
        clicks: clicks.map((c) => ({ column: c.column, value: c.value })),
      }),
    ].filter(Boolean),
    foot,
    theme: dashboard.theme,
    open: open ?? all[0].id,
    pages: all.map((p) => ({
      ...p,
      cells: standing
        .filter((w) => pages.length < 2 || (w.config?.page_id || pages[0].id) === p.id)
        .map((w) => ({ id: w.id, place: at(w), words: w.widget_type === "text", waiting: hasQuery(w) && (!widgetData[w.id] || (!!widgetData[w.id].loading && !widgetData[w.id].columns)), body: <DashboardWidget widget={w} style={{ height: "100%" }} /> })),
    })),
  };
}
