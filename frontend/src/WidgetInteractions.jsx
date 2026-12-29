import React, { useEffect, useState } from "react";
import { api } from "./api";
import { MAX_STEPS } from "./widgetDrill";
import { readable } from "./charts/columns";
import { widgetName } from "./widgetSource";

/** What a click on the widget does: "filter" the others, "drill" into itself, or "none". */
export function clickOf(widget) {
  if (widget?.widget_type !== "chart") return "none";
  if (widget.config?.drill_down?.enabled) return "drill";
  return widget.config?.click === "none" ? "none" : "filter";
}

const GRAINS = ["year", "quarter", "month", "week", "day"];
const keyOf = (step) => (step.rows ? "rows" : `${step.column}|${step.grain || ""}`);
const stepOf = (key) => {
  if (key === "rows") return { rows: true };
  const [column, grain] = key.split("|");
  return grain ? { column, grain } : { column };
};

/** What a click opens, one choice for each click. */
function DrillSteps({ sql, parameters, by, onChange, tr, st }) {
  const [got, setGot] = useState(null);
  useEffect(() => {
    if (!sql?.trim()) { setGot(null); return undefined; }
    let gone = false;
    const timer = setTimeout(() => {
      api.drillChoices(sql, parameters).then((r) => { if (!gone) setGot(r); }, () => { if (!gone) setGot({ columns: [] }); });
    }, 400);
    return () => { gone = true; clearTimeout(timer); };
  }, [sql]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!sql?.trim()) return <p style={{ fontSize: 12, color: "var(--havn-text-secondary)", margin: "8px 0 0" }}>{tr("What comes next can be chosen for a chart with a table or SQL of its own.")}</p>;
  if (got && !got.columns.length) return <p style={{ fontSize: 12, color: "var(--havn-text-secondary)", margin: "8px 0 0" }}>{tr("What comes next cannot be chosen for this query.")}</p>;
  const options = (got?.columns || []).flatMap(({ column, timed }) => (timed
    ? GRAINS.map((g) => [`${column}|${g}`, tr("{name}, by {grain}", { name: readable(column), grain: tr(g) })])
    : [[`${column}|`, readable(column)]]));
  const known = new Set(["rows", ...options.map(([key]) => key)]);
  const ended = by.some((s) => s.rows) || by.length >= MAX_STEPS;
  const places = ended ? by : [...by, null];
  return places.map((step, i) => {
    const label = i ? tr("And on click {n}", { n: i + 1 }) : tr("Divided by");
    return (
      <label key={i} style={{ display: "block", marginTop: 8, fontSize: 12 }}>
        {label}
        <select
          style={st.select} aria-label={label} value={step ? keyOf(step) : ""}
          onChange={(e) => onChange(e.target.value ? [...by.slice(0, i), stepOf(e.target.value), ...(e.target.value === "rows" ? [] : by.slice(i + 1))] : by.slice(0, i))}
        >
          <option value="">{i ? tr("Nothing more") : tr("Not chosen, show only that")}</option>
          {step && !known.has(keyOf(step)) && <option value={keyOf(step)}>{readable(step.column)}</option>}
          {options.map(([key, name]) => <option key={key} value={key}>{name}</option>)}
          <option value="rows">{tr("The rows behind it")}</option>
        </select>
      </label>
    );
  });
}

/** What a chart does when it is clicked, and which filters and clicks a widget follows. */
export default function WidgetInteractions({ shownTitles, widget, dashboard, widgetType, config, setConfig, sql, parameters, tr, st }) {
  const ignores = config?.ignores || {};
  const set = (kind, key, follows) => {
    const left = (ignores[kind] || []).filter((k) => k !== key);
    const next = { ...ignores, [kind]: follows ? left : [...left, key] };
    setConfig({ ...config, ignores: next.filters?.length || next.clicks?.length ? next : undefined });
  };
  const filters = (dashboard?.filters || []).filter((f) => f.column);
  const others = (dashboard?.widgets || []).filter((w) => w.id !== widget?.id && clickOf(w) === "filter");
  const row = (kind, key, label) => (
    <label key={`${kind}:${key}`} style={{ ...st.check, marginTop: 4 }}>
      <input type="checkbox" checked={!(ignores[kind] || []).includes(key)} onChange={(e) => set(kind, key, e.target.checked)} />
      <span>{label}</span>
    </label>
  );
  return (
    <>
      {widgetType === "chart" && (
        <div style={st.section}>
          <div style={st.sectionTitle2}>{tr("When somebody clicks this chart")}</div>
          <select
            style={st.select}
            aria-label={tr("When somebody clicks this chart")}
            value={clickOf({ widget_type: widgetType, config })}
            onChange={(e) => setConfig({
              ...config,
              click: e.target.value === "none" ? "none" : undefined,
              drill_down: { ...config?.drill_down, enabled: e.target.value === "drill" },
            })}
          >
            <option value="filter">{tr("The other charts show only that")}</option>
            <option value="drill">{tr("This chart shows only that")}</option>
            <option value="none">{tr("Nothing")}</option>
          </select>
          {clickOf({ widget_type: widgetType, config }) === "drill" && (
            <DrillSteps
              sql={sql} parameters={parameters} by={Array.isArray(config.drill_down.by) ? config.drill_down.by : []} tr={tr} st={st}
              onChange={(by) => setConfig({ ...config, drill_down: { ...config.drill_down, by } })}
            />
          )}
        </div>
      )}
      {filters.length + others.length > 0 && (
        <div style={st.section}>
          <div style={st.sectionTitle2}>{tr("Interactions")}</div>
          {filters.map((f) => row("filters", f.column, tr("The filter {name}", { name: f.label || f.column })))}
          {others.map((w) => row("clicks", w.id, tr("Clicks in {name}", { name: widgetName(w, shownTitles?.[w.id]) })))}
        </div>
      )}
    </>
  );
}
