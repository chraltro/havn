import React, { createContext, useContext, useState, useCallback, useRef, useEffect, useMemo } from "react";
import { api } from "./api";
import { choosePeriod, chosenPeriod } from "./chosenPeriod";
import { hasQuery } from "./widgetSource";

const DashboardContext = createContext(null);

/** How many widgets one request asks for. */
const AT_A_TIME = 8;

// The last result of each widget under the filters, parameters and dates it was
// read with, so that a dashboard opened again is drawn before it is read again.
const lastResults = new Map();
const MOST_KEPT = 300;

function keepResult(key, result) {
  lastResults.delete(key);
  lastResults.set(key, result);
  if (lastResults.size > MOST_KEPT) lastResults.delete(lastResults.keys().next().value);
}

const MAX_UNDO = 30;

/** What is pressed in the charts, as the server is told of it. */
export const clicksOf = (crossFilters) => crossFilters.map((c) => ({ widget: c.sourceWidgetId, column: c.column, value: c.value }));

const pick = (from, keys) => JSON.parse(JSON.stringify(Object.fromEntries(keys.map((k) => [k, from?.[k] ?? null]))));

// What a widget is sent back as when it was deleted.
const WIDGET_FIELDS = ["id", "widget_type", "chart_type", "title", "sql_query", "config", "position", "filters", "cache_ttl", "sort_order", "source", "source_ref"];

// Saved views are not on the undo stack: a restored snapshot keeps the views
// the dashboard has now instead of deleting ones saved since.
function withCurrentViews(snapshot, current) {
  if (!("settings" in snapshot)) return snapshot;
  return { ...snapshot, settings: { ...(snapshot.settings || {}), saved_views: current?.settings?.saved_views } };
}

