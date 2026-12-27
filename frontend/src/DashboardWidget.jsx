import React, { useState, useRef, useEffect } from "react";
import Waiting from "./Waiting";
import { useDashboard } from "./DashboardContext";
import { api } from "./api";
import WidgetContent, { isStill } from "./WidgetContent";
import { surface } from "./charts/style";
import { datesOf, describedBy, hasQuery, drawnInstead } from "./widgetSource";

function exportWidgetCSV(widget, data) {
  if (!data?.columns || !data?.rows) return;
  const header = data.columns.join(",");
  const body = data.rows.map(r => r.map(v => {
    const s = String(v ?? "");
    return s.includes(",") || s.includes('"') || s.includes("\n") ? `"${s.replace(/"/g, '""')}"` : s;
  }).join(",")).join("\n");
  const blob = new Blob([header + "\n" + body], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${widget.title || "data"}.csv`;
  a.click();
  URL.revokeObjectURL(url);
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
  onDelete,
  onMoveStart,
  onTitleChange,
  style,
}) {
  const { editMode, widgetData, refreshWidget, setCrossFilter, updateWidget, dashboard, showToast, readOnly } = useDashboard();
  const widget = describedBy(saved, widgetData[saved.id]?.tile, !!widgetData[saved.id]?.error);
  const dates = datesOf(widgetData[saved.id]?.tile);
  const instead = drawnInstead(saved, widgetData[saved.id]?.tile);
  const [showMenu, setShowMenu] = useState(false);
  const [editingTitle, setEditingTitle] = useState(false);
  const [titleValue, setTitleValue] = useState(widget.title || "");
  const [isWidgetFullscreen, setIsWidgetFullscreen] = useState(false);
  const [drillState, setDrillState] = useState(null); // { column, value, level }
  const [drillData, setDrillData] = useState(null);
  const menuRef = useRef(null);
  const rawData = widgetData[widget.id];
  const data = drillState && drillData ? drillData : rawData;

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

  // Close menu on outside click
  useEffect(() => {
    if (!showMenu) return;
    const handler = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) setShowMenu(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [showMenu]);

  // Refresh on mount if no data
  useEffect(() => {
    if (hasQuery(widget) && !data) {
      refreshWidget(widget.id);
    }
  }, [widget.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const isLoading = data?.loading;
  const hasError = data?.error;
  const hasData = data && data.columns && data.rows;

  // Published views run only saved queries with declared filters, so chart
  // clicks (drill-down, cross-filter) are an editor feature.
  const handleChartClick = (column, value) => {
    if (column && value !== undefined) {
      if (widget.config?.drill_down?.enabled) {
        // Enter drill-down mode
        setDrillState({ column, value, level: 0 });
        // Fetch drilled-down data
        if (dashboard) {
          api.queryWidget(dashboard.id, widget.id, { [column]: value }).then(result => {
            setDrillData({ ...result, loading: false, error: result.error || null, _fetchedAt: new Date().toISOString(), _queryDuration: rawData?._queryDuration });
          }).catch((e) => {
            // Surface the failure — a swallowed error left the drill-down stuck on its spinner
            setDrillData({ columns: [], rows: [], row_count: 0, loading: false, error: e.message || "Failed to load drill-down data" });
          });
        }
      } else {
        setCrossFilter(widget.id, column, value);
      }
    }
  };

  const resetDrill = () => {
    setDrillState(null);
    setDrillData(null);
  };

  const own = surface(widget.config?.bgColor);

  return (
    <div
      style={{
        ...st.container,
        ...style,
        border: hasError ? "1px solid var(--havn-red)" : "1px solid var(--havn-border)",
        "--hv-page": "var(--havn-bg-secondary, var(--havn-bg))",
        ...own,
      }}
    >
      {/* Title bar (hidden for dividers) */}
      {widget.widget_type !== "divider" && <div style={st.titleBar}>
        <div
          style={{ ...st.dragHandle, ...(editMode ? { cursor: "grab" } : {}) }}
          onPointerDown={editMode && !editingTitle ? onMoveStart : undefined}
          title={editMode && !editingTitle ? "Drag to move" : undefined}
        >
          {editMode && !editingTitle && <span style={st.gripIcon}>⠿</span>}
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
              onClick={(e) => e.stopPropagation()}
              onPointerDown={(e) => e.stopPropagation()}
            />
          ) : (
            <span
              style={st.title}
              onDoubleClick={editMode ? () => { setTitleValue(widget.title || ""); setEditingTitle(true); } : undefined}
              title={widget.title || data?.tile?.title || widget.widget_type}
            >
              {widget.title || data?.tile?.title || widget.widget_type}
            </span>
          )}
          {dates && !editingTitle && (
            <span style={st.dates} title="The dates this figure is added up over: the dashboard's period, or a date filter above">
              {dates}
            </span>
          )}
          {widget.config?.locked && <span title="Locked" style={{ fontSize: 12, opacity: 0.5, marginLeft: 4 }}>&#x1F512;</span>}
        </div>
        <div style={st.actions}>
          {isLoading && <span style={st.spinner}>↻</span>}
          <button
            style={st.menuBtn}
            onClick={() => setIsWidgetFullscreen(true)}
            title="Expand to fullscreen (Escape to close)"
            onMouseEnter={(e) => { e.currentTarget.style.background = "var(--havn-bg)"; e.currentTarget.style.color = "var(--havn-text)"; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = "none"; e.currentTarget.style.color = "var(--havn-text-secondary)"; }}
          >
            ↗
          </button>
          {editMode && (
            <button
              style={st.menuBtn}
              onClick={() => setShowMenu(!showMenu)}
              title="Widget menu: Edit, Refresh, Duplicate, Export, Delete"
              onMouseEnter={(e) => { e.currentTarget.style.background = "var(--havn-bg)"; e.currentTarget.style.color = "var(--havn-text)"; }}
              onMouseLeave={(e) => { e.currentTarget.style.background = "none"; e.currentTarget.style.color = "var(--havn-text-secondary)"; }}
            >
              ⋮
            </button>
          )}
          {showMenu && (
            <div ref={menuRef} style={st.menu}>
              <button style={st.menuItem} onClick={() => { setShowMenu(false); onEdit?.(saved); }}
                onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-bg-secondary, rgba(128,128,128,0.1))"}
                onMouseLeave={(e) => e.currentTarget.style.background = "none"}>
                Edit
              </button>
              <button style={st.menuItem} onClick={() => { setShowMenu(false); refreshWidget(widget.id, { fresh: true }); }}
                onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-bg-secondary, rgba(128,128,128,0.1))"}
                onMouseLeave={(e) => e.currentTarget.style.background = "none"}>
                Refresh
              </button>
              <button style={st.menuItem} onClick={() => { setShowMenu(false); onDuplicate?.(saved); }}
                onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-bg-secondary, rgba(128,128,128,0.1))"}
                onMouseLeave={(e) => e.currentTarget.style.background = "none"}>
                Duplicate
              </button>
              <button style={st.menuItem} onClick={() => { setShowMenu(false); updateWidget(widget.id, { config: { ...saved.config, locked: !saved.config?.locked } }); }}
                onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-bg-secondary, rgba(128,128,128,0.1))"}
                onMouseLeave={(e) => e.currentTarget.style.background = "none"}>
                {widget.config?.locked ? "Unlock" : "Lock"}
              </button>
              {hasData && (
                <button style={st.menuItem} onClick={() => { setShowMenu(false); exportWidgetCSV(widget, data); showToast?.("CSV exported", "success"); }}
                  onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-bg-secondary, rgba(128,128,128,0.1))"}
                  onMouseLeave={(e) => e.currentTarget.style.background = "none"}>
                  Export CSV
                </button>
              )}
              <button style={{ ...st.menuItem, color: "var(--havn-red)" }} onClick={() => { setShowMenu(false); onDelete?.(saved); }}>
                Delete
              </button>
            </div>
          )}
        </div>
      </div>}

      {/* Drill-down breadcrumb */}
      {drillState && (
        <div style={st.drillBreadcrumb}>
          <button style={st.drillBreadcrumbBtn} onClick={resetDrill}>All</button>
          <span style={{ color: "var(--havn-text-secondary)", fontSize: 11 }}>&rsaquo;</span>
          <span style={{ fontSize: 11, color: "var(--havn-text)", fontWeight: 500 }}>{String(drillState.value)}</span>
        </div>
      )}

      {/* Content */}
      <div style={st.content}>
        {isLoading && !hasData && (
          <div style={st.skeleton}>
            <div style={st.skelBar} /><div style={{ ...st.skelBar, width: "60%" }} /><div style={{ ...st.skelBar, width: "80%" }} />
          </div>
        )}

        {hasError && !isLoading && (
          <div style={st.center}>
            <div style={{ color: "var(--havn-red)", fontSize: 13 }}>{data.error}</div>
            <button
              style={st.retryBtn}
              onClick={() => refreshWidget(widget.id, { fresh: true })}
            >
              Retry
            </button>
          </div>
        )}

        {!isLoading && !hasError && !hasData && isStill(widget) && <WidgetContent widget={widget} />}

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
        {instead && hasData && !hasError && data.rows.length > 0 && <p style={st.instead}>{instead}</p>}
        {hasData && !hasError && data.rows.length > 0 && <WidgetContent widget={widget} data={data} onPick={readOnly ? undefined : handleChartClick} />}
      </div>

      {/* Footer — row count + freshness + slow query warning */}
      {hasData && data.row_count > 0 && (widget.position?.h || 4) >= 3 && (
        <div style={st.footer}>
          <span>{data.row_count} row{data.row_count !== 1 ? "s" : ""}</span>
          {data._fetchedAt && <span>· {timeAgo(data._fetchedAt)}</span>}
          {data._queryDuration > 2000 && (
            <span style={{ marginLeft: "auto", color: "var(--havn-yellow)", fontWeight: 500 }} title={`Query took ${(data._queryDuration / 1000).toFixed(1)}s`}>
              {"\u26A0"} {(data._queryDuration / 1000).toFixed(1)}s
            </span>
          )}
        </div>
      )}

      {/* Resize handle (edit mode only, hidden for locked widgets) */}
      {editMode && !widget.config?.locked && (
        <div
          className="dashboard-resize-handle"
          style={st.resizeHandle}
          title="Drag to resize"
        >
          ⌟
        </div>
      )}

      {/* Per-widget fullscreen overlay */}
      {isWidgetFullscreen && (
        <div style={st.widgetFullscreenOverlay}>
          <div style={st.widgetFullscreenHeader}>
            <span style={{ fontSize: 16, fontWeight: 600, color: "var(--havn-text)" }}>{widget.title || data?.tile?.title || widget.widget_type}</span>
            <button
              style={st.widgetFullscreenClose}
              onClick={() => setIsWidgetFullscreen(false)}
              title="Close (Escape)"
              aria-label="Close fullscreen"
            >
              ×
            </button>
          </div>
          <div style={st.widgetFullscreenContent}>
            {hasData && !hasError && data.rows.length === 0 && (
              <div style={st.center}>
                <span style={{ opacity: 0.4, fontSize: 14 }}>{widget.config?.emptyStateMessage || "No data available"}</span>
              </div>
            )}
            {hasData && !hasError && data.rows.length > 0 && <WidgetContent widget={widget} data={data} onPick={readOnly ? undefined : handleChartClick} />}
            {isLoading && !hasData && (
              <div style={st.center}><Waiting /></div>
            )}
            {hasError && !isLoading && (
              <div style={st.center}>
                <div style={{ color: "var(--havn-red)", fontSize: 14 }}>{data.error}</div>
              </div>
            )}
            {!isLoading && !hasError && !hasData && isStill(widget) && <WidgetContent widget={widget} />}
          </div>
        </div>
      )}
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
  },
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
