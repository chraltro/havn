import { $locale } from "./words";
import React, { useContext, useState, useRef, useEffect } from "react";
import { createPortal } from "react-dom";
import { useDismiss, inWindow } from "./a11y";
import { filterOf } from "./filters/onPage";
import Waiting from "./Waiting";
import { clicksOf, useDashboard } from "./DashboardContext";
import { Enlarged, OnPageContext, useOnPage } from "./charts/onPage";
import { isSet } from "./filters/words";
import { api } from "./api";
import MarkRows from "./MarkRows";
import { MarkContext } from "./charts/marks";
import { doesNotFollow } from "./relations/why";
import WidgetContent, { headings, isStill, standsBare } from "./WidgetContent";
import { asLeft, leave, PaperContext } from "./print/onPaper";
import { TableTools } from "./table/TableToolbar";
import { plainName } from "./plainName";
import { surface, unitsNote, withUnits } from "./charts/style";
import { clickOf } from "./WidgetInteractions";
import { drillSteps, openedWidget, stepText } from "./widgetDrill";
import WidgetFigure, { WidgetNotes } from "./WidgetFigure";
import { canTakeLook } from "./widgetLook";
import { csvText, fileName, saveFile } from "./csv";
import { datesOf, describedBy, hasQuery, drawnInstead, plainError, widgetName } from "./widgetSource";

function exportWidgetCSV(widget, data) {
  if (!data?.columns || !data?.rows) return;
  saveFile(fileName(widget.title || data.tile?.title || "data"), csvText(headings(data.columns, widget.config), data.rows));
}

