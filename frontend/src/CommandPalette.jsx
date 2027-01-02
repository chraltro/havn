import { $t } from "./words";
import { useState, useEffect, useRef, useMemo } from "react";
import FocusTrap from "./FocusTrap";
import { useCan } from "./AuthContext";
import { pagesFor, tabAllowed } from "./navigation";
import { rankName } from "./searchRank";
import Name, { FOLDS } from "./Name";
import useNamedThings from "./useNamedThings";

const MRU_KEY = "havn_palette_mru";
const MAX_MRU = 20;
const MAX_RESULTS = 20;

// The search field is a combobox that owns the results listbox; the selected
// result is announced through aria-activedescendant while focus stays in the
// field (the same pattern as the query editor's autocomplete).
const TITLE_ID = "havn-command-palette-title";
const LIST_ID = "havn-command-palette-list";
const optionId = (index) => `havn-command-palette-option-${index}`;

function getMRU() {
  try { return JSON.parse(localStorage.getItem(MRU_KEY) || "[]"); } catch { return []; }
}

function addMRU(id) {
  const mru = getMRU().filter((x) => x !== id);
  mru.unshift(id);
  localStorage.setItem(MRU_KEY, JSON.stringify(mru.slice(0, MAX_MRU)));
}

/** Flatten file tree into a list of file paths */
function flattenFiles(nodes) {
  const result = [];
  function walk(node) {
    if (node.type === "file") result.push(node.path);
    if (node.children) node.children.forEach(walk);
  }
  nodes.forEach(walk);
  return result;
}

