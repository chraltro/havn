import { useState } from "react";
import { rolesOf, uses } from "../charts/settings";
import LoadError from "../LoadError";
import { useTr } from "../widgetEditorCopy";
import { MetricList, MetricSplit } from "../MetricPicker";
import { st } from "./styles";
import { isNumeric, isTemporal, typeColor, typeIcon } from "./columnTypes";
import { AGG_OPTIONS, DATE_GROUPING_OPTIONS, FILTER_OPS } from "./query";
import { ColumnSetting } from "./fields";
import { PeriodColumn } from "./SqlBuilder";
import { ChartAndTypeConfig } from "./ChartAndTypeConfig";

export function VisualBuilder({
  byHand,
  interactions,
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
  linked, usualTitle, showsLink, metrics, metric, onMetric, onSplit,
}) {
  const [opened, setOpened] = useState(null);
  const tr = useTr();
  const [from, setFrom] = useState(null);
  const ofMetrics = metrics !== null && (from ?? (metric ? "metric" : "table")) === "metric";
  return (
    <div style={st.builderScroll}>
      {byHand && <p role="note" style={{ ...st.linkedNote, borderTop: "none" }}>{tr("This query was written by hand. It stays as it is until you change something here.")}</p>}
      {/* ---- Table picker ---- */}
      <div style={st.formSection}>
        {metrics === null ? <div style={st.formLabel}>{tr("Table")}</div> : (
          <div role="group" aria-label={tr("Show numbers from")} style={{ ...st.limitRow, marginBottom: 8 }}>
            {["table", "metric"].map((id) => (
              <button key={id} type="button" aria-pressed={ofMetrics === (id === "metric")} style={{ ...st.limitBtn, ...(ofMetrics === (id === "metric") ? st.limitBtnActive : {}) }}
                onClick={() => setFrom(id)}>{id === "table" ? tr("A table") : tr("A metric")}</button>
            ))}
          </div>
        )}
        <input
          style={st.searchInput}
          placeholder={ofMetrics ? tr("Search metrics...") : tr("Search tables...")}
          value={tableSearch}
          onChange={(e) => setTableSearch(e.target.value)}
        />
        <div style={selectedTable || metric ? st.tableList : { ...st.tableList, maxHeight: "max(160px, calc(100vh - 430px))" }}>
          {ofMetrics ? <MetricList metrics={metrics} chosen={metric?.name} onChoose={onMetric} tr={tr} st={st} /> : <>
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
          </>}
        </div>
      </div>

      {metric && <MetricSplit metric={metric} spec={widgetConfig.spec} setSpec={onSplit} tr={tr} st={st} />}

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
          {selectedColumns.length > 0 && <div style={st.columnHead}><span>{tr("Column")}</span><span>{tr("Summarize")}</span></div>}
          <div style={st.columnList}>
            {tableColumns.map(col => {
              const checked = selectedColumns.some(c => c.name === col.name);
              const showAggDropdown = checked && isNumeric(col.type);
              const showDateDropdown = checked && isTemporal(col.type);
              const showTextAggDropdown = checked && !isNumeric(col.type) && !isTemporal(col.type);
              return (
                <div key={col.name} style={{ ...st.columnRow, ...(checked ? st.columnRowChecked : {}) }}>
                  <label style={st.columnPick}>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleColumn(col)}
                    style={st.checkbox}
                  />
                  <span style={{ ...st.colTypeIcon, color: typeColor(col.type) }}>{typeIcon(col.type)}</span>
                  <span style={st.colName} title={col.name}>{col.name}</span>
                  {!checked && <span style={st.colType}>{col.type}</span>}
                  </label>
                  {/* On the line itself, so that no other column moves when one is chosen. */}
                  {showDateDropdown && (
                    <select
                      aria-label={`${col.name}: ${tr("Group by")}`}
                      style={st.lineSelect}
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
                      aria-label={`${col.name}: ${tr("Summarize")}`}
                      style={st.lineSelect}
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
                      aria-label={`${col.name}: ${tr("Summarize")}`}
                      style={st.lineSelect}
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
                    <button type="button" style={st.lineMore} aria-expanded={opened === col.name} aria-label={`${col.name}: ${tr("More")}`} title={tr("Name and more")} onClick={() => setOpened(opened === col.name ? null : col.name)}>
                      {opened === col.name ? "\u25B4" : "\u25BE"}
                    </button>
                  )}
                  {checked && opened === col.name && <div style={st.columnSettings}>
                    <ColumnSetting label={tr("Shown as")}><input
                      aria-label={`${col.name}: ${tr("Shown as")}`}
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
                    /></ColumnSetting>
                  {widgetType === "chart" && !aggregations[col.name] && !dateGrouping[col.name] && (
                    <ColumnSetting label={tr("Read as")}><select
                      aria-label={`${col.name}: ${tr("Read as")}`}
                      style={{ ...st.inlineSelect, minWidth: 72 }}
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
                    </select></ColumnSetting>
                  )}
                  </div>}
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
          {widgetType === "chart" && rolesOf(chartType).length > 0 && selectedColumns.length > 0 && (
            <div style={{ marginTop: 10 }}>
              <div style={{ ...st.formLabel, fontSize: 11, marginBottom: 4 }}>{tr("Column Encoding")}</div>
              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                {rolesOf(chartType).map(role => (
                  <div key={role} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <span style={{ fontSize: 11, fontWeight: 600, color: "var(--havn-text-secondary)", width: 48, textTransform: "capitalize" }}>{role === "x" && !uses(chartType, "hideX") ? tr("Names") : role === "y" && !uses(chartType, "hideX") ? tr("Values") : role === "x" ? tr("X-axis") : role === "y" ? tr("Y-axis") : tr(role.charAt(0).toUpperCase() + role.slice(1))}</span>
                    <select
                      style={{ ...st.inlineSelect, flex: 1, fontSize: 11 }}
                      aria-label={`${tr("Column Encoding")}: ${role}`}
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
      )}
    </div>
  );
}
