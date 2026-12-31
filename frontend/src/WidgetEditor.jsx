import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import { clicksOf, useDashboard } from "./DashboardContext";
import WidgetInteractions from "./WidgetInteractions";
import { sizeOnPage } from "./gridLayout";
import { describedBy, isLinked } from "./widgetSource";
import { amountColumn, categoryColumn, periodColumn, tablesBySchema, usualAggregation } from "./widgetPresets";
import { analyzeColumns, detectBestChart, readable } from "./charts/columns";
import { CHART_TYPES } from "./charts/types";
import { isStill } from "./WidgetContent";
import StillForm from "./StillForm";
import FocusTrap from "./FocusTrap";
import { useTr } from "./widgetEditorCopy";
import { metricName, metricsFound, usualSplit } from "./MetricPicker";
import { draftOf, drawnNames } from "./widgetNames";
import { namesInResult, sameSql, sqlOf } from "./widgetEditor/query";
import { isNumeric, isTemporal } from "./widgetEditor/columnTypes";
import { renamed } from "./widgetEditor/NamesShown";
import { ALSO, DisplayAs } from "./widgetEditor/ChartAndTypeConfig";
import { st } from "./widgetEditor/styles";
import { VisualBuilder } from "./widgetEditor/VisualBuilder";
import { SQLBuilder } from "./widgetEditor/SqlBuilder";
import { PreviewArea } from "./widgetEditor/PreviewArea";

/*
 * The editor of one dashboard widget: pick a table, choose columns, sum, filter
 * and sort them (or write the SQL), and set how the chart looks.
 */

/** The chart type that suits a result, and what else to suggest beside it. */
const suited = (result) =>
  result?.columns?.length > 0 && result.rows?.length > 0 ? detectBestChart(analyzeColumns(result.columns, result.rows), result.rows.length).type : null;

