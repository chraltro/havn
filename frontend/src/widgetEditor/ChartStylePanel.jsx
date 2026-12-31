import { useState } from "react";
import { splitBy } from "../charts/columns";
import { DARK, LIGHT } from "../charts/shared";
import { isPattern, ownColor, seenThrough, shownColor, stepColors } from "../charts/style";
import { boxSays, coloured, oneEach, standing, uses } from "../charts/settings";
import { DEFAULT_COLOR } from "../charts/rules";
import { clickable } from "../a11y";
import UnitNumber, { useUnitWord } from "../UnitNumber";
import { dressed, useBrand } from "../charts/brand";
import ColorField from "../looks/ColorField";
import SeeThrough from "../looks/SeeThrough";
import ValueColors from "../looks/ValueColors";
import { useLanguage } from "../simple/language";
import { useTr } from "../widgetEditorCopy";
import { DateFormat, NumberFormat, Pattern } from "../NumberFormat";
import { MapFields } from "./MapFields";
import { st } from "./styles";
import { CurrencyField, named, PlainColor, REST_GREY } from "./fields";

/** How the choice of colours that follow the number looks among the others here. */
const SCALE_LOOK = {
  row: { className: "hv-steps-of" },
  select: { style: st.select },
  input: { style: st.input },
  swatch: { style: st.swatch },
  button: { style: st.addSmallBtn },
};

/** What the numbers on a chart are written as when nobody has chosen. */
const usualLabel = (chartType) => (chartType === "pie" || chartType === "donut" ? "both" : "value");

/** Which columns of a waterfall stand on the ground as a total, and are not one more addition or deduction. */
export function TotalBars({ chartType, widgetConfig, setWidgetConfig, data }) {
  const tr = useTr();
  if (chartType !== "waterfall" || !data?.columns?.length) return null;
  const chosen = widgetConfig?.totalBars || [];
  const names = [...new Set([...coloured(chartType, data.columns, data.rows || []), ...chosen])];
  if (!names.length) return null;
  const set = (name, on) => setWidgetConfig({ ...widgetConfig, totalBars: on ? [...chosen, name] : chosen.filter((n) => n !== name) });
  return (
    <div style={st.section}>
      <div style={st.sectionTitle2}>{tr("Show as a total")}</div>
      <p style={{ ...st.aggNote, margin: "0 0 6px" }}>{tr("A total stands on the ground, and the next ones are added to it. A first or last one that is called a total or a result is one already.")}</p>
      <div style={{ maxHeight: 180, overflowY: "auto" }}>
        {names.map((name) => (
          <label key={name} style={{ ...st.check, marginBottom: 4 }}>
            <input type="checkbox" checked={chosen.includes(name)} onChange={(e) => set(name, e.target.checked)} />
            <span>{name}</span>
          </label>
        ))}
      </div>
    </div>
  );
}

