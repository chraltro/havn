import React, { forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState } from "react";
import { api } from "../api";
import ChartPanel from "../ChartPanel";
import ExplainPanel from "../ExplainPanel";
import ResizeHandle from "../ResizeHandle";
import { MOD_KEY } from "../platform";
import { completionFits } from "./queryAutocomplete";
import { useDismiss } from "../a11y";
import { getHistory, keepSheet } from "./session";
import { fmt, detectParams, coerceParamValue, hasLimitClause, statementsIn, statementAt, DEFAULT_LIMIT } from "./sqlText";
import { marksOf, placeInBox } from "./errorPlace";
import SqlBox from "./SqlBox";
import { st } from "./styles";
import { useCompletions } from "./useCompletions";
import { CompletionList } from "./CompletionList";
import { ParameterRow } from "./ParameterRow";
import { HistoryMenu } from "./HistoryMenu";
import { SavedMenu } from "./SavedMenu";
import { ResultsTable } from "./ResultsTable";
import Elapsed from "../Elapsed";
import { formatElapsed } from "./format";

export const EDITOR_MIN_HEIGHT = 80;
const STOPPED = 409; // the server's answer about a query somebody stopped
const RESULTS_MIN_HEIGHT = 160; // room kept below the editor for toolbar + results

const same = (text) => text.replace(/\s+/g, "").toLowerCase();