export default function WidgetEditor({ widget, onClose, onSave, showConfirm }) {
  const { dashboard, updateWidget, addWidget, refreshWidget, widgetData, globalFilters, crossFilters, parameters, period } = useDashboard();
  const isNew = !widget?.id;
  // The answer or the metric it shows, or the metric that was picked here.
  const [link, setLink] = useState(() => (isLinked(widget) ? { source: widget.source, source_ref: widget.source_ref } : null));
  const linked = !!link;
  const picked = linked && (link.source !== widget?.source || link.source_ref !== widget?.source_ref);
  const [metrics, setMetrics] = useState([]);
  const metric = link?.source === "metric" ? metrics.find((m) => m.name === link.source_ref) || null : null;
  const tr = useTr();

  // Restore visual state from config if available
  const savedVisual = widget?.config?._visual || null;
  // The builder's own query is the one that is saved, unless somebody has written over it since.
  const [byBuilder] = useState(() => !!savedVisual?.table && sameSql(sqlOf(savedVisual), widget.sql_query));

  // Mode: "visual" or "sql"
  const [mode, setMode] = useState(
    byBuilder || widget?._fromVisual || !widget?.sql_query ? "visual" : "sql"
  );
  // What the builder says while a query written by hand stands in its place. It gives way when something is changed there.
  const [held, setHeld] = useState(null);

  // Widget metadata
  const [widgetType, setWidgetType] = useState(widget?.widget_type || "chart");
  const [chartType, setChartType] = useState(widget?.chart_type || "bar");
  const [title, setTitle] = useState(widget?.title || "");
  const still = isStill({ widget_type: widgetType });
  // Older notes keep their text where a query would be.
  const [widgetConfig, setWidgetConfig] = useState(() => (widget?.widget_type === "text" && !widget.config?.content && widget.sql_query
    ? { ...widget.config, content: widget.sql_query } : widget?.config || {}));
  const [cacheTtl, setCacheTtl] = useState(widget?.cache_ttl || 0);

  // SQL mode
  const [sqlQuery, setSqlQuery] = useState(widget?.widget_type === "text" ? "" : widget?.sql_query || "");

  // Visual builder state — restore from saved if available
  const [allTables, setAllTables] = useState([]);
  const [selectedTable, setSelectedTable] = useState(
    savedVisual?.table || null
  );
  const [tableColumns, setTableColumns] = useState([]);
  const [tableError, setTableError] = useState(null);
  const [tableReload, setTableReload] = useState(0);
  const [selectedColumns, setSelectedColumns] = useState(
    savedVisual?.selectedColumns || []
  );
  const [aggregations, setAggregations] = useState(
    savedVisual?.aggregations || {}
  );
  const [dateGrouping, setDateGrouping] = useState(
    savedVisual?.dateGrouping || {}
  );
  const [vFilters, setVFilters] = useState(
    savedVisual?.filters || []
  );
  const [orderBy, setOrderBy] = useState(savedVisual?.orderBy || []);
  const [rowLimit, setRowLimit] = useState(savedVisual?.rowLimit ?? 0);
  const [calculatedFields, setCalculatedFields] = useState(
    savedVisual?.calculatedFields || []
  );
  // As typed, by the column of the table. A widget saved before names were kept apart has them there too.
  const [columnDisplayNames, setColumnDisplayNames] = useState(
    savedVisual?.typedNames || savedVisual?.columnDisplayNames || {}
  );
  const [tableSearch, setTableSearch] = useState("");
  const [systemTables, setSystemTables] = useState(false);
  const [sampleData, setSampleData] = useState(null);

  // Preview
  // A saved widget opens with the numbers it shows on the dashboard.
  const [previewData, setPreviewData] = useState(() => {
    const has = !isNew && widget?.sql_query?.trim() ? widgetData?.[widget.id] : null;
    return has?.columns?.length ? has : null;
  });
  const [previewError, setPreviewError] = useState(null);
  const [previewing, setPreviewing] = useState(false);

  // Save
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(null);

  // Unsaved-change tracking, so dismissing the editor can ask first. The
  // preview picks a chart type by itself; that is not the user's change, so
  // the chart type only counts once they choose one.
  const chartPickedRef = useRef(isNew && !!widget?._picked);
  const pickChartType = (t) => {
    chartPickedRef.current = true;
    // A chart with a colour per name becomes a line per name, and not one for all of them.
    if (["line", "area"].includes(t) && !["line", "area"].includes(chartType) && widgetData?.[widget?.id]?.tile?.counts?.split) setWidgetConfig((c) => ({ ...c, split: true }));
    setChartType(t);
  };
  const [seesSql, setSeesSql] = useState(false);
  /** Goes over to SQL with the query of the builder, and keeps what the columns are called. */
  function writeSql() {
    setSqlQuery(getFinalSQL());
    setWidgetConfig((c) => ({ ...c, _visual: { columnDisplayNames: namesInResult({ columns: selectedColumns, aggregations, dateGrouping, calculatedFields }, columnDisplayNames), readAs: readAsInResult() } }));
    setMode("sql");
  }
  // What would be saved. Looking at the other tab is no change.
  function draftKey() {
    return JSON.stringify([widgetType, title, widgetConfig, cacheTtl, getFinalSQL(), columnDisplayNames, picked && link.source_ref]);
  }
  const [initialDraft] = useState(draftKey);
  function hasUnsavedChanges() {
    if (draftKey() !== initialDraft) return true;
    return chartPickedRef.current && chartType !== (widget?.chart_type || "bar");
  }
  // Escape, the backdrop, × and Cancel all land here. Without the app's
  // confirm dialog (a caller that has none) ask with the browser's.
  async function requestClose() {
    if (hasUnsavedChanges()) {
      const message = tr("Discard your changes to this widget?");
      const discard = showConfirm
        ? await showConfirm(tr("Discard changes"), message, tr("Discard"), true)
        : window.confirm(message);
      if (!discard) return;
    }
    onClose();
  }

  // Load tables on mount
  useEffect(() => {
    Promise.resolve(api.metrics?.()).then((r) => setMetrics(r?.metrics || []), () => {});
    api.listTables().then(tables => {
      setAllTables(tables || []);
    }).catch(() => {});
  }, []);

  // Load columns when table selected
  useEffect(() => {
    // Columns and sample belong to one table: drop the previous table's before the new ones arrive.
    setTableColumns([]);
    setSampleData(null);
    setTableError(null);
    if (!selectedTable) return;
    let cancelled = false;
    const fail = (e) => { if (!cancelled) setTableError(e.message || tr("Request failed")); };
    api.describeTable(selectedTable.schema, selectedTable.name).then(desc => {
      if (cancelled) return;
      setTableColumns(desc.columns || []);
      // A new widget follows the dashboard's period where the table has one date that says when.
      const dated = periodColumn(desc.columns || [], (c) => /^(DATE|TIMESTAMP)/i.test(c.type));
      setWidgetConfig(prev => prev.periodColumn === undefined && isNew && dated ? { ...prev, periodColumn: dated.name } : prev);
      // The dashboard's own time column comes along when a table that has it is chosen.
      const usual = selectedTable !== savedVisual?.table && (desc.columns || []).find((c) => c.name === dashboard?.settings?.default_time_column && isTemporal(c.type));
      if (usual) toggleColumn(usual);
    }).catch(fail);
    // Load sample
    api.sampleTable(selectedTable.schema, selectedTable.name, 5).then(data => {
      if (!cancelled) setSampleData(data);
    }).catch(fail);
    return () => { cancelled = true; };
  }, [selectedTable, tableReload]);

  // Auto-run preview when visual config changes (debounced)
  const previewTimerRef = useRef(null);
  useEffect(() => {
    if (mode !== "visual" || !selectedTable || selectedColumns.length === 0) return;
    if (previewTimerRef.current) clearTimeout(previewTimerRef.current);
    previewTimerRef.current = setTimeout(() => {
      const sql = getFinalSQL();
      if (sql) runPreview(sql);
    }, 600);
    return () => { if (previewTimerRef.current) clearTimeout(previewTimerRef.current); };
  }, [selectedTable, selectedColumns, aggregations, dateGrouping, vFilters, orderBy, rowLimit, calculatedFields, mode]);

  const lastPreview = useRef(0);
  // The columns of the last answer, so that a color or a format goes with a column that gets another name.
  const lastColumns = useRef(previewData?.columns);
  async function runPreview(sql = getFinalSQL()) {
    if (!sql.trim()) return;
    const mine = ++lastPreview.current;
    setPreviewing(true);
    setPreviewError(null);
    try {
      // Read as it will be on the dashboard: its period, and what is picked there now.
      const result = dashboard?.id
        ? await api.previewWidget(dashboard.id, { ...(widget?.id ? { widget_id: widget.id } : {}), widget_type: widgetType, chart_type: widgetType === "chart" ? chartType : null, sql_query: sql, config: widgetConfig, filters: globalFilters, parameters, period, click: clicksOf(crossFilters || []) })
        : await api.runQuery(sql);
      // A slow answer to an earlier question must not replace the newest one.
      if (mine !== lastPreview.current) return;
      setPreviewData(result);
      const [was, now] = [lastColumns.current, result.columns];
      if (was) setWidgetConfig((c) => renamed(c, was, now));
      lastColumns.current = now;
      // A new widget takes the form that suits the result, until one is chosen.
      const best = suited(result);
      if (isNew && !chartPickedRef.current && best && best !== "kpi") setChartType(best);
    } catch (e) {
      if (mine !== lastPreview.current) return;
      setPreviewError(e.message || tr("Query failed"));
      setPreviewData(null);
    } finally {
      if (mine === lastPreview.current) setPreviewing(false);
    }
  }

  // Which date it follows the period by, what it does not follow and how a table is totalled decide the numbers too.
  const follows = JSON.stringify([widgetConfig.periodColumn || null, widgetConfig.ignores || null, widgetType === "table" && widgetConfig.showSummary ? widgetConfig.columnTotals || {} : null, (widgetType === "table" && widgetConfig.subtotalBy) || null]);
  const followed = useRef(follows);
  useEffect(() => {
    if (followed.current === follows) return undefined;
    followed.current = follows;
    if (!previewData && !previewError) return undefined;
    const timer = setTimeout(() => runPreview(), 600);
    return () => clearTimeout(timer);
  }, [follows]); // eslint-disable-line react-hooks/exhaustive-deps

  // A saved query without numbers on the dashboard is run when the editor opens.
  useEffect(() => {
    if (!isNew && mode === "sql" && !previewData && sqlQuery.trim()) runPreview();
  }, []);

  const suggestions = useMemo(() => {
    const best = suited(previewData);
    return best ? [best, ...(ALSO[best] || [])] : [];
  }, [previewData]);

  // Generate final SQL
  function getFinalSQL() {
    // Until a table is chosen the widget keeps the query it has.
    if (mode === "sql" || !selectedTable) return sqlQuery;
    const built = builtSQL();
    return built === held ? sqlQuery : built;
  }

  function builtSQL() {
    return selectedTable
      ? sqlOf({ table: selectedTable, selectedColumns, aggregations, dateGrouping, filters: vFilters, orderBy, rowLimit, calculatedFields })
      : "";
  }
  const byHand = mode === "visual" && !!selectedTable && held !== null && builtSQL() === held;

  /** The figure instead of a table or a query, split the usual way until something else is chosen. */
  function pickMetric(m) {
    setSelectedTable(null);
    setSelectedColumns([]);
    setAggregations({});
    setCalculatedFields([]);
    setSqlQuery("");
    setPreviewData(null);
    setPreviewError(null);
    setHeld(null);
    setLink({ source: "metric", source_ref: m.name });
    setWidgetConfig(({ periodColumn, columnEncoding, dataTypeOverrides, ...rest }) => ({ ...rest, spec: usualSplit(m) }));
    if (!chartPickedRef.current && widgetType === "chart") setChartType(m.time_dimension ? "line" : "hbar");
  }

  /** A line for each name when the figure is split over time, and bars beside each other when it has names alone. */
  function splitMetric(spec) {
    const { split, ...rest } = widgetConfig;
    const lines = spec.dimensions.length > 0 && !!spec.grain;
    setWidgetConfig({ ...rest, spec, ...(lines ? { split: true } : {}) });
    if (!chartPickedRef.current && widgetType === "chart") setChartType(spec.grain ? "line" : "hbar");
  }

  function showBuilder() {
    if (mode === "sql") setHeld(sqlQuery.trim() && !sameSql(sqlQuery, builtSQL()) ? builtSQL() : null);
    setMode("visual");
  }

  const readAsInResult = () => namesInResult({ columns: selectedColumns, aggregations, dateGrouping, calculatedFields }, widgetConfig.dataTypeOverrides);

  // What the widget is called until someone types a title: "Amount ex vat by customer name".
  function suggestedTitle() {
    if (still) return "";
    if (!selectedTable) {
      const { columns = [], rows = [] } = previewData || {};
      const at = columns.findIndex((_, i) => i && rows.some((row) => row[i] !== null) && rows.every((row) => row[i] === null || (row[i] !== "" && !Number.isNaN(Number(row[i])))));
      if (at > 0) return tr("{value} by {group}", { value: readable(columns[at]), group: readable(columns[0]).replace(/^./, (ch) => ch.toLowerCase()) });
      return columns.length ? readable(columns[0]) : "Widget";
    }
    const typed = (c) => (columnDisplayNames[c.name] || "").trim();
    const aggCols = selectedColumns.filter(c => aggregations[c.name]);
    const groupCols = selectedColumns.filter(c => !aggregations[c.name]);
    if (!aggCols.length || !groupCols.length) return readable(selectedTable.name);
    const group = typed(groupCols[0]) || readable(groupCols[0].name).replace(/^./, (ch) => ch.toLowerCase());
    return tr("{value} by {group}", { value: typed(aggCols[0]) || readable(aggCols[0].name), group });
  }

  function autoTitle() {
    if (title || !selectedTable) return;
    setTitle(suggestedTitle());
  }

  // A new widget that has nothing to show yet.
  const bare = (mode === "visual" && !still && !!selectedTable && !selectedColumns.length) || (isNew && !linked && (still ? widgetType === "image" && !widgetConfig.image_url : !getFinalSQL()?.trim()));

  /** The names that have a colour now, so that each keeps its own when a reader filters. Those a filter has left say nothing about the others. */
  function colorNames() {
    const data = linkedData || previewData;
    const filtered = crossFilters?.length > 0 || Object.values(globalFilters || {}).some((v) => v !== "" && v !== null && v !== undefined && !(Array.isArray(v) && !v.length));
    if (widgetType !== "chart" || !data?.columns || filtered) return {};
    const names = drawnNames({ chartType, config: widgetConfig, data });
    return names.length > 1 ? { colorNames: names } : {};
  }

  async function handleSave() {
    // One save at a time: a double click on "Add to dashboard" added two.
    if (saving) return;
    autoTitle();
    const finalSQL = still ? "" : getFinalSQL();
    // Save visual builder state in config so it can be restored on edit
    // Without a table or SQL of its own, a linked widget keeps showing what it names.
    const keepsLink = linked && !finalSQL?.trim() && !still;
    const { _visual: before, ...ownConfig } = widgetConfig;
    const configWithVisual = {
      ...ownConfig,
      ...colorNames(),
      // A query of one's own keeps the names of its columns, and nothing of what the builder would have asked.
      ...(before && !sameSql(finalSQL, builtSQL()) && !keepsLink
        ? { _visual: { columnDisplayNames: before.columnDisplayNames, readAs: before.readAs } }
        : before ? { _visual: before } : {}),
      ...(mode === "visual" && selectedTable && !still && !byHand ? {
        _visual: {
          table: selectedTable,
          selectedColumns,
          aggregations,
          dateGrouping,
          filters: vFilters,
          orderBy,
          rowLimit,
          calculatedFields,
          // Charts read names by the columns of the rows: a sum of `amount` is `amount_sum` there.
          columnDisplayNames: namesInResult({ columns: selectedColumns, aggregations, dateGrouping, calculatedFields }, columnDisplayNames),
          typedNames: columnDisplayNames,
          readAs: readAsInResult(),
        }
      } : {}),
    };
    const data = {
      widget_type: widgetType,
      chart_type: widgetType === "chart" ? chartType : null,
      title: title || (keepsLink ? "" : suggestedTitle()),
      ...(keepsLink ? (picked ? { ...link, sql_query: null } : {}) : { sql_query: finalSQL, ...(isLinked(widget) ? { source: "sql" } : {}) }),
      config: configWithVisual,
      cache_ttl: cacheTtl,
    };
    if (isNew) {
      data.position = widget?.position || { x: 1, y: 1, w: 8, h: 4 };
      data.filters = [];
      data.sort_order = 0;
    }
    setSaving(true);
    setSaveError(null);
    const w = isNew ? await addWidget(data) : await updateWidget(widget.id, data);
    setSaving(false);
    if (!w) {
      // The dashboard has already said why (a toast). Stay open: closing
      // here threw the whole widget configuration away.
      setSaveError(isNew ? tr("The widget was not added. Your settings are still here; try again.") : tr("Changes not saved. Your settings are still here; try again."));
      return;
    }
    refreshWidget(isNew ? w.id : widget.id);
    onSave?.();
    onClose();
  }

  /** Numbers that were just chosen are added up, unless somebody has said something else about them. */
  function addUp(cols) {
    setAggregations(a => ({
      ...Object.fromEntries(cols.filter(c => isNumeric(c.type)).map(c => [c.name, usualAggregation(c.name)]).filter(([, how]) => how)),
      ...a,
    }));
  }

  // Column toggle
  function toggleColumn(col) {
    setSelectedColumns(prev => {
      const exists = prev.find(c => c.name === col.name);
      if (exists) {
        const next = prev.filter(c => c.name !== col.name);
        // Clean up agg/order/dateGrouping for removed column
        setAggregations(a => { const n = { ...a }; delete n[col.name]; return n; });
        setDateGrouping(d => { const n = { ...d }; delete n[col.name]; return n; });
        setOrderBy(o => o.filter(x => x.column !== col.name));
        return next;
      }
      addUp([col]);
      // Auto-configure temporal columns: default to "month" grouping + ASC sort
      if (isTemporal(col.type)) {
        setDateGrouping(d => ({ ...d, [col.name]: "month" }));
        setOrderBy(o => {
          if (o.some(x => x.column === col.name)) return o;
          return [...o, { column: col.name, dir: "ASC" }];
        });
        // Auto-suggest line chart when temporal + numeric combo
        const willHaveNumeric = prev.some(c => isNumeric(c.type)) ||
          tableColumns.some(c => isNumeric(c.type) && prev.some(p => p.name === c.name));
        if (willHaveNumeric && !chartPickedRef.current && (chartType === "bar" || chartType === "hbar")) {
          setChartType("line");
        }
      }
      return [...prev, col];
    });
  }

  // Select all / none
  function selectAllColumns() {
    setSelectedColumns([...tableColumns]);
  }
  function selectNoColumns() {
    setSelectedColumns([]);
    setAggregations({});
    setDateGrouping({});
    setOrderBy([]);
  }

  // Quick column templates
  function quickSelectNumeric() {
    const nums = tableColumns.filter(c => isNumeric(c.type));
    addUp(nums.filter(c => !selectedColumns.some(s => s.name === c.name)));
    setSelectedColumns(prev => {
      const existing = new Set(prev.map(c => c.name));
      return [...prev, ...nums.filter(c => !existing.has(c.name))];
    });
  }

  // Quick presets for aggregations
  function applyPreset(preset) {
    const textCol = categoryColumn(tableColumns, c => !isNumeric(c.type) && !isTemporal(c.type) && !/^BOOLEAN/i.test(c.type))
      || tableColumns.find(c => !isNumeric(c.type) && !isTemporal(c.type));
    const numCol = amountColumn(tableColumns, c => isNumeric(c.type));
    if (preset === "count_all") {
      if (textCol) {
        setSelectedColumns([textCol, numCol || textCol]);
        if (numCol) setAggregations({ [numCol.name]: "COUNT" });
        else setAggregations({ [textCol.name]: "COUNT" });
      }
    } else if (preset === "sum_by") {
      if (numCol && textCol) {
        setSelectedColumns([textCol, numCol]);
        setAggregations({ [numCol.name]: "SUM" });
        setOrderBy([{ column: numCol.name, dir: "DESC" }]);
      }
    } else if (preset === "trend") {
      const dateCol = tableColumns.find(c => isTemporal(c.type));
      if (dateCol && numCol) {
        setSelectedColumns([dateCol, numCol]);
        setAggregations({ [numCol.name]: "SUM" });
        setDateGrouping({ [dateCol.name]: "month" });
        setOrderBy([{ column: dateCol.name, dir: "ASC" }]);
        setChartType("line");
      }
    } else if (preset === "top_10") {
      if (numCol && textCol) {
        setSelectedColumns([textCol, numCol]);
        setAggregations({ [numCol.name]: "SUM" });
        setOrderBy([{ column: numCol.name, dir: "DESC" }]);
        setRowLimit(10);
      }
    }
  }

  // Group tables by schema
  const { groups: groupedTables, hidden: hiddenTables } = useMemo(() => {
    const term = tableSearch.toLowerCase();
    const filtered = term ? allTables.filter(t => `${t.schema}.${t.name}`.toLowerCase().includes(term)) : allTables;
    // A search looks everywhere, and a table that is already chosen stays in the list.
    const system = systemTables || !!term || (!!selectedTable && tablesBySchema([selectedTable]).hidden > 0);
    return tablesBySchema(filtered, { system });
  }, [allTables, tableSearch, systemTables, selectedTable]);

  // Chart type groups
  const typeGroups = useMemo(() => {
    const groups = {};
    for (const t of CHART_TYPES) {
      if (!groups[t.group]) groups[t.group] = [];
      groups[t.group].push(t);
    }
    return groups;
  }, []);

  // What a linked widget shows now, until the draft has a query of its own.
  const showsLink = linked && !selectedTable && !sqlQuery.trim();
  const shown = showsLink && !picked ? widgetData?.[widget.id] : null;
  const draft = showsLink && picked
    ? { ...link, widget_type: widgetType, chart_type: widgetType === "chart" ? chartType : null, config: widgetConfig }
    : shown && draftOf({ widget, widgetType, chartType, config: widgetConfig });
  const asked = draft && JSON.stringify(draft);
  const [drafted, setDrafted] = useState(null);
  const draftTimer = useRef(null);
  useEffect(() => {
    if (!asked) return undefined;
    let gone = false;
    draftTimer.current = setTimeout(() => {
      api.previewWidget(dashboard.id, { ...(widget?.id ? { widget_id: widget.id } : {}), ...JSON.parse(asked), filters: globalFilters, parameters, period, click: clicksOf(crossFilters || []) })
        .then((data) => { if (!gone) setDrafted({ asked, data }); })
        .catch((e) => { if (!gone) setDrafted({ asked, data: null, error: e.message || tr("Request failed") }); });
    }, 250);
    return () => { gone = true; clearTimeout(draftTimer.current); };
  }, [asked]); // eslint-disable-line react-hooks/exhaustive-deps
  const now = asked && drafted?.data?.columns?.length ? drafted.data : shown;
  const linkedData = now?.columns?.length ? now : null;
  // What stands over it on the page while nobody has written a title.
  const usualTitle = showsLink ? (picked ? drafted?.data?.tile?.title || metricName(metric) : shown?.tile?.title) || link.source_ref || "" : suggestedTitle();

  // The query of the answer or metric a linked widget shows, for whoever opens the SQL tab.
  const [behind, setBehind] = useState(null);
  const asksBehind = linked && !picked && !!widget?.id && mode === "sql" && !sqlQuery.trim() && !behind;
  useEffect(() => {
    if (!asksBehind) return undefined;
    let gone = false;
    api.widgetSource(dashboard.id, widget.id).then((r) => { if (!gone) setBehind(r); }, (e) => { if (!gone) setBehind({ error: e.message || tr("Request failed") }); });
    return () => { gone = true; };
  }, [asksBehind]); // eslint-disable-line react-hooks/exhaustive-deps

  const interactions = ["chart", "table", "kpi"].includes(widgetType) && (
    <WidgetInteractions shownTitles={Object.fromEntries(Object.entries(widgetData || {}).map(([id, d]) => [id, d?.tile?.title]))} widget={widget} dashboard={dashboard} widgetType={widgetType} config={widgetConfig} setConfig={setWidgetConfig} sql={getFinalSQL()} parameters={parameters} tr={tr} st={st} />
  );

  return (
    <FocusTrap
      labelledBy="havn-widget-editor-title"
      style={st.overlay}
      onClick={(e) => e.target === e.currentTarget && requestClose()}
      onEscape={requestClose}
    >
      <div style={st.panel} className="havn-widget-editor">
        {/* Header */}
        <div style={st.header}>
          <div style={st.headerLeft}>
            <h3 id="havn-widget-editor-title" style={st.heading}>{isNew ? tr("Add Widget") : tr("Edit Widget")}</h3>
            {!still && <div style={st.modeToggle}>
              <button
                aria-pressed={mode === "visual"}
                style={{ ...st.modeBtn, ...(mode === "visual" ? st.modeBtnActive : {}) }}
                onClick={showBuilder}
              >
                {tr("Visual")}
              </button>
              <button
                aria-pressed={mode === "sql"}
                style={{ ...st.modeBtn, ...(mode === "sql" ? st.modeBtnActive : {}) }}
                onClick={() => {
                  if (mode === "visual") setSqlQuery(getFinalSQL());
                  setMode("sql");
                }}
              >
                SQL
              </button>
            </div>}
          </div>
          <button style={st.closeBtn} onClick={requestClose} aria-label={tr("Close")}>×</button>
        </div>

        <div className="havn-widget-body" style={st.body}>
          {/* Left: Config */}
          <div className="havn-widget-config" style={st.configPane}>
            {linked && !picked && !still && (
              <p role="note" style={st.linkedNote}>
                {tr("This widget shows the saved {source} {name}. Choose a table or write SQL to show something else in its place.", { source: tr(widget.source), name: usualTitle || widget.source_ref })}
                {widget.source === "answer" && <>{" "}<a href={`/simple/a/${encodeURIComponent(widget.source_ref)}`} target="_blank" rel="noreferrer" style={{ color: "var(--havn-accent)" }}>{tr("Open the answer")}</a>.</>}
                {mode === "visual" && <>{" "}<button type="button" style={st.inlineLink} onClick={() => setMode("sql")}>{tr("See its SQL")}</button>.</>}
              </p>
            )}
            {still ? (
              <div style={st.builderScroll}>
                {widgetType === "text" && <DisplayAs widgetType={widgetType} setWidgetType={setWidgetType} />}
                <StillForm type={widgetType} config={widgetConfig} setConfig={setWidgetConfig} title={title} setTitle={setTitle} st={st} />
              </div>
            ) : mode === "visual" ? (
              <VisualBuilder
                byHand={byHand}
                groupedTables={groupedTables}
                hiddenTables={hiddenTables}
                showSystemTables={() => setSystemTables(true)}
                tableSearch={tableSearch}
                setTableSearch={setTableSearch}
                selectedTable={selectedTable}
                setSelectedTable={setSelectedTable}
                onTableChange={(t) => { setSelectedTable(t); setSelectedColumns([]); setAggregations({}); setVFilters([]); setOrderBy([]); setWidgetConfig(({ periodColumn, ...rest }) => rest); }}
                metrics={metrics.length ? metricsFound(metrics, tableSearch) : null}
                metric={selectedTable ? null : metric}
                onMetric={pickMetric}
                onSplit={splitMetric}
                tableColumns={tableColumns}
                tableError={tableError}
                onRetryTable={() => setTableReload((n) => n + 1)}
                selectedColumns={selectedColumns}
                toggleColumn={toggleColumn}
                selectAllColumns={selectAllColumns}
                selectNoColumns={selectNoColumns}
                quickSelectNumeric={quickSelectNumeric}
                aggregations={aggregations}
                setAggregations={setAggregations}
                dateGrouping={dateGrouping}
                setDateGrouping={setDateGrouping}
                vFilters={vFilters}
                setVFilters={setVFilters}
                orderBy={orderBy}
                setOrderBy={setOrderBy}
                rowLimit={rowLimit}
                setRowLimit={setRowLimit}
                sampleData={sampleData}
                applyPreset={applyPreset}
                widgetType={widgetType}
                setWidgetType={setWidgetType}
                chartType={chartType}
                setChartType={pickChartType}
                typeGroups={typeGroups}
                suggestions={suggestions}
                title={title}
                setTitle={setTitle}
                widgetConfig={widgetConfig}
                setWidgetConfig={setWidgetConfig}
                cacheTtl={cacheTtl}
                setCacheTtl={setCacheTtl}
                previewData={linkedData || previewData}
                interactions={interactions}
                calculatedFields={calculatedFields}
                setCalculatedFields={setCalculatedFields}
                columnDisplayNames={columnDisplayNames}
                setColumnDisplayNames={setColumnDisplayNames}
                linked={linked}
                usualTitle={usualTitle}
                showsLink={showsLink}
              />
            ) : (
              <SQLBuilder
                behind={showsLink && !picked ? behind : null}
                usualTitle={usualTitle}
                showsLink={showsLink}
                previewError={previewError}
                sqlQuery={sqlQuery}
                setSqlQuery={setSqlQuery}
                runPreview={() => runPreview()}
                previewing={previewing}
                widgetType={widgetType}
                setWidgetType={setWidgetType}
                chartType={chartType}
                setChartType={pickChartType}
                typeGroups={typeGroups}
                suggestions={suggestions}
                title={title}
                setTitle={setTitle}
                widgetConfig={widgetConfig}
                setWidgetConfig={setWidgetConfig}
                cacheTtl={cacheTtl}
                setCacheTtl={setCacheTtl}
                previewData={linkedData || previewData}
                interactions={interactions}
              />
            )}

            {/* Save bar */}
            <div style={st.saveBar}>
              {saveError && <span role="alert" style={st.saveError}>{saveError}</span>}
              <button style={st.cancelBtn} onClick={requestClose}>{tr("Cancel")}</button>
              <button style={{ ...st.saveBtn, ...(saving || bare ? { opacity: 0.6, cursor: "default" } : {}) }} onClick={handleSave} disabled={saving || bare}>
                {saving ? (isNew ? tr("Adding...") : tr("Saving...")) : (isNew ? tr("Add to dashboard") : tr("Save changes"))}
              </button>
            </div>
          </div>

          {/* Right: Live Preview */}
          <div className="havn-widget-preview" style={st.previewPane}>
            <div className="havn-widget-seen-head" style={st.previewHeader}>
              <span style={st.previewLabel}>{tr("Preview")}</span>
              {!still && mode === "visual" && selectedTable && selectedColumns.length > 0 && (
                <button style={st.previewSqlBtn} aria-expanded={seesSql} onClick={() => setSeesSql(!seesSql)}>
                  {seesSql ? tr("Hide SQL") : tr("View SQL")}
                </button>
              )}
            </div>
            {seesSql && !still && mode === "visual" && selectedTable && selectedColumns.length > 0 && (
              <div style={st.sqlSeen}>
                <pre style={st.sqlText} tabIndex={0} aria-label="SQL">{getFinalSQL()}</pre>
                <button style={st.previewSqlBtn} onClick={writeSql}>{tr("Go on in SQL")}</button>
              </div>
            )}
            <PreviewArea
              previewing={previewing || (!!asked && drafted?.asked !== asked)}
              previewError={previewError || (picked && showsLink && drafted?.asked === asked ? drafted.error : null)}
              previewData={linkedData || previewData}
              widgetType={widgetType}
              chartType={chartType}
              widgetConfig={linkedData ? describedBy({ ...widget, ...link, widget_type: widgetType, chart_type: chartType, config: widgetConfig }, linkedData.tile).config
                : mode === "visual" && selectedTable ? { ...widgetConfig, _visual: { table: selectedTable, columnDisplayNames: namesInResult({ columns: selectedColumns, aggregations, dateGrouping, calculatedFields }, columnDisplayNames), readAs: readAsInResult() } }
                : { ...widgetConfig, _visual: widgetConfig._visual ? { columnDisplayNames: widgetConfig._visual.columnDisplayNames, readAs: widgetConfig._visual.readAs } : null }}
              title={title || usualTitle}
              tile={(linkedData || previewData)?.tile}
              size={sizeOnPage(widget?.position)}
              mode={mode}
              hasTable={!!selectedTable || !!linkedData}
              hasColumns={selectedColumns.length > 0 || !!linkedData}
            />
          </div>
        </div>
      </div>
    </FocusTrap>
  );
}
