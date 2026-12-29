import React, { useState, useEffect, useMemo, useRef, useCallback } from "react";
import { api } from "../api";
import { useCan } from "../AuthContext";
import ChartPanel from "../ChartPanel";
import ExplainPanel from "../ExplainPanel";
import { useHintTriggerFn } from "../HintSystem";
import ResizeHandle from "../ResizeHandle";
import useResizable from "../useResizable";
import usePhone from "../usePhone";
import { MOD_KEY } from "../platform";
import { completionFits } from "./queryAutocomplete";
import { useDismiss } from "../a11y";
import { session, getHistory, getSavedParams, saveHistory, withoutRepeats } from "./session";
import { fmt, detectParams, coerceParamValue, hasLimitClause, statementsIn, statementAt, DEFAULT_LIMIT } from "./sqlText";
import { marksOf, placeInBox } from "./errorPlace";
import SqlBox from "./SqlBox";
import { st } from "./styles";
import { SchemaSidebar } from "./SchemaSidebar";
import { useCompletions } from "./useCompletions";
import { CompletionList } from "./CompletionList";
import { ParameterRow } from "./ParameterRow";
import { HistoryMenu } from "./HistoryMenu";
import { SavedMenu } from "./SavedMenu";
import { ResultsTable } from "./ResultsTable";
import Elapsed from "../Elapsed";

const EDITOR_MIN_HEIGHT = 80;
const RESULTS_MIN_HEIGHT = 160; // room kept below the editor for toolbar + results

