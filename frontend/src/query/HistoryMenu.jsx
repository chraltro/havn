import React, { useEffect, useState } from "react";
import { api } from "../api";
import { useCan } from "../AuthContext";
import RunningNow from "../RunningNow";
import { saveHistory } from "./session";
import { st } from "./styles";
import { timeAgo } from "../timeAgo";
import { formatElapsed } from "./format";
import { inWindow } from "../a11y";

export function HistoryMenu({
  history, setHistory, historyOpen, setHistoryOpen, confirmClear, setConfirmClear, historyRef,
  historyBtnRef, setParamValue, replaceAllUndoable,
}) {
  const [wanted, setWanted] = useState("");
  const words = wanted.toLowerCase().split(/\s+/).filter(Boolean);
  // An administrator sees what everybody ran, as the audit log has it.
  const mayAll = useCan()("manage_users");
  const [everybody, setEverybody] = useState(false);
  const [theirs, setTheirs] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    if (!historyOpen || !everybody) return undefined;
    let alive = true;
    setError(null);
    api.getEverybodysQueries().then((d) => alive && setTheirs(d.history)).catch((e) => alive && setError(e.message));
    return () => { alive = false; };
  }, [historyOpen, everybody]);
  const listed = everybody ? theirs || [] : history;
  const shown = listed.filter((h) => words.every((w) => `${h.sql} ${h.error || ""} ${h.who || ""}`.toLowerCase().includes(w)));
  return (
    <div ref={historyRef} className="havn-query-history" style={st.historyWrapper}>
      <button ref={historyBtnRef} onClick={() => { setHistoryOpen(!historyOpen); setConfirmClear(false); }} style={st.historyBtn} title="Query history" aria-label="Query history" aria-expanded={historyOpen} aria-haspopup="true">
        History {history.length > 0 && <span style={st.historyCount}>{history.length}</span>}
      </button>
      {historyOpen && (
        <div ref={inWindow} className="havn-query-history-list" style={st.historyDropdown}>
          <RunningNow />
          <div style={st.historyHeader}>
            {mayAll ? (
              <span role="group" aria-label="Whose queries" style={{ display: "flex", gap: 10 }}>
                {[["Mine", false], ["Everybody's", true]].map(([label, all]) => (
                  <button key={label} type="button" aria-pressed={everybody === all} onClick={() => setEverybody(all)}
                          style={{ ...st.historyClear, fontSize: 11, textDecoration: "none", color: everybody === all ? "var(--havn-accent)" : "var(--havn-text-dim)" }}>{label}</button>
                ))}
              </span>
            ) : <span>Recent queries</span>}
            {history.length > 0 && !everybody && (
              // Two clicks: one stray click used to wipe every saved query.
              <button
                onClick={() => {
                  if (!confirmClear) { setConfirmClear(true); return; }
                  setHistory([]); saveHistory([]); setConfirmClear(false);
                  Promise.resolve(api.clearQueryHistory?.()).catch(() => {});
                }}
                onBlur={() => setConfirmClear(false)}
                style={confirmClear ? { ...st.historyClear, color: "var(--havn-red)" } : st.historyClear}
                title="Clear query history"
              >
                {confirmClear ? `Clear all ${history.length}?` : "Clear"}
              </button>
            )}
          </div>
          {listed.length > 5 && (
            <input value={wanted} onChange={(e) => setWanted(e.target.value)} placeholder="Find in history" aria-label="Find in history" style={st.historySearch} />
          )}
          {everybody && error ? <div style={st.historyEmpty} role="alert">{error}</div> : everybody && !theirs ? <div style={st.historyEmpty}>Loading…</div> : shown.length === 0 ? (
            <div style={st.historyEmpty}>{listed.length === 0 ? "Nothing here yet. What you run, failed or not, is kept for 14 days." : "Nothing found"}</div>
          ) : (
            // All of it: the badge counts up to MAX_HISTORY entries, and
            // listing only 20 made the rest unreachable.
            shown.map((h, i) => (
              <button
                key={`${h.ts}:${i}`}
                onClick={() => {
                  setHistoryOpen(false);
                  // Undoable, so a misclick does not cost the current draft.
                  replaceAllUndoable(h.sql);
                  if (h.params) {
                    for (const [k, v] of Object.entries(h.params)) setParamValue(k, String(v));
                  }
                }}
                title={h.error ? `${h.sql}\n\n${h.error}` : h.sql}
                style={st.historyItem}
                onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-btn-bg)"}
                onMouseLeave={(e) => e.currentTarget.style.background = "none"}
              >
                <span style={st.historySQL}>{h.sql.substring(0, 80)}{h.sql.length > 80 ? "..." : ""}</span>
                <span style={st.historyMeta}>
                  {h.who && <span style={{ ...st.historyTime, marginLeft: 0, color: "var(--havn-text-secondary)" }}>{h.who}</span>}
                  {h.params && Object.keys(h.params).length > 0 && (
                    <span style={st.historyParams}>
                      {Object.entries(h.params).map(([k, v]) => `$${k}=${v}`).join("  ")}
                    </span>
                  )}
                  {h.status === "failed" && <span style={st.historyFailed}>Failed{h.error ? `: ${h.error.split("\n")[0]}` : ""}</span>}
                  {h.status === "stopped" && <span style={{ ...st.historyFailed, color: "var(--havn-text-dim)" }}>{/^The query was stopped/.test(h.error || "") ? h.error : "Query cancelled"}</span>}
                  {h.status === "ok" && h.rows != null && (
                    <span style={{ ...st.historyTime, marginLeft: 0 }}>{h.rows.toLocaleString()} row{h.rows === 1 ? "" : "s"}{h.duration_ms != null ? ` · ${formatElapsed(h.duration_ms)}` : ""}</span>
                  )}
                  {h.ts && <span style={st.historyTime}>{timeAgo(h.ts)}</span>}
                </span>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}
