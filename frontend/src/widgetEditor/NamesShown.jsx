import { useMemo } from "react";
import { ownColor, shownColor } from "../charts/style";
import ColorField from "../looks/ColorField";
import { useTr } from "../widgetEditorCopy";
import HowMany from "../charts/HowMany";
import { useLanguage } from "../simple/language";
import { namesShown } from "../widgetNames";
import { st } from "./styles";
import { REST_GREY } from "./fields";

/** How many names a widget shows, what becomes of the others, and the colour of the piece they are together in. */
export function NamesShown({ widgetType, chartType, widgetConfig, setWidgetConfig, data }) {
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
              <ColorField value={shownColor(own) || REST_GREY} style={st.swatch}
                onChange={(hex) => set({ seriesColors: { ...others, Other: hex } })}
              />
            </label>
            {own && <button style={st.addSmallBtn} onClick={() => set({ seriesColors: Object.keys(others).length ? others : null })}>{tr("Reset")}</button>}
          </div>
        )}
      </div>
    </div>
  );
}

/** `config` for an answer whose columns have got other names: what was set for a column goes with the one in its place. */
export function renamed(config, was, now) {
  const [gone, came] = [was.filter((c) => !now.includes(c)), now.filter((c) => !was.includes(c))];
  if (!gone.length || gone.length !== came.length) return config;
  const name = (n) => came[gone.findIndex((c) => c.toLowerCase() === String(n).toLowerCase())] ?? n;
  const keys = (of) => Object.fromEntries(Object.entries(of).map(([k, v]) => [name(k), v]));
  const out = { ...config };
  for (const key of ["seriesColors", "columnFormats", "columnTotals"]) if (out[key]) out[key] = keys(out[key]);
  for (const key of ["labelSeries", "rightColumns", "comboBarColumns", "tipColumns"]) if (Array.isArray(out[key])) out[key] = out[key].map(name);
  for (const key of ["value_column", "comparison_column"]) if (out[key]) out[key] = name(out[key]);
  if (out.columnEncoding) out.columnEncoding = Object.fromEntries(Object.entries(out.columnEncoding).map(([k, v]) => [k, name(v)]));
  if (out.conditionalRules) out.conditionalRules = out.conditionalRules.map((r) => (r.column ? { ...r, column: name(r.column) } : r));
  if (out._visual?.columnDisplayNames) out._visual = { ...out._visual, columnDisplayNames: keys(out._visual.columnDisplayNames) };
  return JSON.stringify(out) === JSON.stringify(config) ? config : out;
}