export default function QueryPanel({ addOutput, onOpenModel, canDrop = false, showConfirm, onTablesChanged }) {
  // Use ref-based value to preserve browser undo stack (controlled textarea breaks Ctrl+Z)
  const sqlRef = useRef("");
  const [sql, _setSql] = useState("");
  const setSql = (val) => {
    const v = typeof val === "function" ? val(sqlRef.current) : val;
    sqlRef.current = v;
    _setSql(v);
    // Suggestions describe the old text; replacing it (format, history, a
    // completion's fallback path) would apply them at the wrong offset.
    acRequestRef.current++;
    setAcItems([]);
    // Sync textarea value for programmatic changes (format, history, autocomplete)
    if (textareaRef.current && textareaRef.current.value !== v) {
      textareaRef.current.value = v;
    }
  };
  const [limitEnabled, setLimitEnabled] = useState(session.limitEnabled);
  const queryAbortRef = useRef(session.running?.controller ?? null);
  const [results, setResults] = useState(session.results);
  const [runSeq, setRunSeq] = useState(session.runSeq);
  const [queryRunning, setQueryRunning] = useState(!!session.running);
  // Explain and Export have their own busy flags: sharing queryRunning turned
  // the Run button into a Cancel that could not cancel an Explain.
  const [explaining, setExplaining] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [formatting, setFormatting] = useState(false);
  const [error, setError] = useState(session.error);
  const [history, setHistory] = useState(getHistory);
  const [saved, setSaved] = useState([]);
  // The server keeps what each person ran. What this browser kept before that
  // goes there the first time, and nothing is asked for on the way.
  useEffect(() => {
    let alive = true;
    (async () => {
      let store = await api.getQueryHistory();
      const known = new Set(store.history.map((h) => h.sql));
      const only = getHistory().filter((h) => h.sql && !known.has(h.sql)).slice(0, 100);
      if (only.length) store = await api.keepQueries(only.map(({ sql: text, ts, params }) => ({ sql: text, ts, ...(params ? { params } : {}) })));
      if (!alive) return;
      setSaved(store.saved);
      setHistory(store.history);
      saveHistory(store.history);
    })().catch(() => { /* what the browser has is still listed */ });
    return () => { alive = false; };
  }, []);
  const [tables, setTables] = useState([]);
  const [tablesKnown, setTablesKnown] = useState(false);
  const [tablesError, setTablesError] = useState(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const phone = usePhone();
  // On a phone the table list covers the panel instead of standing beside it.
  const [tablesOpen, setTablesOpen] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [viewMode, setViewMode] = useState(session.viewMode);
  const [explainResult, setExplainResult] = useState(null);
  const textareaRef = useRef(null);
  const goRef = useRef(null);
  const historyRef = useRef(null);
  const [maskingPolicies, setMaskingPolicies] = useState({});
  const canWrite = useCan()("write");
  const [paramValues, setParamValues] = useState(getSavedParams);
  const setHintTrigger = useHintTriggerFn();
  const [sidebarWidth, onSidebarResize, onSidebarResizeStart] = useResizable("havn_query_sidebar_width", 200, 120, 400);
  // On a phone the result sits below the editor and the buttons, out of
  // sight: when a run or a plan comes back, the page moves down to it.
  const resultTabsRef = useRef(null);
  const shownResult = useRef({ runSeq, explainResult });
  useEffect(() => {
    const before = shownResult.current;
    shownResult.current = { runSeq, explainResult };
    const fresh = before.runSeq !== runSeq || (explainResult && before.explainResult !== explainResult);
    if (phone && fresh) resultTabsRef.current?.scrollIntoView?.({ block: "start" });
  }, [phone, runSeq, explainResult]);
  const [editorHeight, onEditorResize, onEditorResizeStart, resetEditorHeight] = useResizable("havn_query_editor_height", 300, EDITOR_MIN_HEIGHT, 600);
  // The stored editor height is capped by the space actually available, so the
  // results (and the resize handle under the editor) can never be pushed off
  // a short window. A 600px editor in a 500px panel used to hide both, with no
  // way to drag it back.
  const queryAreaRef = useRef(null);
  const [queryAreaHeight, setQueryAreaHeight] = useState(0);
  useEffect(() => {
    const el = queryAreaRef.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(([entry]) => setQueryAreaHeight(entry.contentRect.height));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const visibleEditorHeight = queryAreaHeight
    ? Math.min(editorHeight, Math.max(EDITOR_MIN_HEIGHT, queryAreaHeight - RESULTS_MIN_HEIGHT))
    : editorHeight;

  const loadTables = useCallback(() => {
    setTablesError(null);
    api.listTables().then(setTables).catch((e) => setTablesError(e.message || "Request failed")).finally(() => setTablesKnown(true));
  }, []);

  useEffect(() => {
    loadTables();
    // The list of masks is for those who may set them.
    if (canWrite) api.listMaskingPolicies().then(policies => {
      const map = {};
      for (const p of policies) map[`${p.schema_name}.${p.table_name}.${p.column_name}`] = p.method;
      setMaskingPolicies(map);
    }).catch(() => {});
    setHintTrigger("queryPanelOpened", true);
  }, []);

  // Restore the last editor draft (tab switches/reloads keep the query); prefill takes priority
  useEffect(() => {
    if (window.__havn_prefill_query) return;
    try {
      const draft = localStorage.getItem("havn_query_draft");
      if (draft && !sqlRef.current) setSql(draft);
    } catch { /* localStorage unavailable */ }
  }, []);

  // Persist the draft (debounced) as the user types
  useEffect(() => {
    const t = setTimeout(() => {
      try { localStorage.setItem("havn_query_draft", sql); } catch { /* ignore */ }
    }, 400);
    return () => clearTimeout(t);
  }, [sql]);
  // Unmounting cancels the debounce above, which dropped the last 400ms of
  // typing whenever the user switched tabs straight away. Save on the way out.
  // A reload or a closed tab does not unmount, so the page going away saves too.
  useEffect(() => {
    const keep = () => {
      try { localStorage.setItem("havn_query_draft", sqlRef.current); } catch { /* ignore */ }
    };
    window.addEventListener("pagehide", keep);
    return () => { window.removeEventListener("pagehide", keep); keep(); };
  }, []);

  // Mirror the UI state that should survive a remount. Results and errors are
  // written to the session where they are produced instead: a run can finish
  // while this instance is gone, and an effect here could overwrite its
  // result with this instance's stale copy.
  useEffect(() => {
    session.viewMode = viewMode;
    session.limitEnabled = limitEnabled;
  }, [viewMode, limitEnabled]);

  // Back on the panel while a run started earlier is still going: show it as
  // running, and pick up its result (and the history it added) when it lands.
  useEffect(() => {
    const running = session.running;
    if (!running) return undefined;
    let alive = true;
    running.promise.finally(() => {
      if (!alive) return;
      setResults(session.results);
      setError(session.error);
      setRunSeq(session.runSeq);
      setHistory(getHistory());
      queryAbortRef.current = null;
      setQueryRunning(false);
    });
    return () => { alive = false; };
  }, []);

  function addToHistory(entry) {
    setHistory((h) => withoutRepeats([entry, ...h]));
    saveHistory(withoutRepeats([entry, ...getHistory()]));
  }

  // Pick up prefilled query — polls briefly to catch async prefills (e.g. onboarding sets it after 200ms)
  useEffect(() => {
    let attempts = 0;
    function check() {
      const pf = window.__havn_prefill_query;
      if (!pf) return false;
      delete window.__havn_prefill_query;
      const query = typeof pf === "string" ? pf : pf.sql;
      const autoRun = typeof pf === "object" && pf.run;
      const next = fmt(query);
      // "Query this table" replaces the editor. Whatever the user had there
      // (or, while the panel is mounting, the saved draft the prefill skips
      // restoring) goes to History first, so an unrun draft is not just gone.
      let previous = sqlRef.current.trim();
      if (!previous) {
        try { previous = (localStorage.getItem("havn_query_draft") || "").trim(); } catch { /* ignore */ }
      }
      if (previous && previous !== next.trim()) {
        const draft = { sql: previous, ts: new Date().toISOString() };
        addToHistory(draft);
        Promise.resolve(api.keepQueries?.([draft])).catch(() => {});
      }
      setSql(next);
      if (autoRun) setTimeout(() => runQuery(), 0);
      return true;
    }
    window.addEventListener("havn-prefill-query", check);
    const stop = () => window.removeEventListener("havn-prefill-query", check);
    if (check()) return stop;
    // Poll for up to 500ms in case prefill is set after mount
    const interval = setInterval(() => {
      attempts++;
      if (check() || attempts >= 5) clearInterval(interval);
    }, 100);
    return () => { stop(); clearInterval(interval); };
  }, []);

  // Close the history dropdown on Escape or an outside click; Escape puts
  // focus back on the History button rather than dropping it on <body>.
  const historyBtnRef = useRef(null);
  useDismiss(historyOpen, () => { setHistoryOpen(false); setConfirmClear(false); }, [historyRef], historyBtnRef);

  // The query to execute: the selected text, or else the statement the cursor is in
  function getEditorQuery() {
    const ta = textareaRef.current;
    const full = sqlRef.current;
    if (ta && ta.selectionStart !== ta.selectionEnd) {
      const sel = full.substring(ta.selectionStart, ta.selectionEnd).trim();
      if (sel) return { query: sel, isSelection: true, start: full.indexOf(sel, ta.selectionStart) };
    }
    const all = statementsIn(full);
    if (all.length < 2) return { query: full.trim(), isSelection: false, start: full.length - full.trimStart().length };
    const at = statementAt(all, ta ? ta.selectionStart : full.length);
    return { query: all[at].text, isSelection: false, start: full.indexOf(all[at].text, all[at].start), of: `statement ${at + 1} of ${all.length}` };
  }

  // Collect typed values for the $params used by queryText; missing names block execution
  function collectParams(queryText) {
    const names = detectParams(queryText);
    if (names.length === 0) return { params: undefined, missing: [] };
    const params = {};
    const missing = [];
    for (const name of names) {
      const raw = paramValues[name];
      if (raw === undefined || String(raw).trim() === "") {
        missing.push(name);
        continue;
      }
      params[name] = coerceParamValue(String(raw));
    }
    return { params, missing };
  }

  function reportMissingParams(missing) {
    const plural = missing.length > 1 ? "s" : "";
    setError(`Missing value${plural} for parameter${plural}: ${missing.map((n) => `$${n}`).join(", ")}. Fill in the Parameters row above the toolbar.`);
  }

  function setParamValue(name, value) {
    setParamValues((prev) => {
      const next = { ...prev, [name]: value };
      try { localStorage.setItem("havn_query_params", JSON.stringify(next)); } catch { /* ignore */ }
      return next;
    });
  }

  // `opts.limit: false` runs without the automatic LIMIT whatever the toggle
  // says (the toggle's new state is not visible to this call yet).
  async function runQuery(opts = {}) {
    if (queryRunning || session.running) return;
    const { query, isSelection, of, start } = getEditorQuery();
    if (!query) return;
    session.asked = { text: sqlRef.current, start };
    const { params, missing } = collectParams(query);
    if (missing.length > 0) {
      reportMissingParams(missing);
      return;
    }
    setQueryRunning(true);
    setError(null);
    setExplainResult(null);
    setViewMode((m) => (m === "plan" ? "table" : m));
    // Fresh AbortController so the Cancel button can abort the in-flight fetch.
    const controller = new AbortController();
    queryAbortRef.current = controller;
    // Default limit goes in the request body; the server wraps the query safely
    const applyLimit = (opts.limit ?? limitEnabled) && !hasLimitClause(query);
    addOutput("info", `Running query${isSelection ? " (selection)" : of ? ` (${of})` : ""}${applyLimit ? ` (limit ${DEFAULT_LIMIT})` : ""}...`);
    // The run writes its outcome to the module session, not only to this
    // component: if the user switches tabs mid-run, this instance unmounts
    // and the next one picks the result up from there.
    const run = (async () => {
      const started = performance.now();
      const ran = { sql: query, ts: new Date().toISOString() };
      if (params && Object.keys(params).length > 0) ran.params = params;
      try {
        const data = await api.runQuery(query, controller.signal, {
          params,
          limit: applyLimit ? DEFAULT_LIMIT : undefined,
          remember: true,
        });
        data.elapsedMs = Math.round(performance.now() - started);
        data.autoLimited = applyLimit;
        data.statement = of;
        session.results = data;
        session.error = null;
        session.runSeq += 1;
        addToHistory({ ...ran, status: "ok", duration_ms: data.elapsedMs, rows: data.rows.length });
        addOutput("info", `Query: ${data.rows.length} row${data.rows.length !== 1 ? "s" : ""} (${data.columns.length} cols)${data.truncated ? "; results capped for display. Use Export CSV for full results." : ""}`);
      } catch (e) {
        if (e.name === "AbortError" || controller.signal.aborted) {
          addOutput("info", "Query cancelled.");
          addToHistory(ran);
        } else {
          // Suppress "Warehouse not found" in the OUTPUT panel (not actionable); inline error still shows
          const msg = e.message || "";
          const isEmptyWarehouse =
            msg.includes("Warehouse not found") || msg.includes("warehouse not initialized");
          // The previous query's rows must not stay on screen under this
          // query's error, where they read as this query's result.
          session.results = null;
          session.error = msg;
          addToHistory({ ...ran, status: "failed", duration_ms: Math.round(performance.now() - started), error: msg });
          if (!isEmptyWarehouse) {
            addOutput("error", `Query error: ${placeInBox(msg, session.asked).message}`);
          }
        }
      } finally {
        session.running = null;
      }
    })();
    session.running = { promise: run, controller, since: Date.now() };
    await run;
    setResults(session.results);
    setError(session.error);
    setRunSeq(session.runSeq);
    queryAbortRef.current = null;
    setQueryRunning(false);
  }

  // Replace the whole buffer as an edit the browser can undo. setSql assigns
  // textarea.value, which wipes the undo history, so a Format (or a History
  // pick) the user did not want could not be taken back with Ctrl+Z.
  function replaceAllUndoable(text) {
    const ta = textareaRef.current;
    if (ta && typeof document.execCommand === "function") {
      acSuppressRef.current = true;
      let ok = false;
      try {
        ta.focus();
        ta.select();
        ok = document.execCommand("insertText", false, text);
      } catch {
        ok = false;
      } finally {
        acSuppressRef.current = false;
      }
      // execCommand fires the textarea's input event, which already synced
      // sqlRef and state through onInput.
      if (ok && ta.value === text) {
        hideCompletions();
        return;
      }
    }
    setSql(text);
  }

  async function explainQuery() {
    if (explaining) return;
    const { query, start } = getEditorQuery();
    if (!query) return;
    session.asked = { text: sqlRef.current, start };
    const { params, missing } = collectParams(query);
    if (missing.length > 0) {
      reportMissingParams(missing);
      return;
    }
    setExplaining(true);
    setError(null);
    setExplainResult(null);
    try {
      const data = await api.explainQuery(query, params);
      setExplainResult({ plan: data.plan, raw: data.raw, isAnalyze: false });
      setViewMode("plan");
      addOutput("info", "EXPLAIN plan generated");
    } catch (e) {
      session.error = e.message;
      setError(e.message);
      // The old plan was cleared above; staying on the Plan view would leave
      // the results area blank under the error.
      setViewMode((m) => (m === "plan" ? "table" : m));
      addOutput("error", `Explain error: ${placeInBox(e.message, session.asked).message}`);
    } finally {
      setExplaining(false);
    }
  }

  async function formatQuery() {
    const before = sqlRef.current;
    if (!before.trim() || formatting) return;
    // Step 1: sql-formatter for layout (line breaks, indentation)
    const layoutFormatted = fmt(before);
    // Step 2: SQLFluff for keyword casing and DuckDB-specific fixes
    let next = layoutFormatted;
    setFormatting(true);
    try {
      const result = await api.formatSql(layoutFormatted);
      if (result.formatted && result.formatted.trim()) next = result.formatted;
    } catch { /* keep the layout-only result */ }
    finally { setFormatting(false); }
    // The round trip to the server takes a moment. Anything typed meanwhile
    // would be overwritten by a format of the older text, so drop it instead.
    if (sqlRef.current !== before) return;
    if (next !== before) replaceAllUndoable(next);
  }

  function handleKeyDown(e) {
    // Autocomplete navigation
    if (acItems.length > 0) {
      if (e.key === "ArrowDown") { e.preventDefault(); acNavigatedRef.current = true; setAcIndex((i) => Math.min(i + 1, acItems.length - 1)); return; }
      if (e.key === "ArrowUp")   { e.preventDefault(); acNavigatedRef.current = true; setAcIndex((i) => Math.max(i - 1, 0)); return; }
      const isTab = e.key === "Tab" && !e.shiftKey;
      const isEnter = e.key === "Enter" && !e.ctrlKey && !e.metaKey && !e.shiftKey;
      if (isTab || isEnter) {
        const ta = textareaRef.current;
        const item = acItems[acIndex];
        // Skip the list when: a selection is active (the key is meant for it),
        // the list is a keystroke behind while columns load (it would replace
        // the wrong characters), or Enter follows a word that is already a
        // keyword or alias and the user did not pick an item with the arrows.
        const usable = ta && ta.selectionStart === ta.selectionEnd && completionFits(sqlRef.current, ta.selectionStart, item);
        if (usable && (isTab || !item.soft || acNavigatedRef.current)) {
          e.preventDefault();
          applyCompletion(item);
          return;
        }
        hideCompletions();
        // Tab was meant to complete; don't send focus out of the editor instead.
        if (isTab) { e.preventDefault(); return; }
      }
      if (e.key === "Escape") { e.preventDefault(); hideCompletions(); return; }
    }
    // Moving the caret leaves any list, shown or still loading, describing the wrong word.
    if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"].includes(e.key)) hideCompletions();
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      runQuery();
    }
    if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key === "F") {
      e.preventDefault();
      formatQuery();
    }
  }

  const {
    acItems, setAcItems, acIndex, setAcIndex, acPos, acListRef, acSuppressRef, lastInputAtRef,
    acNavigatedRef, acRequestRef, hideCompletions, applyCompletion, computeAutocomplete,
  } = useCompletions({ sqlRef, setSql, tables, textareaRef });
  function insertAtCursor(text) {
    const ta = textareaRef.current;
    if (!ta) {
      setSql((prev) => prev + (prev ? " " : "") + text);
      return;
    }
    const start = ta.selectionStart;
    const end = ta.selectionEnd;
    const expected = sqlRef.current.substring(0, start) + text + sqlRef.current.substring(end);
    // Through the browser's editing command, like a completion, so a table
    // inserted from the sidebar is one Ctrl+Z away instead of wiping undo.
    ta.focus();
    ta.setSelectionRange(start, end);
    acSuppressRef.current = true;
    let inserted = false;
    try { inserted = document.execCommand("insertText", false, text); } catch { /* unsupported */ }
    acSuppressRef.current = false;
    if (inserted && ta.value === expected) {
      hideCompletions();
      return;
    }
    setSql(expected);
    setTimeout(() => {
      ta.focus();
      ta.selectionStart = ta.selectionEnd = start + text.length;
    }, 0);
  }

  async function dropTable({ schema, name }) {
    const table = `${schema}.${name}`;
    try {
      const about = await api.aboutDropping(schema, name);
      const kind = about.is_view ? "view" : "table";
      const lines = [`Drop the ${kind} ${table}?`];
      if (about.keeps_history) lines.push(`${about.built_by} adds to it at each run. Its earlier rows do not come back when it is built again.`);
      else if (about.built_by) lines.push(`${about.built_by} makes it again at the next build.`);
      else if (about.loaded_by.length) lines.push(`${about.loaded_by.join(", ")} fills it, and makes it again at the next load.`);
      else lines.push("Nothing in the project makes it again. This cannot be undone.");
      if (about.read_by.length) lines.push(`Read by ${about.read_by.join(", ")}, which will fail until it is back.`);
      if (!(await showConfirm(`Drop ${kind}`, lines.join(" "), `Drop ${kind}`, true))) return;
      await api.dropTable(schema, name);
      addOutput("success", `Dropped ${table}`);
      loadTables();
      onTablesChanged?.();
    } catch (e) {
      setError(`${table} was not dropped: ${e.message}`);
      addOutput("error", `${table} was not dropped: ${e.message}`);
    }
  }

  // With nothing written yet, a table's name alone is not a query: Run would only answer with a syntax error.
  function insertTable(name) {
    insertAtCursor(sqlRef.current.trim() ? name : fmt(`SELECT * FROM ${name}`));
  }

  // Generate starter query suggestions from available tables
  function getSuggestions() {
    if (tables.length === 0) return [];
    const suggestions = [];
    const TIER = ["gold", "silver", "bronze", "landing"];
    for (const tier of TIER) {
      const t = tables.find((t) => t.schema === tier);
      if (t) {
        suggestions.push({ sql: fmt(`SELECT * FROM ${t.schema}.${t.name} LIMIT 10`), label: `Preview ${t.schema}.${t.name}` });
        if (suggestions.length === 1) {
          suggestions.push({ sql: fmt(`SELECT COUNT(*) AS total FROM ${t.schema}.${t.name}`), label: `Count ${t.schema}.${t.name}` });
        }
      }
      if (suggestions.length >= 3) break;
    }
    if (suggestions.length < 4) {
      suggestions.push({
        sql: fmt("SELECT table_schema, table_name FROM information_schema.tables WHERE table_schema NOT IN ('information_schema', '_havn') ORDER BY table_schema, table_name"),
        label: "List all tables",
      });
    }
    return suggestions;
  }

  // The server counts the lines of the statement it was given; the box may have more above it.
  const said = useMemo(() => placeInBox(error, session.asked), [error]);
  const marks = useMemo(() => marksOf(said.places, sql, "The error is about this line"), [said, sql]);
  useEffect(() => {
    if (said.places.length) goRef.current?.show(said.places[0].line);
  }, [said]);

  const suggestions = getSuggestions();
  const detectedParams = detectParams(sql);

  return (
    <div
      style={st.container}
      // Run from anywhere in the panel (a parameter box, the results), not
      // only from the editor. The editor and inputs that handle the keys
      // themselves mark the event, and are left alone.
      onKeyDown={(e) => {
        if (e.defaultPrevented || e.key !== "Enter" || !(e.ctrlKey || e.metaKey)) return;
        e.preventDefault();
        runQuery();
      }}
    >
      <div style={st.main}>
        {/* Schema sidebar */}
        {(!phone || tablesOpen) && (
          <div data-havn-hint="query-sidebar" data-havn-guide="query-tables" className="havn-query-tables" style={{ display: "flex", flexDirection: "column", width: sidebarWidth, flexShrink: 0 }}>
            {phone && (
              <div className="havn-cover-head">
                <h2>Tables</h2>
                <button type="button" onClick={() => setTablesOpen(false)}>Close</button>
              </div>
            )}
            <SchemaSidebar
              tables={tables} waiting={!tablesKnown} tablesError={tablesError} onRetryTables={loadTables}
              onInsert={(text) => { insertAtCursor(text); setTablesOpen(false); }}
              onInsertTable={(name) => { insertTable(name); setTablesOpen(false); }}
              maskingPolicies={maskingPolicies} onOpenModel={onOpenModel}
              onDrop={canDrop ? dropTable : undefined}
            />
          </div>
        )}
        {!phone && <ResizeHandle direction="horizontal" label="Resize table list" onResize={onSidebarResize} onResizeStart={() => { hideCompletions(); onSidebarResizeStart(); }} />}

        {/* Query area */}
        <div ref={queryAreaRef} className="havn-query-area" style={st.queryArea}>
          {/* SQL textarea */}
          <div className="havn-query-editor" style={{ ...st.editorWrapper, height: visibleEditorHeight }}>
            <SqlBox
              boxRef={textareaRef}
              goRef={goRef}
              text={sql}
              marks={marks}
              defaultValue=""
              onInput={(e) => {
                const v = e.target.value; const cur = e.target.selectionStart;
                sqlRef.current = v; _setSql(v);
                lastInputAtRef.current = performance.now();
                // Undo/redo restores text; reopening the list would make the next Enter redo the completion.
                const historyEdit = /^history/.test(e.nativeEvent?.inputType || "");
                if (historyEdit) hideCompletions();
                else if (!acSuppressRef.current) computeAutocomplete(v, cur);
              }}
              onKeyDown={handleKeyDown}
              onBlur={hideCompletions}
              onMouseDown={hideCompletions}
              onScroll={() => {
                // Typing can scroll the textarea itself; only a scroll by the user closes the list.
                if (performance.now() - lastInputAtRef.current > 150) hideCompletions();
              }}
              placeholder="SELECT * FROM ..."
              aria-label="SQL query editor"
              aria-autocomplete="list"
              aria-controls={acItems.length > 0 ? "query-ac-list" : undefined}
              aria-activedescendant={acItems.length > 0 ? `query-ac-${acIndex}` : undefined}
            />
            {acItems.length > 0 && (
              <CompletionList
                acItems={acItems} acIndex={acIndex} setAcIndex={setAcIndex} acPos={acPos}
                acListRef={acListRef} applyCompletion={applyCompletion}
              />
            )}
          </div>
          {!phone && <ResizeHandle
            direction="vertical"
            label="Resize editor"
            onResize={onEditorResize}
            onResizeStart={() => { hideCompletions(); onEditorResizeStart(visibleEditorHeight); }}
            onDoubleClick={resetEditorHeight}
          />}
          <div className="havn-wide-only" style={st.shortcutHint}>
            <span style={st.shortcutKey}>{MOD_KEY}+Enter</span> run selection or statement at cursor &nbsp;·&nbsp;
            <span style={st.shortcutKey}>{MOD_KEY}+Shift+F</span> format &nbsp;·&nbsp;
            <span style={st.shortcutKey}>Tab</span> autocomplete
          </div>
          {/* Parameter inputs for $name placeholders in the query */}
          {detectedParams.length > 0 && (
            <ParameterRow
              paramValues={paramValues} setParamValue={setParamValue} runQuery={runQuery}
              detectedParams={detectedParams}
            />
          )}
          {/* Toolbar */}
          <div style={st.toolbar}>
            {queryRunning ? (
              <button onClick={() => { if (queryAbortRef.current) queryAbortRef.current.abort(); }} style={st.cancelBtn} aria-label="Cancel query">
                Cancel
              </button>
            ) : (
              <button onClick={() => runQuery()} disabled={!sql.trim()} style={!sql.trim() ? st.runBtnDisabled : st.runBtn} aria-label="Run query" title="Run the statement the cursor is in, or the selected text">
                Run <span className="havn-wide-only" style={st.shortcut}>{MOD_KEY}+Enter</span>
              </button>
            )}
            {phone && (
              <button type="button" onClick={() => setTablesOpen(true)} style={st.fmtBtn}>Tables</button>
            )}
            <button onClick={explainQuery} disabled={explaining || !sql.trim()} style={st.fmtBtn} title="Show query execution plan">
              {explaining ? "Explaining…" : "Explain"}
            </button>
            <button onClick={formatQuery} disabled={formatting || !sql.trim()} style={st.fmtBtn} title={`Format SQL (${MOD_KEY}+Shift+F)`}>
              Format <span className="havn-wide-only" style={st.shortcut}>{MOD_KEY}+Shift+F</span>
            </button>
            <button
              onClick={() => setLimitEnabled(!limitEnabled)}
              style={{
                ...st.fmtBtn,
                ...(limitEnabled && { background: "color-mix(in srgb, var(--havn-accent) 15%, transparent)", borderColor: "var(--havn-accent)", color: "var(--havn-accent)" }),
              }}
              title={limitEnabled ? `Auto-limit queries to ${DEFAULT_LIMIT} rows (click to disable)` : `Enable auto-limit to ${DEFAULT_LIMIT} rows`}
              aria-pressed={limitEnabled}
            >
              LIMIT {DEFAULT_LIMIT}
            </button>

            <button
              onClick={async () => {
                if (exporting) return;
                const { query, start } = getEditorQuery();
                if (!query) return;
                session.asked = { text: sqlRef.current, start };
                const { params, missing } = collectParams(query);
                if (missing.length > 0) {
                  reportMissingParams(missing);
                  return;
                }
                setExporting(true);
                addOutput("info", "Exporting to CSV (no row limit)...");
                try {
                  await api.exportCsv(query, params);
                  addOutput("success", "CSV export downloaded");
                } catch (e) {
                  // Shown here too: the output panel is often collapsed, and
                  // a click that silently does nothing reads as a dead button.
                  session.error = `Export failed: ${e.message}`;
                  setError(session.error);
                  addOutput("error", `Export failed: ${e.message}`);
                } finally {
                  setExporting(false);
                }
              }}
              disabled={exporting || !sql.trim()}
              style={st.fmtBtn}
              title="Export full query results as CSV (no row limit)"
            >
              {exporting ? "Exporting…" : "Export CSV"}
            </button>

            <SavedMenu saved={saved} setSaved={setSaved} sql={sql} onPick={replaceAllUndoable} />
            {/* History dropdown */}
            <HistoryMenu
              history={history} setHistory={setHistory} historyOpen={historyOpen}
              setHistoryOpen={setHistoryOpen} confirmClear={confirmClear}
              setConfirmClear={setConfirmClear} historyRef={historyRef}
              historyBtnRef={historyBtnRef} setParamValue={setParamValue}
              replaceAllUndoable={replaceAllUndoable}
            />

          </div>

          {/* Starter suggestions when textarea is empty */}
          {!sql.trim() && suggestions.length > 0 && (
            <div style={st.suggestions}>
              <span style={st.suggestLabel}>Try:</span>
              {suggestions.map((s, i) => (
                // "Preview gold.x" should show rows, not just write the SQL and
                // wait for a second click. Every suggestion is a read-only SELECT.
                <button key={i} onClick={() => { setSql(s.sql); runQuery(); }} style={st.suggestBtn} title={s.sql}>
                  {s.label}
                </button>
              ))}
            </div>
          )}

          {/* Error */}
          {error && (
            <div style={st.error} role="alert">
              <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: "8px" }}>
                <div style={{ display: "flex", alignItems: "flex-start", gap: "8px", minWidth: 0 }}>
                  <span style={st.errorLabel}>Error</span>
                  <span style={st.errorMessage}>{said.message}</span>
                </div>
                {said.places.length > 0 && (
                  <button className="havn-go-to-line" onClick={() => goRef.current?.goTo(said.places[0].line, said.places[0].col)}>
                    Go to line {said.places[0].line}
                  </button>
                )}
                <button
                  onClick={() => { session.error = null; setError(null); }}
                  style={st.errorDismiss}
                  aria-label="Dismiss error"
                  title="Dismiss"
                >{"\u00D7"}</button>
              </div>
            </div>
          )}

          {/* Result tabs */}
          {(results || explainResult) && (
            <div ref={resultTabsRef} style={{ display: "flex", gap: 0, borderBottom: "1px solid var(--havn-border)", padding: "0 12px" }}>
              {results && (
                <button aria-pressed={viewMode === "table"} onClick={() => setViewMode("table")} style={{ padding: "6px 14px", fontSize: 12, fontWeight: 500, cursor: "pointer", background: "none", border: "none", borderBottom: viewMode === "table" ? "2px solid var(--havn-accent)" : "2px solid transparent", color: viewMode === "table" ? "var(--havn-accent)" : "var(--havn-text-secondary)" }}>
                  Table ({results.rows.length}){results.statement && `, ${results.statement}`}
                </button>
              )}
              {results && (
                <button aria-pressed={viewMode === "chart"} onClick={() => setViewMode("chart")} style={{ padding: "6px 14px", fontSize: 12, fontWeight: 500, cursor: "pointer", background: "none", border: "none", borderBottom: viewMode === "chart" ? "2px solid var(--havn-accent)" : "2px solid transparent", color: viewMode === "chart" ? "var(--havn-accent)" : "var(--havn-text-secondary)" }}>
                  Chart
                </button>
              )}
              {explainResult && (
                <button aria-pressed={viewMode === "plan"} onClick={() => setViewMode("plan")} style={{ padding: "6px 14px", fontSize: 12, fontWeight: 500, cursor: "pointer", background: "none", border: "none", borderBottom: viewMode === "plan" ? "2px solid var(--havn-accent)" : "2px solid transparent", color: viewMode === "plan" ? "var(--havn-accent)" : "var(--havn-text-secondary)" }}>
                  Plan
                </button>
              )}
            </div>
          )}

          {/* Results area */}
          {viewMode === "plan" && explainResult && (
            <div className="havn-query-results" style={st.results}>
              <ExplainPanel plan={explainResult.plan} raw={explainResult.raw} isAnalyze={explainResult.isAnalyze} />
            </div>
          )}
          {viewMode === "table" && results && (
            // The previous result stays up while a new run is going, dimmed
            // and marked, so it is not mistaken for the new query's rows.
            <ResultsTable
              setLimitEnabled={setLimitEnabled} results={results} runSeq={runSeq}
              queryRunning={queryRunning} runQuery={runQuery}
            />
          )}
          {viewMode === "chart" && results && (
            <div className="havn-query-results" style={queryRunning ? { ...st.results, ...st.resultsStale } : st.results} aria-busy={queryRunning}>
              <div style={st.resultsBody}>
                <ChartPanel key={runSeq} columns={results.columns} rows={results.rows} />
              </div>
            </div>
          )}

          {/* Empty state — no results yet */}
          {!results && !explainResult && !error && (
            <div style={st.emptyState}>
              <div style={st.emptyText} role="status">
                {queryRunning
                  ? <>Running query… {session.running && <Elapsed since={session.running.since} />}</>
                  : sql.trim() ? (phone ? "Tap Run to see the rows" : `Press ${MOD_KEY}+Enter to run your query`) : "Write a SQL query above to get started"}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