function timeAgo(dateStr) {
  if (!dateStr) return "";
  const now = new Date();
  const d = new Date(dateStr);
  const seconds = Math.floor((now - d) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

// ---------------------------------------------------------------------------
// Widget Component
// ---------------------------------------------------------------------------

export default function DashboardWidget({
  widget: saved,
  onEdit,
  onDuplicate,
  onCopyLook,
  onRelations,
  // The other pages of the dashboard, and how to go to one.
  pages,
  onPage,
  onDelete,
  onMoveStart,
  onTitleChange,
  style,
}) {
  const paper = useContext(PaperContext);
  const { editMode: changing, widgetData, refreshWidget, setCrossFilter, crossFilters, updateWidget, dashboard, showToast, readOnly, globalFilters, parameters, period } = useDashboard();
  // On paper there is nothing to press.
  const editMode = changing && !paper;
  const widget = describedBy(saved, widgetData[saved.id]?.tile, !!widgetData[saved.id]?.error);
  const dates = datesOf(widgetData[saved.id]?.tile, $locale(), widgetData[saved.id]);
  const units = widget.widget_type === "table" ? null : unitsNote(withUnits({ ...widget.config, ...widgetData[saved.id]?.written }), widgetName(widget, widgetData[saved.id]?.tile?.title), $locale());
  const instead = drawnInstead(saved, widgetData[saved.id]?.tile);
  const [showMenu, setShowMenu] = useState(false);
  const [editingTitle, setEditingTitle] = useState(false);
  const [titleValue, setTitleValue] = useState(widget.title || "");
  const [isWidgetFullscreen, setIsWidgetFullscreen] = useState(false);
  const [drillPath, setDrillPath] = useState(() => (paper && asLeft.get(saved.id)?.path) || []); // the marks that were pressed, one after the other
  const [drillData, setDrillData] = useState(() => (paper && asLeft.get(saved.id)?.opened) || null);
  useEffect(() => { if (!paper) leave(saved.id, { path: drillPath, opened: drillData }); }, [drillPath, drillData]); // eslint-disable-line react-hooks/exhaustive-deps
  const menuRef = useRef(null);
  const menuButtonRef = useRef(null);
  // The places in the title bars for a table's own button.
  const [slot, setSlot] = useState(null);
  const [wideSlot, setWideSlot] = useState(null);
  const rawData = widgetData[widget.id];
  const data = drillPath.length && drillData ? drillData : rawData;
  const drawn = openedWidget(widget, drillPath.length ? drillData?.drill : null, drillData?.rows?.length);

  // Close widget fullscreen on Escape. Capture phase and stopPropagation, so
  // the canvas's own Escape shortcut (leave edit mode) never sees this one.
  useEffect(() => {
    if (!isWidgetFullscreen) return;
    const handler = (e) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      setIsWidgetFullscreen(false);
    };
    document.addEventListener("keydown", handler, true);
    return () => document.removeEventListener("keydown", handler, true);
  }, [isWidgetFullscreen]);

  useDismiss(showMenu, () => setShowMenu(false), [menuRef, menuButtonRef], menuButtonRef);

  // Refresh on mount if no data. A published page asks for all of its widgets itself.
  useEffect(() => {
    if (!readOnly && hasQuery(widget) && !data) {
      refreshWidget(widget.id);
    }
  }, [widget.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const isLoading = data?.loading;
  const hasError = data?.error;
  const hasData = data && data.columns && data.rows;

  // Published views run only saved queries with declared filters, so chart
  // clicks (drill-down, cross-filter) are an editor feature.
  const clicked = clickOf(widget);
  const handleChartClick = (column, value, also) => {
    if (column && value !== undefined && clicked !== "none") {
      if (clicked === "drill") {
        if (drillPath.length < Math.max(steps.length, 1)) setDrillPath([...drillPath, { column, value }]);
      } else {
        setCrossFilter(widget.id, column, value, also);
      }
    }
  };

  // Asked again when the chart itself has new numbers: another filter, another period or a refresh.
  const steps = drillSteps(widget);
  const stepKey = JSON.stringify(steps);
  useEffect(() => {
    if (paper) return undefined;
    if (!drillPath.length || !dashboard) {
      setDrillData(null);
      return undefined;
    }
    let gone = false;
    const click = crossFilters.length ? clicksOf(crossFilters) : undefined;
    // Without steps to open into, the chart shows only what was pressed.
    const [{ column, value }] = drillPath;
    const filters = steps.length ? globalFilters : { ...globalFilters, [column]: value };
    setDrillData((was) => (was ? { ...was, loading: true } : { loading: true }));
    api.queryWidget(dashboard.id, widget.id, filters, parameters, period, { click, drill: steps.length ? drillPath : undefined })
      .then((result) => { if (!gone) setDrillData({ ...result, loading: false, error: result.error || null, _fetchedAt: result.read_at || new Date().toISOString(), _queryDuration: result.duration_ms }); })
      .catch((e) => { if (!gone) setDrillData({ columns: [], rows: [], row_count: 0, loading: false, error: e.message || "Failed to load drill-down data" }); });
    return () => { gone = true; };
  }, [drillPath, stepKey, rawData?._fetchedAt]); // eslint-disable-line react-hooks/exhaustive-deps

  // What the viewer has picked that this widget does not follow.
  const unfiltered = !hasError && (data?.unfiltered?.length ? data.unfiltered : data?.tile?.unfiltered) || [];
  const label = (column) => dashboard?.filters?.find((f) => f.column === column)?.label || plainName(column);
  const stays = doesNotFollow($locale(), unfiltered, data?.why ?? data?.tile?.why, label);
  const pressed = crossFilters.some((c) => c.sourceWidgetId === saved.id);
  const pageOf = useOnPage(crossFilters.filter((c) => c.sourceWidgetId === saved.id).map((c) => c.value), crossFilters.length > 0 || Object.values(globalFilters || {}).some(isSet));

  const own = surface(widget.config?.bgColor);
  const name = widgetName(widget, data?.tile?.title ?? filterOf(widget, dashboard?.filters)?.label);
  // A line, a note, a picture without a title and a filter have a title bar only while they can be moved and changed.
  const titled = editMode || !isStill(widget) || (widget.title && !["divider", "filter"].includes(widget.widget_type));

  // Someone who only reads the dashboard can still take the numbers with them.
  const asks = hasQuery(widget) && !readOnly;
  const items = [
    editMode && ["Edit", () => onEdit?.(saved)],
    asks && ["Refresh", () => refreshWidget(widget.id, { fresh: true })],
    editMode && ["Duplicate", () => onDuplicate?.(saved)],
    editMode && onCopyLook && canTakeLook(widget) && ["Copy the look", () => onCopyLook(saved)],
    editMode && [widget.config?.locked ? "Unlock" : "Lock", () => updateWidget(widget.id, { config: { ...saved.config, locked: !saved.config?.locked } })],
    asks && hasData && !hasError && ["Export CSV", () => { exportWidgetCSV(widget, data); showToast?.("CSV exported", "success"); }],
    editMode && ["Delete", () => onDelete?.(saved), true],
  ].filter(Boolean);

  // What the card of a mark offers besides the numbers. The marks of a chart that has been opened are of another query.
  const [rowsOf, setRowsOf] = useState(null);
  const marks = readOnly || editMode || paper || drillPath.length ? null : (column, value, called) => [
    { label: "Show the rows behind", run: () => setRowsOf({ column, value, name: called }) },
    ...(pages || []).map((p) => ({ label: `Open ${p.name} with this`, run: () => {
      if (!crossFilters.some((c) => c.sourceWidgetId === saved.id && c.column === column && c.value === value)) setCrossFilter(saved.id, column, value);
      onPage(p.id);
    } })),
  ];

  const picture = hasData && (
    <OnPageContext.Provider value={pageOf}>
    <MarkContext.Provider value={marks}>
      <WidgetFigure widget={drawn} tile={data.tile} />
      <WidgetContent widget={drawn} data={data} onPick={readOnly || editMode || clicked === "none" ? undefined : handleChartClick} />
      <WidgetNotes widget={drawn} tile={data.tile} />
    </MarkContext.Provider>
    </OnPageContext.Provider>
  );
  const path = drillPath.length > 0 && (
    <div style={st.drillBreadcrumb}>
      {!paper && <button style={st.drillBreadcrumbBtn} onClick={() => setDrillPath([])}>All</button>}
      {drillPath.map((mark, i) => (
        <React.Fragment key={i}>
          <span style={{ color: "var(--havn-text-secondary)", fontSize: 11 }}>&rsaquo;</span>
          {i < drillPath.length - 1
            ? <button style={st.drillBreadcrumbBtn} onClick={() => setDrillPath(drillPath.slice(0, i + 1))}>{stepText(mark)}</button>
            : <span style={{ fontSize: 11, color: "var(--havn-text)", fontWeight: 500 }}>{stepText(mark)}</span>}
        </React.Fragment>
      ))}
    </div>
  );

  return (
    <div
      className="havn-has-table-tools"
      style={{
        ...st.container,
        ...style,
        border: hasError ? "1px solid var(--havn-red)" : pressed ? "1px solid var(--havn-accent)" : "1px solid var(--havn-border)",
        "--hv-page": "var(--havn-bg-secondary, var(--havn-bg))",
        ...own,
        ...(standsBare(widget) && !editMode ? { border: "none", boxShadow: "none", ...(own ? {} : { background: "none" }) } : {}),
      }}
    >
      {titled && <div style={paper ? st.titlePaper : st.titleBar}>
        <div
          style={{ ...(paper ? st.namePaper : st.dragHandle), ...(editMode && onMoveStart ? { cursor: "grab", touchAction: "none" } : {}) }}
          onPointerDown={editMode && !editingTitle ? onMoveStart : undefined}
          title={editMode && !editingTitle && onMoveStart ? "Drag to move" : undefined}
        >
          {editMode && !editingTitle && onMoveStart && <span style={st.gripIcon}>⠿</span>}
          {editingTitle ? (
            <input
              style={st.titleInput}
              value={titleValue}
              onChange={(e) => setTitleValue(e.target.value)}
              onBlur={() => {
                setEditingTitle(false);
                if (titleValue.trim().length > 0 && titleValue.trim() !== (widget.title || "")) {
                  updateWidget(widget.id, { title: titleValue.trim() });
                } else {
                  setTitleValue(widget.title || "");
                }
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") e.target.blur();
                if (e.key === "Escape") { setTitleValue(widget.title || ""); setEditingTitle(false); }
              }}
              autoFocus
              onFocus={(e) => e.target.select()}
              onClick={(e) => e.stopPropagation()}
              onPointerDown={(e) => e.stopPropagation()}
            />
          ) : (
            <span
              style={paper ? st.wholeTitle : st.title}
              onDoubleClick={editMode ? () => { setTitleValue(widget.title || ""); setEditingTitle(true); } : undefined}
              title={name}
            >
              {name}
            </span>
          )}
          {units && !editingTitle && <span style={st.dates}>{units}</span>}
          {dates && !editingTitle && (
            <span style={st.dates} title="The dates this figure is added up over: the dashboard's period, or a date filter above">
              {dates}
            </span>
          )}
          {!hasError && data?.undated && !editingTitle && (
            <span style={st.dates} title={`The query gives no ${widget.config?.periodColumn} for the period to be read against`}>Not by period</span>
          )}
          {unfiltered.length > 0 && !editingTitle && (
            onRelations
              ? <button type="button" className="havn-noprint" style={{ ...st.dates, ...st.badge }} title={`${stays} See the relations between tables.`} onClick={(e) => { e.stopPropagation(); onRelations(stays); }}>Not filtered</button>
              : <span style={st.dates} title={stays}>Not filtered</span>
          )}
          {widget.config?.locked && !paper && <span title="Locked" style={{ fontSize: 12, opacity: 0.5, marginLeft: 4 }}>&#x1F512;</span>}
        </div>
        {!paper && <div style={st.actions}>
          {isLoading && <span style={st.spinner}>↻</span>}
          <span ref={setSlot} />
          <button
            style={st.menuBtn}
            onClick={() => setIsWidgetFullscreen(true)}
            title="Expand to fullscreen (Escape to close)"
            onMouseEnter={(e) => { e.currentTarget.style.background = "var(--havn-bg)"; e.currentTarget.style.color = "var(--havn-text)"; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = "none"; e.currentTarget.style.color = "var(--havn-text-secondary)"; }}
          >
            ↗
          </button>
          {items.length > 0 && (
            <button
              ref={menuButtonRef}
              style={st.menuBtn}
              onClick={() => setShowMenu(!showMenu)}
              title={`Widget menu: ${items.map(([name]) => name).join(", ")}`}
              aria-haspopup="true"
              aria-expanded={showMenu}
              onMouseEnter={(e) => { e.currentTarget.style.background = "var(--havn-bg)"; e.currentTarget.style.color = "var(--havn-text)"; }}
              onMouseLeave={(e) => { e.currentTarget.style.background = "none"; e.currentTarget.style.color = "var(--havn-text-secondary)"; }}
            >
              ⋮
            </button>
          )}
          {showMenu && items.length > 0 && (
            <div ref={(el) => { menuRef.current = el; inWindow(el); }} style={st.menu}>
              {items.map(([name, act, removes]) => (
                <button
                  key={name}
                  style={removes ? { ...st.menuItem, color: "var(--havn-red)" } : st.menuItem}
                  onClick={() => { setShowMenu(false); act(); }}
                  onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-bg-secondary, rgba(128,128,128,0.1))"}
                  onMouseLeave={(e) => e.currentTarget.style.background = "none"}
                >
                  {name}
                </button>
              ))}
            </div>
          )}
        </div>}
      </div>}

      {/* Drill-down breadcrumb */}
      {path}

      {/* Content */}
      <div style={unfiltered.length ? { ...st.content, opacity: 0.55 } : st.content} onDoubleClick={editMode && onEdit ? () => onEdit(saved) : undefined}>
        {isLoading && !hasData && (
          <div style={st.skeleton}>
            <div style={st.skelBar} /><div style={{ ...st.skelBar, width: "60%" }} /><div style={{ ...st.skelBar, width: "80%" }} />
          </div>
        )}

        {hasError && !isLoading && (
          <div style={st.center}>
            <div style={{ ...st.error, fontSize: 13 }}>{plainError(data.error)}</div>
            {!paper && (
              <button
                style={st.retryBtn}
                onClick={() => refreshWidget(widget.id, { fresh: true })}
              >
                Retry
              </button>
            )}
          </div>
        )}

        {!isLoading && !hasError && !hasData && isStill(widget) && <WidgetContent widget={widget} named={!titled} />}

        {!isLoading && !hasError && !hasData && !isStill(widget) && !hasQuery(widget) && (
          <div style={st.center}>
            {editMode ? (
              <>
                <span style={{ opacity: 0.5, fontSize: 22 }}>+</span>
                <span style={{ opacity: 0.5, fontSize: 13 }}>No query configured</span>
                <span style={{ opacity: 0.35, fontSize: 11 }}>Click ⋮ &gt; Edit to set up this widget</span>
              </>
            ) : (
              <span style={{ opacity: 0.25, fontSize: 12 }}>Not configured</span>
            )}
          </div>
        )}

        {hasData && !hasError && data.rows.length === 0 && (
          <div style={st.center}>
            <span style={{ opacity: 0.4, fontSize: 13 }}>{widget.config?.emptyStateMessage || "No data available"}</span>
          </div>
        )}
        {hasData && !hasError && stays && <p style={st.instead}>{stays}</p>}
        {instead && hasData && !hasError && data.rows.length > 0 && <p style={st.instead}>{instead}</p>}
        {hasData && !hasError && data.tile?.caveat && <p style={st.instead}>{data.tile.caveat}</p>}
        {hasData && !hasError && data.rows.length > 0 && <TableTools.Provider value={slot}>{picture}</TableTools.Provider>}
      </div>

      {/* Footer — row count + freshness + slow query warning, for whoever edits, or for all where the dashboard says so */}
      {hasData && data.row_count > 0 && (widget.position?.h || 4) >= 3 && (editMode || dashboard?.settings?.showFooters) && (
        <div style={st.footer}>
          <span>{data.row_count} row{data.row_count !== 1 ? "s" : ""}</span>
          {data._fetchedAt && <span>· {timeAgo(data._fetchedAt)}</span>}
          {!readOnly && data._queryDuration > 2000 && (
            <span style={{ marginLeft: "auto", color: own ? "inherit" : "var(--havn-yellow)", fontWeight: 500 }} title={`Query took ${(data._queryDuration / 1000).toFixed(1)}s`}>
              {"\u26A0"} {(data._queryDuration / 1000).toFixed(1)}s
            </span>
          )}
        </div>
      )}

      {/* Resize handle (edit mode only, hidden for locked widgets) */}
      {editMode && onMoveStart && !widget.config?.locked && (
        <div className="dashboard-resize-handle" style={st.resizeHandle}>
          ⌟
        </div>
      )}

      {/* Per-widget fullscreen overlay */}
      {isWidgetFullscreen && (
        <div style={st.widgetFullscreenOverlay}>
          <div style={st.widgetFullscreenHeader}>
            <span style={{ fontSize: 16, fontWeight: 600, color: "var(--havn-text)" }}>{name}</span>
            {stays && <span style={{ fontSize: 13, color: "var(--havn-text-secondary)" }}>{stays}</span>}
            <span ref={setWideSlot} style={{ marginLeft: "auto" }} />
            <button
              style={st.widgetFullscreenClose}
              onClick={() => setIsWidgetFullscreen(false)}
              title="Close (Escape)"
              aria-label="Close fullscreen"
            >
              ×
            </button>
          </div>
          {path}
          <div style={st.widgetFullscreenContent}>
            {hasData && !hasError && data.rows.length === 0 && (
              <div style={st.center}>
                <span style={{ opacity: 0.4, fontSize: 14 }}>{widget.config?.emptyStateMessage || "No data available"}</span>
              </div>
            )}
            {hasData && !hasError && data.rows.length > 0 && <Enlarged.Provider value={Math.max(1, Math.min(2, window.innerWidth / 1100, window.innerHeight / 620))}><TableTools.Provider value={wideSlot}>{picture}</TableTools.Provider></Enlarged.Provider>}
            {isLoading && !hasData && (
              <div style={st.center}><Waiting /></div>
            )}
            {hasError && !isLoading && (
              <div style={st.center}>
                <div style={{ ...st.error, fontSize: 14 }}>{plainError(data.error)}</div>
              </div>
            )}
            {!isLoading && !hasError && !hasData && isStill(widget) && <WidgetContent widget={widget} />}
          </div>
        </div>
      )}
      {rowsOf && createPortal(
        <MarkRows
          dashboardId={dashboard.id} widget={saved} title={name} mark={rowsOf} onClose={() => setRowsOf(null)}
          ask={{ filters: globalFilters, parameters, period, click: crossFilters.length ? clicksOf(crossFilters) : undefined }}
        />, document.body)}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Styles
// ---------------------------------------------------------------------------

const st = {
  instead: { margin: 0, padding: "8px 14px 0", fontSize: 12.5, color: "var(--havn-text-secondary)" },
  container: {
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    borderRadius: "var(--havn-radius, 8px)",
    display: "flex",
    flexDirection: "column",
    overflow: "hidden",
    position: "relative",
    height: "100%",
    boxShadow: "0 1px 3px rgba(0,0,0,0.06)",
    transition: "border-color 0.15s, box-shadow 0.15s",
  },
  footer: {
    padding: "3px 10px",
    fontSize: 10,
    color: "var(--havn-text-secondary)",
    opacity: 0.6,
    borderTop: "1px solid var(--havn-border)",
    flexShrink: 0,
    display: "flex",
    gap: 4,
  },
  // The whole name, over as many lines as it takes, with the dates after it.
  titlePaper: { padding: "8px 14px 6px", borderBottom: "1px solid var(--havn-border)", flexShrink: 0 },
  namePaper: { display: "flex", flexWrap: "wrap", alignItems: "baseline", gap: "0 8px" },
  wholeTitle: { fontSize: 13, fontWeight: 600, color: "inherit" },
  titleBar: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    padding: "6px 10px",
    borderBottom: "1px solid var(--havn-border)",
    minHeight: 32,
    flexShrink: 0,
  },
  dragHandle: {
    display: "flex",
    alignItems: "center",
    gap: 6,
    flex: 1,
    minWidth: 0,
    cursor: "default",
  },
  gripIcon: {
    opacity: 0.3,
    fontSize: 14,
    cursor: "grab",
    userSelect: "none",
  },
  title: {
    fontSize: 13,
    fontWeight: 600,
    color: "var(--havn-text)",
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
    cursor: "default",
  },
  badge: { background: "none", border: "none", padding: 0, cursor: "pointer", textDecoration: "underline" },
  dates: {
    fontSize: 11,
    color: "var(--havn-text-secondary)",
    whiteSpace: "nowrap",
    flexShrink: 0,
  },
  titleInput: {
    fontSize: 13,
    fontWeight: 600,
    color: "var(--havn-text)",
    background: "var(--havn-bg)",
    border: "1px solid var(--havn-accent)",
    borderRadius: 3,
    padding: "1px 6px",
    outline: "none",
    width: "100%",
    boxSizing: "border-box",
  },
  actions: {
    display: "flex",
    alignItems: "center",
    gap: 4,
    position: "relative",
  },
  spinner: {
    fontSize: 14,
    animation: "spin 1s linear infinite",
    opacity: 0.5,
  },
  menuBtn: {
    background: "none",
    border: "none",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    fontSize: 16,
    padding: "2px 6px",
    borderRadius: 4,
    transition: "background 0.1s, color 0.1s",
  },
  menu: {
    position: "absolute",
    top: "100%",
    right: 0,
    background: "var(--havn-bg)",
    border: "1px solid var(--havn-border)",
    borderRadius: 6,
    padding: 4,
    zIndex: 100,
    minWidth: 120,
    boxShadow: "0 4px 12px rgba(0,0,0,0.2)",
  },
  menuItem: {
    display: "block",
    width: "100%",
    background: "none",
    border: "none",
    color: "var(--havn-text)",
    cursor: "pointer",
    padding: "6px 10px",
    fontSize: 13,
    textAlign: "left",
    borderRadius: 4,
    transition: "background 0.1s",
  },
  content: {
    flex: 1,
    display: "flex",
    flexDirection: "column",
    minHeight: 0,
    overflow: "hidden",
  },
  center: {
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    justifyContent: "center",
    flex: 1,
    gap: 8,
    minHeight: 0,
    padding: 12,
    overflow: "auto",
  },
  error: { color: "var(--havn-red)", textAlign: "center", overflowWrap: "anywhere" },
  retryBtn: {
    background: "none",
    border: "1px solid var(--havn-border)",
    color: "var(--havn-text)",
    cursor: "pointer",
    padding: "4px 12px",
    borderRadius: 4,
    fontSize: 12,
    transition: "background 0.1s",
  },
  resizeHandle: {
    position: "absolute",
    bottom: 2,
    right: 2,
    width: 24,
    height: 24,
    cursor: "nwse-resize",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    fontSize: 12,
    opacity: 0.4,
    color: "var(--havn-text-secondary)",
    userSelect: "none",
    background: "linear-gradient(135deg, transparent 50%, var(--havn-border) 50%, var(--havn-border) 55%, transparent 55%, transparent 65%, var(--havn-border) 65%, var(--havn-border) 70%, transparent 70%)",
    borderRadius: "0 0 var(--havn-radius, 8px) 0",
  },
  widgetFullscreenOverlay: {
    position: "fixed",
    inset: 0,
    zIndex: 9999,
    background: "var(--havn-bg)",
    display: "flex",
    flexDirection: "column",
    overflow: "hidden",
  },
  widgetFullscreenHeader: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    padding: "12px 20px",
    borderBottom: "1px solid var(--havn-border)",
    flexShrink: 0,
  },
  widgetFullscreenClose: {
    background: "none",
    border: "1px solid var(--havn-border)",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    fontSize: 20,
    width: 36,
    height: 36,
    borderRadius: 6,
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
  },
  widgetFullscreenContent: {
    flex: 1,
    display: "flex",
    flexDirection: "column",
    overflow: "hidden",
    padding: 16,
    minHeight: 0,
  },
  skeleton: {
    flex: 1,
    display: "flex",
    flexDirection: "column",
    gap: 8,
    padding: 16,
    justifyContent: "center",
  },
  skelBar: {
    height: 12,
    borderRadius: 4,
    background: "var(--havn-border)",
    opacity: 0.4,
    animation: "pulse 1.5s ease-in-out infinite",
  },
  drillBreadcrumb: {
    display: "flex",
    alignItems: "center",
    gap: 6,
    padding: "3px 10px",
    borderBottom: "1px solid var(--havn-border)",
    background: "var(--havn-bg)",
    flexShrink: 0,
    fontSize: 11,
  },
  drillBreadcrumbBtn: {
    background: "none",
    border: "none",
    color: "var(--havn-accent)",
    cursor: "pointer",
    fontSize: 11,
    padding: 0,
    textDecoration: "underline",
  },
};
