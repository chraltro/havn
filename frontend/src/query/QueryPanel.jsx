import React, { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { api } from "../api";
import { useCan } from "../AuthContext";
import { useHintTriggerFn } from "../HintSystem";
import ResizeHandle from "../ResizeHandle";
import useResizable from "../useResizable";
import usePhone from "../usePhone";
import {
  sheets, openSheet, showSheet, closeSheet, keepSheet, sheetName, getHistory, getSavedParams, saveHistory, withoutRepeats,
} from "./session";
import { fmt } from "./sqlText";
import { st } from "./styles";
import { SchemaSidebar } from "./SchemaSidebar";
import { SheetTabs } from "./SheetTabs";
import Worksheet, { EDITOR_MIN_HEIGHT } from "./Worksheet";

/** Data, Query: the tables on the left, and the open queries, each in a tab of its own. */
export default function QueryPanel({ addOutput, onOpenModel, canDrop = false, showConfirm, onTablesChanged }) {
  const [, redraw] = useReducer((n) => n + 1, 0);
  const sheetRefs = useRef({});
  const open = sheets.list[sheets.at];
  const now = () => sheetRefs.current[sheets.list[sheets.at].id];
  // Only what has been looked at is drawn; from then on it stays, with its undo and its place in the text.
  const [seen, setSeen] = useState(() => new Set([open.id]));
  useEffect(() => { if (!seen.has(open.id)) setSeen(new Set([...seen, open.id])); }, [open.id, seen]);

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
  const addToHistory = useCallback((entry) => {
    setHistory((h) => withoutRepeats([entry, ...h]));
    saveHistory(withoutRepeats([entry, ...getHistory()]));
  }, []);

  const [paramValues, setParamValues] = useState(getSavedParams);
  const setParamValue = useCallback((name, value) => {
    setParamValues((prev) => {
      const next = { ...prev, [name]: value };
      try { localStorage.setItem("havn_query_params", JSON.stringify(next)); } catch { /* ignore */ }
      return next;
    });
  }, []);

  const [tables, setTables] = useState([]);
  const [tablesKnown, setTablesKnown] = useState(false);
  const [tablesError, setTablesError] = useState(null);
  const phone = usePhone();
  // On a phone the table list covers the panel instead of standing beside it.
  const [tablesOpen, setTablesOpen] = useState(false);
  const [maskingPolicies, setMaskingPolicies] = useState({});
  const canWrite = useCan()("write");
  const setHintTrigger = useHintTriggerFn();
  const [sidebarWidth, onSidebarResize, onSidebarResizeStart] = useResizable("havn_query_sidebar_width", 200, 120, 400);
  const editorSize = useResizable("havn_query_editor_height", 300, EDITOR_MIN_HEIGHT, 600);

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

  // A query from elsewhere ("See rows", a saved query) opens beside what is written here, never over it.
  // Polls briefly to catch one that is set just after the page opened (the tour does it after 200ms).
  useEffect(() => {
    let attempts = 0;
    function check() {
      const pf = window.__havn_prefill_query;
      if (!pf) return false;
      delete window.__havn_prefill_query;
      openSheet(typeof pf === "string" ? { sql: fmt(pf) } : { sql: fmt(pf.sql), name: pf.name, run: !!pf.run });
      redraw();
      return true;
    }
    window.addEventListener("havn-prefill-query", check);
    const stop = () => window.removeEventListener("havn-prefill-query", check);
    if (check()) return stop;
    const interval = setInterval(() => {
      attempts++;
      if (check() || attempts >= 5) clearInterval(interval);
    }, 100);
    return () => { stop(); clearInterval(interval); };
  }, []);

  function close(id) {
    const gone = closeSheet(id);
    const sql = gone?.sql.trim();
    if (sql && !history.some((h) => h.sql === sql)) {
      const draft = { sql, ts: new Date().toISOString() };
      addToHistory(draft);
      Promise.resolve(api.keepQueries?.([draft])).catch(() => {});
    }
    redraw();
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
      now()?.say(`${table} was not dropped: ${e.message}`);
      addOutput("error", `${table} was not dropped: ${e.message}`);
    }
  }

  return (
    <div
      style={st.container}
      // Run from anywhere in the panel (a parameter box, the results), not
      // only from the editor. The editor and inputs that handle the keys
      // themselves mark the event, and are left alone.
      onKeyDown={(e) => {
        if (e.defaultPrevented || e.key !== "Enter" || !(e.ctrlKey || e.metaKey)) return;
        e.preventDefault();
        now()?.run();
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
              onInsert={(text) => { now()?.insert(text); setTablesOpen(false); }}
              onInsertTable={(name) => { now()?.insertTable(name); setTablesOpen(false); }}
              maskingPolicies={maskingPolicies} onOpenModel={onOpenModel}
              onDrop={canDrop ? dropTable : undefined}
            />
          </div>
        )}
        {!phone && <ResizeHandle direction="horizontal" label="Resize table list" onResize={onSidebarResize} onResizeStart={() => { now()?.hideCompletions(); onSidebarResizeStart(); }} />}

        <div style={st.queryArea}>
          <SheetTabs
            list={sheets.list} at={sheets.at}
            onPick={(i) => { showSheet(i); redraw(); }}
            onNew={() => { openSheet(); redraw(); }}
            onClose={close}
            onRename={(sheet, name) => { sheet.name = name; keepSheet(sheet); redraw(); }}
          />
          {sheets.list.map((sheet, i) => (sheet === open || seen.has(sheet.id)) && (
            <Worksheet
              key={sheet.id}
              ref={(el) => { if (el) sheetRefs.current[sheet.id] = el; else delete sheetRefs.current[sheet.id]; }}
              sheet={sheet} sheetLabel={sheetName(sheet, i)} active={sheet === open} editorSize={editorSize}
              tables={tables} phone={phone} onShowTables={() => setTablesOpen(true)}
              addOutput={addOutput} onText={redraw} onRunning={redraw}
              history={history} setHistory={setHistory} addToHistory={addToHistory}
              saved={saved} setSaved={setSaved}
              paramValues={paramValues} setParamValue={setParamValue}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
