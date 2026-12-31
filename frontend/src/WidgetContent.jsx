import { $locale } from "./words";
import { useContext, useMemo } from "react";
import { formatsOf } from "./charts/tableLook";
import Kpi from "./charts/Kpi";
import Note from "./charts/Note";
import { displayNames, withoutNulls } from "./charts/SavedChart";
import WidgetChart from "./charts/WidgetChart";
import SortableTable from "./SortableTable";
import FilterWidget from "./filters/FilterWidget";
import { asLeft, leave, PaperContext } from "./print/onPaper";
import PaperTable from "./print/PaperTable";
import { writtenReport } from "./print/reportTable";
import { plainName } from "./plainName";
import { formatNumber } from "./table/cells";
import { totalOf } from "./table/totals";

/*
 * What a widget shows, the same on the canvas, on a published page and in the
 * preview of its editor.
 */

/** What each column is called for somebody who reads: the name it was given, else readable words. */
export const headings = (columns, config) => displayNames(columns, config, $locale()).map(plainName);

/** Whether the first column holds what the numbers of a saved answer are of. */
const namedFirst = ({ columns, tile }) => !!tile?.form && tile.form !== "figure" && columns.length > 1;

/** Widgets that show what they are given and have no query. */
export const isStill = (widget) => ["text", "image", "divider", "filter"].includes(widget.widget_type);

/** A line, and a note or a picture that was asked to, stand on the page itself, without a box around them. */
export const standsBare = (widget) => widget.widget_type === "divider" || (isStill(widget) && !!widget.config?.plain);

function Still({ widget, named }) {
  const config = widget.config || {};
  if (widget.widget_type === "filter") return <FilterWidget widget={widget} named={named} />;
  if (widget.widget_type === "divider") return <hr style={{ border: "none", borderTop: "1px solid var(--havn-border)", margin: "auto 0", width: "100%" }} />;
  if (widget.widget_type === "image") {
    if (!config.image_url) return <div style={st.missing}>No picture chosen</div>;
    return <img className="hv-image" src={config.image_url} alt={widget.title || ""} style={{ objectFit: config.fit }} />;
  }
  // Older notes keep their text where a query would be.
  const text = config.content || widget.sql_query;
  return text ? <div style={st.text}><Note text={text} look={config} /></div> : <div style={st.missing}>Nothing written yet</div>;
}

/**
 * The result of a widget, drawn. `onPick` is called with the column and the
 * cell of a mark that was clicked, as the query returned them.
 */
export default function WidgetContent({ widget, data, onPick, named = true }) {
  return isStill(widget) ? <Still widget={widget} named={named} /> : <Result widget={widget} data={data} onPick={onPick} />;
}

/** The same table on a sheet of paper, sorted as the reader left it. */
function OnPaper({ widget, data, rows, config, totals }) {
  const { locale } = useContext(PaperContext);
  const table = useMemo(() => writtenReport({
    columns: data.columns, labels: headings(data.columns, config), rows, columnTypes: data.column_types, hiddenColumns: data.masked, columnFormats: config.columnFormats, currency: config.currency,
    totals, without: data.without, locale, showSummary: config.showSummary, conditionalRules: config.conditionalRules, count: data.truncated ? Math.max(data.row_count ?? 0, rows.length + 1) : Math.max(data.tile?.counts?.names ?? 0, rows.length), sort: asLeft.get(widget.id)?.sort, look: config, per: data.per, named: namedFirst(data),
  }), [data, rows, config, widget.id, totals, locale]);
  return <PaperTable table={table} title={widget.title || data.tile?.title || ""} />;
}

function Result({ widget, data, onPick }) {
  const { widget_type: type, chart_type: form } = widget;
  const saved = widget.config || {};
  const paper = useContext(PaperContext);
  // The project's own currency, for an amount that does not say another.
  const config = useMemo(() => ({ ...saved, ...(data.currency && !saved.currency && { currency: data.currency }), ...data.written, ...(data.written?.columnFormats && { columnFormats: formatsOf(saved.columnFormats, data.written.columnFormats) }) }), [saved, data.currency, data.written]);
  const rows = useMemo(() => withoutNulls(data.rows, config.nullHandling), [data.rows, config.nullHandling]);
  if (type === "kpi") return <Kpi columns={data.columns} rows={data.rows} config={config} unit={data.tile?.unit} locale={$locale()} />;
  if (type === "chart") {
    const { series, labels, grain, rest, unit, usual } = data.tile ?? {};
    return (
      <div style={st.chart}>
        <WidgetChart type={form} data={{ columns: data.columns, rows: data.rows, series, labels, grain, rest, left: data.tile?.left, adds: data.tile?.adds, whole: data.tile?.whole, split: data.tile?.split, label: data.tile?.label, sums: data.adds, unit, usual }} config={config} name={widget.title || data.tile?.title || ""} fill locale={$locale()} onPick={onPick} />
      </div>
    );
  }
  // An empty cell that is read as nothing counts in an average, and changes no sum.
  const totals = config.nullHandling === "zero" ? data.totals?.map((v, i) => (data.total_by?.[i] === "avg" ? totalOf(data.columns[i], rows.map((r) => r[i]), "avg") : v)) : data.totals;
  if (paper) return <OnPaper widget={widget} data={data} rows={rows} config={config} totals={totals} />;
  const all = data.tile?.counts?.names ?? 0;
  const table = (
    <SortableTable
      onSort={(sort) => leave(widget.id, { sort })}
      fill
      report
      named={namedFirst(data)}
      columns={data.columns}
      labels={headings(data.columns, config)}
      columnTypes={data.column_types}
      hiddenColumns={data.masked}
      rows={rows}
      conditionalRules={config.conditionalRules}
      showSummary={config.showSummary}
      totals={totals}
      without={data.without}
      totalBy={data.total_by}
      per={data.per}
      columnFormats={config.columnFormats}
      look={config}
      currency={config.currency}
      truncated={data.truncated}
      countBelow
    />
  );
  if (all <= rows.length) return table;
  // The sums are of all of them, so a reader has to know that some are not here.
  return (
    <>
      {table}
      <div style={st.cut}>Showing {rows.length} of {formatNumber(all)} rows</div>
    </>
  );
}

const st = {
  chart: { flex: 1, minHeight: 0, display: "flex", flexDirection: "column", padding: "10px 14px 8px" },
  text: { padding: 12, fontSize: 14, color: "var(--havn-text)", overflow: "auto", flex: 1 },
  cut: { flex: "none", padding: "4px 12px 8px", fontSize: 12, color: "var(--havn-text-secondary)" },
  missing: { display: "flex", alignItems: "center", justifyContent: "center", flex: 1, opacity: 0.4, fontSize: 13 },
};
