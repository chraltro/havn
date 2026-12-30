import { useMemo } from "react";
import WidgetIcon from "../WidgetIcon";
import { analyzeColumns } from "../charts/columns";
import { uses } from "../charts/settings";
import { CHART_TYPES } from "../charts/types";
import { DEFAULT_COLOR } from "../charts/rules";
import { symbolOf, useProjectCurrency } from "../useProjectCurrency";
import { useBrand } from "../charts/brand";
import ColorField from "../looks/ColorField";
import { useTr } from "../widgetEditorCopy";
import ColumnTotals from "../ColumnTotals";
import { ColumnFormats, NumberFormat } from "../NumberFormat";
import { st } from "./styles";
import { NamesShown } from "./NamesShown";
import { ChartStylePanel, TotalBars } from "./ChartStylePanel";
import { CurrencyField, named, PlainColor } from "./fields";

export const ALSO = {
  bar: ["hbar", "stacked", "donut"],
  hbar: ["bar", "treemap"],
  line: ["area", "sparkline"],
  kpi: ["gauge", "progress"],
  scatter: ["bubble"],
};

export function DisplayAs({ widgetType, setWidgetType }) {
  const tr = useTr();
  return (
    <div style={st.section}>
      <div style={st.sectionTitle2}>{tr("Display as")}</div>
      <div style={st.typeRow}>
        {[
          { id: "chart", label: "Chart" },
          { id: "kpi", label: "KPI Card" },
          { id: "table", label: "Table" },
          { id: "text", label: "Text" },
        ].map(t => (
          <button
            aria-pressed={widgetType === t.id}
            key={t.id}
            style={{ ...st.typeBtn, ...(widgetType === t.id ? st.typeBtnActive : {}) }}
            onClick={() => setWidgetType(t.id)}
            onMouseDown={(e) => e.preventDefault()}
          >
            <WidgetIcon of={t.id} />
            <span>{tr(t.label)}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

export function ChartAndTypeConfig({
  interactions, usualTitle, showsLink,
  widgetType, setWidgetType, chartType, setChartType,
  typeGroups, suggestions, title, setTitle,
  widgetConfig, setWidgetConfig, cacheTtl, setCacheTtl,
  previewData,
}) {
  const tr = useTr();
  const symbol = symbolOf(useProjectCurrency());
  const page = useBrand();
  // A rule begins in a color of the dashboard, and colors nothing until it has a number to hold against.
  const first = page?.colors?.find((c) => /^#[0-9a-f]{6}$/i.test(c)) || DEFAULT_COLOR;
  const kinds = useMemo(() => {
    const cols = previewData?.columns ? analyzeColumns(previewData.columns, previewData.rows || [], widgetConfig?._visual?.readAs) : [];
    const of = (is) => cols.filter(is).map((c) => previewData.columns[c.index]);
    return { numeric: of((c) => c.isNumeric), dates: of((c) => c.isTemporal && !c.isNumeric) };
  }, [previewData, widgetConfig?._visual?.readAs]);
  return (
    <>
      {/* Title */}
      <div style={st.section}>
        <div style={st.sectionTitle2}>{tr("Title")}</div>
        <input style={st.input} value={title} onChange={(e) => setTitle(e.target.value)} placeholder={usualTitle || tr("Widget title")} aria-label={tr("Title")} />
        {showsLink && (widgetType === "chart" || widgetType === "table") && (
          <label style={{ ...st.check, marginTop: 8 }}>
            <input type="checkbox" checked={widgetConfig?.showFigure !== false} onChange={(e) => setWidgetConfig({ ...widgetConfig, showFigure: e.target.checked ? undefined : false })} style={{ accentColor: "var(--havn-accent)" }} />
            {tr("Show the number over the chart")}
          </label>
        )}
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
                    <WidgetIcon of={t.id} size={22} />
                    {tr(t.label)}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}

      <NamesShown widgetType={widgetType} chartType={chartType} widgetConfig={widgetConfig} setWidgetConfig={setWidgetConfig} data={previewData} />

      <TotalBars chartType={widgetType === "chart" ? chartType : null} widgetConfig={widgetConfig} setWidgetConfig={setWidgetConfig} data={previewData} />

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
          {widgetConfig?.showSummary && kinds.numeric.length > 0 && (
            <ColumnTotals
              st={st}
              columns={kinds.numeric}
              totals={widgetConfig.columnTotals}
              now={{ columns: previewData.columns, by: previewData.total_by, problems: previewData.total_problems }}
              formulas={!previewData.tile?.metric}
              onChange={(columnTotals) => setWidgetConfig({ ...widgetConfig, columnTotals })}
            />
          )}
        </div>
      )}

      {widgetType === "table" && (previewData?.divides?.length > 0 || widgetConfig?.subtotalBy) && (
        <div style={st.section}>
          <label style={{ ...st.check, gap: 6 }}>
            {tr("A total for each")}
            <select aria-label={tr("A total for each")} style={{ ...st.select, width: "auto" }} value={widgetConfig?.subtotalBy || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, subtotalBy: e.target.value || undefined })}>
              <option value="">{tr("None, only at the bottom")}</option>
              {[...new Set([...(widgetConfig?.subtotalBy ? [widgetConfig.subtotalBy] : []), ...(previewData?.divides || [])])].map((c) => <option key={c} value={c}>{widgetConfig?.columnFormats?.[c]?.name || c}</option>)}
            </select>
          </label>
        </div>
      )}

      {/* How each column is written (tables only) */}
      {widgetType === "table" && previewData?.columns?.length > 0 && (
        <div style={st.section}>
          <div style={st.sectionTitle2}>{tr("Format of the columns")}</div>
          <ColumnFormats
            st={st}
            columns={previewData.columns}
            {...kinds}
            formats={widgetConfig?.columnFormats}
            onChange={(columnFormats) => setWidgetConfig({ ...widgetConfig, columnFormats })}
            currency={<CurrencyField style={{ ...st.input, width: 64, minWidth: 0, flex: 1 }} value={widgetConfig?.currency} onChange={(currency) => setWidgetConfig({ ...widgetConfig, currency })} />}
            color={first}
          />
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "8px 14px", marginTop: 10 }}>
            <PlainColor label={tr("Color of the headings")} value={widgetConfig?.tableHead} usual="#e4e7eb" of={["thead th", "backgroundColor"]} onChange={(tableHead) => setWidgetConfig({ ...widgetConfig, tableHead: tableHead || undefined })} />
            <label style={st.check}>
              <input type="checkbox" checked={!!widgetConfig?.tableStripes} onChange={(e) => setWidgetConfig({ ...widgetConfig, tableStripes: e.target.checked || undefined })} style={{ accentColor: "var(--havn-accent)" }} />
              {tr("Every other row shaded")}
            </label>
            <label style={{ ...st.check, gap: 6 }}>
              {tr("Text size")}
              <select aria-label={tr("Text size")} style={{ ...st.select, width: "auto" }} value={widgetConfig?.textSize || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, textSize: e.target.value || undefined })}>
                <option value="small">{tr("Small")}</option>
                <option value="">{tr("Normal")}</option>
                <option value="large">{tr("Large")}</option>
                <option value="huge">{tr("Very large")}</option>
              </select>
            </label>
          </div>
        </div>
      )}

      {/* Background (a chart has it among its styles) */}
      {(widgetType === "table" || widgetType === "kpi") && (
        <div style={{ ...st.section, display: "flex", alignItems: "center", gap: 8 }}>
          <PlainColor label={tr("Background")} value={widgetConfig?.bgColor} usual="#1e1e2e" of={["[data-preview-card]", "backgroundColor"]} onChange={(bgColor) => setWidgetConfig({ ...widgetConfig, bgColor })} />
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
                  style={{ ...st.filterOpSelect, flex: "1 1 100%", minWidth: 0 }}
                  title={rule.column || undefined}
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
                  style={{ ...st.input, ...st.number }}
                  value={rule.value ?? ""}
                  placeholder={tr("Value")}
                  onChange={(e) => {
                    const rules = [...(widgetConfig.conditionalRules || [])];
                    rules[idx] = { ...rule, value: e.target.value === "" ? undefined : Number(e.target.value) };
                    setWidgetConfig({ ...widgetConfig, conditionalRules: rules });
                  }}
                />
                {/* The colour behind the number and the colour of the number, each with a box to leave it out. */}
                {[["bgColor", "Background", rule.bgColor === null ? null : rule.bgColor || DEFAULT_COLOR], ["color", "Text", rule.color || null]].map(([key, name, color]) => {
                  const set = (to) => setWidgetConfig({ ...widgetConfig, conditionalRules: widgetConfig.conditionalRules.map((r, i) => (i === idx ? { ...rule, [key]: to } : r)) });
                  return (
                    <span key={key} style={st.ruleColor}>
                      <label style={st.ruleColor}>
                        <input type="checkbox" checked={color !== null} onChange={(e) => set(e.target.checked ? first : null)} />
                        {tr(name)}
                      </label>
                      {color !== null && <ColorField aria-label={`${tr(name)}: ${tr("Color")}`} value={color} style={{ ...st.swatch, width: 28 }} onChange={(hex) => set(hex)} />}
                    </span>
                  );
                })}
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
                conditionalRules: [...(widgetConfig?.conditionalRules || []), { column: "", op: ">", value: undefined, bgColor: first }],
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

      {interactions}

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
          {!widgetConfig?.noComparison && (
            <label style={{ display: "block", marginTop: 10 }}>
              <span style={st.fieldLabel}>{tr("Show the change as")}</span>
              <select style={st.select} aria-label={tr("Show the change as")} value={widgetConfig?.kpiChange || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, kpiChange: e.target.value || undefined })}>
                <option value="">{tr("Automatic (points for a percentage)")}</option>
                <option value="percent">{tr("Per cent")}</option>
                <option value="points">{tr("Percentage points")}</option>
                <option value="difference">{tr("The plain difference")}</option>
              </select>
            </label>
          )}
          <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
            <div style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{tr("Prefix")}</label>
              <input style={st.input} value={widgetConfig?.prefix || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, prefix: e.target.value })} placeholder={symbol} />
            </div>
            <div style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{tr("Suffix")}</label>
              <input style={st.input} value={widgetConfig?.suffix || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, suffix: e.target.value })} placeholder="%" />
            </div>
          </div>
          <div style={{ marginTop: 10 }}>
            <label style={st.fieldLabel}>{tr("Format")}</label>
            <NumberFormat
              st={st}
              most={4}
              value={{ format: widgetConfig?.kpiValueFormat, decimals: widgetConfig?.kpiDecimals, units: widgetConfig?.displayUnits }}
              onChange={(patch) => setWidgetConfig({ ...widgetConfig, ...named(patch, { format: "kpiValueFormat", decimals: "kpiDecimals", units: "displayUnits" }) })}
              currency={<CurrencyField style={{ ...st.input, width: 64, minWidth: 0, flex: 1 }} value={widgetConfig?.currency} onChange={(currency) => setWidgetConfig({ ...widgetConfig, currency })} />}
            />
          </div>
          <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
            <label style={{ flex: 1 }}>
              <span style={st.fieldLabel}>{tr("Text size")}</span>
              <select aria-label={tr("Text size")} style={st.select} value={widgetConfig?.textSize || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, textSize: e.target.value || undefined })}>
                <option value="small">{tr("Small")}</option>
                <option value="">{tr("Normal")}</option>
                <option value="large">{tr("Large")}</option>
              </select>
            </label>
            <label style={{ flex: 1 }}>
              <span style={st.fieldLabel}>{tr("Position")}</span>
              <select aria-label={tr("Position")} style={st.select} value={widgetConfig?.kpiAlign || ""} onChange={(e) => setWidgetConfig({ ...widgetConfig, kpiAlign: e.target.value || undefined })}>
                <option value="left">{tr("Left")}</option>
                <option value="">{tr("Center")}</option>
                <option value="right">{tr("Right")}</option>
              </select>
            </label>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 10 }}>
            <PlainColor label={tr("Color of the number")} value={widgetConfig?.kpiColor} usual="#12355b" of={[".hv-kpi-value", "color"]} onChange={(kpiColor) => setWidgetConfig({ ...widgetConfig, kpiColor: kpiColor || undefined })} />
          </div>
          <label style={{ ...st.check, marginTop: 10 }}>
            <input type="checkbox" checked={!!widgetConfig?.lowIsGood} onChange={(e) => setWidgetConfig({ ...widgetConfig, lowIsGood: e.target.checked || undefined })} style={{ accentColor: "var(--havn-accent)" }} />
            {tr("Lower is better, as for costs")}
          </label>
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
                  style={{ ...st.input, ...st.number }}
                  value={rule.value ?? ""}
                  placeholder={tr("Value")}
                  onChange={(e) => {
                    const rules = [...(widgetConfig.kpiConditionalRules || [])];
                    rules[idx] = { ...rule, value: e.target.value === "" ? undefined : Number(e.target.value) };
                    setWidgetConfig({ ...widgetConfig, kpiConditionalRules: rules });
                  }}
                />
                <ColorField
                  value={rule.color || "#22c55e"}
                  style={{ ...st.swatch, width: 28 }}
                  onChange={(hex) => {
                    const rules = [...(widgetConfig.kpiConditionalRules || [])];
                    rules[idx] = { ...rule, color: hex };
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
              onClick={() => setWidgetConfig({ ...widgetConfig, kpiConditionalRules: [...(widgetConfig?.kpiConditionalRules || []), { op: ">", value: undefined, color: first }] })}
            >
              {tr("+ Add rule")}
            </button>
          </div>
        </div>
      )}
    </>
  );
}
