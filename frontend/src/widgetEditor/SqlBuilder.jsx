import React, { useEffect, useMemo, useRef } from "react";
import SqlBox from "../query/SqlBox";
import { marksOf, placeInBox } from "../query/errorPlace";
import { useTr } from "../widgetEditorCopy";
import { PERIOD_MARK } from "./query";
import { st } from "./styles";
import { ChartAndTypeConfig } from "./ChartAndTypeConfig";

/**
 * Which date column the dashboard's period is read against. `columns` are the
 * dates of the chosen table; with SQL of one's own the name is typed, and has
 * to be a column of the outermost FROM.
 */
export function PeriodColumn({ widgetConfig, setWidgetConfig, columns, sql }) {
  const tr = useTr();
  const marks = [...(sql || "").matchAll(PERIOD_MARK)];
  const named = marks.length > 0 && marks.every((m) => m[1]);
  const value = widgetConfig.periodColumn || "";
  const set = (name) => setWidgetConfig({ ...widgetConfig, periodColumn: name.trim() || null });
  const label = tr("Date column the dashboard's period is read against");
  return (
    <div>
      <div style={st.formLabel}>{tr("Dashboard period")}</div>
      {columns ? (
        <select style={st.select} value={value} onChange={(e) => set(e.target.value)} aria-label={label}>
          <option value="">{tr("Does not follow the period")}</option>
          {[...new Set([...columns, ...(value ? [value] : [])])].map(c => <option key={c} value={c}>{tr("Follows the period, by {col}", { col: c })}</option>)}
        </select>
      ) : (
        <input
          style={st.select}
          value={value}
          onChange={(e) => set(e.target.value)}
          placeholder={tr("A date column of the query's FROM, such as invoice_date")}
          aria-label={label}
          spellCheck={false}
        />
      )}
      <div style={st.dimHint}>
        {marks.length > 0
          ? named || value
            ? tr("The period goes where {{period}} stands in the query.")
            : tr("Say which date {{period}} is about: name the column here, or write {{period order_date}} in the query.")
          : value
          ? tr("Reads the rows dated in the period chosen for the dashboard, here and in the simple view.")
          : tr("Shows the same rows whatever period the dashboard is read in.")}
      </div>
      {!columns && !marks.length && <div style={st.dimHint}>{tr("In a query with several steps, write WHERE {{period order_date}} in the step that has the date.")}</div>}
    </div>
  );
}

export function SQLBuilder({
  interactions,
  sqlQuery, setSqlQuery, runPreview, previewing,
  widgetType, setWidgetType, chartType, setChartType,
  typeGroups, suggestions, title, setTitle,
  widgetConfig, setWidgetConfig, cacheTtl, setCacheTtl,
  previewData, previewError, behind, usualTitle, showsLink,
}) {
  const tr = useTr();
  const goRef = useRef(null);
  // What the text was when the answer came is what the error is about.
  const { places } = useMemo(() => placeInBox(previewError, { text: sqlQuery, start: 0 }), [previewError]);
  const marks = useMemo(() => marksOf(places, sqlQuery, previewError), [places, sqlQuery, previewError]);
  useEffect(() => {
    if (places.length) goRef.current?.show(places[0].line);
  }, [places]);
  return (
    <div style={st.builderScroll}>
      <div style={st.section}>
        <div style={st.sectionTitle2}>{tr("SQL Query")}</div>
        {behind && <QueryBehind behind={behind} onUse={setSqlQuery} />}
        <SqlBox
          style={st.sqlBox}
          text={sqlQuery}
          marks={marks}
          goRef={goRef}
          aria-label={tr("SQL Query")}
          value={sqlQuery}
          onChange={(e) => setSqlQuery(e.target.value)}
          placeholder={"SELECT category, SUM(revenue) AS total\nFROM gold.orders\nGROUP BY category\nORDER BY total DESC\nLIMIT 20"}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
              e.preventDefault();
              runPreview();
            }
          }}
        />
        <button style={st.runPreviewBtn} onClick={runPreview} disabled={previewing}>
          {previewing ? tr("Running...") : tr("Run preview")} <span style={{ fontSize: 10, opacity: 0.5 }}>Ctrl+Enter</span>
        </button>
      </div>

      <div style={st.formSection}>
        <PeriodColumn widgetConfig={widgetConfig} setWidgetConfig={setWidgetConfig} sql={sqlQuery} />
      </div>

      <ChartAndTypeConfig
        interactions={interactions}
        usualTitle={usualTitle}
        showsLink={showsLink}
        widgetType={widgetType}
        setWidgetType={setWidgetType}
        chartType={chartType}
        setChartType={setChartType}
        typeGroups={typeGroups}
        suggestions={suggestions}
        title={title}
        setTitle={setTitle}
        widgetConfig={widgetConfig}
        setWidgetConfig={setWidgetConfig}
        cacheTtl={cacheTtl}
        setCacheTtl={setCacheTtl}
        previewData={previewData}
      />
    </div>
  );
}

/** The query an answer or a metric is read with, and the way to the models under it. */
function QueryBehind({ behind, onUse }) {
  const tr = useTr();
  if (behind.error) return <p role="alert" style={{ ...st.aggNote, margin: "0 0 8px" }}>{behind.error}</p>;
  return (
    <div style={{ marginBottom: 12 }}>
      <p style={{ ...st.aggNote, margin: "0 0 6px" }}>{tr("These numbers are read with this query:")}</p>
      <pre style={st.behind}>{behind.sql}</pre>
      {behind.models.length > 0 && (
        <p style={{ ...st.aggNote, margin: "6px 0 0" }}>
          {tr("Calculated in")}{" "}
          {behind.models.map((m, i) => (
            <React.Fragment key={m.name}>
              {i > 0 && ", "}
              {m.file ? <a href={`/build?file=${encodeURIComponent(m.file)}`} style={{ color: "var(--havn-accent)" }}>{m.name}</a> : m.name}
            </React.Fragment>
          ))}
        </p>
      )}
      <button style={{ ...st.addSmallBtn, marginTop: 8 }} onClick={() => onUse(behind.sql)}>{tr("Start from this query")}</button>
      <p style={{ ...st.aggNote, margin: "10px 0 6px" }}>{tr("SQL of your own takes its place:")}</p>
    </div>
  );
}