export function ChartStylePanel({ chartType, widgetConfig, setWidgetConfig, previewData }) {
  const tr = useTr();
  const locale = useLanguage(undefined) ?? "en";
  const brand = useBrand();
  // Only what changes something on a chart of this type.
  const has = (...some) => some.some((setting) => uses(chartType, setting));
  const { columns: names = [], rows = [] } = previewData || {};
  const follows = names.length > 0 && oneEach(chartType, names, rows, widgetConfig.columnEncoding, widgetConfig._visual?.readAs);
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
  // How the numbers on the value axis are written, so that a number is typed as it is read there.
  const written = { ...widgetConfig, ...previewData?.written, ...(isPattern(widgetConfig.axisFormat) ? { numberFormat: widgetConfig.axisFormat } : {}) };
  const unit = useUnitWord(written);
  const numbers = has("columns", "right") && previewData?.columns ? coloured(chartType, previewData.columns, previewData.rows || []) : [];
  const labelled = has("labelSeries") && previewData?.columns
    ? coloured(chartType, previewData.columns, previewData.rows || [], widgetConfig.columnEncoding, widgetConfig._visual?.readAs).filter((n) => n !== previewData.tile?.rest)
    : [];
  // What a mark can say besides the numbers that are drawn.
  const split = previewData?.columns && !previewData.tile?.form
    ? splitBy(chartType, previewData.columns, previewData.rows || [], widgetConfig.columnEncoding, widgetConfig._visual?.readAs)
    : null;
  const tips = boxSays(chartType, "columns") && previewData?.columns && !previewData.tile?.form ? previewData.columns : [];
  const tipped = (widgetConfig.tipColumns || []).filter((c) => tips.includes(c));
  const canTip = tips.length > 2 && !split;
  const inBox = canTip || boxSays(chartType, "share") || boxSays(chartType, "total");
  const asColumns = !has("columns") ? [] : widgetConfig.comboBarColumns?.length ? widgetConfig.comboBarColumns : numbers.slice(0, 1);
  // A saved answer says itself what is read where.
  const onRight = has("right") && numbers.length > 1 && !previewData?.tile?.form ? numbers.filter((n) => !asColumns.includes(n)) : [];

  return (
    <div>
      {/* Background */}
      {sectionHeader("background", "Background")}
      {openSections.background && (
        <div style={{ ...st.foldBody, flexDirection: "row", alignItems: "center" }}>
          <PlainColor label={tr("Background")} value={widgetConfig.bgColor} usual="#1e1e2e" of={["[data-preview-card]", "backgroundColor"]} onChange={(bgColor) => upd({ bgColor })} />
        </div>
      )}

      {has("map") && sectionHeader("map", "Map")}
      {has("map") && openSections.map && <MapFields config={widgetConfig} upd={upd} />}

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
          {follows && (
            <ValueColors
              value={widgetConfig.valueColors}
              locale={locale}
              look={SCALE_LOOK}
              onChange={(valueColors) => upd({ valueColors })}
            />
          )}
          {has("through") && (
            <SeeThrough locale={locale} value={seenThrough(widgetConfig)} onChange={(seeThrough) => upd({ seeThrough })} />
          )}
        </div>
      )}

      {/* Series Colors */}
      {previewData?.columns?.length > 0 && (() => {
        const names = previewData.tile?.labels || {};
        // The steps of a waterfall are drawn by what they do, until one of them is given a colour.
        const steps = chartType === "waterfall";
        const alone = steps
          ? { names: coloured(chartType, previewData.columns, previewData.rows || [], widgetConfig.columnEncoding, widgetConfig._visual?.readAs) }
          : standing(chartType, previewData.columns, previewData.rows || [], widgetConfig.columnEncoding, widgetConfig._visual?.readAs);
        const yCols = steps ? [] : alone ? [alone.series] : coloured(chartType, previewData.columns, previewData.rows || [], widgetConfig.columnEncoding, widgetConfig._visual?.readAs).filter((n) => n !== previewData.tile?.rest);
        const palette = brand?.palette?.length ? brand.palette.map(shownColor) : document.documentElement.style.colorScheme === "light" ? LIGHT : DARK;
        if (yCols.length === 0 && !steps) return null;
        const own = widgetConfig.seriesColors || {};
        const apart = alone ? alone.names.filter((n) => ownColor(widgetConfig, n)) : [];
        const left = alone ? alone.names.filter((n) => !apart.includes(n)) : [];
        const usual = (col, i) => (alone && col !== alone.series && shownColor(ownColor(widgetConfig, alone.series))) || palette[i % palette.length];
        return (
          <>
            {sectionHeader("seriesColors", "Series Colors")}
            {openSections.seriesColors && (
              <div style={{ ...st.foldBody, maxHeight: 340, overflowY: "auto" }}>
                {steps && [["up", tr("Increase")], ["down", tr("Decrease")], ["total", tr("Total")]].map(([step, called]) => (
                  <div key={`step ${step}`} style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span style={{ fontSize: 12, color: "var(--havn-text)", flex: 1 }}>{called}</span>
                    <ColorField
                      aria-label={called}
                      value={shownColor(stepColors(dressed(widgetConfig, brand))[step]) || REST_GREY}
                      style={st.swatch}
                      onChange={(hex) => upd({ stepColors: { ...widgetConfig.stepColors, [step]: hex } })}
                    />
                  </div>
                ))}
                {[...yCols, ...apart].map((col, i) => {
                  const all = alone && col === alone.series;
                  const called = all ? tr("All bars") : names[col] || col;
                  return (
                    <div key={col} style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <span style={{ fontSize: 12, color: "var(--havn-text)", flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={called}>{called}</span>
                      <ColorField
                        aria-label={called}
                        value={shownColor(ownColor(widgetConfig, col)) || usual(col, alone ? 0 : i)}
                        style={st.swatch}
                        onChange={(hex) => upd({ seriesColors: { ...own, [col]: hex } })}
                      />
                      {alone && !all && (
                        <button
                          style={st.removeBtn}
                          title={tr("Remove")}
                          aria-label={`${tr("Remove")} ${called}`}
                          onClick={() => upd({ seriesColors: Object.fromEntries(Object.entries(own).filter(([k]) => k.toLowerCase() !== col.toLowerCase())) })}
                        >&times;</button>
                      )}
                    </div>
                  );
                })}
                {left.length > 0 && (
                  <select aria-label={tr("+ Give one bar its own color")} style={st.select} value="" onChange={(e) => upd({ seriesColors: { ...own, [e.target.value]: DEFAULT_COLOR } })}>
                    <option value="">{tr("+ Give one bar its own color")}</option>
                    {left.map((n) => <option key={n} value={n}>{n}</option>)}
                  </select>
                )}
                {(Object.keys(own).length > 0 || widgetConfig.stepColors) && (
                  <button
                    style={st.addSmallBtn}
                    onClick={() => upd({ seriesColors: null, stepColors: null })}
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
              <label style={st.fieldLabel}>{tr("Y-axis min")}{unit}</label>
              <UnitNumber config={written} aria-label={tr("Y-axis min")} style={st.input} value={widgetConfig.yMin} onChange={(yMin) => upd({ yMin })} placeholder={tr("Auto")} />
            </div>
            <div style={{ flex: 1 }}>
              <label style={st.fieldLabel}>{tr("Y-axis max")}{unit}</label>
              <UnitNumber config={written} aria-label={tr("Y-axis max")} style={st.input} value={widgetConfig.yMax} onChange={(yMax) => upd({ yMax })} placeholder={tr("Auto")} />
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
          {has("axisFormat") && (
            <div>
              <span style={st.fieldLabel}>{tr("Numbers on the axis")}</span>
              <select aria-label={tr("Numbers on the axis")} style={st.select} value={isPattern(widgetConfig.axisFormat) ? "own" : ""} onChange={(e) => upd({ axisFormat: e.target.value ? "#,##0" : undefined })}>
                <option value="">{tr("As the other numbers")}</option>
                <option value="own">{tr("A pattern of your own")}</option>
              </select>
              {isPattern(widgetConfig.axisFormat) && <Pattern st={st} value={widgetConfig.axisFormat} onChange={(axisFormat) => upd({ axisFormat })} />}
            </div>
          )}
          {has("angle") && (
            <label>
              <span style={st.fieldLabel}>{tr("Names under the axis")}</span>
              <select aria-label={tr("Names under the axis")} style={st.select} value={widgetConfig.labelAngle || ""} onChange={(e) => upd({ labelAngle: e.target.value || undefined })}>
                <option value="">{tr("As there is room")}</option>
                <option value="level">{tr("Level")}</option>
                <option value="lean">{tr("Leaning")}</option>
                <option value="upright">{tr("Upright")}</option>
              </select>
            </label>
          )}
          {has("log") && (
            <label style={st.check}>
              <input type="checkbox" checked={!!widgetConfig.logScale} onChange={(e) => upd({ logScale: e.target.checked || undefined })} style={{ accentColor: "var(--havn-accent)" }} />
              {tr("Logarithmic scale")}
            </label>
          )}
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

      {/* Lines against a scale of their own */}
      {onRight.length > 0 && sectionHeader("right", "Second axis")}
      {onRight.length > 0 && openSections.right && (
        <div style={st.foldBody}>
          <span style={{ fontSize: 12, color: "var(--havn-text-secondary)" }}>{tr("These lines are read on an axis of their own on the right.")}</span>
          {onRight.map((name) => {
            const chosen = (widgetConfig.rightColumns || []).filter((c) => onRight.includes(c));
            const next = chosen.includes(name) ? chosen.filter((c) => c !== name) : [...chosen, name];
            return (
              <label key={name} style={st.check}>
                {/* Something is left to read on the left. */}
                <input type="checkbox" checked={chosen.includes(name)} disabled={next.length === numbers.length} onChange={() => upd({ rightColumns: next.length ? next : undefined })} style={{ accentColor: "var(--havn-accent)" }} />
                {name}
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
          {widgetConfig.showLegend !== false && has("legendPlace") && (
            <label>
              <span style={st.fieldLabel}>{tr("Position")}</span>
              <select aria-label={tr("Position of the legend")} style={st.select} value={widgetConfig.legendPosition || ""} onChange={(e) => upd({ legendPosition: e.target.value || undefined })}>
                <option value="">{tr("Auto")}</option>
                <option value="top">{tr("Above the chart")}</option>
                <option value="bottom">{tr("Below the chart")}</option>
                <option value="left">{tr("Left of the chart")}</option>
                <option value="right">{tr("Right of the chart")}</option>
              </select>
            </label>
          )}
        </div>
      )}

      {/* Text size */}
      {sectionHeader("textSize", "Text size")}
      {openSections.textSize && (
        <div style={st.foldBody}>
          <select
            aria-label={tr("Text size")}
            style={st.select}
            value={typeof widgetConfig.textSize === "number" ? "own" : ["small", "large", "huge"].includes(widgetConfig.textSize) ? widgetConfig.textSize : "normal"}
            onChange={(e) => upd({ textSize: e.target.value === "normal" ? undefined : e.target.value === "own" ? 9 : e.target.value })}
          >
            <option value="small">{tr("Small")}</option>
            <option value="normal">{tr("Normal")}</option>
            <option value="large">{tr("Large")}</option>
            <option value="huge">{tr("Very large")}</option>
            <option value="own">{tr("In points")}</option>
          </select>
          {typeof widgetConfig.textSize === "number" && (
            <input type="number" min={5} max={40} step={0.5} aria-label={tr("Points")} style={st.input} value={widgetConfig.textSize || ""} onChange={(e) => upd({ textSize: Number(e.target.value) })} />
          )}
        </div>
      )}

      {/* Number format */}
      {sectionHeader("numberFormat", "Number Format")}
      {openSections.numberFormat && (
        <div style={st.foldBody}>
          <NumberFormat
            st={st}
            value={{ format: widgetConfig.numberFormat, decimals: widgetConfig.decimalPrecision, units: widgetConfig.displayUnits }}
            onChange={(patch) => upd(named(patch, { format: "numberFormat", decimals: "decimalPrecision", units: "displayUnits" }))}
            currency={<CurrencyField style={{ ...st.input, width: 64, minWidth: 0, flex: 1 }} value={widgetConfig.currency} onChange={(currency) => upd({ currency })} />}
          />
        </div>
      )}

      {/* Date format */}
      {has("dates") && sectionHeader("dateFormat", "Date Format")}
      {has("dates") && openSections.dateFormat && (
        <div style={st.foldBody}>
          <DateFormat st={st} value={widgetConfig.dateFormat} onChange={(dateFormat) => upd({ dateFormat })} />
        </div>
      )}

      {/* Data labels */}
      {has("labels") && sectionHeader("dataLabels", "Data Labels")}
      {has("labels") && openSections.dataLabels && (
        <div style={st.foldBody}>
          <label style={st.check}>
            <input type="checkbox" checked={chartType === "hbar" ? widgetConfig.showDataLabels !== false : !!widgetConfig.showDataLabels} onChange={(e) => upd({ showDataLabels: e.target.checked })} style={{ accentColor: "var(--havn-accent)" }} />
            {tr("Show data labels")}
          </label>
          {has("totals") && (
            <label style={st.check}>
              <input type="checkbox" checked={!!widgetConfig.stackTotals} onChange={(e) => upd({ stackTotals: e.target.checked || undefined })} style={{ accentColor: "var(--havn-accent)" }} />
              {tr("Total on top of each stack")}
            </label>
          )}
          {widgetConfig.showDataLabels && (
            <>
              {has("labelPlace") && <div>
                <label style={st.fieldLabel}>{tr("Position")}</label>
                <div style={st.choices}>
                  {["above", "center", "below"].map(v => (
                    <label key={v} style={st.check}>
                      <input type="radio" name="dataLabelPos" checked={(widgetConfig.dataLabelPosition || (chartType === "combo" ? "below" : "above")) === v} onChange={() => upd({ dataLabelPosition: v })} style={{ accentColor: "var(--havn-accent)" }} />
                      {tr(v.charAt(0).toUpperCase() + v.slice(1))}
                    </label>
                  ))}
                </div>
              </div>}
              {has("labelSeries") && labelled.length > 1 && (
                <div>
                  <span style={st.fieldLabel}>{tr("Numbers on")}</span>
                  {labelled.map((name) => {
                    const chosen = widgetConfig.labelSeries?.length ? widgetConfig.labelSeries : labelled;
                    const next = chosen.includes(name) ? chosen.filter((n) => n !== name) : [...chosen, name];
                    return (
                      <label key={name} style={st.check}>
                        <input type="checkbox" checked={chosen.includes(name)} disabled={!next.length} onChange={() => upd({ labelSeries: labelled.every((n) => next.includes(n)) ? undefined : next })} style={{ accentColor: "var(--havn-accent)" }} />
                        {previewData.tile?.labels?.[name] || name}
                      </label>
                    );
                  })}
                </div>
              )}
              {has("labelFormat") && <div>
                <label style={st.fieldLabel}>{tr("Format")}</label>
                <select style={st.select} value={widgetConfig.dataLabelFormat || usualLabel(chartType)} onChange={(e) => upd({ dataLabelFormat: e.target.value })}>
                  <option value="value">{tr("Value")}</option>
                  <option value="percent">{tr("Percentage")}</option>
                  <option value="both">{tr("Value + %")}</option>
                </select>
              </div>}
            </>
          )}
        </div>
      )}

      {/* The box at a mark */}
      {inBox && sectionHeader("tip", "Tooltip")}
      {inBox && openSections.tip && (
        <div style={st.foldBody}>
          {[["tipShare", "Share of the whole", "share"], ["tipTotal", "Total of a stack", "total"]].filter(([, , what]) => boxSays(chartType, what)).map(([key, name]) => (
            <label key={key} style={st.check}>
              <input type="checkbox" checked={widgetConfig[key] !== false} onChange={(e) => upd({ [key]: e.target.checked ? undefined : false })} style={{ accentColor: "var(--havn-accent)" }} />
              {tr(name)}
            </label>
          ))}
          {canTip && (
            <div>
              <span style={st.fieldLabel}>{tr("Said in the box and not drawn")}</span>
              {tips.map((name) => {
                const next = tipped.includes(name) ? tipped.filter((n) => n !== name) : [...tipped, name];
                return (
                  <label key={name} style={st.check}>
                    <input type="checkbox" checked={tipped.includes(name)} disabled={next.length > tips.length - 2} onChange={() => upd({ tipColumns: next.length ? next : undefined })} style={{ accentColor: "var(--havn-accent)" }} />
                    {name}
                  </label>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Reference lines */}
      {has("lines") && sectionHeader("refLines", "Reference Lines")}
      {has("lines") && openSections.refLines && (
        <div style={st.foldBody}>
          {unit && refLines.length > 0 && <span style={st.fieldLabel}>{tr("Typed as on the axis")}{unit}</span>}
          {refLines.map((rl, idx) => (
            <div key={idx} style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <UnitNumber
                config={written}
                style={{ ...st.input, ...st.number }}
                value={rl.value}
                aria-label={`${tr("Value")}${unit}`}
                placeholder={tr("Value")}
                onChange={(value) => {
                  const updated = [...refLines];
                  updated[idx] = { ...rl, value };
                  upd({ referenceLines: updated });
                }}
              />
              <input
                style={{ ...st.input, width: 80, minWidth: 80, flex: 1 }}
                value={rl.label || ""}
                placeholder={tr("Label")}
                onChange={(e) => {
                  const updated = [...refLines];
                  updated[idx] = { ...rl, label: e.target.value };
                  upd({ referenceLines: updated });
                }}
              />
              <ColorField
                value={shownColor(rl.color) || "#ef4444"}
                style={{ ...st.swatch, width: 28 }}
                onChange={(hex) => {
                  const updated = [...refLines];
                  updated[idx] = { ...rl, color: hex };
                  upd({ referenceLines: updated });
                }}
              />
              <select
                style={{ ...st.filterOpSelect, width: 92 }}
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
          {unit && widgetConfig.referenceBands?.length > 0 && <span style={st.fieldLabel}>{tr("Typed as on the axis")}{unit}</span>}
          {(widgetConfig.referenceBands || []).map((band, idx) => (
            <div key={idx} style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <UnitNumber
                config={written}
                style={{ ...st.input, ...st.number }}
                value={band.from}
                aria-label={`${tr("From")}${unit}`}
                placeholder={tr("From")}
                onChange={(from) => {
                  const updated = [...(widgetConfig.referenceBands || [])];
                  updated[idx] = { ...band, from };
                  upd({ referenceBands: updated });
                }}
              />
              <span style={{ fontSize: 11, color: "var(--havn-text-secondary)" }}>–</span>
              <UnitNumber
                config={written}
                style={{ ...st.input, ...st.number }}
                value={band.to}
                aria-label={`${tr("To")}${unit}`}
                placeholder={tr("To")}
                onChange={(to) => {
                  const updated = [...(widgetConfig.referenceBands || [])];
                  updated[idx] = { ...band, to };
                  upd({ referenceBands: updated });
                }}
              />
              <input
                style={{ ...st.input, width: 80, minWidth: 80, flex: 1 }}
                value={band.label || ""}
                placeholder={tr("Label")}
                onChange={(e) => {
                  const updated = [...(widgetConfig.referenceBands || [])];
                  updated[idx] = { ...band, label: e.target.value };
                  upd({ referenceBands: updated });
                }}
              />
              <ColorField
                value={band.color || "#6366f1"}
                style={{ ...st.swatch, width: 28 }}
                onChange={(hex) => {
                  const updated = [...(widgetConfig.referenceBands || [])];
                  updated[idx] = { ...band, color: hex };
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
