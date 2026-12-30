import React, { createContext, useContext, useState, useCallback, useRef, useEffect, useMemo } from "react";
import { api, Kept, sawDashboard } from "./api";
import { choosePeriod, chosenPeriod } from "./chosenPeriod";
import { asChosen, openedWith, withFilters } from "./filterAddress";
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

/** What is pressed in the charts, as the server is told of it. */
export const clicksOf = (crossFilters) => crossFilters.map((c) => ({ widget: c.sourceWidgetId, column: c.column, value: c.value }));

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** What is new or gone in `now`, as the server merges it: null takes a setting away. */
function settingsChanged(was = {}, now = {}) {
  const keys = new Set([...Object.keys(was), ...Object.keys(now)]);
  return Object.fromEntries([...keys].filter((k) => !same(was[k], now[k])).map((k) => [k, now[k] ?? null]));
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

  // The dashboard on the screen, and the parameters a newly opened one starts with.
  const shownRef = useRef(null);
  shownRef.current = dashboard;
  const openedWithRef = useRef(null);
  // The way a change made elsewhere was asked about: the next press takes it.
  const sureRef = useRef(null);

  // Load a dashboard by ID
  const loadDashboard = useCallback(async (id) => {
    try {
      const full = await api.getDashboard(id);
      sawDashboard(id, full.steps);
      setDashboard(full);
      setWidgetData({});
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
      sureRef.current = null;
      setLastSavedAt(null);
      setGlobalFilters(openedWith(full.starts));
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
    const set = Object.fromEntries(Object.entries(filters).filter(([, v]) => v !== null && v !== undefined && v !== ""));
    window.history.replaceState(null, "", withFilters(window.location.pathname + window.location.search, asChosen(set, shownRef.current?.starts)));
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

  /** Lets go of everything that is chosen. With `start` the dashboard is as it opens. */
  const resetFilters = useCallback((start) => {
    const next = start ? openedWith(shownRef.current?.starts, {}) : {};
    setGlobalFilters(next);
    syncFiltersToUrl(next);
    setCrossFilters([]);
  }, [syncFiltersToUrl]);

  const loadChoices = useCallback((filter) => api.dashboardFilterOptions(shownRef.current.id, filter.id), []);

  // Set cross-filter from a chart click
  const setCrossFilterValue = useCallback((widgetId, column, value, also) => {
    // A piece of a stack is of two columns: March, and the product group.
    const marks = [{ column, value }, ...(also ? [also] : [])].map((m) => ({ sourceWidgetId: widgetId, ...m }));
    setCrossFilters(prev => {
      // The mark that is pressed again lets go. Another one takes its place: in the same chart, and in one
      // that is split the same way, since nothing is in March and in April at once.
      const others = prev.filter((c) => c.sourceWidgetId !== widgetId && !marks.some((m) => m.column === c.column));
      const mine = prev.filter((c) => c.sourceWidgetId === widgetId);
      const again = mine.length === marks.length && marks.every((m) => mine.some((c) => c.column === m.column && c.value === m.value));
      return again ? others : [...others, ...marks];
    });
  }, []);

  /** Lets go of one mark, or of all of them. */
  const clearCrossFilter = useCallback((widgetId, column) => setCrossFilters((prev) => (typeof widgetId === "string" ? prev.filter((c) => c.sourceWidgetId !== widgetId || c.column !== column) : [])), []);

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
    const readAgain = async () => {
      const now = await api.getDashboard(id);
      sawDashboard(id, now.steps);
      show(() => now);
    };
    // How many steps there are now comes with every answer.
    const saved = async (send) => {
      let sent;
      try {
        sent = await write(send);
      } catch (e) {
        if (!(e instanceof Kept)) throw e;
        // The version that was chosen instead is somebody else's, and not on this page yet.
        await readAgain();
        throw e;
      }
      const { steps, ...got } = sent ?? {};
      if (steps?.others) readAgain();
      else if (steps) show(() => ({ steps }));
      sureRef.current = null;
      return got;
    };
    // Others may stand elsewhere once one has come or gone.
    const stand = (places) => (all) => (places ? all.map((w) => (places[w.id] ? { ...w, position: places[w.id] } : w)) : all);
    return {
      async fields({ settings, ...updates }) {
        const settings_changes = settings && settingsChanged(shownRef.current?.settings, settings);
        const result = await saved(() => api.updateDashboard(id, { ...updates, ...(settings && { settings_changes }) }));
        const was = shownRef.current?.starts ?? {};
        show(() => ({ ...updates, ...(settings && { settings }), ...result }));
        // A filter that was given another value to start with is set to it here as well.
        const begins = Object.entries(result.starts ?? {}).filter(([k, v]) => !same(v, was[k]));
        if (begins.length) setGlobalFilters((prev) => ({ ...prev, ...Object.fromEntries(begins) }));
      },
      async added(widget) {
        const { places, ...w } = await saved(() => api.addWidget(id, widget));
        widgets((all) => stand(places)([...all, w]));
        return w;
      },
      async changed(widgetId, updates) {
        const w = await saved(() => api.updateWidget(id, widgetId, updates));
        widgets((all) => all.map((ww) => (ww.id === widgetId ? { ...ww, ...w } : ww)));
        return w;
      },
      async together(changes) {
        const { widgets: made = [] } = await saved(() => api.updateWidgets(id, changes));
        const by = new Map(made.map((w) => [w.id, w]));
        widgets((all) => all.map((w) => (by.has(w.id) ? { ...w, ...by.get(w.id) } : w)));
      },
      async removed(widgetId) {
        const { places } = await saved(() => api.deleteWidget(id, widgetId));
        show((d) => ({ on_no_page: d.on_no_page?.filter((w) => w !== widgetId) }));
        widgets((all) => stand(places)(all.filter((w) => w.id !== widgetId)));
        setWidgetData(({ [widgetId]: _gone, ...rest }) => rest);
      },
      async moved(positions) {
        await saved(() => api.updateWidgetPositions(id, positions));
        const to = new Map(positions.map((p) => [p.id, p.position]));
        widgets((all) => all.map((w) => (to.has(w.id) ? { ...w, position: to.get(w.id) } : w)));
        show(() => ({ arranged: true }));
      },
      async withoutPage(pageId) {
        await saved(() => api.deletePage(id, pageId));
        const now = await api.getDashboard(id);
        show(() => now);
      },
    };
  }, [id, write]);

  // Update dashboard on server. Resolves true once saved, false on failure.
  const saveDashboard = useCallback(async (updates) => {
    if (!dashboard) return false;
    try {
      await put.fields(updates);
      return true;
    } catch (e) {
      reportError("Couldn't save the dashboard", e);
      return false;
    }
  }, [dashboard, put, reportError]);

  // Take a page away with everything on it. Resolves true once it is gone.
  const deletePage = useCallback(async (pageId) => {
    try {
      await put.withoutPage(pageId);
      return true;
    } catch (e) {
      reportError("Couldn't delete the page", e);
      return false;
    }
  }, [put, reportError]);

  // Add widget. Resolves to the new widget, or null on failure.
  const addWidget = useCallback(async (widgetData) => {
    if (!dashboard) return null;
    try {
      return await put.added(widgetData);
    } catch (e) {
      reportError("Couldn't add the widget", e);
      return null;
    }
  }, [dashboard, put, reportError]);

  // Update widget. Resolves to the saved widget, or null on failure.
  const updateWidget = useCallback(async (widgetId, updates) => {
    if (!dashboard) return null;
    try {
      return await put.changed(widgetId, updates);
    } catch (e) {
      reportError("Couldn't save the widget", e);
      return null;
    }
  }, [dashboard, put, reportError]);

  // Several widgets in one step: [{ id, updates }]. Resolves true once all are saved; when one cannot be, none is.
  const updateWidgets = useCallback(async (changes) => {
    if (!dashboard) return false;
    try {
      await put.together(changes);
      return true;
    } catch (e) {
      reportError("Couldn't save the widgets", e);
      return false;
    }
  }, [dashboard, put, reportError]);

  // Delete widget. Resolves true once deleted.
  const removeWidget = useCallback(async (widgetId) => {
    if (!dashboard) return false;
    try {
      await put.removed(widgetId);
      return true;
    } catch (e) {
      reportError("Couldn't delete the widget", e);
      return false;
    }
  }, [dashboard, put, reportError]);

  // Batch position update. The canvas only previews a drag locally, so on
  // failure the widget simply stays where the server has it.
  const updatePositions = useCallback(async (positions) => {
    if (!dashboard) return false;
    try {
      await put.moved(positions);
      return true;
    } catch (e) {
      reportError("Couldn't save the widget layout", e);
      return false;
    }
  }, [dashboard, put, reportError]);

  // One history for both views, kept by the server. One step at a time, so two quick presses cannot land out of order.
  const steppingRef = useRef(false);
  const step = useCallback(async (way, failed) => {
    if (!id || steppingRef.current) return;
    steppingRef.current = true;
    const sure = sureRef.current === way;
    sureRef.current = null;
    try {
      const was = new Map((shownRef.current?.widgets || []).map((w) => [w.id, w]));
      const { ask, said, dashboard: now } = await write(() => api.stepDashboard(id, way, sure));
      if (ask) {
        // The next press means it.
        sureRef.current = way;
        showToast(ask, "info", 9000);
        return;
      }
      setDashboard((d) => (d?.id === id ? now : d));
      if (said) showToast(said);
      const shows = ({ position: _p, sort_order: _s, ...w }) => w;
      for (const w of now.widgets) if (was.has(w.id) && hasQuery(w) && !same(shows(was.get(w.id)), shows(w))) refreshWidget(w.id);
    } catch (e) {
      reportError(failed, e);
    } finally {
      steppingRef.current = false;
    }
  }, [id, refreshWidget, reportError, showToast, write]);
  const undo = useCallback(() => step("undo", "Couldn't undo"), [step]);
  const redo = useCallback(() => step("redo", "Couldn't redo"), [step]);

  const steps = dashboard?.steps;
  const canUndo = !!steps?.undo;
  const canRedo = !!steps?.redo;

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
      await write(() => api.updateDashboard(dashboard.id, { settings_changes: { saved_views: updated } }));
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
    syncFiltersToUrl(view.filters || {});
    const there = new Set((dashboard.widgets || []).map((w) => w.id));
    setCrossFilters((view.clicks || []).filter((c) => there.has(c.sourceWidgetId)));
    // Apply parameters
    if (view.parameters) {
      setParameters(view.parameters);
    }
    // Views saved before they had a period leave it as it is.
    if (view.period !== undefined) choose(dashboard.id, view.period);
  }, [dashboard, savedViews, choose, syncFiltersToUrl]);

  const deleteView = useCallback(async (viewId) => {
    if (!dashboard) return;
    const index = savedViews.findIndex(v => v.id === viewId);
    if (index < 0) return;
    const removed = savedViews[index];
    const updated = savedViews.filter(v => v.id !== viewId);
    setSavedViews(updated);
    try {
      await write(() => api.updateDashboard(dashboard.id, { settings_changes: { saved_views: updated } }));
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
    resetFilters,
    loadChoices,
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
    undoWhat: steps?.undo_what,
    redoWhat: steps?.redo_what,
    deletePage,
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
