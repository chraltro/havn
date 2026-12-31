import { $locale } from "../words";
import { useCallback } from "react";
import { api } from "../api";
import { useDashboard } from "../DashboardContext";
import { hasQuery, widgetName } from "../widgetSource";
import Slicer from "./Slicer";
import { EMPTY, RELATIVE, say, shownAs, waysOf } from "./words";

const WAYS = { menu: "A field", buttons: "Buttons", list: "A list", slider: "A slider" };
const OWN = "own";

/**
 * How a filter is shown, where it stands, what it starts with and what follows it.
 *
 * `place` ("strip" or "page"), `page_id` and `ignored_by` go along with the filter when it is saved. The server keeps
 * them with the widgets.
 */
export default function FilterPlace({ filter, pageId, onChange, st }) {
  const { dashboard, widgetData } = useDashboard();
  const pages = dashboard?.settings?.pages || [];
  const where = placeOf(filter, dashboard, pageId);
  const ways = waysOf(filter.type);
  const load = useCallback(async () => {
    if (!filter.options_sql) return { options: filter.options || [] };
    const got = await api.runQuery(filter.options_sql);
    return { options: (got?.rows || []).map((r) => (r[0] === null ? EMPTY : String(r[0]))) };
  }, [filter.options_sql, filter.options]);
  const relative = RELATIVE.includes(filter.start);
  const dates = filter.type === "date_range";
  const charts = (dashboard?.widgets || []).filter(hasQuery);
  const ignores = (w) => (filter.ignored_by ? filter.ignored_by.includes(w.id) : !!w.config?.ignores?.filters?.includes(filter.column));
  const follow = (w, on) => {
    const now = charts.filter(ignores).map((x) => x.id);
    onChange({ ignored_by: on ? now.filter((x) => x !== w.id) : [...now, w.id] });
  };
  const following = charts.filter((w) => !ignores(w)).length;
  return (
    <>
      <div style={{ ...st.filterRow, marginTop: 8 }}>
        <label style={{ flex: 1 }}>
          <span style={st.fieldLabel}>Where it stands</span>
          <select style={st.select} value={where.place === "strip" ? "" : where.page_id || "-"} onChange={(e) => onChange(e.target.value ? { place: "page", page_id: e.target.value === "-" ? null : e.target.value } : { place: "strip", page_id: null })}>
            <option value="">In the strip at the top</option>
            {pages.length > 1 ? pages.map((p) => <option key={p.id} value={p.id}>On the page {p.name}</option>) : <option value={where.page_id || "-"}>On the page</option>}
          </select>
        </label>
        <label style={{ flex: 1 }}>
          <span style={st.fieldLabel}>Shown as</span>
          <select style={st.select} value={shownAs(filter)} disabled={ways.length < 2} onChange={(e) => onChange({ shown: e.target.value })}>
            {ways.map((w) => <option key={w} value={w}>{filter.type === "dropdown" && w === "menu" ? "A dropdown" : WAYS[w]}</option>)}
          </select>
        </label>
      </div>
      {where.place === "strip" && shownAs(filter) === "list" && <div style={st.hint}>An open list needs a place on the page. In the strip it is a dropdown.</div>}
      {where.place === "page" && <div style={st.hint}>On the page it can be moved and sized like the charts.</div>}
      <div style={{ marginTop: 6 }}>
        <span style={st.fieldLabel}>Starts with</span>
        {dates && (
          <select style={st.select} aria-label="Starts with" value={relative ? filter.start : filter.start ? OWN : ""} onChange={(e) => onChange({ start: e.target.value === OWN ? { from: null, to: null } : e.target.value || null })}>
            <option value="">All dates</option>
            {RELATIVE.map((r) => <option key={r} value={r}>{say($locale(), r)}</option>)}
            <option value={OWN}>Dates of your own</option>
          </select>
        )}
        {(!dates || (filter.start && !relative)) && (
          <Slicer key={filter.options_sql || filter.type} filter={{ ...filter, shown: "menu", label: "Starts with" }} value={filter.start ?? null} set={(start) => onChange({ start: start ?? (dates ? { from: null, to: null } : null) })} load={load} locale={$locale()} named={false} />
        )}
      </div>
      {filter.column && charts.length > 0 && (
        <details style={{ marginTop: 8 }}>
          <summary style={st.summary}>Which figures follow: {following === charts.length ? "all that can" : `${following} of ${charts.length}`}</summary>
          <div style={st.follow}>
            {charts.map((w) => (
              <label key={w.id} style={st.follows}>
                <input type="checkbox" checked={!ignores(w)} onChange={(e) => follow(w, e.target.checked)} />
                {widgetName(w, widgetData?.[w.id]?.tile?.title)}
              </label>
            ))}
          </div>
        </details>
      )}
    </>
  );
}

/** Where the filter stands: what was just chosen, or where its box is. */
function placeOf(filter, dashboard, pageId) {
  if (filter.place) return { place: filter.place, page_id: filter.page_id ?? pageId };
  const pages = dashboard?.settings?.pages || [];
  const box = dashboard?.widgets?.find((w) => w.widget_type === "filter" && w.config?.filter === filter.id);
  return box ? { place: "page", page_id: box.config?.page_id || pages[0]?.id || pageId } : { place: "strip", page_id: null };
}
