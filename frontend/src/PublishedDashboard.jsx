import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import Waiting from "./Waiting";
import { api } from "./api";
import DashboardContext from "./DashboardContext";
import { BrandContext } from "./charts/brand";
import DashboardWidget from "./DashboardWidget";
import { useStanding } from "./dashboardPlaces";
import { GAP, GRID_COLS, ROW_HEIGHT, readingOrder } from "./gridLayout";
import { themed } from "./simple/themes";
import DashboardFilterBar from "./DashboardFilterBar";
import { openedWith } from "./filterAddress";
import { usePaper } from "./print/Paper";
import { engineerBoard } from "./print/engineerBoard";
import { useTheme } from "./ThemeProvider";
import { COLOR_THEMES } from "./themes";
import PasswordInput from "./PasswordInput";
import { accountProblem } from "./LoginPage";
import { useCellSum } from "./table/cellSum";

/*
 * The published, read-only view of a dashboard at /p/<key>.
 *
 * No editor chrome and no SQL: the page gets a SQL-free definition from
 * /api/published/<key> and asks the server to run the dashboard's saved
 * queries with the viewer's filter values. Widgets render through the same
 * DashboardWidget the editor uses, fed by a read-only DashboardContext.
 *
 * ?embed=1 trims the header for iframes; ?theme=<color theme id> picks a
 * theme (e.g. havn-light to match a light host page).
 */

const NARROW_PX = 760;
const AUTO_REFRESH_MS = 5 * 60 * 1000;
/** Widgets asked for together. The first request holds the top of the page. */
const AT_A_TIME = 8;