export default function CommandPalette({ isOpen, onClose, files, tables, streams, onOpenFile, onSelectTable, onNavigate, onRunStream, onOpened }) {
  const can = useCan();
  const [query, setQuery] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef(null);
  const listRef = useRef(null);

  // The list is read again each time the palette opens, so that a file made a moment ago is in it.
  const onOpenedRef = useRef(onOpened);
  onOpenedRef.current = onOpened;

  // Reset on open, and put the caret in the search field. A single deferred
  // focus() was not enough: when the palette opened while the code editor had
  // focus, the editor could take it back a moment later, leaving the palette
  // open with typing still going into the editor. Focus now, and re-assert it
  // over the next frames until the field holds it.
  useEffect(() => {
    if (!isOpen) return;
    onOpenedRef.current?.();
    setQuery("");
    setSelectedIndex(0);
    let frame = 0;
    let tries = 0;
    const claim = () => {
      const input = inputRef.current;
      if (!input) return;
      if (document.activeElement !== input) input.focus({ preventScroll: true });
      tries += 1;
      if (tries < 5) frame = requestAnimationFrame(claim);
    };
    claim();
    return () => cancelAnimationFrame(frame);
  }, [isOpen]);

  const named = useNamedThings(isOpen, onNavigate);

  // Build all searchable items
  const allItems = useMemo(() => {
    const items = [];

    // Files
    const filePaths = flattenFiles(files || []);
    for (const path of filePaths) {
      const name = path.split("/").pop();
      const ext = name.split(".").pop();
      const icon = ext === "sql" ? "SQL" : ext === "py" ? "PY" : ext === "yml" ? "YML" : ext === "dpnb" ? "NB" : "F";
      items.push({
        id: `file:${path}`,
        name,
        secondary: path,
        category: "Files",
        icon,
        action: () => { onOpenFile(path); onClose(); },
      });
    }

    // Tables
    for (const t of (tables || [])) {
      const key = `${t.schema}.${t.name}`;
      items.push({
        id: `table:${key}`,
        name: key,
        secondary: t.type === "VIEW" ? "view" : "table",
        category: "Tables",
        icon: t.type === "VIEW" ? "V" : "T",
        action: () => { onSelectTable(t.schema, t.name); onClose(); },
      });
    }

    // Models (transform SQL files)
    for (const path of filePaths) {
      if (path.startsWith("transform/") && path.endsWith(".sql")) {
        const modelName = path.replace(/^transform\//, "").replace(/\.sql$/, "").replace(/\//g, ".");
        items.push({
          id: `model:${path}`,
          name: modelName,
          secondary: path,
          category: "Models",
          icon: "M",
          action: () => { onOpenFile(path); onClose(); },
        });
      }
    }

    // Commands
    const commands = [
      { name: $t("Home"), secondary: "Pipeline health and what needs attention", icon: "\u2302", action: () => { onNavigate("Overview"); onClose(); } },
      tabAllowed("Ship", can) && { name: $t("Ship"), secondary: "Review and merge changes", icon: "\u21E1", action: () => { onNavigate("Ship"); onClose(); } },
      can("execute") && { name: $t("Run transform"), secondary: "Build all SQL models", icon: "\u25B6", action: () => { onNavigate("Editor"); onClose(); } },
      { name: $t("Run diff"), secondary: "Preview transform changes", icon: "\u0394", action: () => { onNavigate("Diff"); onClose(); } },
      { name: $t("Query table"), secondary: "Open SQL query runner", icon: "Q", action: () => { onNavigate("Query"); onClose(); } },
      { name: $t("Rewind"), secondary: "Put tables back to an earlier run", words: "restore undo roll back time travel", icon: "\u21BA", action: () => { onNavigate("DAG:Rewind"); onClose(); } },
      { name: $t("View DAG"), secondary: "Model dependency graph", icon: "D", action: () => { onNavigate("DAG"); onClose(); } },
      { name: $t("Settings"), secondary: "Configuration and preferences", icon: "\u2699", action: () => { onNavigate("Settings"); onClose(); } },
      can("manage_users") && { name: $t("What havn did"), secondary: "What was asked, thought and done, and why", words: "log why thinking reason decided", icon: "?", action: () => { onNavigate("What havn did"); onClose(); } },
      { name: $t("View runs"), secondary: "Pipeline run history", icon: "H", action: () => { onNavigate("Runs"); onClose(); } },
      { name: $t("Data quality"), secondary: "Contracts, assertions, freshness", icon: "\u2713", action: () => { onNavigate("Quality"); onClose(); } },
      can("write") && { name: $t("Tidy up models"), secondary: "Merge models about the same thing, remove unused ones", words: "merge duplicate consolidate optimize clean", icon: "\u2261", action: () => { onNavigate("Tidy up models"); onClose(); } },
      tabAllowed("Git", can) && { name: $t("Git"), secondary: "Commit, push, branch", icon: "G", action: () => { onNavigate("Git"); onClose(); } },
    ].filter(Boolean);
    // Every other page by its name, those under More too.
    for (const { name, about, tab } of pagesFor(can)) {
      if (!commands.some((c) => c.name === name)) commands.push({ name, secondary: about, icon: "\u2192", action: () => { onNavigate(tab); onClose(); } });
    }
    for (const cmd of commands) {
      items.push({ id: `cmd:${cmd.name}`, category: "Commands", ...cmd });
    }

    // Streams
    for (const name of can("execute") ? Object.keys(streams || {}) : []) {
      items.push({
        id: `stream:${name}`,
        name: `Run stream: ${name}`,
        secondary: streams[name]?.description || "Pipeline job",
        category: "Commands",
        icon: "\u25B6",
        action: () => { onRunStream(name); onClose(); },
      });
    }

    for (const { open, ...item } of named) items.push({ ...item, action: () => { open(); onClose(); } });

    return items;
  }, [files, tables, streams, named, onOpenFile, onSelectTable, onNavigate, onRunStream, onClose, can]);

  // Filter and sort results
  const results = useMemo(() => {
    if (!query.trim()) {
      // Show MRU items first, then commands
      const mru = getMRU();
      const mruItems = mru.map((id) => allItems.find((item) => item.id === id)).filter(Boolean);
      const commandItems = allItems.filter((item) => item.category === "Commands" && !mru.includes(item.id));
      return [...mruItems, ...commandItems].slice(0, MAX_RESULTS);
    }

    const scored = [];
    for (const item of allItems) {
      // A hit in the line under the name counts for less than one in the name.
      const second = rankName(query, item.secondary);
      const other = item.words ? rankName(query, item.words) : -1;
      const scores = [rankName(query, item.name), second < 0 ? -1 : second + 5, other < 0 ? -1 : other + 5].filter((s) => s >= 0);
      if (scores.length) scored.push({ item, score: Math.min(...scores) });
    }

    // The best match first, and among equals the one used last. Used last
    // before best put hr_employee_month.sql over the hr_employee.sql that was typed.
    const mru = getMRU();
    const used = (item) => { const i = mru.indexOf(item.id); return i < 0 ? MAX_MRU : i; };
    scored.sort((a, b) => Math.floor(a.score) - Math.floor(b.score) || used(a.item) - used(b.item) || a.score - b.score);

    return scored.slice(0, MAX_RESULTS).map((s) => s.item);
  }, [query, allItems]);

  // Scroll selected item into view
  useEffect(() => {
    if (!listRef.current) return;
    const el = listRef.current.querySelector(`[data-palette-index="${selectedIndex}"]`);
    if (el) el.scrollIntoView({ block: "nearest" });
  }, [selectedIndex]);

  // Reset selection and scroll to top when query changes
  useEffect(() => {
    setSelectedIndex(0);
    if (listRef.current) listRef.current.scrollTop = 0;
  }, [query]);

  // Escape is handled by the FocusTrap around the dialog.
  function handleKeyDown(e) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSelectedIndex((i) => Math.min(i + 1, results.length - 1));
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      setSelectedIndex((i) => Math.max(i - 1, 0));
      return;
    }
    if (e.key === "Enter" && results[selectedIndex]) {
      e.preventDefault();
      const item = results[selectedIndex];
      addMRU(item.id);
      item.action();
      return;
    }
  }

  if (!isOpen) return null;

  // Group results by category for headers
  const grouped = [];
  let lastCategory = null;
  for (let i = 0; i < results.length; i++) {
    const item = results[i];
    if (item.category !== lastCategory) {
      grouped.push({ type: "header", category: item.category });
      lastCategory = item.category;
    }
    grouped.push({ type: "item", item, index: i });
  }

  const hasResults = results.length > 0;

  // A modal dialog: the FocusTrap keeps Tab inside it (focus no longer
  // escapes to the page behind) and closes it on Escape.
  return (
    <FocusTrap labelledBy={TITLE_ID} style={cpStyles.overlay} onClick={onClose} onEscape={onClose}>
      <div style={cpStyles.modal} onClick={(e) => e.stopPropagation()}>
        <h2 id={TITLE_ID} style={cpStyles.srOnly}>Command palette</h2>
        <div style={cpStyles.inputRow}>
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="var(--havn-text-dim)" strokeWidth="1.5" style={{ flexShrink: 0 }} aria-hidden="true">
            <circle cx="6.5" cy="6.5" r="5"/>
            <path d="M10.5 10.5L14.5 14.5"/>
          </svg>
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Search files, tables, dashboards, people, settings"
            style={cpStyles.input}
            role="combobox"
            aria-label="Command palette search"
            aria-autocomplete="list"
            aria-expanded={hasResults}
            aria-controls={hasResults ? LIST_ID : undefined}
            aria-activedescendant={results[selectedIndex] ? optionId(selectedIndex) : undefined}
            autoFocus
          />
          <kbd style={cpStyles.kbd} aria-hidden="true">esc</kbd>
        </div>
        {!hasResults ? (
          <div style={cpStyles.list}>
            <div style={cpStyles.empty} role="status">No results</div>
          </div>
        ) : (
          <div style={cpStyles.list} ref={listRef} id={LIST_ID} role="listbox" aria-label="Results">
            {grouped.map((entry, gi) => {
              if (entry.type === "header") {
                // Visual grouping only; each option names its category itself.
                return (
                  <div key={`h-${gi}`} style={cpStyles.categoryHeader} aria-hidden="true">
                    {$t(entry.category)}
                  </div>
                );
              }
              const { item, index } = entry;
              const isSelected = index === selectedIndex;
              return (
                <div
                  key={item.id}
                  id={optionId(index)}
                  role="option"
                  aria-selected={isSelected}
                  data-palette-index={index}
                  style={isSelected ? cpStyles.resultActive : cpStyles.result}
                  onClick={() => { addMRU(item.id); item.action(); }}
                  onMouseEnter={() => setSelectedIndex(index)}
                >
                  <span style={isSelected ? { ...cpStyles.resultIcon, ...cpStyles.onActive } : cpStyles.resultIcon} aria-hidden="true">{item.icon}</span>
                  <span style={cpStyles.resultName}><Name>{item.name}</Name></span>
                  {item.secondary && <span style={isSelected ? { ...cpStyles.resultSecondary, color: "inherit" } : cpStyles.resultSecondary}>{item.secondary}</span>}
                  <span style={cpStyles.srOnly}>, {$t(item.category)}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </FocusTrap>
  );
}

const cpStyles = {
  overlay: {
    position: "fixed", inset: 0, background: "rgba(0,0,0,0.45)",
    display: "flex", alignItems: "flex-start", justifyContent: "center",
    // Modal tier: Ctrl+K over a fullscreen dashboard (9999) opened it behind.
    zIndex: 10000, paddingTop: "min(20vh, 120px)",
  },
  modal: {
    width: "500px", maxWidth: "90vw", maxHeight: "400px",
    background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)",
    borderRadius: "8px", overflow: "hidden", display: "flex", flexDirection: "column",
    boxShadow: "0 8px 32px rgba(0,0,0,0.4)",
  },
  inputRow: {
    display: "flex", alignItems: "center", gap: "8px", padding: "10px 14px",
    borderBottom: "1px solid var(--havn-border)",
  },
  input: {
    flex: 1, background: "none", border: "none", color: "var(--havn-text)",
    fontSize: "14px", fontFamily: "var(--havn-font)", outline: "none",
  },
  kbd: {
    fontSize: "10px", fontFamily: "var(--havn-font-mono)", color: "var(--havn-text-dim)",
    background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)",
    borderRadius: "3px", padding: "1px 5px", flexShrink: 0,
  },
  list: {
    flex: 1, overflow: "auto", padding: "4px 0",
  },
  // Names the dialog for screen readers without showing a heading.
  srOnly: {
    position: "absolute", width: 1, height: 1, padding: 0, margin: -1,
    overflow: "hidden", clip: "rect(0, 0, 0, 0)", whiteSpace: "nowrap", border: 0,
  },
  empty: {
    padding: "24px 16px", color: "var(--havn-text-dim)", fontSize: "13px", textAlign: "center",
  },
  categoryHeader: {
    padding: "6px 14px 2px", fontSize: "10px", fontWeight: 600,
    color: "var(--havn-text-dim)", textTransform: "uppercase", letterSpacing: "0.5px",
  },
  result: {
    display: "flex", alignItems: "center", gap: "8px", padding: "6px 14px",
    cursor: "pointer", fontSize: "13px", transition: "background 0.08s",
  },
  resultActive: {
    display: "flex", alignItems: "center", gap: "8px", padding: "6px 14px",
    cursor: "pointer", fontSize: "13px", background: "var(--havn-accent)",
    color: "var(--havn-on-accent)", borderRadius: "0",
  },
  resultIcon: {
    width: "22px", height: "20px", display: "flex", alignItems: "center", justifyContent: "center",
    fontSize: "10px", fontWeight: 700, fontFamily: "var(--havn-font-mono)",
    background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border)",
    borderRadius: "3px", flexShrink: 0, color: "var(--havn-text-secondary)",
  },
  // On the marked row the icon takes the row's own two colours, the other way round.
  onActive: { background: "var(--havn-on-accent)", border: "1px solid var(--havn-on-accent)", color: "var(--havn-accent)" },
  resultName: {
    fontFamily: "var(--havn-font-mono)", fontSize: "13px", ...FOLDS,
  },
  resultSecondary: {
    fontSize: "11px", color: "var(--havn-text-dim)", overflow: "hidden",
    textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1,
  },
};
