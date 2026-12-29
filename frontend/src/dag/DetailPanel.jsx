import React, { useState, useEffect, useMemo } from "react";
import Waiting from "../Waiting";
import { api } from "../api";
import { HeldNotice } from "./HeldNotice";
import Name, { FOLDS } from "../Name";

// ---------------------------------------------------------------------------
// Detail Panel (shown when a node is clicked in rewind mode)
// ---------------------------------------------------------------------------

export function DetailPanel({ modelName, runId, runs, snapshotsByRun, onClose, onRestore, showConfirm, held, onReleased }) {
  const [sample, setSample] = useState(null);
  const [loading, setLoading] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [keep, setKeep] = useState(true);

  const snapshot = snapshotsByRun?.[runId]?.[modelName];

  useEffect(() => {
    if (!runId || !modelName || !snapshot?.file_path) { setSample(null); return; }
    // Scrubbing the timeline fires one fetch per run; only the latest may land.
    let stale = false;
    setLoading(true);
    api.getSnapshotSample(runId, modelName, 50)
      .then((s) => { if (!stale) setSample(s); })
      .catch(() => { if (!stale) setSample(null); })
      .finally(() => { if (!stale) setLoading(false); });
    return () => { stale = true; };
  }, [runId, modelName]);

  // Row count history across runs
  const history = useMemo(() => {
    if (!runs || !snapshotsByRun) return [];
    return runs.slice().reverse().map(r => {
      const s = snapshotsByRun[r.run_id]?.[modelName];
      return s ? { run_id: r.run_id, ts: r.started_at, row_count: s.row_count } : null;
    }).filter(Boolean);
  }, [runs, snapshotsByRun, modelName]);

  async function handleRestore() {
    // The SQL is not restored, so the next build gives today's figures again.
    let next = "";
    try {
      const [first, ...others] = await api.getModelBuilders(modelName);
      const when = first?.next_run ? first.next_run.slice(0, 16).replace("T", " ") : "";
      if (first && keep) next = ` ${first.name}${others.length ? ` and ${others.length} more job${others.length > 1 ? "s" : ""}` : ""} will skip this table${when ? `, also at ${when}` : ""}, until you release it.`;
      else if (first) next = ` ${first.name}${others.length ? ` and ${others.length} more job${others.length > 1 ? "s" : ""}` : ""} will build it${when ? `, the next time ${when}` : ""}, and writes over what you restore.`;
    } catch { /* the question can be asked without it */ }
    const text = `Restore ${modelName} from this run? Downstream models will be re-built. The SQL stays as it is now.`
      + (next || (keep ? " Builds skip this table until you release it." : " The next build writes over what you restore."));
    if (!(await (showConfirm ? showConfirm("Restore Snapshot", text, "Restore", true) : confirm(text)))) return;
    setRestoring(true);
    try {
      await onRestore(runId, modelName, keep);
    } finally {
      setRestoring(false);
    }
  }

  return (
    <div className="havn-dag-detail" style={ds.panel}>
      <div style={ds.panelHeader}>
        <span style={ds.panelTitle}><Name>{modelName}</Name></span>
        <button onClick={onClose} style={ds.closeBtn} aria-label="Close snapshot panel" title="Close">{"\u00D7"}</button>
      </div>

      <HeldNotice model={modelName} held={held} onReleased={onReleased} />
      {snapshot ? (
        <div style={ds.panelBody}>
          <div style={ds.statRow}>
            <span style={ds.statLabel}>Rows</span>
            <span style={ds.statValue}>{snapshot.row_count?.toLocaleString()}</span>
          </div>
          <div style={ds.statRow}>
            <span style={ds.statLabel}>Columns</span>
            <span style={ds.statValue}>{snapshot.col_count}</span>
          </div>
          <div style={ds.statRow}>
            <span style={ds.statLabel}>Size</span>
            <span style={ds.statValue}>
              {snapshot.size_bytes < 1048576
                ? `${(snapshot.size_bytes / 1024).toFixed(1)} KB`
                : `${(snapshot.size_bytes / 1048576).toFixed(1)} MB`}
            </span>
          </div>
          <div style={ds.statRow}>
            <span style={ds.statLabel}>Status</span>
            <span style={{ ...ds.statValue, color: snapshot.file_path ? "var(--havn-green)" : "var(--havn-text-dim)" }}>
              {snapshot.file_path ? "Restorable" : "Expired"}
            </span>
          </div>

          {/* Row count history sparkline */}
          {history.length > 1 && (
            <div style={ds.histSection}>
              <span style={ds.statLabel}>Row count history</span>
              <div style={ds.sparkContainer}>
                {(() => {
                  const counts = history.map(h => h.row_count);
                  const max = Math.max(...counts, 1);
                  const w = 200, h = 40;
                  return (
                    <svg width={w} height={h} style={{ display: "block" }}>
                      <polyline
                        fill="none"
                        stroke="var(--havn-accent, #3ECFB4)"
                        strokeWidth="1.5"
                        points={counts.map((c, i) =>
                          `${(i / (counts.length - 1)) * w},${h - (c / max) * (h - 4) - 2}`
                        ).join(" ")}
                      />
                    </svg>
                  );
                })()}
              </div>
            </div>
          )}

          {/* Sample data preview */}
          {loading && <div style={ds.loadingText}><Waiting label="Loading sample" /></div>}
          {sample && sample.columns && sample.rows && sample.rows.length > 0 && (
            <div style={ds.sampleSection}>
              <span style={ds.statLabel}>Sample data</span>
              <div style={ds.sampleTable}>
                <table style={ds.table}>
                  <thead>
                    <tr>{sample.columns.map((c, i) => <th key={i} style={ds.th}>{c}</th>)}</tr>
                  </thead>
                  <tbody>
                    {sample.rows.slice(0, 10).map((row, ri) => (
                      <tr key={ri}>
                        {row.map((v, ci) => <td key={ci} style={ds.td} title={v == null ? undefined : String(v)}>{v ?? ""}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Restore button */}
          {snapshot.file_path && (
            <label style={ds.keep}>
              <input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} />
              Keep it like this until I release it
            </label>
          )}
          {snapshot.file_path && (
            <button
              onClick={handleRestore}
              disabled={restoring}
              style={ds.restoreBtn}
            >
              {restoring ? "Restoring..." : "Restore to this point"}
            </button>
          )}
        </div>
      ) : (
        <div style={ds.panelBody}>
          <div style={ds.loadingText}>{/^landing\./i.test(modelName || "")
            ? "Rewind keeps what models build. A loaded table is not kept: load it again, or restore a backup."
            : "No snapshot for this model at this run."}</div>
        </div>
      )}
    </div>
  );
}

// Detail panel styles
const ds = {
  panel: { width: 320, borderLeft: "1px solid var(--havn-border)", display: "flex", flexDirection: "column", overflow: "hidden", background: "var(--havn-bg-secondary)", flexShrink: 0 },
  panelHeader: { display: "flex", justifyContent: "space-between", alignItems: "center", padding: "10px 12px", borderBottom: "1px solid var(--havn-border)" },
  panelTitle: { fontWeight: 600, fontSize: 13, fontFamily: "var(--havn-font-mono)", ...FOLDS },
  closeBtn: { background: "none", border: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: 16, padding: "2px 6px", lineHeight: 1 },
  panelBody: { flex: 1, overflow: "auto", padding: "12px", fontSize: 12 },
  statRow: { display: "flex", justifyContent: "space-between", alignItems: "baseline", padding: "5px 0", borderBottom: "1px solid var(--havn-border-light)" },
  statLabel: { color: "var(--havn-text-secondary)", fontSize: 11, fontWeight: 500 },
  statValue: { fontWeight: 600, fontSize: 12, fontFamily: "var(--havn-font-mono)" },
  histSection: { marginTop: 14 },
  sparkContainer: { marginTop: 6 },
  sampleSection: { marginTop: 14 },
  sampleTable: { marginTop: 6, overflow: "auto", maxHeight: 200, border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)" },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 10, fontFamily: "var(--havn-font-mono)" },
  th: { textAlign: "left", padding: "4px 6px", background: "var(--havn-bg-tertiary)", borderBottom: "1px solid var(--havn-border-light)", position: "sticky", top: 0, fontWeight: 600, fontSize: 10 },
  td: { padding: "3px 6px", borderBottom: "1px solid var(--havn-border-light)", maxWidth: 120, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  keep: { display: "flex", gap: 6, alignItems: "center", marginTop: 14, fontSize: 12, color: "var(--havn-text-secondary)" },
  restoreBtn: { marginTop: 8, padding: "6px 12px", background: "var(--havn-green)", color: "var(--havn-on-green)", border: "1px solid var(--havn-green-border)", borderRadius: "var(--havn-radius-lg)", cursor: "pointer", fontSize: 11, fontWeight: 500, width: "100%" },
  loadingText: { color: "var(--havn-text-dim)", padding: "8px 0", fontSize: 11 },
};
