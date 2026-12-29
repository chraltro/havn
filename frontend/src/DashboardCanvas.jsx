import React, { useState, useCallback, useRef, useEffect, useMemo } from "react";
import { useDismiss } from "./a11y";
import { flushSync } from "react-dom";
import { byTable } from "./columnChoices";
import { api } from "./api";
import { useCan } from "./AuthContext";
import { datesOf } from "./chosenPeriod";
import { useDashboard } from "./DashboardContext";
import DashboardWidget from "./DashboardWidget";
import DashboardFilterManager from "./DashboardFilterManager";
import DashboardFilterBar from "./DashboardFilterBar";
import NotScheduled from "./NotScheduled";
import WidgetIcon from "./WidgetIcon";
import ShareDialog from "./ShareDialog";
import CopyLook from "./CopyLook";
import FocusTrap from "./FocusTrap";
import ViewAsDialog, { useMayViewAs } from "./ViewAsDialog";
import { SimpleDashboardLink, useSimpleViewEnabled } from "./shell/SimpleViewLink";
import { GAP, GRID_COLS, MIN_H, MIN_W, PADDING, ROW_HEIGHT, at, nextPlace, placed, readingOrder } from "./gridLayout";
import { isLinked, widgetName } from "./widgetSource";
import { clockText } from "./timeAgo";

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

/** Narrower than this, the widgets stand under each other. */
const NARROW_PX = 768;
/** This close to the edge of the canvas, it scrolls along with what is dragged. */
const EDGE = 48;

// The dashboard setting that lets accounts locked to the simple view open it: engine/wizard/access.py.
const SHOWN_IN_SIMPLE = "show_in_simple";

// The periods a dashboard can be read in from here; the simple view has months, quarters and dates of its own too.
const PERIODS = [["last12", "Last 12 months"], ["this_year", "This year"], ["last_year", "Last year"], ["all", "All time"]];

