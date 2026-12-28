import React, { useState, useEffect, useMemo, useRef, useCallback } from "react";
import Waiting from "./Waiting";
import { api } from "./api";
import { useDashboard } from "./DashboardContext";
import { describedBy, isLinked } from "./widgetSource";
import { amountColumn, categoryColumn, periodColumn, tablesBySchema } from "./widgetPresets";
import { analyzeColumns, detectBestChart, readable } from "./charts/columns";
import { DARK, LIGHT, ownColor, plainColor, surface } from "./charts/style";
import { coloured, uses } from "./charts/settings";
import { CHART_TYPES } from "./charts/types";
import WidgetContent, { isStill } from "./WidgetContent";
import StillForm from "./StillForm";
import FocusTrap from "./FocusTrap";
import LoadError from "./LoadError";
import { clickable } from "./a11y";
import { useTr } from "./widgetEditorCopy";
import HowMany from "./charts/HowMany";
import { useLanguage } from "./simple/language";
import { draftOf, namesShown } from "./widgetNames";

/**
 * Widget Editor — visual query builder + chart configurator.
 *
 * Two modes:
 *   Visual (default) — pick table, check columns, add aggregations/filters/sort
 *   SQL (advanced)   — raw SQL editor for power users
 *
 * Flow: Pick Table → Select Columns → Configure (agg/filter/sort) → Choose Chart → Save
 */

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** The chart type that suits a result, and what else to suggest beside it. */
const suited = (result) =>
  result?.columns?.length > 0 && result.rows?.length > 0 ? detectBestChart(analyzeColumns(result.columns, result.rows), result.rows.length).type : null;
const ALSO = {
  bar: ["hbar", "stacked", "donut"],
  hbar: ["bar", "treemap"],
  line: ["area", "sparkline"],
  kpi: ["gauge", "progress"],
  scatter: ["bubble"],
};

/** What the grey of the rest looks like in a colour field, which takes no variables. */
const REST_GREY = "#7b8088";

const NUMERIC_TYPES = /^(INTEGER|BIGINT|SMALLINT|TINYINT|HUGEINT|FLOAT|DOUBLE|DECIMAL|NUMERIC|REAL)/i;
const TEMPORAL_TYPES = /^(DATE|TIMESTAMP|TIME|INTERVAL)/i;

function isNumeric(type) { return NUMERIC_TYPES.test(type); }
function isTemporal(type) { return TEMPORAL_TYPES.test(type); }
function typeIcon(type) {
  if (isNumeric(type)) return "#";
  if (isTemporal(type)) return "⏱";
  if (/^BOOLEAN/i.test(type)) return "◉";
  return "Aa";
}
function typeColor(type) {
  if (isNumeric(type)) return "var(--havn-accent)";
  if (isTemporal(type)) return "var(--havn-yellow)";
  if (/^BOOLEAN/i.test(type)) return "var(--havn-purple)";
  return "var(--havn-green)";
}

export const AGG_OPTIONS = [
  { value: "", label: "Raw value" },
  { value: "SUM", label: "Sum" },
  { value: "AVG", label: "Average" },
  { value: "COUNT", label: "Count" },
  { value: "MIN", label: "Min" },
  { value: "MAX", label: "Max" },
  { value: "COUNT_DISTINCT", label: "Count distinct" },
];

export const FILTER_OPS = [
  { value: "=", label: "equals" },
  { value: "!=", label: "not equals" },
  { value: ">", label: "greater than" },
  { value: "<", label: "less than" },
  { value: ">=", label: "at least" },
  { value: "<=", label: "at most" },
  { value: "LIKE", label: "contains" },
  { value: "IS NULL", label: "is null" },
  { value: "IS NOT NULL", label: "is not null" },
];

export const DATE_GROUPING_OPTIONS = [
  { value: "", label: "Raw" },
  { value: "day", label: "Day" },
  { value: "week", label: "Week" },
  { value: "month", label: "Month" },
  { value: "quarter", label: "Quarter" },
  { value: "year", label: "Year" },
];

// ---------------------------------------------------------------------------
// SQL Generator — builds SQL from visual config
// ---------------------------------------------------------------------------

// When date grouping is active, numeric columns that have no explicit aggregation are added up.
// This prevents the common mistake of grouping by date but getting one row per original value.
function effectiveAggregations(columns, aggregations, dateGrouping) {
  const out = { ...aggregations };
  if (columns.some(c => dateGrouping?.[c.name])) {
    for (const col of columns) {
      if (!out[col.name] && !dateGrouping?.[col.name] && isNumeric(col.type)) out[col.name] = "SUM";
    }
  }
  return out;
}

/** The name each chosen column has in the rows buildSQL's query gives: `[source column, result column]`. */
export function resultNames({ columns, aggregations, dateGrouping, calculatedFields }) {
  const agg = effectiveAggregations(columns, aggregations, dateGrouping);
  return [
    ...columns.map(col => {
      const dg = dateGrouping?.[col.name];
      if (dg && isTemporal(col.type)) return [col.name, `${col.name}_${dg}`];
      if (agg[col.name] === "COUNT_DISTINCT") return [col.name, `${col.name}_count_distinct`];
      return [col.name, agg[col.name] ? `${col.name}_${agg[col.name].toLowerCase()}` : col.name];
    }),
    ...(calculatedFields || []).filter(cf => cf.name && cf.expression).map(cf => [cf.name, cf.name]),
  ];
}

/** The names typed for the chosen columns, under the names the rows have them by. */
export function namesInResult(config, typed) {
  return Object.fromEntries(resultNames(config).filter(([from]) => typed?.[from]).map(([from, to]) => [to, typed[from]]));
}