export function publishedKeyFromPath(pathname) {
  const m = /^\/p\/([^/?#]+)\/?$/.exec(pathname || "");
  return m ? decodeURIComponent(m[1]) : null;
}

function fmtWhen(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  if (isNaN(d)) return null;
  return d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function relativeAge(iso, now = Date.now()) {
  if (!iso) return null;
  const t = new Date(iso).getTime();
  if (isNaN(t)) return null;
  const mins = Math.max(0, Math.round((now - t) / 60000));
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} days ago`;
}

/** Phone layout groups: runs of KPI widgets become one two-up row each. */
export function stackGroups(widgets) {
  const out = [];
  for (const w of readingOrder(widgets)) {
    const last = out[out.length - 1];
    if (w.widget_type === "kpi" && last?.kpis) last.kpis.push(w);
    else if (w.widget_type === "kpi") out.push({ key: `k-${w.id}`, kpis: [w] });
    else out.push({ key: w.id, widget: w });
  }
  return out;
}

function stackedHeight(w) {
  const h = (w.position?.h || 4) * ROW_HEIGHT;
  if (w.widget_type === "divider") return 24;
  // A list of names keeps its height, and the others are as high as what they hold.
  if (w.widget_type === "filter") return "auto";
  if (w.widget_type === "text") return Math.max(100, Math.min(h, 320));
  return Math.max(240, Math.min(h, 420));
}

export default function PublishedDashboard({ shareKey }) {
  useCellSum();
  const params = useMemo(() => new URLSearchParams(window.location.search), []);
  const embed = params.get("embed") === "1";
  const { setColorThemeId } = useTheme();

  useEffect(() => {
    const t = params.get("theme");
    if (t && COLOR_THEMES[t]) setColorThemeId(t);
  }, [params, setColorThemeId]);

  const [state, setState] = useState({ status: "loading" });
  const [widgetData, setWidgetData] = useState({});
  const [globalFilters, setGlobalFilters] = useState({});
  // Those the reader has emptied, so that they do not stay as the dashboard starts.
  const [emptied, setEmptied] = useState(() => new Set());
  const [parameters, setParameters] = useState({});
  const [freshness, setFreshness] = useState(null);
  const [loadedAt, setLoadedAt] = useState(null);
  const [activePage, setActivePage] = useState(null);
  const seqRef = useRef(0);

  const load = useCallback(async () => {
    try {
      const data = await api.getPublished(shareKey);
      const defaults = {};
      for (const p of data.dashboard.settings?.parameters || []) defaults[p.name] = p.default ?? "";
      setParameters(defaults);
      setGlobalFilters(openedWith(data.dashboard.starts, {}));
      setEmptied(new Set());
      setFreshness(data.freshness);
      document.title = `${data.dashboard.name} · havn`;
      setState({ status: "ready", data });
    } catch (e) {
      const msg = e?.message || "This link could not be opened.";
      if (msg === "Authentication required") setState({ status: "signin" });
      else setState({ status: "error", message: msg });
    }
  }, [shareKey]);

  useEffect(() => { load(); }, [load]);

  const dashboard = useMemo(() => {
    if (state.status !== "ready") return null;
    const d = state.data.dashboard;
    return {
      ...d,
      // DashboardWidget only checks that a query exists; the SQL stays on the server.
      widgets: d.widgets.map(w => ({ ...w, sql_query: w.has_query ? "saved" : null })),
    };
  }, [state]);

  // The request each widget waits for: an answer to an older one is not written over a newer.
  const askedRef = useRef({});
  const runQueries = useCallback(async (widgetIds, { unattended = false } = {}) => {
    if (!dashboard) return;
    const seq = ++seqRef.current;
    const targets = widgetIds || readingOrder(dashboard.widgets.filter(w => w.has_query)).map(w => w.id);
    for (const id of targets) askedRef.current[id] = seq;
    const write = (ids, make) => setWidgetData(prev => {
      const next = { ...prev };
      for (const id of ids) if (askedRef.current[id] === seq) next[id] = make(id, prev[id]);
      return next;
    });
    write(targets, (_, was) => ({ ...was, loading: true, error: null }));
    const ask = async (ids) => {
      try {
        const res = await api.queryPublished(shareKey, { ...Object.fromEntries([...emptied].map((c) => [c, ""])), ...globalFilters }, parameters, ids);
        const now = new Date().toISOString();
        write(ids, (id) => {
          const r = res.results?.[id] || { columns: [], rows: [], row_count: 0 };
          return { ...r, loading: false, error: r.error || null, _fetchedAt: r.read_at || now };
        });
        if (seq !== seqRef.current) return;
        if (res.freshness) setFreshness(res.freshness);
        setLoadedAt(new Date());
      } catch (e) {
        if (e?.message === "Authentication required") { setState({ status: "signin" }); return; }
        // A screen on a wall keeps its numbers when one reading in between fails: the age beside the title tells how old they are.
        write(ids, (_, was) => unattended && was?.rows?.length
          ? { ...was, loading: false }
          : { columns: [], rows: [], row_count: 0, loading: false, error: e?.message || "Could not load" });
      }
    };
    const parts = [];
    for (let at = 0; at < targets.length; at += AT_A_TIME) parts.push(targets.slice(at, at + AT_A_TIME));
    if (parts.length) await ask(parts[0]);
    await Promise.all(parts.slice(1).map(ask));
  }, [dashboard, shareKey, globalFilters, emptied, parameters]);

  const runRef = useRef(runQueries);
  runRef.current = runQueries;

  // Initial load, and re-run when filters change (debounced like the editor).
  const begunRef = useRef(false);
  useEffect(() => {
    if (!dashboard) return undefined;
    const t = setTimeout(() => runRef.current(), begunRef.current ? 250 : 0);
    begunRef.current = true;
    return () => clearTimeout(t);
  }, [dashboard, globalFilters, emptied, parameters]);

  // Keep a wall-mounted or long-open view current.
  useEffect(() => {
    if (!dashboard) return undefined;
    const id = setInterval(() => { if (!document.hidden) runRef.current(null, { unattended: true }); }, AUTO_REFRESH_MS);
    return () => clearInterval(id);
  }, [dashboard]);

  const setFilter = useCallback((col, value) => {
    setEmptied((was) => new Set([...was, col]));
    setGlobalFilters(prev => {
      const next = { ...prev };
      if (value === null || value === undefined || value === "" || (Array.isArray(value) && value.length === 0)) delete next[col];
      else next[col] = value;
      return next;
    });
  }, []);

  const resetFilters = useCallback((start) => {
    setEmptied(new Set(start ? [] : Object.keys(dashboard?.starts || {})));
    setGlobalFilters(start ? openedWith(dashboard?.starts, {}) : {});
  }, [dashboard]);

  const optionsCache = useRef(new Map());
  const loadChoices = useCallback(async (filter) => {
    if (!optionsCache.current.has(filter.id)) optionsCache.current.set(filter.id, await api.publishedFilterOptions(shareKey, filter.id));
    return optionsCache.current.get(filter.id);
  }, [shareKey]);
  const loadFilterOptions = useCallback(async (filter) => filter.options || (await loadChoices(filter)).options || [], [loadChoices]);

  const ctx = useMemo(() => ({
    dashboard,
    readOnly: true,
    editMode: false,
    setEditMode: () => {},
    globalFilters,
    crossFilters: [],
    widgetData,
    parameters,
    setFilter,
    setParameter: (name, value) => setParameters(prev => ({ ...prev, [name]: value })),
    setCrossFilter: () => {},
    clearCrossFilter: () => {},
    refreshWidget: (id) => runRef.current([id]),
    refreshAll: () => runRef.current(),
    updateWidget: () => {},
    savedViews: [],
    saveView: () => {},
    loadView: () => {},
    deleteView: () => {},
    showToast: () => {},
    loadFilterOptions,
    loadChoices,
    resetFilters,
    emptied,
  }), [dashboard, globalFilters, emptied, widgetData, parameters, setFilter, resetFilters, loadChoices, loadFilterOptions]);

  // Width-driven layout: the page may live in a narrow iframe on a wide screen.
  const bodyRef = useRef(null);
  const [width, setWidth] = useState(typeof window !== "undefined" ? window.innerWidth : 1200);
  useEffect(() => {
    const el = bodyRef.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(entries => flushSync(() => setWidth(entries[0].contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, [state.status]);
  const narrow = width < NARROW_PX;

  const pages = dashboard?.settings?.pages || [];
  const standing = useStanding(dashboard, pages);
  const [paper, print] = usePaper("en", () => dashboard && standing.length > 0 && engineerBoard({ dashboard, standing, pages, open: activePage || pages[0]?.id, widgetData, filters: globalFilters, parameters, foot: freshness?.as_of ? [`Data as of ${fmtWhen(freshness.as_of)}.`] : [] }));

  if (state.status === "loading") return <Centered><span style={s.muted}><Waiting label="Loading dashboard" /></span></Centered>;
  if (state.status === "signin") return <SignIn onSignedIn={load} />;
  if (state.status === "error") {
    return (
      <Centered>
        <div style={s.messageCard}>
          <div style={s.messageTitle}>This dashboard isn't available</div>
          <div style={s.muted}>{state.message.replace(/^Error \(\d+\): /, "")}</div>
          <div style={{ ...s.muted, marginTop: 12, fontSize: 12 }}>Ask the person who shared it for a new link.</div>
        </div>
      </Centered>
    );
  }

  const pageId = activePage || pages[0]?.id || null;
  const on = (id) => pages.length < 2 ? standing : standing.filter(w => (w.config?.page_id || pages[0]?.id) === id);
  const visible = on(pageId);
  const hasControls = (dashboard.filters || []).length > 0 || (dashboard.settings?.parameters || []).length > 0;
  const asOf = freshness?.as_of;

  return (
    <BrandContext.Provider value={dashboard.theme?.base ?? null}>
    <DashboardContext.Provider value={ctx}>
      {paper}
      <div style={s.page}>
        <header style={{ ...s.header, ...(embed ? s.headerEmbed : {}), ...(narrow ? s.headerNarrow : {}) }}>
          <div style={{ minWidth: 0 }}>
            <h1 style={{ ...s.title, ...(embed || narrow ? s.titleSmall : {}) }}>{dashboard.name}</h1>
            {!embed && dashboard.description && <p style={s.description}>{dashboard.description}</p>}
          </div>
          <div style={{ ...s.meta, ...(narrow ? s.metaNarrow : {}) }}>
            <span title={asOf ? `Oldest build among the models this dashboard reads: ${fmtWhen(asOf)}` : "No build record for the tables this dashboard reads"}>
              <span style={{ ...s.dot, background: asOf ? "var(--havn-green)" : "var(--havn-text-dim, #8A94A7)" }} />
              {asOf ? <>Data as of <strong style={s.strong}>{fmtWhen(asOf)}</strong> · {relativeAge(asOf)}</> : <>Data freshness unknown</>}
            </span>
            {standing.length > 0 && !embed && <button style={s.refresh} onClick={print} title="On paper or as a PDF, as it looks here">Print</button>}
            <button style={s.refresh} onClick={() => runRef.current()} title="Reload the data">
              ↻ <span>{loadedAt ? `Loaded ${loadedAt.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}` : "Refresh"}</span>
            </button>
          </div>
        </header>

        {pages.length > 1 && !narrow && (
          <nav style={s.pageTabs} aria-label="Dashboard pages">
            {pages.map(p => (
              <button aria-current={p.id === pageId ? "page" : undefined} key={p.id} style={{ ...s.pageTab, ...(p.id === pageId ? s.pageTabActive : {}) }} onClick={() => setActivePage(p.id)}>
                {p.name}
              </button>
            ))}
          </nav>
        )}

        {hasControls && (
          <div style={{ ...s.filters, ...(narrow ? s.filtersNarrow : {}) }}>
            <DashboardFilterBar />
          </div>
        )}

        <main ref={bodyRef} style={{ ...s.body, ...(narrow ? s.bodyNarrow : {}), ...themed(dashboard.theme) }}>
          {visible.length === 0 && <Centered><span style={s.muted}>This dashboard has no widgets yet.</span></Centered>}
          {narrow ? (
            <div style={s.stack}>
              {/* All the pages under each other, each under its name. */}
              {(pages.length < 2 ? [null] : pages).flatMap(page => [
                ...(page ? [{ key: `p-${page.id}`, name: page.name }] : []),
                ...stackGroups(page ? on(page.id) : visible),
              ]).map(group => group.name !== undefined ? <h2 key={group.key} style={s.pageName}>{group.name}</h2> : group.kpis ? (
                // Headline numbers pair up on a phone instead of each taking a screen's worth of height.
                <div key={group.key} style={s.kpiPair}>
                  {group.kpis.map(w => (
                    <div key={w.id} style={{ height: 148, minWidth: 0 }}>
                      <DashboardWidget widget={w} style={{ height: "100%" }} />
                    </div>
                  ))}
                </div>
              ) : (
                <div key={group.key} style={{ height: stackedHeight(group.widget), minWidth: 0 }}>
                  <DashboardWidget widget={group.widget} style={{ height: "100%" }} />
                </div>
              ))}
            </div>
          ) : (
            <div style={s.grid}>
              {visible.map(w => {
                const pos = w.position || { x: 1, y: 1, w: 6, h: 4 };
                return (
                  <div key={w.id} style={{ gridColumn: `${pos.x || 1} / span ${Math.min(pos.w || 6, GRID_COLS)}`, gridRow: `${pos.y || 1} / span ${pos.h || 4}`, minWidth: 0, minHeight: 0 }}>
                    <DashboardWidget widget={w} style={{ height: "100%" }} />
                  </div>
                );
              })}
            </div>
          )}
        </main>

        {!embed && (
          <footer style={s.footer}>
            <span>View only{state.data.share.mode === "signed_in" && state.data.viewer?.username ? ` · signed in as ${state.data.viewer.username}` : ""}</span>
            <span>Published with havn</span>
          </footer>
        )}
      </div>
    </DashboardContext.Provider>
    </BrandContext.Provider>
  );
}

function Centered({ children }) {
  return <div style={s.centered}>{children}</div>;
}

function SignIn({ onSignedIn }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api.login(username, password);
      api.setToken(res.token);
      await onSignedIn();
    } catch (err) {
      setError(accountProblem(err?.message || "Sign-in failed."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Centered>
      <form style={s.messageCard} onSubmit={submit}>
        <div style={s.messageTitle}>Sign in to view this dashboard</div>
        <div style={{ ...s.muted, marginBottom: 14 }}>It is shared with people who have a havn account.</div>
        <label style={s.label} htmlFor="pub-user">Username</label>
        <input id="pub-user" style={s.input} value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" autoFocus />
        <label style={s.label} htmlFor="pub-pass">Password</label>
        <PasswordInput words={{ show: "Show the password", hide: "Hide the password" }} id="pub-pass" style={s.input} value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" />
        {error && <div style={s.error} role="alert">{error}</div>}
        <button type="submit" style={s.primary} disabled={busy || !username || !password}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </Centered>
  );
}

const s = {
  page: { minHeight: "100vh", display: "flex", flexDirection: "column", background: "var(--havn-bg)", color: "var(--havn-text)", fontFamily: "var(--havn-font)" },
  header: { display: "flex", alignItems: "flex-end", justifyContent: "space-between", gap: 24, padding: "28px 32px 18px", borderBottom: "1px solid var(--havn-border)" },
  headerEmbed: { padding: "12px 16px 10px", alignItems: "center" },
  headerNarrow: { flexDirection: "column", alignItems: "stretch", gap: 10, padding: "18px 16px 14px" },
  title: { margin: 0, fontSize: 26, fontWeight: 600, letterSpacing: "-0.01em", lineHeight: 1.15, overflowWrap: "anywhere" },
  titleSmall: { fontSize: 19 },
  description: { margin: "6px 0 0", fontSize: 14, color: "var(--havn-text-secondary)", maxWidth: 720, lineHeight: 1.5 },
  meta: { display: "flex", alignItems: "center", gap: 14, fontSize: 12.5, color: "var(--havn-text-secondary)", flexShrink: 0, flexWrap: "wrap", justifyContent: "flex-end" },
  metaNarrow: { justifyContent: "space-between" },
  strong: { color: "var(--havn-text)", fontWeight: 500 },
  dot: { display: "inline-block", width: 7, height: 7, borderRadius: "50%", marginRight: 7, verticalAlign: "1px" },
  refresh: { background: "none", border: "1px solid var(--havn-border)", color: "var(--havn-text-secondary)", borderRadius: 6, padding: "5px 10px", fontSize: 12, cursor: "pointer", fontFamily: "inherit", display: "inline-flex", gap: 6, alignItems: "center" },
  pageTabs: { display: "flex", gap: 4, padding: "8px 28px 0", borderBottom: "1px solid var(--havn-border)", overflowX: "auto" },
  pageTab: { background: "none", border: "none", borderBottom: "2px solid transparent", color: "var(--havn-text-secondary)", padding: "8px 12px", fontSize: 13, cursor: "pointer", fontFamily: "inherit", whiteSpace: "nowrap" },
  pageTabActive: { color: "var(--havn-text)", borderBottomColor: "var(--havn-accent)", fontWeight: 500 },
  pageName: { margin: "10px 0 0", fontSize: 16, fontWeight: 600 },
  filters: { padding: "4px 20px 0" },
  filtersNarrow: { padding: "4px 4px 0" },
  body: { flex: 1, padding: "16px 32px 28px", minWidth: 0 },
  bodyNarrow: { padding: "12px 16px 20px" },
  grid: { display: "grid", gridTemplateColumns: `repeat(${GRID_COLS}, minmax(0, 1fr))`, gridAutoRows: `${ROW_HEIGHT}px`, gap: GAP },
  stack: { display: "flex", flexDirection: "column", gap: GAP },
  kpiPair: { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))", gap: GAP },
  footer: { display: "flex", justifyContent: "space-between", gap: 12, padding: "14px 32px", borderTop: "1px solid var(--havn-border)", fontSize: 12, color: "var(--havn-text-dim, var(--havn-text-secondary))", flexWrap: "wrap" },
  centered: { minHeight: "60vh", display: "flex", alignItems: "center", justifyContent: "center", padding: 16, background: "var(--havn-bg)", color: "var(--havn-text)", fontFamily: "var(--havn-font)" },
  muted: { color: "var(--havn-text-secondary)", fontSize: 14, lineHeight: 1.5 },
  messageCard: { width: "100%", maxWidth: 380, background: "var(--havn-bg-secondary, var(--havn-bg))", border: "1px solid var(--havn-border)", borderRadius: 10, padding: 24, display: "flex", flexDirection: "column" },
  messageTitle: { fontSize: 17, fontWeight: 600, marginBottom: 6 },
  label: { fontSize: 12, color: "var(--havn-text-secondary)", margin: "10px 0 4px" },
  input: { background: "var(--havn-bg)", border: "1px solid var(--havn-border)", borderRadius: 6, color: "var(--havn-text)", padding: "8px 10px", fontSize: 14, fontFamily: "inherit" },
  error: { color: "var(--havn-red)", fontSize: 13, marginTop: 10 },
  primary: { marginTop: 16, background: "var(--havn-accent)", color: "var(--havn-bg)", border: "none", borderRadius: 6, padding: "9px 12px", fontSize: 14, fontWeight: 600, cursor: "pointer", fontFamily: "inherit" },
};