/** One sheet: the box for SQL, its buttons and its answer. `sheet` (session.js) holds what outlives this component. */
export default forwardRef(function Worksheet({
  sheet, sheetLabel, active, editorSize, tables, phone, onShowTables, addOutput, onText, onRunning,
  history, setHistory, addToHistory, saved, setSaved, paramValues, setParamValue,
}, handle) {
  // Use ref-based value to preserve browser undo stack (controlled textarea breaks Ctrl+Z)
  const sqlRef = useRef(sheet.sql);
  const [sql, _setSql] = useState(sheet.sql);
  const written = (v) => {
    sqlRef.current = v;
    sheet.sql = v;
    _setSql(v);
    onText(sheet);
  };
  const setSql = (val) => {
    const v = typeof val === "function" ? val(sqlRef.current) : val;
    written(v);
    // Suggestions describe the old text; replacing it (format, history, a
    // completion's fallback path) would apply them at the wrong offset.
    acRequestRef.current++;
    setAcItems([]);
    // Sync textarea value for programmatic changes (format, history, autocomplete)
    if (textareaRef.current && textareaRef.current.value !== v) {
      textareaRef.current.value = v;
    }
  };
  const [limitEnabled, setLimitEnabled] = useState(sheet.limitEnabled);
  const queryAbortRef = useRef(sheet.running?.controller ?? null);
  const [results, setResults] = useState(sheet.results);
  const [runSeq, setRunSeq] = useState(sheet.runSeq);
  const [queryRunning, setQueryRunning] = useState(!!sheet.running);
  // Explain and Export have their own busy flags: sharing queryRunning turned
  // the Run button into a Cancel that could not cancel an Explain.
  const [explaining, setExplaining] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [formatting, setFormatting] = useState(false);
  const [error, setError] = useState(sheet.error);
  const [stopped, setStopped] = useState(sheet.stopped);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [viewMode, setViewMode] = useState(sheet.viewMode);
  const [explainResult, setExplainResult] = useState(null);
  const textareaRef = useRef(null);
  const goRef = useRef(null);
  const historyRef = useRef(null);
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
  const [editorHeight, onEditorResize, onEditorResizeStart, resetEditorHeight] = editorSize;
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

  // Keep the text a moment after the last key, and on the way out: a reload or a closed window does not unmount.
  useEffect(() => {
    const t = setTimeout(() => keepSheet(sheet), 400);
    return () => clearTimeout(t);
  }, [sql, sheet]);
  useEffect(() => {
    const keep = () => { if (!sheet.closed) keepSheet(sheet); };
    window.addEventListener("pagehide", keep);
    return () => { window.removeEventListener("pagehide", keep); keep(); };
  }, [sheet]);

  // Mirror the UI state that should survive a remount. Results and errors are
  // written to the sheet where they are produced instead: a run can finish
  // while this instance is gone, and an effect here could overwrite its
  // result with this instance's stale copy.
  useEffect(() => {
    sheet.viewMode = viewMode;
    sheet.limitEnabled = limitEnabled;
  }, [viewMode, limitEnabled]);

  // Back on the panel while a run started earlier is still going: show it as
  // running, and pick up its result (and the history it added) when it lands.
  useEffect(() => {
    const running = sheet.running;
    if (!running) return undefined;
    let alive = true;
    running.promise.finally(() => {
      if (!alive) return;
      setResults(sheet.results);
      setError(sheet.error);
      setStopped(sheet.stopped);
      setRunSeq(sheet.runSeq);
      setHistory(getHistory());
      queryAbortRef.current = null;
      setQueryRunning(false);
      onRunning();
    });
    return () => { alive = false; };
  }, []);

  // openSheet() put text in this sheet, or asks for it to be run ("See rows", a table's Query button).
  useEffect(() => {
    if (sqlRef.current !== sheet.sql) setSql(sheet.sql);
    if (!active || !sheet.run) return;
    sheet.run = false;
    runQuery();
  });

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

  // `opts.limit: false` runs without the automatic LIMIT whatever the toggle
  // says (the toggle's new state is not visible to this call yet).
  async function runQuery(opts = {}) {
    if (queryRunning || sheet.running) return;
    hideCompletions();
    const { query, isSelection, of, start } = getEditorQuery();
    if (!query) return;
    sheet.asked = { text: sqlRef.current, start };
    const { params, missing } = collectParams(query);
    if (missing.length > 0) {
      reportMissingParams(missing);
      return;
    }
    setQueryRunning(true);
    setError(null);
    setStopped(null);
    sheet.stopped = null;
    setExplainResult(null);
    setViewMode((m) => (m === "plan" ? "table" : m));
    // Fresh AbortController so the Cancel button can abort the in-flight fetch.
    const controller = new AbortController();
    queryAbortRef.current = controller;
    // Default limit goes in the request body; the server wraps the query safely
    const applyLimit = (opts.limit ?? limitEnabled) && !hasLimitClause(query);
    addOutput("info", `Running query${isSelection ? " (selection)" : of ? ` (${of})` : ""}${applyLimit ? ` (limit ${DEFAULT_LIMIT})` : ""}...`);
    // The run writes its outcome to the sheet, not only to this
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
        data.query = query;
        sheet.results = data;
        sheet.error = null;
        sheet.runSeq += 1;
        addToHistory({ ...ran, status: "ok", duration_ms: data.elapsedMs, rows: data.rows.length });
        addOutput("info", `Query: ${data.rows.length} row${data.rows.length !== 1 ? "s" : ""} (${data.columns.length} cols)${data.truncated ? "; results capped for display. Use Export CSV for full results." : ""}`);
      } catch (e) {
        const elapsed = Math.round(performance.now() - started);
        if (e.name === "AbortError" || controller.signal.aborted || e.status === STOPPED) {
          const said = e.status === STOPPED ? e.message : "Query cancelled";
          // The rows of the query before belong to another text than the one in the box.
          sheet.results = null;
          sheet.error = null;
          sheet.stopped = `${said} after ${formatElapsed(elapsed)}.`;
          addOutput("info", sheet.stopped);
          addToHistory({ ...ran, status: "stopped", duration_ms: elapsed, error: said });
        } else {
          // Suppress "Warehouse not found" in the OUTPUT panel (not actionable); inline error still shows
          const msg = e.message || "";
          const isEmptyWarehouse =
            msg.includes("Warehouse not found") || msg.includes("warehouse not initialized");
          // The previous query's rows must not stay on screen under this
          // query's error, where they read as this query's result.
          sheet.results = null;
          sheet.error = msg;
          addToHistory({ ...ran, status: "failed", duration_ms: elapsed, error: msg });
          if (!isEmptyWarehouse) {
            // The reason stands over the rows; here it is for whoever has gone to another page meanwhile.
            addOutput("error", "The query failed. The reason is on the Query page.");
          }
        }
      } finally {
        sheet.running = null;
      }
    })();
    sheet.running = { promise: run, controller, since: Date.now() };
    onRunning();
    await run;
    onRunning();
    setResults(sheet.results);
    setError(sheet.error);
    setStopped(sheet.stopped);
    setRunSeq(sheet.runSeq);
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

  async function explainQuery({ measure = false } = {}) {
    if (explaining) return;
    const { query, start } = getEditorQuery();
    if (!query) return;
    sheet.asked = { text: sqlRef.current, start };
    const { params, missing } = collectParams(query);
    if (missing.length > 0) {
      reportMissingParams(missing);
      return;
    }
    setExplaining(true);
    setError(null);
    if (!measure) setExplainResult(null);
    try {
      const data = await (measure ? api.profileQuery : api.explainQuery)(query, params);
      setExplainResult({ plan: data.plan, raw: data.raw, isAnalyze: measure });
      setViewMode("plan");
      addOutput("info", measure ? "The query was run and measured" : "EXPLAIN plan generated");
    } catch (e) {
      sheet.error = e.message;
      setError(e.message);
      // The old plan was cleared above; staying on the Plan view would leave
      // the results area blank under the error.
      setViewMode((m) => (m === "plan" ? "table" : m));
      addOutput("error", "Explain failed. The reason is on the Query page.");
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

  // With nothing written yet, a table's name alone is not a query: Run would only answer with a syntax error.
  function insertTable(name) {
    insertAtCursor(sqlRef.current.trim() ? name : fmt(`SELECT * FROM ${name}`));
  }

  useImperativeHandle(handle, () => ({
    insert: insertAtCursor,
    insertTable,
    run: runQuery,
    hideCompletions,
    say(message) { sheet.error = message; setError(message); },
  }));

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
  const said = useMemo(() => placeInBox(error, sheet.asked), [error]);
  const marks = useMemo(() => marksOf(said.places, sql, "The error is about this line"), [said, sql]);
  useEffect(() => {
    if (said.places.length) goRef.current?.show(said.places[0].line);
  }, [said]);

  // The rows stay while the text above them is changed; then they are said to be older than it.
  const older = !!results?.query && !same(sql).includes(same(results.query));
  const suggestions = getSuggestions();
  const detectedParams = detectParams(sql);

  return (
    <div ref={queryAreaRef} className="havn-query-area" style={active ? st.queryArea : { display: "none" }} role="tabpanel" aria-label={sheetLabel}>
      {/* SQL textarea */}
      <div className="havn-query-editor" style={{ ...st.editorWrapper, height: visibleEditorHeight }}>
        <SqlBox
          boxRef={textareaRef}
          goRef={goRef}
          text={sql}
          marks={marks}
          defaultValue={sheet.sql}
          onInput={(e) => {
            const v = e.target.value; const cur = e.target.selectionStart;
            written(v);
            lastInputAtRef.current = performance.now();
            // Undo/redo restores text; reopening the list would make the next Enter redo the completion.
            // What was pasted is written already.
            const notTyped = /^(history|insertFrom(Paste|Drop))/.test(e.nativeEvent?.inputType || "");
            if (notTyped) hideCompletions();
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
          <button type="button" onClick={onShowTables} style={st.fmtBtn}>Tables</button>
        )}
        <button onClick={() => explainQuery()} disabled={explaining || !sql.trim()} style={st.fmtBtn} title="Show query execution plan">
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
            sheet.asked = { text: sqlRef.current, start };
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
              sheet.error = `Export failed: ${e.message}`;
              setError(sheet.error);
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
              onClick={() => { sheet.error = null; setError(null); }}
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
          <ExplainPanel plan={explainResult.plan} raw={explainResult.raw} isAnalyze={explainResult.isAnalyze} onMeasure={() => explainQuery({ measure: true })} measuring={explaining} />
        </div>
      )}
      {viewMode === "table" && results && (
        // The previous result stays up while a new run is going, dimmed
        // and marked, so it is not mistaken for the new query's rows.
        <ResultsTable
          setLimitEnabled={setLimitEnabled} results={results} runSeq={runSeq}
          queryRunning={queryRunning} runQuery={runQuery} since={sheet.running?.since} older={older}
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
              ? <>Running query… {sheet.running && <Elapsed since={sheet.running.since} />}</>
              : stopped ? stopped
              : sql.trim() ? (phone ? "Tap Run to see the rows" : `Press ${MOD_KEY}+Enter to run your query`) : "Write a SQL query above to get started"}
          </div>
        </div>
      )}
    </div>
  );
});
