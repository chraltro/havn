import { $locale } from "../words";
import { useMemo } from "react";
import Waiting from "../Waiting";
import { useDashboard } from "../DashboardContext";
import { themed } from "../simple/themes";
import WidgetFigure, { WidgetNotes } from "../WidgetFigure";
import { useSize } from "../charts/useSize";
import { dated } from "../widgetSource";
import { surface, unitsNote, withUnits } from "../charts/style";
import WidgetContent, { isStill, standsBare } from "../WidgetContent";
import { useProjectCurrency } from "../useProjectCurrency";
import { useTr } from "../widgetEditorCopy";
import { st } from "./styles";

/** The widget in the shape and with the sizes it has on the page, as large as there is room for. */
function AsOnThePage({ size, title, dates, bare, filled, own, foot, children }) {
  const [ref, wide, tall] = useSize();
  if (!size) return <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column", overflow: "hidden", borderRadius: 6, ...own }}>{dates && <div style={st.previewTitle}>{title}<span style={st.previewDates}>{dates}</span></div>}{children}{foot}</div>;
  // Larger too, but not so large that it stops looking like the page. One that would be too small to read is scrolled.
  const scale = Math.min(1.6, wide / size.width, Math.max(0.75, tall ? tall / size.height : 1)) || 1;
  return (
    <div className="havn-widget-seen" style={st.previewRoom}>
      <div ref={ref} style={st.previewSeen}>
        <div style={{ width: size.width * scale, height: size.height * scale, flexShrink: 0 }}>
          <div data-preview-card style={{ ...st.previewCard, ...size, ...(bare ? { border: "none", ...(filled ? {} : { background: "none" }) } : {}), ...own, transform: scale !== 1 ? `scale(${scale})` : undefined }}>
            {title && <div style={st.previewTitle}><span className="havn-tile-name"><span>{title}</span>{dates && <span style={st.previewDates}>{dates}</span>}</span></div>}
            <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column", overflow: "hidden" }}>{children}</div>
            {foot}
          </div>
        </div>
      </div>
    </div>
  );
}

export function PreviewArea({ previewing, previewError, previewData, widgetType, chartType, widgetConfig, title, tile, size, mode, hasTable, hasColumns }) {
  const tr = useTr();
  const currency = useProjectCurrency();
  const data = useMemo(() => previewData && { currency, ...previewData }, [previewData, currency]);
  const widget = useMemo(() => ({ widget_type: widgetType, chart_type: chartType, config: widgetConfig, title }), [widgetType, chartType, widgetConfig, title]);
  // The font and the colors the dashboard stands on, without the color of the page around the cards.
  const { dashboard } = useDashboard();
  const own = useMemo(() => {
    const { background, ...look } = themed(dashboard?.theme) ?? {};
    return { ...look, ...surface(widgetConfig?.bgColor) };
  }, [dashboard?.theme, widgetConfig?.bgColor]);
  if (isStill(widget)) return <AsOnThePage size={size} title={widgetType === "divider" ? "" : title} bare={standsBare(widget)} filled={!!widgetConfig?.bgColor} own={own}><WidgetContent widget={widget} /></AsOnThePage>;
  if (previewing && !previewData) return <div style={st.previewCenter}>{tr("Running query...")}</div>;
  if (previewError) return <div style={{ ...st.previewCenter, color: "var(--havn-red)" }}>{previewError}</div>;

  if (!previewData) {
    if (mode === "visual" && !hasTable) return <div style={st.previewCenter}>{tr("Pick a table to get started")}</div>;
    if (mode === "visual" && !hasColumns) return <div style={st.previewCenter}>{tr("Now select some columns")}</div>;
    if (mode === "sql") return <div style={st.previewCenter}>{tr("Write a query and press Ctrl+Enter")}</div>;
    return <div style={st.previewCenter}><Waiting label={tr("Loading")} /></div>;
  }

  const { columns, rows } = previewData;
  const units = widgetType === "table" ? null : unitsNote(withUnits({ ...widgetConfig, ...previewData.written }), title, $locale());
  const shownRows = previewData.row_count ?? rows?.length ?? 0;
  const { widget: shown, dates } = dated(widget, tile, null);
  return (
    <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column", overflow: "hidden", opacity: previewing ? 0.6 : 1, transition: "opacity 0.15s" }} aria-busy={previewing}>
      <AsOnThePage size={size} title={title} dates={[units, dates].filter(Boolean).join(", ")} own={own}>
        <WidgetFigure widget={widget} tile={tile} />
        <WidgetContent widget={shown} data={data} />
        <WidgetNotes widget={widget} tile={tile} />
      </AsOnThePage>
      <div style={st.previewMeta}>
        {shownRows === 1 ? tr("1 row") : tr("{n} rows", { n: shownRows })}, {columns?.length === 1 ? tr("1 column") : tr("{n} columns", { n: columns?.length ?? 0 })}
        {previewData.truncated && <span style={{ color: "var(--havn-yellow)", marginLeft: 8 }}>{tr("(truncated)")}</span>}
        {previewData.undated && widgetConfig?.periodColumn && <span role="note" style={{ color: "var(--havn-yellow)", marginLeft: 8 }}>{tr("The period of the dashboard is not used here: the query gives no {col} outside its steps.", { col: widgetConfig.periodColumn })}</span>}
        {size && <span style={{ marginLeft: 8 }}>{tr("Shown in the shape it has on the page.")}</span>}
      </div>
    </div>
  );
}
