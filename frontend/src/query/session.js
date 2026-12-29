const MAX_HISTORY = 50;

const SHEETS = "havn_query_sheets";
const OPEN = "havn_query_open";
const DRAFT = "havn_query_draft";
let made = 0;

/**
 * One query with its answer. The panel unmounts on every tab switch (App renders it conditionally), so what a sheet
 * must keep lives here and not in the component: coming back shows the last result, the error, the view and the LIMIT
 * toggle, and reattaches to a run still in flight.
 */
function newSheet({ id, name = "", sql = "" } = {}) {
  return {
    id: id || `${Date.now().toString(36)}-${(made++).toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
    name,
    sql,
    run: false,         // run it as soon as it is open
    results: null,
    error: null,
    stopped: null,      // what to say where the answer would be, when the query was stopped before it had one
    asked: null,        // { text, start }: the box as it was, and where in it the statement last sent begins
    viewMode: "table",
    limitEnabled: true,
    runSeq: 0,          // bumps per result, so the table resets its sort/filters/column state
    running: null,      // { promise, controller, since } while a run is in flight
  };
}

function read() {
  try {
    const kept = JSON.parse(localStorage.getItem(SHEETS) || "[]");
    return Array.isArray(kept) ? kept.filter((s) => s && typeof s.id === "string" && typeof s.sql === "string") : [];
  } catch { return []; }
}

function write(list) {
  try { localStorage.setItem(SHEETS, JSON.stringify(list)); } catch { /* storage unavailable or full */ }
}

/** Keep the text and name of a sheet. Only its own place in the list is written: another window may have others open. */
export function keepSheet({ id, name, sql }) {
  const list = read();
  const at = list.findIndex((s) => s.id === id);
  if (at < 0) list.push({ id, name, sql });
  else list[at] = { id, name, sql };
  const place = (s) => { const i = sheets.list.findIndex((o) => o.id === s.id); return i < 0 ? sheets.list.length : i; };
  write(list.sort((a, b) => place(a) - place(b)));
}

function firstSheets() {
  const kept = read();
  if (kept.length) return kept.map(newSheet);
  let sql = "";
  try { sql = localStorage.getItem(DRAFT) || ""; localStorage.removeItem(DRAFT); } catch { /* storage unavailable */ }
  return [newSheet({ sql })];
}

export const sheets = { list: firstSheets(), at: 0 };
if (sheets.list[0].sql) keepSheet(sheets.list[0]);
try { sheets.at = Math.max(0, sheets.list.findIndex((s) => s.id === sessionStorage.getItem(OPEN))); } catch { /* storage unavailable */ }

/** Show the sheet at place `at`, also after a reload of this window. */
export function showSheet(at) {
  sheets.at = at;
  try { sessionStorage.setItem(OPEN, sheets.list[at].id); } catch { /* storage unavailable */ }
}

/** Open a query in a sheet of its own: the one that has it already, the open one when it is empty, or a new one. */
export function openSheet({ sql = "", name = "", run = false } = {}) {
  const same = sql.trim() ? sheets.list.findIndex((s) => s.sql.trim() === sql.trim()) : -1;
  const now = sheets.list[sheets.at];
  if (same >= 0) {
    showSheet(same);
  } else if (sql.trim() && !now.sql.trim() && !now.running) {
    Object.assign(now, { sql, name: now.name || name });
  } else {
    sheets.list = [...sheets.list, newSheet({ sql, name })];
    showSheet(sheets.list.length - 1);
  }
  const open = sheets.list[sheets.at];
  open.run = run;
  keepSheet(open);
  return open;
}

/** Close a sheet. There is always one. Returns the one that was closed. */
export function closeSheet(id) {
  const at = sheets.list.findIndex((s) => s.id === id);
  if (at < 0) return null;
  const closed = sheets.list[at];
  closed.closed = true;
  closed.running?.controller.abort();
  sheets.list = sheets.list.filter((s) => s.id !== id);
  if (!sheets.list.length) sheets.list = [newSheet()];
  showSheet(at < sheets.at || sheets.at >= sheets.list.length ? Math.max(0, sheets.at - 1) : sheets.at);
  write(read().filter((s) => s.id !== id));
  return closed;
}

/** What a sheet is called on its tab: its own name, or the first table it reads. */
export function sheetName(sheet, index) {
  if (sheet.name) return sheet.name;
  const table = sheet.sql.replace(/--[^\n]*|\/\*[\s\S]*?\*\//g, " ").match(/\bfrom\s+"?([\p{L}\p{N}_]+)"?(?:\."?([\p{L}\p{N}_]+)"?)?(?![\p{L}\p{N}_"]|\s*\()/iu);
  return table ? table[2] || table[1] : `Query ${index + 1}`;
}

export function getHistory() {
  try {
    return JSON.parse(localStorage.getItem("havn_query_history") || "[]");
  } catch { return []; }
}

/** Newest first, and the same text only once. */
export function withoutRepeats(h) {
  const seen = new Set();
  return h.filter((e) => !seen.has(e.sql) && seen.add(e.sql));
}

export function saveHistory(h) {
  localStorage.setItem("havn_query_history", JSON.stringify(h.slice(0, MAX_HISTORY)));
}

export function getSavedParams() {
  try {
    return JSON.parse(localStorage.getItem("havn_query_params") || "{}");
  } catch { return {}; }
}
