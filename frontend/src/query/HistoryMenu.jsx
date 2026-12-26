import React from "react";
import { saveHistory } from "./session";
import { st } from "./styles";
import { timeAgo } from "../timeAgo";

export function HistoryMenu({
  history, setHistory, historyOpen, setHistoryOpen, confirmClear, setConfirmClear, historyRef,
  historyBtnRef, setParamValue, replaceAllUndoable,
}) {
  return (
    <div ref={historyRef} className="havn-query-history" style={st.historyWrapper}>
      <button ref={historyBtnRef} onClick={() => { setHistoryOpen(!historyOpen); setConfirmClear(false); }} style={st.historyBtn} title="Query history" aria-label="Query history" aria-expanded={historyOpen} aria-haspopup="true">
        History {history.length > 0 && <span style={st.historyCount}>{history.length}</span>}
      </button>
      {historyOpen && (
        <div className="havn-query-history-list" style={st.historyDropdown}>
          <div style={st.historyHeader}>
            <span>Recent Queries</span>
            {history.length > 0 && (
              // Two clicks: one stray click used to wipe every saved query.
              <button
                onClick={() => {
                  if (!confirmClear) { setConfirmClear(true); return; }
                  setHistory([]); saveHistory([]); setConfirmClear(false);
                }}
                onBlur={() => setConfirmClear(false)}
                style={confirmClear ? { ...st.historyClear, color: "var(--havn-red)" } : st.historyClear}
                title="Clear query history"
              >
                {confirmClear ? `Clear all ${history.length}?` : "Clear"}
              </button>
            )}
          </div>
          {history.length === 0 ? (
            <div style={st.historyEmpty}>No history yet</div>
          ) : (
            // All of it: the badge counts up to MAX_HISTORY entries, and
            // listing only 20 made the rest unreachable.
            history.map((h, i) => (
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
                title={h.sql}
                style={st.historyItem}
                onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-btn-bg)"}
                onMouseLeave={(e) => e.currentTarget.style.background = "none"}
              >
                <span style={st.historySQL}>{h.sql.substring(0, 80)}{h.sql.length > 80 ? "..." : ""}</span>
                <span style={st.historyMeta}>
                  {h.params && Object.keys(h.params).length > 0 && (
                    <span style={st.historyParams}>
                      {Object.entries(h.params).map(([k, v]) => `$${k}=${v}`).join("  ")}
                    </span>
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
