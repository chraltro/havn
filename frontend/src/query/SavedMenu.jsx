import React, { useRef, useState } from "react";
import { api } from "../api";
import { useDismiss, inWindow } from "../a11y";
import { st } from "./styles";

/** Queries kept under a name, each person's own. */
export function SavedMenu({ saved, setSaved, sql, onPick }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [error, setError] = useState(null);
  const [taken, setTaken] = useState(false);
  const [sure, setSure] = useState(null);
  const box = useRef(null);
  const button = useRef(null);
  const close = () => { setOpen(false); setError(null); setTaken(false); setSure(null); };
  useDismiss(open, close, [box], button);

  async function save(replace) {
    setError(null);
    try {
      const entry = await api.saveQuery(name, sql, replace);
      setSaved((all) => [...all.filter((q) => q.name.toLowerCase() !== entry.name.toLowerCase()), entry]
        .sort((a, b) => a.name.localeCompare(b.name)));
      setName("");
      setTaken(false);
    } catch (e) {
      setTaken(e.status === 409);
      setError(e.message);
    }
  }

  async function remove(q) {
    if (sure !== q.name) { setSure(q.name); return; }
    setSure(null);
    try {
      await api.deleteSavedQuery(q.name);
      setSaved((all) => all.filter((x) => x.name !== q.name));
    } catch (e) { setError(e.message); }
  }

  return (
    <div ref={box} style={{ ...st.historyWrapper, marginLeft: "auto" }}>
      <button ref={button} type="button" onClick={() => (open ? close() : setOpen(true))} style={st.historyBtn}
              aria-label="Saved queries" aria-expanded={open} aria-haspopup="true" title="Queries you have saved">
        Saved {saved.length > 0 && <span style={st.historyCount}>{saved.length}</span>}
      </button>
      {open && (
        <div ref={inWindow} className="havn-query-history-list" style={st.historyDropdown}>
          <form style={st.savedForm} onSubmit={(e) => { e.preventDefault(); save(false); }}>
            <input value={name} onChange={(e) => { setName(e.target.value); setTaken(false); setError(null); }} maxLength={120}
                   placeholder={sql.trim() ? "Name for this query" : "Write a query first"} aria-label="Name for this query"
                   style={{ ...st.historySearch, margin: 0, width: "auto", flex: 1 }} />
            <button type="submit" style={st.historyBtn} disabled={!name.trim() || !sql.trim()}>Save</button>
          </form>
          {error && (
            <div style={st.savedError} role="alert">
              {error} {taken && <button type="button" style={st.historyClear} onClick={() => save(true)}>Replace it</button>}
            </div>
          )}
          {saved.length === 0 && <div style={st.historyEmpty}>No saved queries yet. Only you see yours.</div>}
          {saved.map((q) => (
            <div key={q.name} style={st.savedRow}>
              <button type="button" title={q.sql} style={{ ...st.historyItem, borderBottom: "none", minWidth: 0 }}
                      onClick={() => { close(); setName(q.name); onPick(q.sql); }}>
                <span style={{ display: "block" }}>{q.name}</span>
                <span style={{ ...st.historySQL, color: "var(--havn-text-dim)" }}>{q.sql.replace(/\s+/g, " ").slice(0, 90)}</span>
              </button>
              <button type="button" onClick={() => remove(q)} onBlur={() => setSure(null)} aria-label={`Delete ${q.name}`}
                      style={{ ...st.historyClear, padding: "0 12px", ...(sure === q.name ? { color: "var(--havn-red)" } : null) }}>
                {sure === q.name ? "Delete?" : "Delete"}
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