export function buildSQL(config) {
  const { table, columns, aggregations, dateGrouping, filters, orderBy, limit, calculatedFields } = config;
  if (!table || columns.length === 0) return "";

  const fqn = `${table.schema}.${table.name}`;
  const hasAgg = columns.some(c => aggregations[c.name]);
  const hasDateGroup = columns.some(c => dateGrouping?.[c.name]);
  const effectiveAgg = effectiveAggregations(columns, aggregations, dateGrouping);

  // SELECT clause
  const selectParts = columns.map(col => {
    const agg = effectiveAgg[col.name];
    const dg = dateGrouping?.[col.name];

    // Date grouping: wrap in DATE_TRUNC
    if (dg && isTemporal(col.type)) {
      const truncExpr = `DATE_TRUNC('${dg}', ${col.name})`;
      const alias = `${col.name}_${dg}`;
      return `${truncExpr} AS ${alias}`;
    }
    if (agg === "COUNT_DISTINCT") return `COUNT(DISTINCT ${col.name}) AS ${col.name}_count_distinct`;
    if (agg) return `${agg}(${col.name}) AS ${col.name}_${agg.toLowerCase()}`;
    return col.name;
  });

  // Calculated fields: add to SELECT
  const calcFields = (calculatedFields || []).filter(cf => cf.name && cf.expression);
  for (const cf of calcFields) {
    selectParts.push(`${cf.expression} AS ${cf.name}`);
  }

  // GROUP BY — all non-aggregated columns (using expressions, not aliases)
  // Calculated fields that use aggregation functions are excluded from GROUP BY
  const AGG_RE = /\b(SUM|AVG|COUNT|MIN|MAX|TOTAL|GROUP_CONCAT)\s*\(/i;
  const groupExprs = (hasAgg || hasDateGroup)
    ? [
        ...columns.filter(c => !effectiveAgg[c.name]).map(col => {
          const dg = dateGrouping?.[col.name];
          if (dg && isTemporal(col.type)) return `DATE_TRUNC('${dg}', ${col.name})`;
          return col.name;
        }),
        ...calcFields.filter(cf => !AGG_RE.test(cf.expression)).map(cf => cf.expression),
      ]
    : [];

  // WHERE
  const whereParts = filters
    .filter(f => f.column && f.op)
    .map(f => {
      if (f.op === "IS NULL") return `${f.column} IS NULL`;
      if (f.op === "IS NOT NULL") return `${f.column} IS NOT NULL`;
      if (f.op === "LIKE") return `${f.column} ILIKE '%${(f.value || "").replace(/'/g, "''")}%'`;
      return `${f.column} ${f.op} '${(f.value || "").replace(/'/g, "''")}'`;
    });

  // ORDER BY — use expressions for date-truncated columns
  const orderParts = orderBy
    .filter(o => o.column && o.dir)
    .map(o => {
      // Find the column to check if it has date grouping
      const col = columns.find(c => c.name === o.column);
      const dg = col && dateGrouping?.[col.name];
      if (dg && col && isTemporal(col.type)) {
        return `DATE_TRUNC('${dg}', ${o.column}) ${o.dir}`;
      }
      // A column that is added up is sorted by its sum: the rows it is the sum of are gone.
      const agg = col && effectiveAgg[col.name];
      if (agg === "COUNT_DISTINCT") return `COUNT(DISTINCT ${o.column}) ${o.dir}`;
      if (agg) return `${agg}(${o.column}) ${o.dir}`;
      return `${o.column} ${o.dir}`;
    });

  // Auto-add ORDER BY for date-grouped columns when no explicit order is set
  if (orderParts.length === 0 && hasDateGroup) {
    for (const col of columns) {
      const dg = dateGrouping?.[col.name];
      if (dg && isTemporal(col.type)) {
        orderParts.push(`DATE_TRUNC('${dg}', ${col.name}) ASC`);
        break;
      }
    }
  }

  let sql = `SELECT\n    ${selectParts.join(",\n    ")}\nFROM ${fqn}`;
  if (whereParts.length) sql += `\nWHERE ${whereParts.join("\n  AND ")}`;
  if (groupExprs.length) sql += `\nGROUP BY ${groupExprs.join(", ")}`;
  if (orderParts.length) sql += `\nORDER BY ${orderParts.join(", ")}`;
  if (limit) sql += `\nLIMIT ${limit}`;

  return sql;
}

// ---------------------------------------------------------------------------
// Main Component
// ---------------------------------------------------------------------------

export default function WidgetEditor({ widget, onClose, onSave, showConfirm }) {
  const { dashboard, updateWidget, addWidget, refreshWidget, widgetData, globalFilters, parameters, period } = useDashboard();
  const isNew = !widget?.id;
  const linked = isLinked(widget);
  const tr = useTr();

  // Restore visual state from config if available
  const savedVisual = widget?.config?._visual || null;
  const hasVisualState = !!savedVisual;

  // Mode: "visual" or "sql"
  const [mode, setMode] = useState(
    hasVisualState || widget?._fromVisual || !widget?.sql_query ? "visual" : "sql"
  );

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
  const chartPickedRef = useRef(false);
  const pickChartType = (t) => {
    chartPickedRef.current = true;
    // A chart with a colour per name becomes a line per name, and not one for all of them.
    if (["line", "area"].includes(t) && !["line", "area"].includes(chartType) && widgetData?.[widget?.id]?.tile?.counts?.split) setWidgetConfig((c) => ({ ...c, split: true }));
    setChartType(t);
  };
  function draftKey() {
    return JSON.stringify([
      mode, widgetType, title, widgetConfig, cacheTtl, sqlQuery, selectedTable, selectedColumns,
      aggregations, dateGrouping, vFilters, orderBy, rowLimit, calculatedFields, columnDisplayNames,
    ]);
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
      const sql = buildSQL({
        table: selectedTable,
        columns: selectedColumns,
        aggregations,
        dateGrouping,
        filters: vFilters,
        orderBy,
        limit: rowLimit,
        calculatedFields,
      });
      if (sql) runPreview(sql);
    }, 600);
    return () => { if (previewTimerRef.current) clearTimeout(previewTimerRef.current); };
  }, [selectedTable, selectedColumns, aggregations, dateGrouping, vFilters, orderBy, rowLimit, calculatedFields, mode]);

  const lastPreview = useRef(0);
  async function runPreview(sql = getFinalSQL()) {
    if (!sql.trim()) return;
    const mine = ++lastPreview.current;
    setPreviewing(true);
    setPreviewError(null);
    try {
      const result = await api.runQuery(sql);
      // A slow answer to an earlier question must not replace the newest one.
      if (mine !== lastPreview.current) return;
      setPreviewData(result);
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
    if (mode === "sql") return sqlQuery;
    return buildSQL({
      table: selectedTable,
      columns: selectedColumns,
      aggregations,
      dateGrouping,
      filters: vFilters,
      orderBy,
      limit: rowLimit,
      calculatedFields,
    });
  }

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
  const bare = isNew && !linked && (still ? widgetType === "image" && !widgetConfig.image_url : !getFinalSQL()?.trim());

  async function handleSave() {
    // One save at a time: a double click on "Add to dashboard" added two.
    if (saving) return;
    autoTitle();
    const finalSQL = still ? "" : getFinalSQL();
    // Save visual builder state in config so it can be restored on edit
    // Without a table or SQL of its own, a linked widget keeps showing what it names.
    const keepsLink = linked && !finalSQL?.trim() && !still;
    const configWithVisual = {
      ...widgetConfig,
      ...(mode === "visual" && selectedTable && !still ? {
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
        }
      } : {}),
    };
    const data = {
      widget_type: widgetType,
      chart_type: widgetType === "chart" ? chartType : null,
      title: title || (keepsLink ? "" : suggestedTitle()),
      ...(keepsLink ? {} : { sql_query: finalSQL, ...(linked ? { source: "sql" } : {}) }),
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
        if (willHaveNumeric && (chartType === "bar" || chartType === "hbar")) {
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
  const shown = linked && !selectedTable && !sqlQuery.trim() ? widgetData?.[widget.id] : null;
  const draft = shown && draftOf({ widget, widgetType, chartType, config: widgetConfig });
  const asked = draft && JSON.stringify(draft);
  const [drafted, setDrafted] = useState(null);
  const draftTimer = useRef(null);
  useEffect(() => {
    if (!asked) return undefined;
    let gone = false;
    draftTimer.current = setTimeout(() => {
      api.queryWidget(dashboard.id, widget.id, globalFilters, parameters, period, JSON.parse(asked))
        .then((data) => { if (!gone) setDrafted({ asked, data }); })
        .catch(() => { if (!gone) setDrafted({ asked, data: null }); });
    }, 250);
    return () => { gone = true; clearTimeout(draftTimer.current); };
  }, [asked]); // eslint-disable-line react-hooks/exhaustive-deps
  const now = asked && drafted?.data?.columns?.length ? drafted.data : shown;
  const linkedData = now?.columns?.length ? now : null;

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
                onClick={() => setMode("visual")}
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
            {linked && !still && (
              <p role="note" style={st.linkedNote}>
                {tr("This widget shows the saved {source} {name}. Choose a table or write SQL to show something else in its place.", { source: tr(widget.source), name: widget.source_ref })}
              </p>
            )}
            {still ? (
              <div style={st.builderScroll}>
                {widgetType === "text" && <DisplayAs widgetType={widgetType} setWidgetType={setWidgetType} />}
                <StillForm type={widgetType} config={widgetConfig} setConfig={setWidgetConfig} title={title} setTitle={setTitle} st={st} />
              </div>
            ) : mode === "visual" ? (
              <VisualBuilder
                groupedTables={groupedTables}
                hiddenTables={hiddenTables}
                showSystemTables={() => setSystemTables(true)}
                tableSearch={tableSearch}
                setTableSearch={setTableSearch}
                selectedTable={selectedTable}
                setSelectedTable={setSelectedTable}
                onTableChange={(t) => { setSelectedTable(t); setSelectedColumns([]); setAggregations({}); setVFilters([]); setOrderBy([]); setWidgetConfig(({ periodColumn, ...rest }) => rest); }}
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
                calculatedFields={calculatedFields}
                setCalculatedFields={setCalculatedFields}
                columnDisplayNames={columnDisplayNames}
                setColumnDisplayNames={setColumnDisplayNames}
                linked={linked}
              />
            ) : (
              <SQLBuilder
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
            <div style={st.previewHeader}>
              <span style={st.previewLabel}>{tr("Preview")}</span>
              {!still && mode === "visual" && selectedTable && selectedColumns.length > 0 && (
                <button style={st.previewSqlBtn} onClick={() => { setSqlQuery(getFinalSQL()); setMode("sql"); }}>
                  {tr("View SQL")}
                </button>
              )}
            </div>
            <PreviewArea
              previewing={previewing || (!!asked && drafted?.asked !== asked)}
              previewError={previewError}
              previewData={linkedData || previewData}
              widgetType={widgetType}
              chartType={chartType}
              widgetConfig={linkedData ? describedBy({ ...widget, config: widgetConfig }, linkedData.tile).config
                : mode === "visual" && selectedTable ? { ...widgetConfig, _visual: { table: selectedTable, columnDisplayNames: namesInResult({ columns: selectedColumns, aggregations, dateGrouping, calculatedFields }, columnDisplayNames) } }
                : { ...widgetConfig, _visual: null }}
              title={title}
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

// ---------------------------------------------------------------------------
// Visual Builder — fluid scrollable form (no accordion steps)
// ---------------------------------------------------------------------------

function VisualBuilder({
  groupedTables, hiddenTables, showSystemTables, tableSearch, setTableSearch,
  selectedTable, setSelectedTable, onTableChange, tableColumns, tableError, onRetryTable, selectedColumns,
  toggleColumn, selectAllColumns, selectNoColumns, quickSelectNumeric,
  aggregations, setAggregations, dateGrouping, setDateGrouping,
  vFilters, setVFilters,
  orderBy, setOrderBy, rowLimit, setRowLimit, sampleData,
  applyPreset, widgetType, setWidgetType, chartType, setChartType,
  typeGroups, suggestions, title, setTitle, widgetConfig, setWidgetConfig,
  cacheTtl, setCacheTtl, previewData,
  calculatedFields, setCalculatedFields,
  columnDisplayNames, setColumnDisplayNames,
  linked,
}) {
  const tr = useTr();
  return (
    <div style={st.builderScroll}>
      {/* ---- Table picker ---- */}
      <div style={st.formSection}>
        <div style={st.formLabel}>{tr("Table")}</div>
        <input
          style={st.searchInput}
          placeholder={tr("Search tables...")}
          value={tableSearch}
          onChange={(e) => setTableSearch(e.target.value)}
        />
        <div style={st.tableList}>
          {Object.entries(groupedTables).map(([schema, tables]) => (
            <div key={schema}>
              <div style={st.schemaLabel}>{schema}</div>
              {tables.map(t => (
                <button
                  aria-pressed={selectedTable?.name === t.name && selectedTable?.schema === t.schema}
                  key={`${t.schema}.${t.name}`}
                  style={{
                    ...st.tableItem,
                    ...(selectedTable?.name === t.name && selectedTable?.schema === t.schema ? st.tableItemActive : {}),
                  }}
                  onClick={() => (onTableChange || setSelectedTable)(t)}
                >
                  <span style={st.tableIcon}>{t.type === "view" ? "◇" : "▦"}</span>
                  {t.name}
                </button>
              ))}
            </div>
          ))}
          {Object.keys(groupedTables).length === 0 && (
            <div style={st.emptyMsg}>{tr("No tables found")}</div>
          )}
          {hiddenTables > 0 && (
            <button style={st.systemTables} onClick={showSystemTables}>
              {tr("Show havn's own {count} tables", { count: hiddenTables })}
            </button>
          )}
        </div>
      </div>

      {/* ---- Columns (merged selection + configuration) ---- */}
      {selectedTable && (
        <div style={st.formSection}>
          <div style={st.formLabel}>{tr("Columns")}</div>
          {tableError && <LoadError what={`${selectedTable.schema}.${selectedTable.name}`} error={tableError} onRetry={onRetryTable} style={{ marginBottom: 8 }} />}

          {/* Quick presets */}
          {tableColumns.length > 0 && (
            <div style={st.presets}>
              <span style={st.presetsLabel}>{tr("Quick start:")}</span>
              {tableColumns.some(c => !isNumeric(c.type) && !isTemporal(c.type)) && tableColumns.some(c => isNumeric(c.type)) && (
                <button style={st.presetBtn} onClick={() => applyPreset("sum_by")}>{tr("Sum by category")}</button>
              )}
              {tableColumns.some(c => isTemporal(c.type)) && tableColumns.some(c => isNumeric(c.type)) && (
                <button style={st.presetBtn} onClick={() => applyPreset("trend")}>{tr("Trend over time")}</button>
              )}
              {tableColumns.some(c => isNumeric(c.type)) && (
                <button style={st.presetBtn} onClick={() => applyPreset("top_10")}>{tr("Top 10")}</button>
              )}
              <button style={st.presetBtn} onClick={() => applyPreset("count_all")}>{tr("Count by group")}</button>
            </div>
          )}

          {/* Bulk actions */}
          <div style={st.bulkActions}>
            <button style={st.bulkBtn} onClick={selectAllColumns}>{tr("All")}</button>
            <button style={st.bulkBtn} onClick={selectNoColumns}>{tr("None")}</button>
            {tableColumns.some(c => isNumeric(c.type)) && (
              <button style={st.bulkBtn} onClick={quickSelectNumeric}>{tr("+ Numeric")}</button>
            )}
          </div>

          {/* Merged column list: checkbox + icon + name + inline dropdown */}
          <div style={st.columnList}>
            {tableColumns.map(col => {
              const checked = selectedColumns.some(c => c.name === col.name);
              const showAggDropdown = checked && isNumeric(col.type);
              const showDateDropdown = checked && isTemporal(col.type);
              const showTextAggDropdown = checked && !isNumeric(col.type) && !isTemporal(col.type);
              return (
                <div key={col.name} style={{ ...st.columnRow, ...(checked ? st.columnRowChecked : {}) }}>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleColumn(col)}
                    style={st.checkbox}
                  />
                  <span style={{ ...st.colTypeIcon, color: typeColor(col.type) }}>{typeIcon(col.type)}</span>
                  <span style={st.colName} title={col.name}>{col.name}</span>
                  {showDateDropdown && (
                    <select
                      style={st.inlineSelect}
                      value={dateGrouping[col.name] || ""}
                      onChange={(e) => setDateGrouping(prev => ({ ...prev, [col.name]: e.target.value }))}
                      onClick={(e) => e.stopPropagation()}
                    >
                      {DATE_GROUPING_OPTIONS.map(opt => (
                        <option key={opt.value} value={opt.value}>{tr(opt.label)}</option>
                      ))}
                    </select>
                  )}
                  {showAggDropdown && (
                    <select
                      style={st.inlineSelect}
                      value={aggregations[col.name] || ""}
                      onChange={(e) => setAggregations(prev => ({ ...prev, [col.name]: e.target.value }))}
                      onClick={(e) => e.stopPropagation()}
                    >
                      {AGG_OPTIONS.map(opt => (
                        <option key={opt.value} value={opt.value}>{tr(opt.label)}</option>
                      ))}
                    </select>
                  )}
                  {showTextAggDropdown && (
                    <select
                      style={st.inlineSelect}
                      value={aggregations[col.name] || ""}
                      onChange={(e) => setAggregations(prev => ({ ...prev, [col.name]: e.target.value }))}
                      onClick={(e) => e.stopPropagation()}
                    >
                      {AGG_OPTIONS
                        .filter(opt => opt.value === "" || opt.value === "COUNT" || opt.value === "COUNT_DISTINCT" || opt.value === "MIN" || opt.value === "MAX")
                        .map(opt => (
                          <option key={opt.value} value={opt.value}>{tr(opt.label)}</option>
                        ))}
                    </select>
                  )}
                  {checked && (
                    <input
                      style={{ ...st.inlineSelect, minWidth: 70, fontSize: 11, padding: "2px 4px" }}
                      value={columnDisplayNames[col.name] || ""}
                      onChange={(e) => setColumnDisplayNames(prev => {
                        const next = { ...prev };
                        if (e.target.value) next[col.name] = e.target.value;
                        else delete next[col.name];
                        return next;
                      })}
                      placeholder={tr("Display name...")}
                      onClick={(e) => e.stopPropagation()}
                      title={tr("Rename column as it appears in charts")}
                    />
                  )}
                  {checked && (
                    <select
                      style={{ ...st.inlineSelect, minWidth: 72, fontSize: 10 }}
                      value={(widgetConfig.dataTypeOverrides || {})[col.name] || "auto"}
                      onChange={(e) => {
                        const overrides = { ...(widgetConfig.dataTypeOverrides || {}) };
                        if (e.target.value === "auto") delete overrides[col.name];
                        else overrides[col.name] = e.target.value;
                        setWidgetConfig({ ...widgetConfig, dataTypeOverrides: overrides });
                      }}
                      onClick={(e) => e.stopPropagation()}
                      title={tr("Override data type for chart rendering")}
                    >
                      <option value="auto">{tr("Auto")}</option>
                      <option value="numeric">{tr("Numeric")}</option>
                      <option value="category">{tr("Category")}</option>
                      <option value="temporal">{tr("Temporal")}</option>
                    </select>
                  )}
                  {!checked && <span style={st.colType}>{col.type}</span>}
                </div>
              );
            })}
          </div>

          {/* Group-by summary */}
          {(selectedColumns.some(c => aggregations[c.name]) || selectedColumns.some(c => dateGrouping[c.name])) && (
            <div style={st.aggNote}>
              {tr("Group by: {columns}", { columns: selectedColumns.filter(c => !aggregations[c.name]).map(c => {
                const dg = dateGrouping[c.name];
                if (dg) return `${c.name} (${tr(dg)})`;
                return c.name;
              }).join(", ") || tr("(none)") })}
            </div>
          )}

          {/* Column encoding (X, Y, Color, Size) */}
          {selectedColumns.length > 0 && (
            <div style={{ marginTop: 10 }}>
              <div style={{ ...st.formLabel, fontSize: 11, marginBottom: 4 }}>{tr("Column Encoding")}</div>
              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                {["x", "y", "color", "size"].map(role => (
                  <div key={role} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <span style={{ fontSize: 11, fontWeight: 600, color: "var(--havn-text-secondary)", width: 40, textTransform: "capitalize" }}>{role === "x" ? tr("X-axis") : role === "y" ? tr("Y-axis") : tr(role.charAt(0).toUpperCase() + role.slice(1))}</span>
                    <select
                      style={{ ...st.inlineSelect, flex: 1, fontSize: 11 }}
                      value={(widgetConfig.columnEncoding || {})[role] || ""}
                      onChange={(e) => {
                        const enc = { ...(widgetConfig.columnEncoding || {}) };
                        if (e.target.value) enc[role] = e.target.value;
                        else delete enc[role];
                        setWidgetConfig({ ...widgetConfig, columnEncoding: enc });
                      }}
                    >
                      <option value="">{tr("Auto")}</option>
                      {selectedColumns.map(c => (
                        <option key={c.name} value={c.name}>{c.name}</option>
                      ))}
                    </select>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* ---- Calculated Fields ---- */}
      {selectedTable && (
        <div style={st.formSection}>
          <div style={{ ...st.formLabel, display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            {tr("Calculated Fields")}
            <button style={st.addSmallBtn} onClick={() => setCalculatedFields(prev => [...prev, { name: "", expression: "" }])}>
              {tr("+ Add")}
            </button>
          </div>
          {calculatedFields.length === 0 && (
            <div style={st.dimHint}>{tr("No calculated fields")}</div>
          )}
          {calculatedFields.map((cf, ci) => (
            <div key={ci} style={{ ...st.filterRow, flexWrap: "wrap" }}>
              <input
                style={{ ...st.filterValueInput, flex: "0 0 120px" }}
                value={cf.name}
                placeholder={tr("Field name")}
                onChange={(e) => setCalculatedFields(prev => prev.map((x, i) => i === ci ? { ...x, name: e.target.value } : x))}
              />
              <input
                style={{ ...st.filterValueInput, flex: 1 }}
                value={cf.expression}
                placeholder="price * quantity"
                onChange={(e) => setCalculatedFields(prev => prev.map((x, i) => i === ci ? { ...x, expression: e.target.value } : x))}
              />
              <button style={st.removeBtn} aria-label={tr("Remove calculated field")} title={tr("Remove calculated field")} onClick={() => setCalculatedFields(prev => prev.filter((_, i) => i !== ci))}>×</button>
            </div>
          ))}
        </div>
      )}

      {/* ---- Filters ---- */}
      {selectedTable && (
        <div style={st.formSection}>
          <div style={{ ...st.formLabel, display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            {tr("Filters")}
            <button style={st.addSmallBtn} onClick={() => setVFilters(prev => [...prev, { column: "", op: "=", value: "" }])}>
              {tr("+ Add")}
            </button>
          </div>
          {vFilters.length === 0 && (
            <div style={st.dimHint}>{tr("No filters applied")}</div>
          )}
          {vFilters.map((f, fi) => (
            <div key={fi} style={st.filterRow}>
              <select
                style={st.filterSelect}
                value={f.column}
                onChange={(e) => setVFilters(prev => prev.map((x, i) => i === fi ? { ...x, column: e.target.value } : x))}
              >
                <option value="">{tr("Column...")}</option>
                {tableColumns.map(c => <option key={c.name} value={c.name}>{c.name}</option>)}
              </select>
              <select
                style={st.filterOpSelect}
                value={f.op}
                onChange={(e) => setVFilters(prev => prev.map((x, i) => i === fi ? { ...x, op: e.target.value } : x))}
              >
                {FILTER_OPS.map(op => <option key={op.value} value={op.value}>{tr(op.label)}</option>)}
              </select>
              {f.op !== "IS NULL" && f.op !== "IS NOT NULL" && (
                <input
                  style={st.filterValueInput}
                  value={f.value || ""}
                  placeholder={tr("value")}
                  onChange={(e) => setVFilters(prev => prev.map((x, i) => i === fi ? { ...x, value: e.target.value } : x))}
                />
              )}
              <button style={st.removeBtn} aria-label={tr("Remove filter")} title={tr("Remove filter")} onClick={() => setVFilters(prev => prev.filter((_, i) => i !== fi))}>×</button>
            </div>
          ))}
        </div>
      )}

      {/* ---- Sort + Limit ---- */}
      {selectedTable && (
        <div style={st.formSection}>
          <div style={{ ...st.formLabel, display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            {tr("Sort")}
            <button style={st.addSmallBtn} onClick={() => setOrderBy(prev => [...prev, { column: "", dir: "ASC" }])}>
              {tr("+ Add")}
            </button>
          </div>
          {orderBy.map((o, oi) => (
            <div key={oi} style={st.filterRow}>
              <select
                style={st.filterSelect}
                value={o.column}
                onChange={(e) => setOrderBy(prev => prev.map((x, i) => i === oi ? { ...x, column: e.target.value } : x))}
              >
                <option value="">{tr("Column...")}</option>
                {selectedColumns.map(c => <option key={c.name} value={c.name}>{c.name}</option>)}
              </select>
              <select
                style={st.filterOpSelect}
                value={o.dir}
                onChange={(e) => setOrderBy(prev => prev.map((x, i) => i === oi ? { ...x, dir: e.target.value } : x))}
              >
                <option value="ASC">{tr("Ascending")}</option>
                <option value="DESC">{tr("Descending")}</option>
              </select>
              <button style={st.removeBtn} aria-label={tr("Remove sort")} title={tr("Remove sort")} onClick={() => setOrderBy(prev => prev.filter((_, i) => i !== oi))}>×</button>
            </div>
          ))}

          <div style={{ ...st.formLabel, marginTop: 10 }}>{tr("Limit")}</div>
          <div style={st.limitRow}>
            {[10, 25, 50, 100, 500, 1000].map(n => (
              <button
                aria-pressed={rowLimit === n}
                key={n}
                style={{ ...st.limitBtn, ...(rowLimit === n ? st.limitBtnActive : {}) }}
                onClick={() => setRowLimit(n)}
              >
                {n}
              </button>
            ))}
            <button
              aria-pressed={rowLimit === 0}
              style={{ ...st.limitBtn, ...(rowLimit === 0 ? st.limitBtnActive : {}) }}
              onClick={() => setRowLimit(0)}
            >
              {tr("All")}
            </button>
          </div>
        </div>
      )}

      {selectedTable && tableColumns.some(c => /^(DATE|TIMESTAMP)/i.test(c.type)) && (
        <div style={st.formSection}>
          <PeriodColumn
            widgetConfig={widgetConfig}
            setWidgetConfig={setWidgetConfig}
            columns={tableColumns.filter(c => /^(DATE|TIMESTAMP)/i.test(c.type)).map(c => c.name)}
          />
        </div>
      )}

      {/* ---- Visualization (chart type + config) ----
          A saved answer or metric has its numbers without a table: its title and chart can be changed as it is. */}
      {(selectedTable || linked) && (
        <ChartAndTypeConfig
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
      )}
    </div>
  );
}

/**
 * Which date column the dashboard's period is read against. `columns` are the
 * dates of the chosen table; with SQL of one's own the name is typed, and has
 * to be a column of the outermost FROM.
 */
function PeriodColumn({ widgetConfig, setWidgetConfig, columns }) {
  const tr = useTr();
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
        {value
          ? tr("Reads the rows dated in the period chosen for the dashboard, here and in the simple view.")
          : tr("Shows the same rows whatever period the dashboard is read in.")}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// SQL Builder (advanced mode)
// ---------------------------------------------------------------------------

function SQLBuilder({
  sqlQuery, setSqlQuery, runPreview, previewing,
  widgetType, setWidgetType, chartType, setChartType,
  typeGroups, suggestions, title, setTitle,
  widgetConfig, setWidgetConfig, cacheTtl, setCacheTtl,
  previewData,
}) {
  const tr = useTr();
  return (
    <div style={st.builderScroll}>
      <div style={st.section}>
        <div style={st.sectionTitle2}>{tr("SQL Query")}</div>
        <textarea
          style={st.textarea}
          value={sqlQuery}
          onChange={(e) => setSqlQuery(e.target.value)}
          placeholder={"SELECT category, SUM(revenue) AS total\nFROM gold.orders\nGROUP BY category\nORDER BY total DESC\nLIMIT 20"}
          rows={8}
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
        <PeriodColumn widgetConfig={widgetConfig} setWidgetConfig={setWidgetConfig} />
      </div>

      <ChartAndTypeConfig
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

// ---------------------------------------------------------------------------
// Chart Style Panel (collapsible sections)
// ---------------------------------------------------------------------------

/** What the numbers on a chart are written as when nobody has chosen. */
const usualLabel = (chartType) => (chartType === "pie" || chartType === "donut" ? "both" : "value");

function ChartStylePanel({ chartType, widgetConfig, setWidgetConfig, previewData }) {
  const tr = useTr();
  // Only what changes something on a chart of this type.
  const has = (...some) => some.some((setting) => uses(chartType, setting));
  const [openSections, setOpenSections] = useState({});
  const toggle = (key) => setOpenSections(prev => ({ ...prev, [key]: !prev[key] }));
  const upd = (patch) => setWidgetConfig({ ...widgetConfig, ...patch });

  const sectionHeader = (key, english) => {
    const label = tr(english);
    return (
      <div
        onClick={() => toggle(key)}
        {...clickable(() => toggle(key), label)}
        aria-expanded={!!openSections[key]}
        style={{ ...st.foldHead, ...(openSections[key] ? { borderBottom: "none" } : {}) }}
      >
        <span>{label}</span>
        <span style={{ fontSize: 10, opacity: 0.6 }}>{openSections[key] ? "\u25B2" : "\u25BC"}</span>
      </div>
    );
  };

  const refLines = widgetConfig.referenceLines || [];
  const numbers = has("columns") && previewData?.columns ? coloured(chartType, previewData.columns, previewData.rows || []) : [];

  return (
    <div>
      {/* Background */}
      {sectionHeader("background", "Background")}
      {openSections.background && (
        <div style={{ ...st.foldBody, flexDirection: "row", alignItems: "center" }}>
          <label style={{ fontSize: 12, color: "var(--havn-text)" }}>{tr("Background")}</label>
          <input
            type="color"
            value={widgetConfig.bgColor || "#1e1e2e"}
            style={st.swatch}
            onChange={(e) => upd({ bgColor: e.target.value })}
          />
          {widgetConfig.bgColor && (
            <button
              style={st.addSmallBtn}
              onClick={() => upd({ bgColor: null })}
            >
              {tr("Reset")}
            </button>
          )}
        </div>
      )}

      {/* Palette */}
      {has("palette") && sectionHeader("palette", "Palette")}
      {has("palette") && openSections.palette && (
        <div style={st.foldBody}>
          <select
            style={st.select}
            value={Array.isArray(widgetConfig.palette) ? "own" : widgetConfig.palette || "default"}
            onChange={(e) => upd({ palette: e.target.value })}
          >
            {Array.isArray(widgetConfig.palette) && <option value="own">{tr("Own colors")}</option>}
            <option value="default">{tr("Default")}</option>
            <option value="colorblind">{tr("Colorblind")}</option>
            <option value="categorical">{tr("Categorical")}</option>
            <option value="sequential">{tr("Sequential")}</option>
            <option value="diverging">{tr("Diverging")}</option>
          </select>
        </div>
      )}

      {/* Series Colors */}
      {previewData?.columns?.length > 0 && (() => {
        const names = previewData.tile?.labels || {};
        const yCols = coloured(chartType, previewData.columns, previewData.rows || [], widgetConfig.columnEncoding).filter((n) => n !== previewData.tile?.rest);
        const palette = document.documentElement.style.colorScheme === "light" ? LIGHT : DARK;
        if (yCols.length === 0) return null;
        return (
          <>
            {sectionHeader("seriesColors", "Series Colors")}
            {openSections.seriesColors && (
              <div style={{ ...st.foldBody, maxHeight: 340, overflowY: "auto" }}>
                {yCols.map((col, i) => (
                  <div key={col} style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span style={{ fontSize: 12, color: "var(--havn-text)", flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={names[col] || col}>{names[col] || col}</span>
                    <input
                      type="color"
                      aria-label={names[col] || col}
                      value={plainColor(ownColor(widgetConfig, col)) || palette[i % palette.length]}
                      style={st.swatch}
                      onChange={(e) => {
                        const updated = { ...(widgetConfig.seriesColors || {}), [col]: e.target.value };
                        upd({ seriesColors: updated });
                      }}
                    />
                  </div>
                ))}
                {Object.keys(widgetConfig.seriesColors || {}).length > 0 && (
                  <button
                    style={st.addSmallBtn}
                    onClick={() => upd({ seriesColors: null })}
                  >
                    {tr("Reset to palette")}
                  </button>
                )}
              </div>
            )}
          </>
        );
      })()}

      {/* Axis configuration */}
      {has("limits", "hideX", "hideY", "grid") && sectionHeader("axis", "Axis Configuration")}
      {has("limits", "hideX", "hideY", "grid") && openSections.axis && (
        <div style={st.foldBody}>
          {has("limits") && <div style={{ display: "flex", gap: 8 }}>
            <div style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{tr("Y-axis min")}</label>
              <input
                type="number"
                style={st.input}
                value={widgetConfig.yMin ?? ""}
                onChange={(e) => upd({ yMin: e.target.value === "" ? undefined : Number(e.target.value) })}
                placeholder={tr("Auto")}
              />
            </div>
            <div style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{tr("Y-axis max")}</label>
              <input
                type="number"
                style={st.input}
                value={widgetConfig.yMax ?? ""}
                onChange={(e) => upd({ yMax: e.target.value === "" ? undefined : Number(e.target.value) })}
                placeholder={tr("Auto")}
              />
            </div>
          </div>}
          {has("hideX", "hideY") && <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
            <label style={st.check}>
              <input type="checkbox" checked={!!widgetConfig.hideXLabels} onChange={(e) => upd({ hideXLabels: e.target.checked })} style={{ accentColor: "var(--havn-accent)" }} />
              {tr("Hide X labels")}
            </label>
            <label style={st.check}>
              <input type="checkbox" checked={!!widgetConfig.hideYLabels} onChange={(e) => upd({ hideYLabels: e.target.checked })} style={{ accentColor: "var(--havn-accent)" }} />
              {tr("Hide Y labels")}
            </label>
          </div>}
          <label style={st.check}>
            <input type="checkbox" checked={widgetConfig.showGridlines !== false} onChange={(e) => upd({ showGridlines: e.target.checked })} style={{ accentColor: "var(--havn-accent)" }} />
            {tr("Show gridlines")}
          </label>
          {widgetConfig.showGridlines !== false && (
            <div>
              <label style={st.fieldLabel}>{tr("Gridline style")}</label>
              <div style={st.choices}>
                {["solid", "dashed", "dotted"].map(v => (
                  <label key={v} style={st.check}>
                    <input
                      type="radio"
                      name="gridlineStyle"
                      checked={(widgetConfig.gridlineStyle || "solid") === v}
                      onChange={() => upd({ gridlineStyle: v })}
                      style={{ accentColor: "var(--havn-accent)" }}
                    />
                    {tr(v.charAt(0).toUpperCase() + v.slice(1))}
                  </label>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* What one number is measured against */}
      {has("low", "high", "target") && sectionHeader("range", "Lowest, highest and target")}
      {has("low", "high", "target") && openSections.range && (
        <div style={{ ...st.foldBody, flexDirection: "row" }}>
          {[["low", "min", tr("Lowest")], ["high", "max", tr("Highest")], ["target", "target", tr("Target")]].filter(([setting]) => has(setting)).map(([setting, key, label]) => (
            <div key={key} style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{label}</label>
              <input
                type="number"
                aria-label={label}
                style={st.input}
                value={widgetConfig[key] ?? (setting === "target" && !has("high") ? widgetConfig.max : null) ?? ""}
                onChange={(e) => upd({ [key]: e.target.value === "" ? undefined : Number(e.target.value), ...(setting === "target" && !has("high") ? { max: undefined } : {}) })}
                placeholder={tr("Auto")}
              />
            </div>
          ))}
        </div>
      )}

      {/* Which numbers of a combo are columns */}
      {has("columns") && numbers.length > 1 && sectionHeader("bars", "Drawn as columns")}
      {has("columns") && numbers.length > 1 && openSections.bars && (
        <div style={st.foldBody}>
          {numbers.map((name) => {
            const chosen = widgetConfig.comboBarColumns?.length ? widgetConfig.comboBarColumns : [numbers[0]];
            const on = chosen.includes(name);
            const next = on ? chosen.filter((c) => c !== name) : [...chosen, name];
            return (
              <label key={name} style={st.check}>
                {/* A combo has at least one of each. */}
                <input type="checkbox" checked={on} disabled={!next.length || next.length === numbers.length} onChange={() => upd({ comboBarColumns: next })} style={{ accentColor: "var(--havn-accent)" }} />
                {previewData.tile?.labels?.[name] || name}
              </label>
            );
          })}
        </div>
      )}

      {/* Legend */}
      {has("legend") && sectionHeader("legend", "Legend")}
      {has("legend") && openSections.legend && (
        <div style={st.foldBody}>
          <label style={st.check}>
            <input type="checkbox" checked={widgetConfig.showLegend !== false} onChange={(e) => upd({ showLegend: e.target.checked ? undefined : false })} style={{ accentColor: "var(--havn-accent)" }} />
            {tr("Show what each color is")}
          </label>
        </div>
      )}

      {/* Text size */}
      {sectionHeader("textSize", "Text size")}
      {openSections.textSize && (
        <div style={st.foldBody}>
          <select
            aria-label={tr("Text size")}
            style={st.select}
            value={["small", "large"].includes(widgetConfig.textSize) ? widgetConfig.textSize : "normal"}
            onChange={(e) => upd({ textSize: e.target.value === "normal" ? undefined : e.target.value })}
          >
            <option value="small">{tr("Small")}</option>
            <option value="normal">{tr("Normal")}</option>
            <option value="large">{tr("Large")}</option>
          </select>
        </div>
      )}

      {/* Number format */}
      {sectionHeader("numberFormat", "Number Format")}
      {openSections.numberFormat && (
        <div style={{ ...st.foldBody, flexDirection: "row" }}>
          <select
            aria-label={tr("Number format")}
            style={{ ...st.select, flex: 2 }}
            value={widgetConfig.numberFormat || "auto"}
            onChange={(e) => upd({ numberFormat: e.target.value === "auto" ? undefined : e.target.value })}
          >
            <option value="auto">{tr("Auto")}</option>
            <option value="plain">{tr("Plain")}</option>
            <option value="compact">{tr("Compact (K/M/B)")}</option>
            <option value="percent">{tr("Percentage")}</option>
            <option value="currency">{tr("Currency")}</option>
          </select>
          {widgetConfig.numberFormat === "currency" && (
            <input
              aria-label={tr("Currency code")}
              style={{ ...st.input, width: 64, minWidth: 0, flex: 1 }}
              value={widgetConfig.currency || ""}
              maxLength={3}
              placeholder="USD"
              onChange={(e) => upd({ currency: e.target.value.toUpperCase() || undefined })}
            />
          )}
          <input
            type="number"
            aria-label={tr("Decimals")}
            min={0}
            max={6}
            style={{ ...st.input, width: 64, minWidth: 0, flex: 1 }}
            value={widgetConfig.decimalPrecision ?? ""}
            placeholder={tr("Decimals")}
            onChange={(e) => upd({ decimalPrecision: e.target.value === "" ? undefined : Number(e.target.value) })}
          />
        </div>
      )}

      {/* Date format */}
      {has("dates") && sectionHeader("dateFormat", "Date Format")}
      {has("dates") && openSections.dateFormat && (
        <div style={st.foldBody}>
          <select
            style={st.select}
            value={widgetConfig.dateFormat || "auto"}
            onChange={(e) => upd({ dateFormat: e.target.value })}
          >
            <option value="auto">{tr("Auto")}</option>
            <option value="YYYY-MM-DD">YYYY-MM-DD</option>
            <option value="MMM DD">MMM DD (Jan 15)</option>
            <option value="MMM YYYY">MMM YYYY (Jan 2024)</option>
            <option value="DD/MM/YYYY">DD/MM/YYYY</option>
            <option value="MM/DD/YYYY">MM/DD/YYYY</option>
            <option value="YYYY">YYYY</option>
            <option value="Q YYYY">Q1 2024</option>
          </select>
        </div>
      )}

      {/* Data labels */}
      {has("labels") && sectionHeader("dataLabels", "Data Labels")}
      {has("labels") && openSections.dataLabels && (
        <div style={st.foldBody}>
          <label style={st.check}>
            <input type="checkbox" checked={!!widgetConfig.showDataLabels} onChange={(e) => upd({ showDataLabels: e.target.checked })} style={{ accentColor: "var(--havn-accent)" }} />
            {tr("Show data labels")}
          </label>
          {widgetConfig.showDataLabels && (
            <>
              {has("labelPlace") && <div>
                <label style={st.fieldLabel}>{tr("Position")}</label>
                <div style={st.choices}>
                  {["above", "center", "below"].map(v => (
                    <label key={v} style={st.check}>
                      <input type="radio" name="dataLabelPos" checked={(widgetConfig.dataLabelPosition || "above") === v} onChange={() => upd({ dataLabelPosition: v })} style={{ accentColor: "var(--havn-accent)" }} />
                      {tr(v.charAt(0).toUpperCase() + v.slice(1))}
                    </label>
                  ))}
                </div>
              </div>}
              <div>
                <label style={st.fieldLabel}>{tr("Format")}</label>
                <select style={st.select} value={widgetConfig.dataLabelFormat || usualLabel(chartType)} onChange={(e) => upd({ dataLabelFormat: e.target.value })}>
                  <option value="value">{tr("Value")}</option>
                  <option value="percent">{tr("Percentage")}</option>
                  <option value="both">{tr("Value + %")}</option>
                </select>
              </div>
            </>
          )}
        </div>
      )}

      {/* Reference lines */}
      {has("lines") && sectionHeader("refLines", "Reference Lines")}
      {has("lines") && openSections.refLines && (
        <div style={st.foldBody}>
          {refLines.map((rl, idx) => (
            <div key={idx} style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <input
                type="number"
                style={{ ...st.input, width: 64, flex: "none" }}
                value={rl.value ?? ""}
                placeholder={tr("Value")}
                onChange={(e) => {
                  const updated = [...refLines];
                  updated[idx] = { ...rl, value: e.target.value === "" ? undefined : Number(e.target.value) };
                  upd({ referenceLines: updated });
                }}
              />
              <input
                style={{ ...st.input, width: 80, minWidth: 0, flex: 1 }}
                value={rl.label || ""}
                placeholder={tr("Label")}
                onChange={(e) => {
                  const updated = [...refLines];
                  updated[idx] = { ...rl, label: e.target.value };
                  upd({ referenceLines: updated });
                }}
              />
              <input
                type="color"
                value={plainColor(rl.color) || "#ef4444"}
                style={{ ...st.swatch, width: 28 }}
                onChange={(e) => {
                  const updated = [...refLines];
                  updated[idx] = { ...rl, color: e.target.value };
                  upd({ referenceLines: updated });
                }}
              />
              <select
                style={{ ...st.filterOpSelect, width: 72 }}
                value={rl.style || "dashed"}
                onChange={(e) => {
                  const updated = [...refLines];
                  updated[idx] = { ...rl, style: e.target.value };
                  upd({ referenceLines: updated });
                }}
              >
                <option value="solid">{tr("Solid")}</option>
                <option value="dashed">{tr("Dashed")}</option>
              </select>
              <button
                style={st.removeBtn}
                onClick={() => upd({ referenceLines: refLines.filter((_, j) => j !== idx) })}
                title={tr("Remove")}
              >&times;</button>
            </div>
          ))}
          <button
            style={st.addSmallBtn}
            onClick={() => upd({ referenceLines: [...refLines, { value: 0, label: "", color: "#ef4444", style: "dashed" }] })}
          >
            {tr("+ Add reference line")}
          </button>
        </div>
      )}

      {/* Reference bands (shaded ranges) */}
      {has("bands") && sectionHeader("refBands", "Reference Bands")}
      {has("bands") && openSections.refBands && (
        <div style={st.foldBody}>
          {(widgetConfig.referenceBands || []).map((band, idx) => (
            <div key={idx} style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <input
                type="number"
                style={{ ...st.input, width: 56, flex: "none" }}
                value={band.from ?? ""}
                placeholder={tr("From")}
                onChange={(e) => {
                  const updated = [...(widgetConfig.referenceBands || [])];
                  updated[idx] = { ...band, from: e.target.value === "" ? undefined : Number(e.target.value) };
                  upd({ referenceBands: updated });
                }}
              />
              <span style={{ fontSize: 11, color: "var(--havn-text-secondary)" }}>–</span>
              <input
                type="number"
                style={{ ...st.input, width: 56, flex: "none" }}
                value={band.to ?? ""}
                placeholder={tr("To")}
                onChange={(e) => {
                  const updated = [...(widgetConfig.referenceBands || [])];
                  updated[idx] = { ...band, to: e.target.value === "" ? undefined : Number(e.target.value) };
                  upd({ referenceBands: updated });
                }}
              />
              <input
                style={{ ...st.input, width: 60, minWidth: 0, flex: 1 }}
                value={band.label || ""}
                placeholder={tr("Label")}
                onChange={(e) => {
                  const updated = [...(widgetConfig.referenceBands || [])];
                  updated[idx] = { ...band, label: e.target.value };
                  upd({ referenceBands: updated });
                }}
              />
              <input
                type="color"
                value={band.color || "#6366f1"}
                style={{ ...st.swatch, width: 28 }}
                onChange={(e) => {
                  const updated = [...(widgetConfig.referenceBands || [])];
                  updated[idx] = { ...band, color: e.target.value };
                  upd({ referenceBands: updated });
                }}
              />
              <button
                style={st.removeBtn}
                onClick={() => upd({ referenceBands: (widgetConfig.referenceBands || []).filter((_, j) => j !== idx) })}
                title={tr("Remove")}
              >&times;</button>
            </div>
          ))}
          <button
            style={st.addSmallBtn}
            onClick={() => upd({ referenceBands: [...(widgetConfig.referenceBands || []), { from: 0, to: 100, label: "", color: "#6366f1" }] })}
          >
            {tr("+ Add reference band")}
          </button>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Shared: Chart type + widget type config
// ---------------------------------------------------------------------------

/** How many names a widget shows, what becomes of the others, and the colour of the piece they are together in. */
function NamesShown({ widgetType, chartType, widgetConfig, setWidgetConfig, data }) {
  const tr = useTr();
  const locale = useLanguage(undefined);
  const there = useMemo(() => namesShown({ widgetType, chartType, config: widgetConfig, data, locale }), [widgetType, chartType, widgetConfig, data, locale]);
  const lines = widgetType === "chart" && ["line", "area"].includes(chartType) && data?.tile?.forms?.includes("lines");
  if (!there && !lines) return null;
  const set = (patch) => setWidgetConfig({ ...widgetConfig, ...patch });
  const own = ownColor(widgetConfig, "Other") || ownColor(widgetConfig, "Andre");
  const { Other, Andre, ...others } = widgetConfig.seriesColors || {};
  return (
    <div style={st.section}>
      <div style={st.sectionTitle2}>{widgetType === "table" ? tr("Rows shown") : tr("Names shown")}</div>
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        {lines && (
          <label style={st.check}>
            <input type="checkbox" checked={!!widgetConfig.split} onChange={(e) => set({ split: e.target.checked || undefined })} style={{ accentColor: "var(--havn-accent)" }} />
            {tr("One line for each name")}
          </label>
        )}
        {there && <HowMany
          label={tr("How many")} labelStyle={st.fieldLabel} style={st.select}
          value={widgetConfig.rows ?? 0} total={there.total}
          auto={tr("Automatic")} some={(n) => tr("The {n} largest", { n })} all={tr("All {n}", { n: there.total })}
          onChange={(n) => set({ rows: n || undefined })}
        />}
        {there?.along && (
          <HowMany
            label={tr("How many along the axis")} labelStyle={st.fieldLabel} style={st.select}
            value={widgetConfig.along ?? 0} total={there.along}
            auto={tr("Automatic")} some={(n) => tr("The {n} largest", { n })} all={tr("All {n}", { n: there.along })}
            onChange={(n) => set({ along: n || undefined })}
          />
        )}
        {there?.rest && (
          <label>
            <span style={st.fieldLabel}>{tr("The names not shown")}</span>
            <select style={st.select} value={there.rest} onChange={(e) => set({ rest: e.target.value })}>
              <option value="together">{tr("Added together as Other")}</option>
              <option value="out">{tr("Left out")}</option>
            </select>
          </label>
        )}
        {there?.rest === "together" && (
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <label style={{ ...st.check, flex: 1 }}>
              <span style={{ flex: 1 }}>{tr("Color of Other")}</span>
              <input
                type="color" value={plainColor(own) || REST_GREY} style={st.swatch}
                onChange={(e) => set({ seriesColors: { ...others, Other: e.target.value } })}
              />
            </label>
            {own && <button style={st.addSmallBtn} onClick={() => set({ seriesColors: Object.keys(others).length ? others : null })}>{tr("Reset")}</button>}
          </div>
        )}
      </div>
    </div>
  );
}

function DisplayAs({ widgetType, setWidgetType }) {
  const tr = useTr();
  return (
    <div style={st.section}>
      <div style={st.sectionTitle2}>{tr("Display as")}</div>
      <div style={st.typeRow}>
        {[
          { id: "chart", label: "Chart", icon: "📊" },
          { id: "kpi", label: "KPI Card", icon: "🔢" },
          { id: "table", label: "Table", icon: "▦" },
          { id: "text", label: "Text", icon: "📝" },
        ].map(t => (
          <button
            aria-pressed={widgetType === t.id}
            key={t.id}
            style={{ ...st.typeBtn, ...(widgetType === t.id ? st.typeBtnActive : {}) }}
            onClick={() => setWidgetType(t.id)}
            onMouseDown={(e) => e.preventDefault()}
          >
            <span style={{ fontSize: 16 }}>{t.icon}</span>
            <span>{tr(t.label)}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

function ChartAndTypeConfig({
  widgetType, setWidgetType, chartType, setChartType,
  typeGroups, suggestions, title, setTitle,
  widgetConfig, setWidgetConfig, cacheTtl, setCacheTtl,
  previewData,
}) {
  const tr = useTr();
  return (
    <>
      {/* Title */}
      <div style={st.section}>
        <div style={st.sectionTitle2}>{tr("Title")}</div>
        <input style={st.input} value={title} onChange={(e) => setTitle(e.target.value)} placeholder={tr("Widget title")} />
      </div>

      <DisplayAs widgetType={widgetType} setWidgetType={setWidgetType} />

      {/* Chart type (only for chart widget) */}
      {widgetType === "chart" && (
        <div style={st.section}>
          <div style={st.sectionTitle2}>{tr("Chart type")}</div>
          {suggestions.length > 0 && (
            <div style={st.suggestions}>
              <span style={{ fontSize: 11, color: "var(--havn-text-secondary)" }}>{tr("Recommended: ")}</span>
              {suggestions.map(s => {
                const info = CHART_TYPES.find(t => t.id === s);
                return (
                  <button
                    aria-pressed={chartType === s} key={s} style={{ ...st.suggChip, ...(chartType === s ? st.suggChipActive : {}) }}
                    onClick={() => (s === "kpi" ? setWidgetType(s) : setChartType(s))}
                    title={info?.desc ? tr(info.desc) : s}>
                    {info ? tr(info.label) : tr("KPI card")}
                  </button>
                );
              })}
            </div>
          )}
          {Object.entries(typeGroups).map(([group, types]) => (
            <div key={group} style={{ marginTop: 10 }}>
              <div style={st.groupLabel}>{tr(group)}</div>
              <div style={st.chartTypeGrid}>
                {types.map(t => (
                  <button
                    aria-pressed={chartType === t.id}
                    key={t.id}
                    style={{ ...st.chartTypeBtn, ...(chartType === t.id ? st.chartTypeBtnActive : {}) }}
                    onClick={() => setChartType(t.id)}
                    onMouseDown={(e) => e.preventDefault()}
                    title={tr(t.desc || t.label)}
                  >
                    {tr(t.label)}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}

      <NamesShown widgetType={widgetType} chartType={chartType} widgetConfig={widgetConfig} setWidgetConfig={setWidgetConfig} data={previewData} />

      {/* Axis labels (for chart types) */}
      {widgetType === "chart" && uses(chartType, "titles") && (
        <div style={st.section}>
          <div style={st.sectionTitle2}>{tr("Axis labels")}</div>
          <div style={{ display: "flex", gap: 8 }}>
            <div style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{tr("X-axis")}</label>
              <input
                style={st.input}
                value={widgetConfig?.xAxisLabel || ""}
                onChange={(e) => setWidgetConfig({ ...widgetConfig, xAxisLabel: e.target.value })}
                placeholder={tr("Auto (column name)")}
              />
            </div>
            <div style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{tr("Y-axis")}</label>
              <input
                style={st.input}
                value={widgetConfig?.yAxisLabel || ""}
                onChange={(e) => setWidgetConfig({ ...widgetConfig, yAxisLabel: e.target.value })}
                placeholder={tr("Auto (column name)")}
              />
            </div>
          </div>
        </div>
      )}

      {/* Null value handling */}
      {((widgetType === "chart" && uses(chartType, "nulls")) || widgetType === "table") && (
        <div style={st.section}>
          <div style={st.sectionTitle2}>{tr("Null values")}</div>
          <select
            style={st.select}
            value={widgetConfig?.nullHandling || "gap"}
            onChange={(e) => setWidgetConfig({ ...widgetConfig, nullHandling: e.target.value })}
          >
            <option value="gap">{tr("Show gap")}</option>
            <option value="zero">{tr("Show as zero")}</option>
            {(widgetType === "table" || widgetConfig?.nullHandling === "na") && <option value="na">{tr("Show as N/A")}</option>}
          </select>
        </div>
      )}

      {/* Summary row (tables only) */}
      {widgetType === "table" && (
        <div style={st.section}>
          <label style={st.check}>
            <input
              type="checkbox"
              checked={!!widgetConfig?.showSummary}
              onChange={(e) => setWidgetConfig({ ...widgetConfig, showSummary: e.target.checked })}
            />
            <span>{tr("Show summary row (totals)")}</span>
          </label>
        </div>
      )}

      {/* Conditional formatting (tables only) */}
      {widgetType === "table" && (
        <div style={st.section}>
          <div style={st.sectionTitle2}>{tr("Conditional formatting")}</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <span style={{ fontSize: 11, color: "var(--havn-text-secondary)" }}>{tr("Color numeric cells by value rules")}</span>
            {(widgetConfig?.conditionalRules || []).map((rule, idx) => (
              <div key={idx} style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <select
                  aria-label={tr("Column")}
                  style={{ ...st.filterOpSelect, flex: "1 1 90px", minWidth: 0 }}
                  value={rule.column || ""}
                  onChange={(e) => {
                    const rules = [...(widgetConfig.conditionalRules || [])];
                    rules[idx] = { ...rule, column: e.target.value || undefined };
                    setWidgetConfig({ ...widgetConfig, conditionalRules: rules });
                  }}
                >
                  <option value="">{tr("All columns")}</option>
                  {[...new Set([...(previewData?.columns || []), rule.column].filter(Boolean))].map((c) => <option key={c} value={c}>{c}</option>)}
                </select>
                <select
                  style={{ ...st.filterOpSelect, width: 50 }}
                  value={rule.op || ">"}
                  onChange={(e) => {
                    const rules = [...(widgetConfig.conditionalRules || [])];
                    rules[idx] = { ...rule, op: e.target.value };
                    setWidgetConfig({ ...widgetConfig, conditionalRules: rules });
                  }}
                >
                  <option value=">">&gt;</option>
                  <option value="<">&lt;</option>
                  <option value=">=">&ge;</option>
                  <option value="<=">&le;</option>
                  <option value="=">=</option>
                </select>
                <input
                  type="number"
                  style={{ ...st.input, width: 56, flex: "none" }}
                  value={rule.value ?? ""}
                  placeholder={tr("Value")}
                  onChange={(e) => {
                    const rules = [...(widgetConfig.conditionalRules || [])];
                    rules[idx] = { ...rule, value: e.target.value === "" ? undefined : Number(e.target.value) };
                    setWidgetConfig({ ...widgetConfig, conditionalRules: rules });
                  }}
                />
                <input
                  type="color"
                  value={rule.bgColor || "#22c55e"}
                  style={{ ...st.swatch, width: 28 }}
                  onChange={(e) => {
                    const rules = [...(widgetConfig.conditionalRules || [])];
                    rules[idx] = { ...rule, bgColor: e.target.value };
                    setWidgetConfig({ ...widgetConfig, conditionalRules: rules });
                  }}
                />
                <button
                  style={st.removeBtn}
                  onClick={() => {
                    const rules = (widgetConfig.conditionalRules || []).filter((_, i) => i !== idx);
                    setWidgetConfig({ ...widgetConfig, conditionalRules: rules });
                  }}
                  title={tr("Remove")}
                >&times;</button>
              </div>
            ))}
            <button
              style={st.addSmallBtn}
              onClick={() => setWidgetConfig({
                ...widgetConfig,
                conditionalRules: [...(widgetConfig?.conditionalRules || []), { column: "", op: ">", value: 0, bgColor: "#22c55e" }],
              })}
            >
              {tr("+ Add rule")}
            </button>
          </div>
        </div>
      )}

      {/* Empty state message */}
      {(widgetType === "chart" || widgetType === "table" || widgetType === "kpi") && (
        <div style={st.section}>
          <div style={st.sectionTitle2}>{tr("Empty state message")}</div>
          <input
            style={st.input}
            value={widgetConfig?.emptyStateMessage || ""}
            onChange={(e) => setWidgetConfig({ ...widgetConfig, emptyStateMessage: e.target.value })}
            placeholder={tr("No data available")}
          />
        </div>
      )}

      {/* Query timeout */}
      {(widgetType === "chart" || widgetType === "table" || widgetType === "kpi") && (
        <div style={st.section}>
          <div style={st.sectionTitle2}>{tr("Query timeout (seconds)")}</div>
          <input
            type="number"
            style={st.input}
            min={1}
            max={300}
            value={widgetConfig?.queryTimeout ?? 30}
            onChange={(e) => {
              const v = parseInt(e.target.value, 10);
              setWidgetConfig({ ...widgetConfig, queryTimeout: (isNaN(v) || v < 1) ? 30 : Math.min(v, 300) });
            }}
            placeholder="30"
          />
        </div>
      )}

      {/* Drill-down toggle (chart widgets only) */}
      {widgetType === "chart" && (
        <div style={st.section}>
          <label style={st.check}>
            <input
              type="checkbox"
              checked={!!widgetConfig?.drill_down?.enabled}
              onChange={(e) => setWidgetConfig({ ...widgetConfig, drill_down: { ...widgetConfig?.drill_down, enabled: e.target.checked } })}
            />
            <span>{tr("Enable drill-down on click")}</span>
          </label>
        </div>
      )}

      {/* Chart Style (collapsible) */}
      {widgetType === "chart" && (
        <ChartStylePanel chartType={chartType} widgetConfig={widgetConfig} setWidgetConfig={setWidgetConfig} previewData={previewData} />
      )}

      {/* KPI config */}
      {widgetType === "kpi" && previewData?.columns && (
        <div style={st.section}>
          <div style={st.sectionTitle2}>{tr("KPI Settings")}</div>
          <label style={st.fieldLabel}>{tr("Value column")}</label>
          <select style={st.select} value={widgetConfig?.value_column || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, value_column: e.target.value })}>
            <option value="">{tr("Automatic (the first number)")}</option>
            {previewData.columns.map(c => <option key={c} value={c}>{c}</option>)}
          </select>
          <label style={{ ...st.fieldLabel, marginTop: 10 }}>{tr("Compare to")}</label>
          <select
            style={st.select}
            aria-label={tr("Compare to")}
            value={widgetConfig?.noComparison ? "none" : `:${widgetConfig?.comparison_column || ""}`}
            onChange={(e) => {
              const { noComparison, comparison_column, ...rest } = widgetConfig || {};
              const name = e.target.value.slice(1);
              setWidgetConfig(e.target.value === "none" ? { ...rest, noComparison: true } : name ? { ...rest, comparison_column: name } : rest);
            }}
          >
            <option value=":">{tr("Automatic (the next number)")}</option>
            <option value="none">{tr("Nothing")}</option>
            {previewData.columns.map(c => <option key={c} value={`:${c}`}>{c}</option>)}
          </select>
          <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
            <div style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{tr("Prefix")}</label>
              <input style={st.input} value={widgetConfig?.prefix || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, prefix: e.target.value })} placeholder="$" />
            </div>
            <div style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{tr("Suffix")}</label>
              <input style={st.input} value={widgetConfig?.suffix || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, suffix: e.target.value })} placeholder="%" />
            </div>
          </div>
          <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
            <div style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{tr("Format")}</label>
              <select style={st.select} value={widgetConfig?.kpiValueFormat || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, kpiValueFormat: e.target.value || undefined })}>
                <option value="">{tr("Auto")}</option>
                <option value="plain">{tr("Plain")}</option>
                <option value="compact">{tr("Compact (K/M/B)")}</option>
                <option value="percent">{tr("Percentage")}</option>
                <option value="currency">{tr("Currency")}</option>
              </select>
            </div>
            <div style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{tr("Decimals")}</label>
              <input aria-label={tr("Decimals")} type="number" min={0} max={4} style={st.input} value={widgetConfig?.kpiDecimals ?? ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, kpiDecimals: e.target.value === "" ? undefined : Number(e.target.value) })} placeholder={tr("Auto")} />
            </div>
          </div>
          {widgetConfig?.kpiValueFormat === "currency" && (
            <div style={{ marginTop: 10 }}>
              <label style={st.fieldLabel}>{tr("Currency code")}</label>
              <input aria-label={tr("Currency code")} style={st.input} maxLength={3} placeholder="USD" value={widgetConfig?.currency || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, currency: e.target.value.toUpperCase() || undefined })} />
            </div>
          )}
          <div style={{ marginTop: 10 }}>
            <label style={st.fieldLabel}>{tr("Subtitle")}</label>
            <input style={st.input} value={widgetConfig?.kpiSubtitle || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, kpiSubtitle: e.target.value })} placeholder={tr("e.g. vs last quarter")} />
          </div>
          <div style={{ marginTop: 10 }}>
            <label style={st.fieldLabel}>{tr("Conditional colors")}</label>
            {(widgetConfig?.kpiConditionalRules || []).map((rule, idx) => (
              <div key={idx} style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 6 }}>
                <select
                  style={{ ...st.filterOpSelect, width: 60 }}
                  value={rule.op || ">"}
                  onChange={(e) => {
                    const rules = [...(widgetConfig.kpiConditionalRules || [])];
                    rules[idx] = { ...rule, op: e.target.value };
                    setWidgetConfig({ ...widgetConfig, kpiConditionalRules: rules });
                  }}
                >
                  <option value=">">&gt;</option>
                  <option value="<">&lt;</option>
                  <option value=">=">&ge;</option>
                  <option value="<=">&le;</option>
                  <option value="=">=</option>
                </select>
                <input
                  type="number"
                  style={{ ...st.input, width: 64, flex: "none" }}
                  value={rule.value ?? ""}
                  placeholder={tr("Value")}
                  onChange={(e) => {
                    const rules = [...(widgetConfig.kpiConditionalRules || [])];
                    rules[idx] = { ...rule, value: e.target.value === "" ? undefined : Number(e.target.value) };
                    setWidgetConfig({ ...widgetConfig, kpiConditionalRules: rules });
                  }}
                />
                <input
                  type="color"
                  value={rule.color || "#22c55e"}
                  style={{ ...st.swatch, width: 28 }}
                  onChange={(e) => {
                    const rules = [...(widgetConfig.kpiConditionalRules || [])];
                    rules[idx] = { ...rule, color: e.target.value };
                    setWidgetConfig({ ...widgetConfig, kpiConditionalRules: rules });
                  }}
                />
                <button
                  style={st.removeBtn}
                  onClick={() => {
                    const rules = (widgetConfig.kpiConditionalRules || []).filter((_, i) => i !== idx);
                    setWidgetConfig({ ...widgetConfig, kpiConditionalRules: rules });
                  }}
                  title={tr("Remove")}
                >&times;</button>
              </div>
            ))}
            <button
              style={{ ...st.addSmallBtn, marginTop: 8 }}
              onClick={() => setWidgetConfig({ ...widgetConfig, kpiConditionalRules: [...(widgetConfig?.kpiConditionalRules || []), { op: ">", value: 0, color: "#22c55e" }] })}
            >
              {tr("+ Add rule")}
            </button>
          </div>
        </div>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Preview Area
// ---------------------------------------------------------------------------

function PreviewArea({ previewing, previewError, previewData, widgetType, chartType, widgetConfig, title, mode, hasTable, hasColumns }) {
  const tr = useTr();
  const widget = useMemo(() => ({ widget_type: widgetType, chart_type: chartType, config: widgetConfig, title }), [widgetType, chartType, widgetConfig, title]);
  if (isStill(widget)) return <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column", ...surface(widgetConfig?.bgColor) }}><WidgetContent widget={widget} /></div>;
  if (previewing && !previewData) return <div style={st.previewCenter}>{tr("Running query...")}</div>;
  if (previewError) return <div style={{ ...st.previewCenter, color: "var(--havn-red)" }}>{previewError}</div>;

  if (!previewData) {
    if (mode === "visual" && !hasTable) return <div style={st.previewCenter}>{tr("Pick a table to get started")}</div>;
    if (mode === "visual" && !hasColumns) return <div style={st.previewCenter}>{tr("Now select some columns")}</div>;
    if (mode === "sql") return <div style={st.previewCenter}>{tr("Write a query and press Ctrl+Enter")}</div>;
    return <div style={st.previewCenter}><Waiting label={tr("Loading")} /></div>;
  }

  const { columns, rows } = previewData;
  return (
    <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column", overflow: "hidden", borderRadius: 6, opacity: previewing ? 0.6 : 1, transition: "opacity 0.15s", ...surface(widgetConfig?.bgColor) }} aria-busy={previewing}>
      <WidgetContent widget={widget} data={previewData} />
      <div style={st.previewMeta}>
        {tr("{rows} rows, {columns} columns", { rows: previewData.row_count ?? rows?.length ?? 0, columns: columns?.length ?? 0 })}
        {previewData.truncated && <span style={{ color: "var(--havn-yellow)", marginLeft: 8 }}>{tr("(truncated)")}</span>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Styles
// ---------------------------------------------------------------------------

const st = {
  // Modal tier: at 2000 the editor opened *behind* a fullscreen dashboard (9999).
  overlay: { position: "fixed", inset: 0, background: "rgba(0,0,0,0.5)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 10000 },
  panel: { background: "var(--havn-bg)", border: "1px solid var(--havn-border)", borderRadius: 12, width: "92vw", maxWidth: 1100, height: "85vh", maxHeight: 760, display: "flex", flexDirection: "column", overflow: "hidden" },
  header: { display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 20px", borderBottom: "1px solid var(--havn-border)", flexShrink: 0 },
  headerLeft: { display: "flex", alignItems: "center", gap: 16 },
  heading: { margin: 0, fontSize: 16, fontWeight: 600, color: "var(--havn-text)" },
  modeToggle: { display: "flex", border: "1px solid var(--havn-border)", borderRadius: 6, overflow: "hidden" },
  modeBtn: { background: "none", border: "none", color: "var(--havn-text-secondary)", cursor: "pointer", padding: "4px 14px", fontSize: 12, fontWeight: 500 },
  modeBtnActive: { background: "var(--havn-accent)", color: "var(--havn-on-accent)" },
  closeBtn: { background: "none", border: "none", color: "var(--havn-text-secondary)", fontSize: 22, cursor: "pointer", padding: "0 4px" },
  body: { display: "flex", flex: 1, overflow: "hidden" },
  configPane: { width: "42%", display: "flex", flexDirection: "column", borderRight: "1px solid var(--havn-border)" },
  builderScroll: { flex: 1, overflow: "auto", padding: "0" },
  previewPane: { flex: 1, display: "flex", flexDirection: "column", overflow: "hidden" },
  previewHeader: { display: "flex", alignItems: "center", justifyContent: "space-between", padding: "8px 16px", borderBottom: "1px solid var(--havn-border)", flexShrink: 0 },
  previewLabel: { fontSize: 12, fontWeight: 600, color: "var(--havn-text-secondary)" },
  previewSqlBtn: { background: "none", border: "1px solid var(--havn-border)", color: "var(--havn-text-secondary)", borderRadius: 4, padding: "2px 8px", fontSize: 11, cursor: "pointer" },
  previewCenter: { display: "flex", alignItems: "center", justifyContent: "center", flex: 1, color: "var(--havn-text-secondary)", fontSize: 13 },
  previewEmpty: { textAlign: "center", display: "flex", flexDirection: "column", alignItems: "center", gap: 8, opacity: 0.6 },
  previewMeta: { padding: "6px 16px", fontSize: 11, color: "var(--havn-text-secondary)", borderTop: "1px solid var(--havn-border)", flexShrink: 0 },

  // Fluid form sections (replaces accordion sections)
  formSection: { padding: "12px 16px 14px", borderBottom: "1px solid var(--havn-border)" },
  formLabel: { fontSize: 12, fontWeight: 600, color: "var(--havn-text-secondary)", marginBottom: 8 },
  dimHint: { fontSize: 11, color: "var(--havn-text-secondary)", opacity: 0.6, padding: "2px 0" },

  // Legacy section styles (used by SQLBuilder and ChartAndTypeConfig)
  section: { padding: "12px 16px 14px", borderBottom: "1px solid var(--havn-border)" },
  sectionTitle2: { display: "block", fontSize: 12, fontWeight: 600, color: "var(--havn-text-secondary)", marginBottom: 8 },

  // Settings that fold away
  foldHead: { display: "flex", alignItems: "center", justifyContent: "space-between", padding: "11px 16px", borderBottom: "1px solid var(--havn-border)", fontSize: 12, fontWeight: 600, color: "var(--havn-text-secondary)", cursor: "pointer", userSelect: "none" },
  foldBody: { display: "flex", flexDirection: "column", alignItems: "stretch", gap: 10, padding: "0 16px 14px", borderBottom: "1px solid var(--havn-border)" },
  check: { display: "flex", alignItems: "center", gap: 8, fontSize: 12, color: "var(--havn-text)", cursor: "pointer" },
  choices: { display: "flex", flexWrap: "wrap", gap: "6px 14px" },

  swatch: { width: 32, height: 28, border: "1px solid var(--havn-border)", borderRadius: 4, padding: 1, cursor: "pointer", background: "none" },

  // Table picker
  searchInput: { width: "100%", padding: "7px 10px", border: "1px solid var(--havn-border)", borderRadius: 6, background: "var(--havn-bg-secondary, var(--havn-bg))", color: "var(--havn-text)", fontSize: 13, outline: "none", marginBottom: 6, boxSizing: "border-box" },
  tableList: { maxHeight: 160, overflow: "auto" },
  schemaLabel: { fontSize: 10, fontWeight: 700, color: "var(--havn-text-secondary)", textTransform: "uppercase", letterSpacing: 0.5, padding: "4px 0 2px", marginTop: 2 },
  tableItem: { display: "flex", alignItems: "center", gap: 6, width: "100%", background: "none", border: "none", color: "var(--havn-text)", cursor: "pointer", padding: "4px 8px", fontSize: 13, textAlign: "left", borderRadius: 4 },
  tableItemActive: { background: "var(--havn-accent)", color: "var(--havn-on-accent)" },
  tableIcon: { fontSize: 12, opacity: 0.5 },
  systemTables: { display: "block", width: "100%", marginTop: 6, padding: "6px 8px", background: "none", border: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: 12, textAlign: "left" },
  emptyMsg: { padding: 12, color: "var(--havn-text-secondary)", fontSize: 13, textAlign: "center" },

  // Column picker (merged with configuration)
  presets: { display: "flex", alignItems: "center", gap: 4, flexWrap: "wrap", marginBottom: 6 },
  presetsLabel: { fontSize: 11, color: "var(--havn-text-secondary)" },
  presetBtn: { background: "var(--havn-bg-secondary, var(--havn-bg))", border: "1px solid var(--havn-accent)", borderRadius: 12, padding: "3px 10px", fontSize: 11, color: "var(--havn-accent)", cursor: "pointer", whiteSpace: "nowrap" },
  bulkActions: { display: "flex", gap: 4, marginBottom: 6 },
  bulkBtn: { background: "none", border: "1px solid var(--havn-border)", borderRadius: 4, padding: "2px 8px", fontSize: 11, color: "var(--havn-text-secondary)", cursor: "pointer" },
  columnList: { maxHeight: 240, overflow: "auto", border: "1px solid var(--havn-border)", borderRadius: 6 },
  columnRow: { display: "flex", alignItems: "center", gap: 8, padding: "5px 10px", borderBottom: "1px solid var(--havn-border)" },
  columnRowChecked: { background: "rgba(99,102,241,0.08)" },
  checkbox: { accentColor: "var(--havn-accent)", margin: 0, cursor: "pointer", flexShrink: 0 },
  colTypeIcon: { fontSize: 11, fontWeight: 700, width: 18, textAlign: "center", flexShrink: 0 },
  colName: { fontSize: 13, color: "var(--havn-text)", flex: 1, minWidth: 50, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  colType: { fontSize: 10, color: "var(--havn-text-secondary)", flexShrink: 0 },
  inlineSelect: { padding: "2px 4px", border: "1px solid var(--havn-border)", borderRadius: 4, background: "var(--havn-bg-secondary, var(--havn-bg))", color: "var(--havn-text)", fontSize: 11, minWidth: 64, maxWidth: 100, flexShrink: 0 },
  aggNote: { fontSize: 11, color: "var(--havn-text-secondary)", marginTop: 6 },

  // Configure section
  addSmallBtn: { alignSelf: "flex-start", background: "none", border: "1px solid var(--havn-border)", borderRadius: 4, padding: "2px 8px", fontSize: 11, color: "var(--havn-accent)", cursor: "pointer" },
  filterRow: { display: "flex", alignItems: "center", gap: 4, marginBottom: 4 },
  filterSelect: { padding: "3px 6px", border: "1px solid var(--havn-border)", borderRadius: 4, background: "var(--havn-bg-secondary, var(--havn-bg))", color: "var(--havn-text)", fontSize: 12, flex: 1, minWidth: 0 },
  filterOpSelect: { padding: "3px 6px", border: "1px solid var(--havn-border)", borderRadius: 4, background: "var(--havn-bg-secondary, var(--havn-bg))", color: "var(--havn-text)", fontSize: 12, width: 90 },
  filterValueInput: { padding: "3px 6px", border: "1px solid var(--havn-border)", borderRadius: 4, background: "var(--havn-bg-secondary, var(--havn-bg))", color: "var(--havn-text)", fontSize: 12, flex: 1, minWidth: 0 },
  removeBtn: { background: "none", border: "none", color: "var(--havn-red)", cursor: "pointer", fontSize: 16, padding: "0 4px", lineHeight: 1, flexShrink: 0 },
  limitRow: { display: "flex", gap: 4, flexWrap: "wrap" },
  limitBtn: { padding: "4px 10px", border: "1px solid var(--havn-border)", borderRadius: 4, background: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: 12 },
  limitBtnActive: { background: "var(--havn-accent)", color: "var(--havn-on-accent)", borderColor: "var(--havn-accent)" },

  // Chart & type config
  input: { width: "100%", padding: "6px 10px", border: "1px solid var(--havn-border)", borderRadius: 5, background: "var(--havn-bg-secondary, var(--havn-bg))", color: "var(--havn-text)", fontSize: 13, outline: "none", boxSizing: "border-box" },
  select: { width: "100%", padding: "6px 10px", border: "1px solid var(--havn-border)", borderRadius: 5, background: "var(--havn-bg-secondary, var(--havn-bg))", color: "var(--havn-text)", fontSize: 13, outline: "none", boxSizing: "border-box" },
  fieldLabel: { display: "block", fontSize: 11, fontWeight: 500, color: "var(--havn-text-secondary)", marginBottom: 4 },
  textarea: { width: "100%", padding: "8px 10px", border: "1px solid var(--havn-border)", borderRadius: 5, background: "var(--havn-bg-secondary, var(--havn-bg))", color: "var(--havn-text)", fontSize: 13, outline: "none", boxSizing: "border-box", fontFamily: "var(--havn-font-mono)", resize: "vertical" },
  runPreviewBtn: { margin: "8px 0 0", padding: "7px 16px", background: "var(--havn-accent)", color: "var(--havn-on-accent)", border: "none", borderRadius: 5, cursor: "pointer", fontSize: 12, fontWeight: 500 },
  typeRow: { display: "flex", gap: 6 },
  typeBtn: { flex: 1, padding: "8px 0", border: "1px solid var(--havn-border)", borderRadius: 6, background: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: 11, fontWeight: 500, display: "flex", flexDirection: "column", alignItems: "center", gap: 2 },
  typeBtnActive: { background: "var(--havn-accent)", color: "var(--havn-on-accent)", borderColor: "var(--havn-accent)" },
  suggestions: { display: "flex", alignItems: "center", gap: 4, flexWrap: "wrap" },
  suggChip: { padding: "2px 10px", border: "1px solid var(--havn-accent)", borderRadius: 12, background: "none", color: "var(--havn-accent)", cursor: "pointer", fontSize: 11 },
  suggChipActive: { background: "var(--havn-accent)", color: "var(--havn-on-accent)" },
  groupLabel: { fontSize: 10, fontWeight: 600, color: "var(--havn-text-secondary)", textTransform: "uppercase", letterSpacing: 0.5, marginBottom: 4 },
  chartTypeGrid: { display: "flex", flexWrap: "wrap", gap: 6 },
  chartTypeBtn: { padding: "4px 8px", border: "1px solid var(--havn-border)", borderRadius: 4, background: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: 11 },
  chartTypeBtnActive: { background: "var(--havn-accent)", color: "var(--havn-on-accent)", borderColor: "var(--havn-accent)" },

  // Save bar
  saveBar: { display: "flex", gap: 8, justifyContent: "flex-end", alignItems: "center", padding: "10px 16px", borderTop: "1px solid var(--havn-border)", flexShrink: 0 },
  linkedNote: { margin: 0, padding: "10px 16px", fontSize: 13, lineHeight: 1.45, color: "var(--havn-text-secondary)", borderBottom: "1px solid var(--havn-border)" },
  saveError: { flex: 1, minWidth: 0, fontSize: 12, color: "var(--havn-red)" },
  cancelBtn: { background: "none", border: "1px solid var(--havn-border)", color: "var(--havn-text-secondary)", borderRadius: 6, padding: "8px 18px", cursor: "pointer", fontSize: 13 },
  saveBtn: { background: "var(--havn-accent)", color: "var(--havn-on-accent)", border: "none", borderRadius: 6, padding: "8px 18px", cursor: "pointer", fontSize: 13, fontWeight: 600 },
};