export function DashboardProvider({ children }) {
  const [dashboard, setDashboard] = useState(null);
  const [editMode, setEditMode] = useState(false);
  const [globalFilters, setGlobalFilters] = useState({});
  // What is pressed in the charts, one mark in each: they add up.
  const [crossFilters, setCrossFilters] = useState([]);
  const [widgetData, setWidgetData] = useState({});
  const [parameters, setParameters] = useState({});
  // The dates widgets that follow a period are read in; empty is the dashboard's own.
  const [period, setPeriod] = useState("");
  const choose = useCallback((id, next) => {
    choosePeriod(id, next);
    setPeriod(next);
  }, []);
  const [autoRefresh, setAutoRefresh] = useState(0);
  const refreshTimerRef = useRef(null);

  // Undo/Redo stacks
  const [undoStack, setUndoStack] = useState([]);
  const [redoStack, setRedoStack] = useState([]);

  // How many changes are on their way to the server. Every change is saved as it is made.
  const [unsaved, setUnsaved] = useState(0);
  const [lastSavedAt, setLastSavedAt] = useState(null);

  // Saved filter views
  const [savedViews, setSavedViews] = useState([]);

  // Toast notifications
  const [toasts, setToasts] = useState([]);
  const toastIdRef = useRef(0);
  const showToast = useCallback((message, type = "info", duration) => {
    const id = ++toastIdRef.current;
    setToasts(prev => [...prev, { id, message, type }]);
    // Errors stay up longer: they are read, not glanced at.
    setTimeout(() => setToasts(prev => prev.filter(t => t.id !== id)), duration ?? (type === "error" ? 6000 : 3000));
  }, []);

  // A failed write: the console for debugging, a toast so the user knows.
  const reportError = useCallback((what, e) => {
    console.error(`${what}:`, e);
    showToast(`${what}: ${e?.message || e}`, "error");
  }, [showToast]);

  // Changes are sent one after another, so that a later one never arrives before an earlier one.
  const lineRef = useRef(Promise.resolve());
  const write = useCallback((send) => {
    setUnsaved((n) => n + 1);
    const sent = lineRef.current.then(send);
    lineRef.current = sent.catch(() => {});
    return sent.then((got) => { setLastSavedAt(new Date()); return got; }).finally(() => setUnsaved((n) => n - 1));
  }, []);

  // A change that was saved, as the two calls that take it back and make it again.
  // Noted once the write has succeeded, so a failed save leaves nothing to undo.
  const pushUndo = useCallback((back, again) => {
    setUndoStack((prev) => [...prev, { back, again }].slice(-MAX_UNDO));
    setRedoStack([]);
  }, []);

  // The dashboard on the screen, and the parameters a newly opened one starts with.
  const shownRef = useRef(null);
  shownRef.current = dashboard;
  const openedWithRef = useRef(null);

  // Load a dashboard by ID
  const loadDashboard = useCallback(async (id) => {
    try {
      const full = await api.getDashboard(id);
      setDashboard(full);
      setWidgetData({});
      setGlobalFilters({});
      // Auto-enter edit mode for new/empty dashboards
      if (!full.widgets || full.widgets.length === 0) setEditMode(true);
      setCrossFilters([]);
      // Initialize parameters from dashboard settings
      const params = full.settings?.parameters || [];
      const defaults = {};
      for (const p of params) {
        defaults[p.name] = p.default ?? "";
      }
      // The same dashboard read again keeps its widgets mounted, and they are filled by the batch.
      if (shownRef.current?.id !== full.id) {
        const last = chosenPeriod(full.id);
        setPeriod(!last || last === (full.settings?.period || "last12") ? "" : last);
      }
      openedWithRef.current = shownRef.current?.id === full.id ? null : defaults;
      setParameters(defaults);
      // Initialize saved views
      setSavedViews(full.settings?.saved_views || []);
      // Reset undo/redo and dirty state on load
      setUndoStack([]);
      setRedoStack([]);
      setLastSavedAt(null);
      // Restore filters from URL if present
      try {
        const urlParams = new URLSearchParams(window.location.search);
        const restored = {};
        for (const [key, val] of urlParams.entries()) {
          if (!key.startsWith("f_")) continue;
          const filterId = key.slice(2);
          try { restored[filterId] = JSON.parse(val); } catch { restored[filterId] = val; }
        }
        if (Object.keys(restored).length > 0) setGlobalFilters(restored);
      } catch (_) {}
      return full;
    } catch (e) {
      reportError("Couldn't open the dashboard", e);
      return null;
    }
  }, [reportError]);

  // Close/unload dashboard
  const closeDashboard = useCallback(() => {
    setDashboard(null);
    setWidgetData({});
    setEditMode(false);
    setGlobalFilters({});
    setCrossFilters([]);
    setParameters({});
    setSavedViews([]);
    setUndoStack([]);
    setRedoStack([]);
    setLastSavedAt(null);
  }, []);

  // Ask for the results of `ids`, a screenful at a time from the top, so that
  // what is looked at first is there first. Answers can arrive out of order
  // when a filter changes under way: only the last question asked about a
  // widget may write its result. `fresh` reads the warehouse again even when
  // nothing in it has changed.
  const askedRef = useRef({});
  const askFor = useCallback(async (ids, { fresh = false } = {}) => {
    if (!dashboard || !ids.length) return;
    const id = dashboard.id;
    const filters = globalFilters;
    // The server keeps the pressed chart as it was, and says which of the others cannot follow.
    const click = clicksOf(crossFilters);
    const about = JSON.stringify([id, filters, click, parameters, period]);
    const seq = (askedRef.current.last = (askedRef.current.last || 0) + 1);
    for (const w of ids) askedRef.current[w] = seq;
    setWidgetData(prev => {
      const next = { ...prev };
      // What it showed the last time stands until the new answer is there.
      for (const w of ids) next[w] = { ...(prev[w]?.columns ? prev[w] : lastResults.get(`${about}|${w}`)), loading: true, error: null };
      return next;
    });
    const write = (entries) => setWidgetData(prev => {
      const next = { ...prev };
      for (const [w, result] of entries) if (askedRef.current[w] === seq) next[w] = { ...next[w], ...result, loading: false };
      return next;
    });
    const place = Object.fromEntries((dashboard.widgets || []).map(w => [w.id, (w.position?.y ?? 0) * 100 + (w.position?.x ?? 0)]));
    const sorted = [...ids].sort((a, b) => (place[a] ?? 0) - (place[b] ?? 0));
    const parts = [];
    for (let at = 0; at < sorted.length; at += AT_A_TIME) parts.push(sorted.slice(at, at + AT_A_TIME));
    const ask = async (widgets) => {
      const started = Date.now();
      try {
        const { results = {} } = await api.queryDashboardBatch(id, filters, parameters, period, { widgets, fresh, ...(click.length > 0 && { click }) });
        const fetchedAt = new Date().toISOString();
        write(widgets.map(w => {
          const result = results[w];
          if (!result) return [w, {}];
          if (!result.error) keepResult(`${about}|${w}`, result);
          return [w, { ...result, error: result.error || null, _fetchedAt: result.read_at || fetchedAt, _queryDuration: result.duration_ms ?? Date.now() - started }];
        }));
      } catch (e) {
        write(widgets.map(w => [w, { columns: [], rows: [], row_count: 0, error: e.message || "The query failed", _queryDuration: Date.now() - started }]));
      }
    };
    await ask(parts[0]);
    await Promise.all(parts.slice(1).map(ask));
  }, [dashboard, globalFilters, crossFilters, parameters, period]);
  const askForRef = useRef(askFor);
  askForRef.current = askFor;

  // Refresh one widget. Widgets ask as they mount, so those asked for in the same moment go together.
  const waitingRef = useRef(null);
  const refreshWidget = useCallback((widgetId, { fresh = false } = {}) => {
    if (fresh) return askForRef.current([widgetId], { fresh });
    if (!waitingRef.current) {
      const ids = [];
      waitingRef.current = { ids, done: Promise.resolve().then(() => {
        waitingRef.current = null;
        return askForRef.current(ids);
      }) };
    }
    waitingRef.current.ids.push(widgetId);
    return waitingRef.current.done;
  }, []);

  const refreshAll = useCallback(
    ({ fresh = false } = {}) => askFor((dashboard?.widgets || []).filter(hasQuery).map(w => w.id), { fresh }),
    [dashboard, askFor],
  );

  // Sync filter state to URL search params
  const syncFiltersToUrl = useCallback((filters) => {
    try {
      const url = new URL(window.location.href);
      // Clear old filter params
      for (const key of [...url.searchParams.keys()]) {
        if (key.startsWith("f_")) url.searchParams.delete(key);
      }
      // Set new filter params
      for (const [k, v] of Object.entries(filters)) {
        if (v !== null && v !== undefined && v !== "") {
          url.searchParams.set(`f_${k}`, typeof v === "object" ? JSON.stringify(v) : String(v));
        }
      }
      window.history.replaceState(null, "", url.toString());
    } catch (_) { /* ignore in non-browser env */ }
  }, []);

  // Restore filters from URL on dashboard load
  const restoreFiltersFromUrl = useCallback(() => {
    try {
      const params = new URLSearchParams(window.location.search);
      const restored = {};
      for (const [key, val] of params.entries()) {
        if (!key.startsWith("f_")) continue;
        const filterId = key.slice(2);
        try { restored[filterId] = JSON.parse(val); } catch { restored[filterId] = val; }
      }
      if (Object.keys(restored).length > 0) setGlobalFilters(restored);
    } catch (_) {}
  }, []);

  // Set a global filter and re-query
  const setFilter = useCallback((filterId, value) => {
    setGlobalFilters(prev => {
      const next = { ...prev };
      if (value === null || value === undefined || value === "") {
        delete next[filterId];
      } else {
        next[filterId] = value;
      }
      syncFiltersToUrl(next);
      return next;
    });
  }, [syncFiltersToUrl]);

  // Set cross-filter from a chart click
  const setCrossFilterValue = useCallback((widgetId, column, value) => {
    setCrossFilters(prev => {
      // The mark that is pressed again lets go. Another one takes its place: in the same chart, and in one
      // that is split the same way, since nothing is in March and in April at once.
      const others = prev.filter((c) => c.sourceWidgetId !== widgetId && c.column !== column);
      const again = prev.some((c) => c.sourceWidgetId === widgetId && c.column === column && c.value === value);
      return again ? others : [...others, { sourceWidgetId: widgetId, column, value }];
    });
  }, []);

  /** Lets go of what is pressed in one chart, or in all of them. */
  const clearCrossFilter = useCallback((widgetId) => setCrossFilters((prev) => (typeof widgetId === "string" ? prev.filter((c) => c.sourceWidgetId !== widgetId) : [])), []);

  // Set parameter value
  const setParameter = useCallback((name, value) => {
    setParameters(prev => ({ ...prev, [name]: value }));
  }, []);

  // Timers call through this ref: a closure captured when the timer was set
  // would run a refreshAll with stale filters and parameters.
  const refreshAllRef = useRef(refreshAll);
  refreshAllRef.current = refreshAll;

  // Auto-refresh on filter/parameter/crossFilters changes (debounced)
  const filterDebounceRef = useRef(null);
  useEffect(() => {
    // Another dashboard has just opened: each of its widgets asks for its
    // own data as it mounts, and asking for all of them here as well ran
    // every query twice.
    if (openedWithRef.current === parameters) {
      openedWithRef.current = null;
      return;
    }
    openedWithRef.current = null;
    if (!dashboard || !dashboard.widgets?.some(hasQuery)) return;
    if (filterDebounceRef.current) clearTimeout(filterDebounceRef.current);
    filterDebounceRef.current = setTimeout(() => refreshAllRef.current(), 300);
    return () => { if (filterDebounceRef.current) clearTimeout(filterDebounceRef.current); };
  }, [globalFilters, crossFilters, parameters, period]); // eslint-disable-line react-hooks/exhaustive-deps

  // Auto-refresh timer
  useEffect(() => {
    if (refreshTimerRef.current) {
      clearInterval(refreshTimerRef.current);
      refreshTimerRef.current = null;
    }
    if (autoRefresh > 0 && dashboard) {
      refreshTimerRef.current = setInterval(() => {
        if (!document.hidden) {
          refreshAllRef.current({ fresh: true });
        }
      }, autoRefresh * 1000);
    }
    return () => {
      if (refreshTimerRef.current) clearInterval(refreshTimerRef.current);
    };
  }, [autoRefresh, dashboard]); // eslint-disable-line react-hooks/exhaustive-deps

  // Each of these writes one kind of change and shows it once it is saved. Undo and redo use the same ones.
  const id = dashboard?.id;
  const put = useMemo(() => {
    const show = (change) => setDashboard((prev) => (prev?.id === id ? { ...prev, ...change(prev) } : prev));
    const widgets = (change) => show((d) => ({ widgets: change(d.widgets || []) }));
    return {
      async fields(updates) {
        const result = await write(() => api.updateDashboard(id, updates));
        show(() => ({ ...updates, ...result }));
      },
      async added(widget) {
        const w = await write(() => api.addWidget(id, widget));
        widgets((all) => [...all, w]);
        return w;
      },
      async changed(widgetId, updates) {
        const w = await write(() => api.updateWidget(id, widgetId, updates));
        widgets((all) => all.map((ww) => (ww.id === widgetId ? { ...ww, ...w } : ww)));
        return w;
      },
      async removed(widgetId) {
        await write(() => api.deleteWidget(id, widgetId));
        widgets((all) => all.filter((w) => w.id !== widgetId));
        setWidgetData(({ [widgetId]: _gone, ...rest }) => rest);
      },
      async moved(positions) {
        await write(() => api.updateWidgetPositions(id, positions));
        const to = new Map(positions.map((p) => [p.id, p.position]));
        widgets((all) => all.map((w) => (to.has(w.id) ? { ...w, position: to.get(w.id) } : w)));
      },
    };
  }, [id, write]);

  // Update dashboard on server. Resolves true once saved, false on failure.
  const saveDashboard = useCallback(async (updates) => {
    if (!dashboard) return false;
    const before = pick(dashboard, Object.keys(updates));
    try {
      await put.fields(updates);
      pushUndo(
        () => put.fields(withCurrentViews(before, shownRef.current)),
        () => put.fields(withCurrentViews(updates, shownRef.current)),
      );
      return true;
    } catch (e) {
      reportError("Couldn't save the dashboard", e);
      return false;
    }
  }, [dashboard, put, pushUndo, reportError]);

  // Add widget. Resolves to the new widget, or null on failure.
  const addWidget = useCallback(async (widgetData) => {
    if (!dashboard) return null;
    try {
      const w = await put.added(widgetData);
      pushUndo(() => put.removed(w.id), () => put.added(pick(w, WIDGET_FIELDS)));
      return w;
    } catch (e) {
      reportError("Couldn't add the widget", e);
      return null;
    }
  }, [dashboard, put, pushUndo, reportError]);

  // Update widget. Resolves to the saved widget, or null on failure.
  const updateWidget = useCallback(async (widgetId, updates) => {
    if (!dashboard) return null;
    // What a widget shows and where it comes from belong together.
    const asked = "source" in updates || "sql_query" in updates ? [...Object.keys(updates), "source", "source_ref"] : Object.keys(updates);
    const before = pick(dashboard.widgets?.find((w) => w.id === widgetId), [...new Set(asked)]);
    const change = async (to) => {
      await put.changed(widgetId, to);
      refreshWidget(widgetId);
    };
    try {
      const w = await put.changed(widgetId, updates);
      pushUndo(() => change(before), () => change(updates));
      return w;
    } catch (e) {
      reportError("Couldn't save the widget", e);
      return null;
    }
  }, [dashboard, put, pushUndo, refreshWidget, reportError]);

  // Several widgets in one step: [{ id, updates }]. Resolves true once all are saved.
  const updateWidgets = useCallback(async (changes) => {
    if (!dashboard) return false;
    const before = changes.map(({ id: one, updates }) => ({ id: one, updates: pick(dashboard.widgets?.find((w) => w.id === one), Object.keys(updates)) }));
    const saved = [];
    const change = async (all) => { for (const c of all) await put.changed(c.id, c.updates); };
    const note = () => pushUndo(() => change(before.slice(0, saved.length)), () => change(changes.slice(0, saved.length)));
    try {
      for (const c of changes) saved.push(await put.changed(c.id, c.updates));
      note();
      return true;
    } catch (e) {
      // What did get saved can still be taken back.
      if (saved.length) note();
      reportError("Couldn't save the widgets", e);
      return false;
    }
  }, [dashboard, put, pushUndo, reportError]);

  // Delete widget. Resolves true once deleted.
  const removeWidget = useCallback(async (widgetId) => {
    const widget = dashboard?.widgets?.find((w) => w.id === widgetId);
    if (!dashboard) return false;
    try {
      await put.removed(widgetId);
      if (widget) pushUndo(() => put.added(pick(widget, WIDGET_FIELDS)), () => put.removed(widgetId));
      return true;
    } catch (e) {
      reportError("Couldn't delete the widget", e);
      return false;
    }
  }, [dashboard, put, pushUndo, reportError]);

  // Batch position update. The canvas only previews a drag locally, so on
  // failure the widget simply stays where the server has it.
  const updatePositions = useCallback(async (positions) => {
    if (!dashboard) return false;
    const before = (dashboard.widgets || []).filter((w) => positions.some((p) => p.id === w.id)).map((w) => ({ id: w.id, position: w.position }));
    try {
      await put.moved(positions);
      pushUndo(() => put.moved(before), () => put.moved(positions));
      return true;
    } catch (e) {
      reportError("Couldn't save the widget layout", e);
      return false;
    }
  }, [dashboard, put, pushUndo, reportError]);

  // One step at a time, so two quick presses cannot land out of order. A step
  // that could not be saved stays where it was, to be tried again.
  const steppingRef = useRef(false);
  const step = useCallback(async (from, setFrom, setTo, way, failed) => {
    const entry = from[from.length - 1];
    if (!entry || steppingRef.current) return;
    steppingRef.current = true;
    try {
      await entry[way]();
      setFrom((s) => s.filter((e) => e !== entry));
      setTo((s) => [...s, entry]);
    } catch (e) {
      reportError(failed, e);
    } finally {
      steppingRef.current = false;
    }
  }, [reportError]);
  const undo = useCallback(() => step(undoStack, setUndoStack, setRedoStack, "back", "Couldn't undo"), [step, undoStack]);
  const redo = useCallback(() => step(redoStack, setRedoStack, setUndoStack, "again", "Couldn't redo"), [step, redoStack]);

  const canUndo = undoStack.length > 0;
  const canRedo = redoStack.length > 0;

  // Saved filter views
  const saveView = useCallback(async (name) => {
    if (!dashboard) return;
    const view = {
      id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
      name,
      filters: { ...globalFilters },
      parameters: { ...parameters },
      clicks: crossFilters,
      period,
      created_at: new Date().toISOString(),
    };
    const updated = [...savedViews, view];
    setSavedViews(updated);
    try {
      await write(() => api.updateDashboard(dashboard.id, { settings: { ...dashboard.settings, saved_views: updated } }));
      setDashboard(prev => ({ ...prev, settings: { ...prev.settings, saved_views: updated } }));
    } catch (e) {
      setSavedViews(prev => prev.filter(v => v.id !== view.id));
      reportError("Couldn't save the view", e);
    }
  }, [dashboard, globalFilters, crossFilters, parameters, period, savedViews, reportError, write]);

  const loadView = useCallback((viewId) => {
    const view = savedViews.find(v => v.id === viewId);
    if (!view) return;
    // Apply filters
    setGlobalFilters(view.filters || {});
    const there = new Set((dashboard.widgets || []).map((w) => w.id));
    setCrossFilters((view.clicks || []).filter((c) => there.has(c.sourceWidgetId)));
    // Apply parameters
    if (view.parameters) {
      setParameters(view.parameters);
    }
    // Views saved before they had a period leave it as it is.
    if (view.period !== undefined) choose(dashboard.id, view.period);
  }, [dashboard, savedViews, choose]);

  const deleteView = useCallback(async (viewId) => {
    if (!dashboard) return;
    const index = savedViews.findIndex(v => v.id === viewId);
    if (index < 0) return;
    const removed = savedViews[index];
    const updated = savedViews.filter(v => v.id !== viewId);
    setSavedViews(updated);
    try {
      await write(() => api.updateDashboard(dashboard.id, { settings: { ...dashboard.settings, saved_views: updated } }));
      setDashboard(prev => ({ ...prev, settings: { ...prev.settings, saved_views: updated } }));
    } catch (e) {
      // Put the view back where it was.
      setSavedViews(prev => prev.some(v => v.id === viewId) ? prev : [...prev.slice(0, index), removed, ...prev.slice(index)]);
      reportError("Couldn't delete the view", e);
    }
  }, [dashboard, savedViews, reportError, write]);

  const value = {
    dashboard,
    editMode,
    setEditMode,
    globalFilters,
    crossFilters,
    widgetData,
    parameters,
    period,
    setPeriod: (next) => choose(dashboard.id, next),
    autoRefresh,
    setAutoRefresh,
    loadDashboard,
    closeDashboard,
    saveDashboard,
    setFilter,
    setCrossFilter: setCrossFilterValue,
    clearCrossFilter,
    setParameter,
    refreshWidget,
    refreshAll,
    addWidget,
    updateWidget,
    updateWidgets,
    removeWidget,
    updatePositions,
    undo,
    redo,
    canUndo,
    canRedo,
    saving: unsaved > 0,
    lastSavedAt,
    savedViews,
    saveView,
    loadView,
    deleteView,
    toasts,
    showToast,
  };

  return (
    <DashboardContext.Provider value={value}>
      {children}
      {/* Toast notifications */}
      {toasts.length > 0 && (
        <div style={{
          position: "fixed", bottom: 20, right: 20, zIndex: 10001,
          display: "flex", flexDirection: "column", gap: 8, pointerEvents: "none",
        }}>
          {toasts.map(t => (
            <div key={t.id} role={t.type === "error" ? "alert" : "status"} style={{
              background: t.type === "error" ? "var(--havn-red)" : t.type === "success" ? "var(--havn-green)" : "var(--havn-bg-secondary, #1e1e2e)",
              color: t.type === "error" ? "var(--havn-on-red)" : t.type === "success" ? "var(--havn-on-green)" : "var(--havn-text)",
              border: "1px solid var(--havn-border)",
              borderRadius: 8, padding: "8px 16px", fontSize: 13,
              boxShadow: "0 4px 12px rgba(0,0,0,0.3)",
              animation: "fadeInUp 0.2s ease-out",
              pointerEvents: "auto",
            }}>
              {t.message}
            </div>
          ))}
        </div>
      )}
    </DashboardContext.Provider>
  );
}

export function useDashboard() {
  const ctx = useContext(DashboardContext);
  if (!ctx) throw new Error("useDashboard must be used within DashboardProvider");
  return ctx;
}

export default DashboardContext;