const AUTO_REFRESH_OPTIONS = [
  { label: "Off", value: 0 },
  { label: "30s", value: 30 },
  { label: "1m", value: 60 },
  { label: "5m", value: 300 },
  { label: "15m", value: 900 },
];

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function _relativeTime(date) {
  if (!date) return "";
  const now = new Date();
  const seconds = Math.floor((now - date) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

// ---------------------------------------------------------------------------
// Main Canvas Component
// ---------------------------------------------------------------------------

export default function DashboardCanvas({ onBack, onEditWidget, showConfirm, embedMode }) {
  const canWrite = useCan()("write");
  const {
    dashboard,
    editMode,
    setEditMode,
    saveDashboard,
    refreshAll,
    period,
    setPeriod,
    addWidget,
    removeWidget,
    updateWidget,
    updatePositions,
    widgetData,
    autoRefresh,
    setAutoRefresh,
    undo,
    redo,
    canUndo,
    canRedo,
    saving,
    lastSavedAt,
  } = useDashboard();

  const [editingName, setEditingName] = useState(false);
  const [nameValue, setNameValue] = useState("");
  // A widget being moved or resized, and where everything stands meanwhile.
  const [gesture, setGesture] = useState(null);
  const [localPositions, setLocalPositions] = useState({});
  const [isFullscreen, setIsFullscreen] = useState(false);
  // Set in the simple view, by widget, once somebody has moved something there.
  const ownPlaces = Object.keys(dashboard?.settings?.simple_places || {}).some((id) => dashboard.widgets?.some((w) => w.id === id));
  const [showFilterManager, setShowFilterManager] = useState(false);
  const [lookOf, setLookOf] = useState(null); // the widget whose look is being copied
  const [showSettings, setShowSettings] = useState(false);
  const [showMoreMenu, setShowMoreMenu] = useState(false);
  const [showShareDialog, setShowShareDialog] = useState(false);
  const [temporalColumns, setTemporalColumns] = useState([]);
  const [tablesRead, setTablesRead] = useState([]);
  const [activePageId, setActivePageId] = useState(null);
  const [pageContextMenu, setPageContextMenu] = useState(null);
  const [showNewPage, setShowNewPage] = useState(false);
  const [newPageName, setNewPageName] = useState("");
  const gridRef = useRef(null);
  const moreMenuRef = useRef(null);
  const simpleView = useSimpleViewEnabled(!embedMode);
  const mayViewAs = useMayViewAs();
  const [showViewAs, setShowViewAs] = useState(false);

  // Load temporal columns when settings panel opens
  useEffect(() => {
    if (!showSettings) return;
    api.getAutocomplete().then(data => {
      const TEMPORAL_RE = /^(DATE|TIMESTAMP|TIME|INTERVAL)/i;
      setTemporalColumns((data?.columns || []).filter((c) => c.name && TEMPORAL_RE.test(c.type || "")));
    }).catch(() => {});
    api.getStandingStill?.(dashboard?.id).then((r) => setTablesRead(r?.reads || [])).catch(() => {});
  }, [showSettings]); // eslint-disable-line react-hooks/exhaustive-deps
  // Only the name counts, so each is there once: with the dashboard's own tables, or with the others.
  const timeColumns = useMemo(() => {
    const names = (used) => [...new Set(byTable(temporalColumns, tablesRead).filter((t) => t.used === used).flatMap((t) => t.columns.map((c) => c.name)))];
    const here = names(true);
    return [["In this dashboard", here], ["In other tables", names(false).filter((n) => !here.includes(n))]].filter(([, list]) => list.length);
  }, [temporalColumns, tablesRead]);

  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    const el = gridRef.current;
    if (!el) return;
    const ro = new ResizeObserver(entries => flushSync(() => setNarrow(entries[0].contentRect.width < NARROW_PX)));
    ro.observe(el);
    return () => ro.disconnect();
  }, [dashboard?.id]);

  // Multi-page support
  const pages = dashboard?.settings?.pages || [{ id: "main", name: "Main" }];
  const currentPageId = activePageId || pages[0]?.id || "main";

  // Initialize activePageId when dashboard loads
  useEffect(() => {
    if (dashboard && !activePageId) {
      const ps = dashboard.settings?.pages;
      if (ps && ps.length > 0) setActivePageId(ps[0].id);
      else setActivePageId("main");
    }
  }, [dashboard?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const allWidgets = dashboard?.widgets || [];
  // Filter widgets to only show those on the active page
  const widgets = allWidgets.filter(w => {
    const wPage = w.config?.page_id;
    // Widgets with no page_id belong to the first page
    if (!wPage) return currentPageId === pages[0]?.id;
    return wPage === currentPageId;
  });

  // A widget that comes onto the open page while editing (added, copied, brought back) is brought into view.
  const here = `${dashboard?.id} ${currentPageId}`;
  const known = useRef({ here: null, ids: [] });
  useEffect(() => {
    const ids = widgets.map((w) => w.id);
    const fresh = known.current.here === here ? ids.filter((id) => !known.current.ids.includes(id)) : [];
    known.current = { here, ids };
    if (editMode && fresh.length === 1) gridRef.current?.querySelector(`[data-widget-id="${CSS.escape(fresh[0])}"]`)?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  }); // eslint-disable-line react-hooks/exhaustive-deps

  // Fullscreen change listener
  useEffect(() => {
    const handler = () => setIsFullscreen(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", handler);
    return () => document.removeEventListener("fullscreenchange", handler);
  }, []);

  // The menu closes on a press outside it and on Escape.
  useEffect(() => {
    if (!showMoreMenu) return;
    const outside = (e) => {
      if (moreMenuRef.current && !moreMenuRef.current.contains(e.target)) setShowMoreMenu(false);
    };
    const escape = (e) => e.key === "Escape" && setShowMoreMenu(false);
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("mousedown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [showMoreMenu]);

  // Keyboard shortcuts
  useEffect(() => {
    const handler = (e) => {
      // Text fields keep their own shortcuts: Ctrl+Z in a title input must undo
      // the typing, not the last dashboard layout change.
      const t = e.target;
      if (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable) return;
      // An open modal (settings, filters, widget editor, a confirm) owns the
      // keyboard wherever focus is: Escape there closes the dialog, and must
      // not also leave edit mode behind it.
      if (document.querySelector('[aria-modal="true"]')) return;
      // The same goes for the open menu, which closes itself on Escape.
      if (showMoreMenu) return;
      if ((e.ctrlKey || e.metaKey) && e.key === "z" && !e.shiftKey) {
        e.preventDefault();
        undo();
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key === "z" && e.shiftKey) {
        e.preventDefault();
        redo();
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key === "y") {
        e.preventDefault();
        redo();
        return;
      }
      if (e.key === "e" && !e.ctrlKey && !e.metaKey && canWrite) {
        e.preventDefault();
        setEditMode(prev => !prev);
      }
      if (e.key === "f" && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        toggleFullscreen();
      }
      if (e.key === "Escape") {
        if (isFullscreen) document.exitFullscreen?.();
        else if (editMode) setEditMode(false);
      }
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [editMode, isFullscreen, showMoreMenu, undo, redo, canWrite]); // eslint-disable-line react-hooks/exhaustive-deps

  // Leaving while a change is on its way to the server may lose it.
  useEffect(() => {
    if (!saving) return;
    const handler = (e) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [saving]);

  function toggleFullscreen() {
    if (document.fullscreenElement) {
      document.exitFullscreen?.();
    } else {
      document.documentElement.requestFullscreen?.();
    }
  }

  // App's confirm dialog sits on the modal tier (10000), above the
  // fullscreen canvas (9999), so it works in both modes.
  function confirmDanger(title, body) {
    if (showConfirm) return showConfirm(title, body, "Delete", true);
    return Promise.resolve(window.confirm(body));
  }

  // Page management
  async function addPage() {
    const name = newPageName.trim();
    if (!name) return;
    const newId = "page_" + Date.now();
    const newPages = [...pages, { id: newId, name }];
    setShowNewPage(false);
    setNewPageName("");
    // Switch only once the page exists: a failed save would leave an empty
    // canvas for a page that is not in the tab bar. Give the name back instead.
    if (await saveDashboard({ settings: { ...(dashboard.settings || {}), pages: newPages } })) {
      setActivePageId(newId);
    } else {
      setShowNewPage(true);
      setNewPageName(name);
    }
  }

  function renamePage(pageId) {
    const page = pages.find(p => p.id === pageId);
    if (!page) return;
    const name = prompt("Rename page:", page.name);
    if (!name || !name.trim()) return;
    const newPages = pages.map(p => p.id === pageId ? { ...p, name: name.trim() } : p);
    saveDashboard({ settings: { ...(dashboard.settings || {}), pages: newPages } });
  }

  async function deletePage(pageId) {
    if (pages.length <= 1) return; // can't delete last page
    const page = pages.find(p => p.id === pageId);
    // The page's widgets are not deleted with it: they stay on the dashboard,
    // but no page shows them any more. Say so before going ahead.
    const hidden = allWidgets.filter(w => w.config?.page_id === pageId).length;
    const ok = await confirmDanger(
      "Delete Page",
      `Delete the page "${page?.name || "Untitled"}"?` +
        (hidden > 0 ? ` Its ${hidden} widget${hidden === 1 ? "" : "s"} will no longer be shown on any page (Undo brings the page back).` : ""),
    );
    if (!ok) return;
    const newPages = pages.filter(p => p.id !== pageId);
    const saved = await saveDashboard({ settings: { ...(dashboard.settings || {}), pages: newPages } });
    if (saved && currentPageId === pageId) setActivePageId(newPages[0]?.id);
  }

  // Name editing
  function startEditName() {
    setNameValue(dashboard?.name || "");
    setEditingName(true);
  }

  function saveName() {
    setEditingName(false);
    if (nameValue.trim() && nameValue.trim() !== dashboard?.name) {
      saveDashboard({ name: nameValue.trim() });
    }
  }

  // Add new widget — opens editor with optional preset
  function handleAddWidget(preset) {
    const defaults = {
      widget_type: "chart",
      chart_type: "bar",
      title: "",
      sql_query: "",
      config: { page_id: currentPageId },
      position: nextPlace(widgets, 8, 4),
      filters: [],
      cache_ttl: 0,
      sort_order: widgets.length,
      _fromVisual: true,
    };

    // Apply preset overrides
    if (preset === "kpi") Object.assign(defaults, { widget_type: "kpi", chart_type: null, position: nextPlace(widgets, 6, 3) });
    else if (preset === "table") Object.assign(defaults, { widget_type: "table", chart_type: null, position: nextPlace(widgets, 12, 5) });
    else if (preset === "text") Object.assign(defaults, { widget_type: "text", chart_type: null, position: nextPlace(widgets, 6, 3) });
    else if (preset === "line") Object.assign(defaults, { chart_type: "line", position: nextPlace(widgets, 12, 5) });
    else if (preset === "bar") Object.assign(defaults, { chart_type: "bar", position: nextPlace(widgets, 8, 4) });
    else if (preset === "image") Object.assign(defaults, { widget_type: "image", chart_type: null, position: nextPlace(widgets, 8, 4) });
    else if (preset === "divider") Object.assign(defaults, { widget_type: "divider", chart_type: null, position: nextPlace(widgets, 24, 1) });

    if (onEditWidget) onEditWidget(defaults);
  }

  // Duplicate widget
  async function handleDuplicate(widget) {
    await addWidget({
      widget_type: widget.widget_type,
      chart_type: widget.chart_type,
      title: widget.title ? `${widget.title} (copy)` : "",
      sql_query: widget.sql_query,
      source: widget.source || "sql",
      source_ref: widget.source_ref ?? null,
      config: widget.config || {},
      position: nextPlace(widgets, widget.position?.w || 8, widget.position?.h || 4),
      filters: widget.filters || [],
      cache_ttl: widget.cache_ttl || 0,
      sort_order: widgets.length,
    });
  }

  // Delete widget with confirmation
  async function handleDelete(widget) {
    const ok = await confirmDanger(
      "Delete Widget",
      `Delete "${widgetName(widget, widgetData?.[widget.id]?.tile?.title)}"? You can bring it back with Undo.`,
    );
    if (!ok) return;
    await removeWidget(widget.id);
  }

  // --- Move and resize (pointer events, not HTML5 drag) ---

  function start(kind, e, widget) {
    // Stacked, the widgets have no places of their own to be dragged to.
    if (!editMode || narrow || widget.config?.locked || e.button > 0 || !gridRef.current) return;
    e.preventDefault();
    e.stopPropagation();
    setGesture({ kind, id: widget.id, x: e.clientX, y: e.clientY, scroll: gridRef.current.scrollTop, from: at(widget), widgets });
  }

  useEffect(() => {
    const grid = gridRef.current;
    if (!gesture || !grid) return;
    const { kind, id, from } = gesture;
    let pointer = null, changed = [], frame = 0;

    function show() {
      const column = (grid.clientWidth - 2 * PADDING + GAP) / GRID_COLS;
      const cols = Math.round((pointer.x - gesture.x) / column);
      const rows = Math.round((pointer.y - gesture.y + grid.scrollTop - gesture.scroll) / (ROW_HEIGHT + GAP));
      const within = (n, low, high) => Math.max(low, Math.min(high, n));
      const to = kind === "move"
        ? { ...from, x: within(from.x + cols, 1, GRID_COLS - from.w + 1), y: Math.max(1, from.y + rows) }
        : { ...from, w: within(from.w + cols, MIN_W, GRID_COLS - from.x + 1), h: Math.max(MIN_H, from.h + rows) };
      changed = placed(gesture.widgets, id, to);
      setLocalPositions(Object.fromEntries(changed.map((p) => [p.id, p.position])));
    }

    function follow() {
      frame = requestAnimationFrame(follow);
      if (!pointer) return;
      const { top, bottom } = grid.getBoundingClientRect();
      const by = pointer.y < top + EDGE ? pointer.y - top - EDGE : pointer.y > bottom - EDGE ? pointer.y - bottom + EDGE : 0;
      const before = grid.scrollTop;
      if (by) grid.scrollTop += by / 4;
      if (grid.scrollTop !== before) show();
    }

    function onMove(e) {
      pointer = { x: e.clientX, y: e.clientY };
      show();
    }

    async function onUp() {
      setGesture(null);
      // What was dragged stays where it was dropped while it is being saved.
      if (changed.length) await updatePositions(changed);
      setLocalPositions({});
    }

    function cancel() {
      setGesture(null);
      setLocalPositions({});
    }

    // Escape puts it back, and does not leave edit mode as well.
    function onKey(e) {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      cancel();
    }

    frame = requestAnimationFrame(follow);
    document.addEventListener("pointermove", onMove);
    document.addEventListener("pointerup", onUp);
    document.addEventListener("pointercancel", cancel);
    document.addEventListener("keydown", onKey, true);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("pointermove", onMove);
      document.removeEventListener("pointerup", onUp);
      document.removeEventListener("pointercancel", cancel);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [gesture, updatePositions]);

  if (!dashboard) return null;

  return (
    <div
      // Embed mode stays in the page flow: pinned over the whole window it
      // covered the filter bar rendered above it.
      style={{ ...st.outer, ...(isFullscreen ? st.fullscreen : {}) }}
      {...(dashboard?.settings?.darkMode ? { "data-havn-dark": "true" } : {})}
    >
      {/* Toolbar — hidden in embed mode */}
      {!embedMode && <div className="havn-dash-toolbar" style={st.toolbar}>
        <div style={st.toolbarLeft}>
          {!isFullscreen && (
            <button style={st.backBtn} onClick={onBack} title="Back to list">
              ←
            </button>
          )}
          {editingName ? (
            <input
              style={st.nameInput}
              value={nameValue}
              onChange={(e) => setNameValue(e.target.value)}
              onBlur={saveName}
              onKeyDown={(e) => e.key === "Enter" && saveName()}
              autoFocus
            />
          ) : (
            <h2
              style={st.dashName}
              onClick={editMode ? startEditName : undefined}
              title={[editMode ? `${dashboard.name} (click to rename)` : dashboard.name, dashboard.updated_by && `edited by ${dashboard.updated_by}`].filter(Boolean).join(", ")}
            >
              {dashboard.name}
            </h2>
          )}
          {/* Every change is saved as it is made; when the last one was, on hover. */}
          {editMode && (
            <span style={st.saveIndicator} title={lastSavedAt ? `Last saved ${_relativeTime(lastSavedAt)}` : "Changes are saved as you make them"}>
              <span style={{ ...st.saveDot, background: saving ? "var(--havn-yellow, #e5c07b)" : "var(--havn-green, #98c379)" }} />
              {saving ? "Saving" : "Saved"}
            </span>
          )}
        </div>
        <div className="havn-dash-tools" style={st.toolbarRight}>
          {/* The period, for widgets that follow one: saved answers, metrics, and SQL that names its date column. */}
          {(dashboard.widgets || []).some((w) => isLinked(w) || w.config?.periodColumn) && (
            <select
              style={{ ...st.toolBtn, paddingRight: 6 }}
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
              aria-label="Period"
              title="The dates read by widgets that follow the dashboard's period"
            >
              {!PERIODS.some(([id]) => id === (dashboard.settings?.period || "last12")) && <option value="">{datesOf(dashboard.settings.period)}</option>}
              {/* Chosen in the simple view. */}
              {period && !PERIODS.some(([id]) => id === period) && <option value={period}>{datesOf(period)}</option>}
              {PERIODS.map(([id, label]) => (
                <option key={id} value={id === (dashboard.settings?.period || "last12") ? "" : id}>{label}</option>
              ))}
            </select>
          )}

          {/* Undo/Redo */}
          {editMode && (
            <>
              <button
                style={{ ...st.toolBtn, ...(canUndo ? {} : st.toolBtnDisabled) }}
                onClick={undo}
                disabled={!canUndo}
                title="Undo (Ctrl+Z)"
              >
                ↶
              </button>
              <button
                style={{ ...st.toolBtn, ...(canRedo ? {} : st.toolBtnDisabled) }}
                onClick={redo}
                disabled={!canRedo}
                title="Redo (Ctrl+Shift+Z)"
              >
                ↷
              </button>
            </>
          )}

          {editMode && <AddWidgetMenu onAdd={(preset) => (preset === "filter" ? setShowFilterManager("new") : handleAddWidget(preset))} />}

          {canWrite && (
            <button
              style={{
                ...st.toolBtn,
                ...(editMode && { background: "var(--havn-green, #16a34a)", color: "var(--havn-on-green)" }),
              }}
              onClick={() => setEditMode(!editMode)}
              title={editMode ? "Leave edit mode (E). Changes are saved already." : "Edit mode (E)"}
            >
              {editMode ? "Done" : "Edit"}
            </button>
          )}


          {simpleView && ownPlaces && (
            <span style={{ fontSize: 12, color: "var(--havn-text-secondary)", whiteSpace: "nowrap" }} title="Somebody has moved something in the simple view, so things lie differently there. What is on it is the same. Moves here are not seen there until the places from here are chosen in the simple view, under Change.">
              Arranged differently there
            </span>
          )}
          {simpleView && !dashboard.is_template && (
            <SimpleDashboardLink id={dashboard.id} className="havn-tool-link" style={{ ...st.toolBtn, textDecoration: "none", display: "inline-flex", alignItems: "center", whiteSpace: "nowrap" }} />
          )}

          {/* What is used now and then: one menu, so the row stays short. */}
          <div ref={moreMenuRef} style={{ position: "relative" }}>
            <button
              style={st.toolBtn}
              onClick={() => setShowMoreMenu(!showMoreMenu)}
              aria-label="More"
              aria-haspopup="menu"
              aria-expanded={showMoreMenu}
              title="More"
            >
              ⋯
            </button>
            {showMoreMenu && (
              <div className="havn-menu" role="menu" style={st.dropdown}>
                <MenuItem onClick={() => { setShowMoreMenu(false); refreshAll({ fresh: true }); }} title="Refresh all widgets">Refresh now</MenuItem>
                <div style={st.dropdownLabel} id="havn-dash-auto">Auto-refresh</div>
                <div role="group" aria-labelledby="havn-dash-auto" style={st.dropdownChoices}>
                  {AUTO_REFRESH_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      role="menuitemradio"
                      aria-checked={autoRefresh === opt.value}
                      style={{ ...st.dropdownChoice, ...(autoRefresh === opt.value ? st.dropdownChoiceOn : {}) }}
                      onClick={() => { setAutoRefresh(opt.value); setShowMoreMenu(false); }}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
                <div style={st.dropdownRule} />
                {editMode && (
                  <>
                    <MenuItem onClick={() => { setShowMoreMenu(false); setShowFilterManager(true); }} title="Manage dashboard filters">Filters</MenuItem>
                    <MenuItem onClick={() => { setShowMoreMenu(false); setShowSettings(true); }} title="Dashboard settings">Settings</MenuItem>
                  </>
                )}
                {canWrite && (
                  <MenuItem onClick={() => { setShowMoreMenu(false); setShowShareDialog(true); }} title="Publish, share links, embed and scheduled reports">Share</MenuItem>
                )}
                {simpleView && mayViewAs && (
                  <MenuItem onClick={() => { setShowMoreMenu(false); setShowViewAs(true); }} title="See this dashboard as a reader sees it">View as...</MenuItem>
                )}
                <MenuItem onClick={() => { setShowMoreMenu(false); toggleFullscreen(); }} title="Fullscreen (F)">{isFullscreen ? "Leave fullscreen" : "Fullscreen"}</MenuItem>
              </div>
            )}
          </div>
        </div>
      </div>}

      {!isFullscreen && <NotScheduled dashboardId={dashboard.id} version={dashboard.updated_at} />}

      {/* Under the title, on the page and in full screen. */}
      <div style={st.filterBar}>
        <DashboardFilterBar showConfirm={showConfirm} />
      </div>

      {/* Page tab bar */}
      {pages.length > 0 && (
        <div style={st.pageTabBar}>
          {pages.map(page => (
            <button
              aria-current={currentPageId === page.id ? "page" : undefined}
              key={page.id}
              style={{
                ...st.pageTab,
                ...(currentPageId === page.id ? st.pageTabActive : {}),
              }}
              onClick={() => setActivePageId(page.id)}
              onContextMenu={(e) => {
                if (!editMode) return;
                e.preventDefault();
                setPageContextMenu({ pageId: page.id, x: e.clientX, y: e.clientY });
              }}
            >
              {page.name}
            </button>
          ))}
          {editMode && !showNewPage && (
            <button style={st.pageAddBtn} onClick={() => setShowNewPage(true)} title="Add page">
              +
            </button>
          )}
          {editMode && showNewPage && (
            <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
              <input
                style={{ padding: "3px 8px", fontSize: 12, border: "1px solid var(--havn-border)", borderRadius: 4, background: "var(--havn-bg)", color: "var(--havn-text)", width: 120 }}
                placeholder="Page name"
                value={newPageName}
                onChange={(e) => setNewPageName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") addPage();
                  if (e.key === "Escape") { setShowNewPage(false); setNewPageName(""); }
                }}
                autoFocus
              />
              <button style={st.pageAddBtn} onClick={addPage} disabled={!newPageName.trim()}>OK</button>
              <button style={{ ...st.pageAddBtn, color: "var(--havn-text-secondary)" }} onClick={() => { setShowNewPage(false); setNewPageName(""); }} aria-label="Cancel new page" title="Cancel">&times;</button>
            </span>
          )}
          {/* Page context menu */}
          {pageContextMenu && editMode && (
            <PageContextMenu
              x={pageContextMenu.x}
              y={pageContextMenu.y}
              onRename={() => { renamePage(pageContextMenu.pageId); setPageContextMenu(null); }}
              onDelete={pages.length > 1 ? () => { deletePage(pageContextMenu.pageId); setPageContextMenu(null); } : null}
              onClose={() => setPageContextMenu(null)}
            />
          )}
        </div>
      )}

      {/* Canvas Grid */}
      <div
        ref={gridRef}
        data-dashboard-columns={narrow ? 1 : GRID_COLS}
        style={{
          ...st.grid,
          gridTemplateColumns: `repeat(${narrow ? 1 : GRID_COLS}, minmax(0, 1fr))`,
          ...(editMode ? { ...st.gridEdit, userSelect: "none" } : {}),
          background: dashboard?.settings?.canvasBgColor || undefined,
        }}
      >
        {(narrow ? readingOrder(widgets) : widgets).map(w => {
          const pos = localPositions[w.id] || at(w);
          return (
            <div
              key={w.id}
              data-widget-id={w.id}
              style={{
                gridColumn: narrow ? "1 / -1" : `${pos.x} / span ${Math.min(pos.w, GRID_COLS)}`,
                // Stacked, a widget still spans its height in grid rows: a
                // min-height inside one fixed 64px row overflowed it and the
                // next widget painted over the rest.
                gridRow: narrow ? `span ${pos.h}` : `${pos.y} / span ${pos.h}`,
                minHeight: 0,
                minWidth: 0,
                position: "relative",
                userSelect: editMode ? "none" : undefined,
                ...(gesture?.id === w.id ? { zIndex: 5, boxShadow: "0 8px 24px rgba(0,0,0,0.35)" } : {}),
                ...(editMode ? { outline: "1px dashed rgba(128,128,128,0.2)", outlineOffset: -1 } : {}),
              }}
            >
              <DashboardWidget
                widget={w}
                onEdit={() => onEditWidget?.(w)}
                onDuplicate={() => handleDuplicate(w)}
                onCopyLook={() => setLookOf(w.id)}
                onDelete={() => handleDelete(w)}
                onMoveStart={narrow || w.config?.locked ? undefined : (e) => start("move", e, w)}
                style={{ height: "100%" }}
              />
              {/* Resize handle — pointer events, no browser drag ghost */}
              {editMode && !narrow && !w.config?.locked && (
                <div
                  style={{
                    position: "absolute",
                    bottom: 0,
                    right: 0,
                    width: 20,
                    height: 20,
                    cursor: "nwse-resize",
                    touchAction: "none",
                    zIndex: 10,
                  }}
                  title="Drag to resize"
                  onPointerDown={(e) => start("resize", e, w)}
                />
              )}
            </div>
          );
        })}

        {/* Empty state */}
        {widgets.length === 0 && (
          <div style={{
            gridColumn: "1 / -1",
            gridRow: "1 / span 6",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            gap: 12,
          }}>
            <div style={{ opacity: 0.25 }}><WidgetIcon of="bar" size={48} /></div>
            {editMode ? (
              <>
                <div style={{ fontSize: 15, fontWeight: 500, color: "var(--havn-text)" }}>
                  Click <strong>+ Add widget</strong> to create your first visualization
                </div>
                <div style={{ fontSize: 12, color: "var(--havn-text-secondary)" }}>
                  Pick a table, select columns, and choose a chart type
                </div>
              </>
            ) : (
              <>
                <div style={{ fontSize: 15, fontWeight: 500, color: "var(--havn-text)" }}>
                  No widgets yet
                </div>
                {canWrite && (
                  <button
                    style={{ ...st.addBtn, marginTop: 4 }}
                    onClick={() => setEditMode(true)}
                  >
                    Start editing
                  </button>
                )}
              </>
            )}
          </div>
        )}
      </div>

      {lookOf && allWidgets.some((w) => w.id === lookOf) && (
        <CopyLook widget={allWidgets.find((w) => w.id === lookOf)} pages={pages} onClose={() => setLookOf(null)} />
      )}

      {/* Filter manager modal */}
      {showFilterManager && (
        <DashboardFilterManager withNew={showFilterManager === "new"} showConfirm={showConfirm} onClose={() => setShowFilterManager(false)} />
      )}

      {/* Settings panel */}
      {showSettings && (
        <FocusTrap
          labelledBy="havn-dashboard-settings-title"
          style={st.settingsOverlay}
          onClick={(e) => e.target === e.currentTarget && setShowSettings(false)}
          onEscape={() => setShowSettings(false)}
        >
          <div style={st.settingsPanel}>
            <div style={st.settingsHeader}>
              <h3 id="havn-dashboard-settings-title" style={{ margin: 0, fontSize: 16, fontWeight: 600, color: "var(--havn-text)" }}>Dashboard Settings</h3>
              <button style={{ background: "none", border: "none", color: "var(--havn-text-secondary)", fontSize: 20, cursor: "pointer" }} onClick={() => setShowSettings(false)} aria-label="Close">×</button>
            </div>
            <div style={st.settingsBody}>
              <p style={{ margin: "0 0 12px", fontSize: 12, color: "var(--havn-text-secondary)" }}>Every change is saved as you make it.{saving ? " Saving..." : ""}</p>
              <label style={st.settingsLabel}>Name</label>
              <TypedField style={st.settingsInput} value={dashboard?.name || ""} required aria-label="Name" onSave={(name) => saveDashboard({ name })} />

              <label style={st.settingsLabel}>Description</label>
              <TypedField as="textarea" style={{ ...st.settingsInput, minHeight: 60, resize: "vertical" }} value={dashboard?.description || ""}
                aria-label="Description"
                onSave={(description) => saveDashboard({ description })}
                placeholder="What does this dashboard show?" />

              <label style={st.settingsLabel}>Canvas color</label>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <PickedColor
                  aria-label="Canvas color"
                  value={dashboard?.settings?.canvasBgColor || "#1e1e2e"}
                  style={{ width: 36, height: 32, border: "1px solid var(--havn-border)", borderRadius: 4, padding: 1, cursor: "pointer", background: "none" }}
                  onSave={(canvasBgColor) => saveDashboard({ settings: { ...dashboard.settings, canvasBgColor } })}
                />
                {dashboard?.settings?.canvasBgColor && (
                  <button
                    style={{ background: "none", border: "1px solid var(--havn-border)", color: "var(--havn-text-secondary)", cursor: "pointer", padding: "4px 8px", borderRadius: 4, fontSize: 11 }}
                    onClick={() => saveDashboard({ settings: { ...dashboard.settings, canvasBgColor: undefined } })}
                  >
                    Reset
                  </button>
                )}
              </div>

              <label style={{ ...st.settingsLabel, marginTop: 12, display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={!!dashboard?.settings?.darkMode}
                  onChange={(e) => saveDashboard({ settings: { ...dashboard.settings, darkMode: e.target.checked } })}
                  style={{ accentColor: "var(--havn-accent)" }}
                />
                Dark mode
              </label>

              {simpleView && !dashboard.is_template && (
                <>
                  <label style={{ ...st.settingsLabel, marginTop: 12, display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={!!dashboard?.settings?.[SHOWN_IN_SIMPLE]}
                      onChange={(e) => saveDashboard({ settings: { ...dashboard.settings, [SHOWN_IN_SIMPLE]: e.target.checked || undefined } })}
                      style={{ accentColor: "var(--havn-accent)" }}
                    />
                    Show to people who only have the simple view
                  </label>
                  <div style={{ fontSize: 10, color: "var(--havn-text-secondary)", marginTop: 2 }}>
                    Everyone else sees this dashboard in the simple view already. People locked to the simple view see it only with this on, or when it holds a saved answer.
                  </div>
                </>
              )}

              <label style={{ ...st.settingsLabel, marginTop: 12 }}>Default time column</label>
              <select
                style={st.settingsInput}
                value={dashboard?.settings?.default_time_column || ""}
                onChange={(e) => saveDashboard({ settings: { ...dashboard.settings, default_time_column: e.target.value || undefined } })}
              >
                <option value="">None</option>
                {timeColumns.map(([title, list]) => (
                  <optgroup key={title} label={title}>
                    {list.map((c) => <option key={c} value={c}>{c}</option>)}
                  </optgroup>
                ))}
              </select>
              <div style={{ fontSize: 10, color: "var(--havn-text-secondary)", marginTop: 2 }}>
                Auto-select this column when adding widgets via the visual builder
              </div>

              <div style={{ marginTop: 16, fontSize: 12, color: "var(--havn-text-secondary)" }}>
                <div>Created by: {dashboard?.created_by || "–"}</div>
                <div>Created: {clockText(dashboard?.created_at) || "–"}</div>
                <div>Updated: {clockText(dashboard?.updated_at) || "–"}</div>
                <div>Widgets: {widgets.length}</div>
              </div>
              <button style={{ ...st.addBtn, marginTop: 16 }} onClick={() => setShowSettings(false)}>Done</button>
            </div>
          </div>
        </FocusTrap>
      )}

      {/* Share: published links, embed snippet, reports */}
      {showShareDialog && (
        <ShareDialog dashboard={dashboard} onClose={() => setShowShareDialog(false)} />
      )}
      {showViewAs && <ViewAsDialog dashboard={dashboard} onClose={() => setShowViewAs(false)} />}
    </div>
  );
}

// Page context menu (right-click on page tab)
/** A text that is saved when it is left and has changed. Enter leaves a field of one line. */
function TypedField({ as: As = "input", value, required, onSave, ...rest }) {
  const [typed, setTyped] = useState(value);
  useEffect(() => setTyped(value), [value]);
  const leave = () => {
    const text = typed.trim();
    if (required && !text) return setTyped(value);
    if (text !== value) onSave(text);
  };
  return (
    <As
      {...rest}
      value={typed}
      onChange={(e) => setTyped(e.target.value)}
      onBlur={leave}
      onKeyDown={(e) => { if (e.key === "Enter" && As === "input") e.currentTarget.blur(); }}
    />
  );
}

/** A colour that is saved when the picker is closed, not at every point the pointer passes in it. */
function PickedColor({ value, onSave, ...rest }) {
  const [picked, setPicked] = useState(value);
  const ref = useRef(null);
  const saveRef = useRef(onSave);
  saveRef.current = onSave;
  useEffect(() => setPicked(value), [value]);
  useEffect(() => {
    const input = ref.current;
    const done = () => saveRef.current(input.value);
    input.addEventListener("change", done);
    return () => input.removeEventListener("change", done);
  }, []);
  return <input type="color" ref={ref} {...rest} value={picked} onChange={(e) => setPicked(e.target.value)} />;
}

function MenuItem({ onClick, title, children }) {
  return (
    <button
      role="menuitem"
      style={st.dropdownItem}
      title={title}
      onClick={onClick}
      onMouseEnter={(e) => (e.currentTarget.style.background = "var(--havn-bg-secondary, rgba(128,128,128,0.1))")}
      onMouseLeave={(e) => (e.currentTarget.style.background = "none")}
    >
      {children}
    </button>
  );
}

function PageContextMenu({ x, y, onRename, onDelete, onClose }) {
  const ref = useRef(null);
  useDismiss(true, onClose, [ref]);

  return (
    <div ref={ref} style={{ position: "fixed", left: x, top: y, background: "var(--havn-bg)", border: "1px solid var(--havn-border)", borderRadius: 6, padding: 4, zIndex: 300, minWidth: 120, boxShadow: "0 4px 12px rgba(0,0,0,0.2)" }}>
      <button
        style={{ display: "block", width: "100%", background: "none", border: "none", color: "var(--havn-text)", cursor: "pointer", padding: "6px 10px", fontSize: 13, textAlign: "left", borderRadius: 4 }}
        onClick={onRename}
        onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-bg-secondary, rgba(128,128,128,0.1))"}
        onMouseLeave={(e) => e.currentTarget.style.background = "none"}
      >
        Rename
      </button>
      {onDelete && (
        <button
          style={{ display: "block", width: "100%", background: "none", border: "none", color: "var(--havn-red)", cursor: "pointer", padding: "6px 10px", fontSize: 13, textAlign: "left", borderRadius: 4 }}
          onClick={onDelete}
          onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-bg-secondary, rgba(128,128,128,0.1))"}
          onMouseLeave={(e) => e.currentTarget.style.background = "none"}
        >
          Delete
        </button>
      )}
    </div>
  );
}

// Quick-add widget menu
function AddWidgetMenu({ onAdd }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useDismiss(open, () => setOpen(false), [ref]);

  const templates = [
    { id: null, label: "Custom", desc: "Full visual builder" },
    { id: "bar", label: "Bar Chart", desc: "Compare categories" },
    { id: "line", label: "Time Series", desc: "Trend over time" },
    { id: "kpi", label: "KPI Card", desc: "Big number + delta" },
    { id: "table", label: "Data Table", desc: "Rows and columns" },
    { id: "text", label: "Text Note", desc: "Markdown content" },
    { id: "image", label: "Image", desc: "Embed an image" },
    { id: "divider", label: "Divider", desc: "Horizontal separator" },
    { id: "filter", label: "Filter", desc: "For the whole dashboard, under its title" },
  ];

  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button style={st.addBtn} onClick={() => setOpen(!open)}>
        + Add widget
      </button>
      {open && (
        <div className="havn-menu" style={st.addMenu}>
          {templates.map(t => (
            <button key={t.id || "custom"} style={st.addMenuItem}
              onClick={() => { setOpen(false); onAdd(t.id); }}
              onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-bg-secondary, rgba(128,128,128,0.1))"}
              onMouseLeave={(e) => e.currentTarget.style.background = "none"}>
              <span style={st.addMenuIcon}><WidgetIcon of={t.id || "custom"} /></span>
              <div>
                <div style={st.addMenuLabel}>{t.label}</div>
                <div style={st.addMenuDesc}>{t.desc}</div>
              </div>
            </button>
          ))}
          <p style={st.addMenuNote}>There is no map. Places can be shown as horizontal bars, the largest first.</p>
        </div>
      )}
    </div>
  );
}

const st = {
  // A flex child of the column that holds the filter bar above it; the
  // height:100% only applies where the parent is not a flex column.
  outer: {
    display: "flex",
    flexDirection: "column",
    height: "100%",
    flex: 1,
    minHeight: 0,
    overflow: "hidden",
  },
  fullscreen: {
    position: "fixed",
    inset: 0,
    zIndex: 9999,
    background: "var(--havn-bg)",
  },
  toolbar: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
    gap: "8px 12px",
    padding: "8px 16px",
    borderBottom: "1px solid var(--havn-border)",
    flexShrink: 0,
    background: "var(--havn-bg)",
  },
  toolbarLeft: {
    display: "flex",
    alignItems: "center",
    gap: 10,
    flex: "1 1 240px",
    minWidth: 0,
  },
  toolbarRight: {
    display: "flex",
    alignItems: "center",
    gap: 6,
    flexShrink: 0,
  },
  backBtn: {
    background: "none",
    border: "none",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    fontSize: 18,
    padding: "2px 8px",
  },
  dashName: {
    margin: 0,
    fontSize: 16,
    fontWeight: 600,
    color: "var(--havn-text)",
    cursor: "default",
    minWidth: 0,
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  },
  nameInput: {
    fontSize: 16,
    fontWeight: 600,
    color: "var(--havn-text)",
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    border: "1px solid var(--havn-accent)",
    borderRadius: 4,
    padding: "2px 8px",
    outline: "none",
  },
  toolBtn: {
    background: "none",
    border: "1px solid var(--havn-border)",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    padding: "5px 10px",
    borderRadius: 5,
    fontSize: 13,
    whiteSpace: "nowrap",
  },
  toolBtnDisabled: {
    opacity: 0.35,
    cursor: "default",
  },
  saveIndicator: {
    fontSize: 12,
    color: "var(--havn-text-secondary)",
    display: "flex",
    alignItems: "center",
    flexShrink: 0,
    whiteSpace: "nowrap",
    userSelect: "none",
  },
  saveDot: {
    display: "inline-block",
    width: 8,
    height: 8,
    borderRadius: "50%",
    marginRight: 5,
  },
  addBtn: {
    background: "none",
    border: "1px solid var(--havn-accent)",
    color: "var(--havn-accent)",
    cursor: "pointer",
    padding: "5px 12px",
    borderRadius: 5,
    fontSize: 13,
    fontWeight: 500,
    whiteSpace: "nowrap",
  },
  dropdown: {
    position: "absolute",
    top: "100%",
    right: 0,
    background: "var(--havn-bg)",
    border: "1px solid var(--havn-border)",
    borderRadius: 6,
    padding: 4,
    zIndex: 100,
    minWidth: 232,
    boxShadow: "0 4px 12px rgba(0,0,0,0.2)",
    marginTop: 4,
  },
  dropdownLabel: {
    padding: "6px 10px 4px",
    fontSize: 12,
    color: "var(--havn-text-secondary)",
  },
  dropdownChoices: {
    display: "flex",
    flexWrap: "wrap",
    gap: 4,
    padding: "0 10px 6px",
  },
  dropdownChoice: {
    background: "none",
    border: "1px solid var(--havn-border)",
    borderRadius: 4,
    color: "var(--havn-text)",
    cursor: "pointer",
    padding: "3px 8px",
    fontSize: 12,
  },
  dropdownChoiceOn: {
    borderColor: "var(--havn-accent)",
    color: "var(--havn-accent)",
    fontWeight: 600,
  },
  dropdownRule: {
    height: 1,
    margin: "4px 0",
    background: "var(--havn-border)",
  },
  dropdownItem: {
    display: "block",
    width: "100%",
    background: "none",
    border: "none",
    cursor: "pointer",
    padding: "6px 10px",
    fontSize: 13,
    textAlign: "left",
    borderRadius: 4,
    color: "var(--havn-text)",
    whiteSpace: "nowrap",
  },
  grid: {
    display: "grid",
    gridAutoRows: `${ROW_HEIGHT}px`,
    gap: GAP,
    padding: PADDING,
    flex: 1,
    overflow: "auto",
    // The browser would scroll along with the widgets that move, on top of what a drag scrolls.
    overflowAnchor: "none",
    position: "relative",
  },
  gridEdit: {},
  addMenu: {
    position: "absolute",
    top: "100%",
    right: 0,
    marginTop: 4,
    background: "var(--havn-bg)",
    border: "1px solid var(--havn-border)",
    borderRadius: 8,
    padding: 4,
    zIndex: 200,
    minWidth: 200,
    boxShadow: "0 8px 24px rgba(0,0,0,0.2)",
  },
  addMenuItem: {
    display: "flex",
    alignItems: "center",
    gap: 10,
    width: "100%",
    background: "none",
    border: "none",
    color: "var(--havn-text)",
    cursor: "pointer",
    padding: "8px 12px",
    borderRadius: 6,
    textAlign: "left",
    fontSize: 13,
    transition: "background 0.1s",
  },
  addMenuIcon: {
    width: 28,
    height: 28,
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    border: "1px solid var(--havn-border)",
    borderRadius: 6,
    fontSize: 14,
    fontWeight: 700,
    color: "var(--havn-accent)",
    flexShrink: 0,
  },
  addMenuLabel: { fontWeight: 600, fontSize: 13, color: "var(--havn-text)" },
  addMenuNote: { margin: 0, padding: "8px 12px", borderTop: "1px solid var(--havn-border)", fontSize: 11, lineHeight: 1.4, color: "var(--havn-text-secondary)", maxWidth: 220 },
  addMenuDesc: { fontSize: 11, color: "var(--havn-text-secondary)", marginTop: 1 },
  filterBar: { flexShrink: 0 },
  settingsOverlay: { position: "fixed", inset: 0, background: "rgba(0,0,0,0.4)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 10000 },
  settingsPanel: { background: "var(--havn-bg)", border: "1px solid var(--havn-border)", borderRadius: 12, width: 420, maxWidth: "90vw" },
  settingsHeader: { display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 20px", borderBottom: "1px solid var(--havn-border)" },
  settingsBody: { padding: 20 },
  settingsLabel: { display: "block", fontSize: 12, fontWeight: 600, color: "var(--havn-text-secondary)", marginBottom: 4, marginTop: 12 },
  settingsInput: { width: "100%", padding: "7px 10px", border: "1px solid var(--havn-border)", borderRadius: 6, background: "var(--havn-bg-secondary, var(--havn-bg))", color: "var(--havn-text)", fontSize: 13, outline: "none", boxSizing: "border-box" },
  pageTabBar: {
    display: "flex",
    alignItems: "center",
    gap: 2,
    padding: "0 16px",
    borderBottom: "1px solid var(--havn-border)",
    flexShrink: 0,
    background: "var(--havn-bg)",
    overflowX: "auto",
  },
  pageTab: {
    background: "none",
    border: "none",
    borderBottom: "2px solid transparent",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    padding: "8px 14px",
    fontSize: 13,
    fontWeight: 500,
    whiteSpace: "nowrap",
  },
  pageTabActive: {
    color: "var(--havn-accent)",
    borderBottomColor: "var(--havn-accent)",
    fontWeight: 600,
  },
  pageAddBtn: {
    background: "none",
    border: "1px dashed var(--havn-border)",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    padding: "4px 10px",
    borderRadius: 4,
    fontSize: 14,
    marginLeft: 4,
  },
};
