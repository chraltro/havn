import React, { useEffect } from "react";

const SUCCESS_AUTO_DISMISS_MS = 12000;

/**
 * Post-pipeline-run summary card.
 * Shown in the output area after a stream/transform completes,
 * bridging the user from "it ran" to "here's what to do next."
 */
export default function RunSummary({ summary, onNavigate, onDismiss }) {
  const isSuccess = summary?.status === "success";

  // Auto-dismiss the success card after a bit so it doesn't linger across
  // unrelated sections. Failures stay until manually dismissed so the user
  // always sees what broke. The timer resets whenever a new summary arrives.
  useEffect(() => {
    if (!summary || !isSuccess || !onDismiss) return;
    const t = setTimeout(onDismiss, SUCCESS_AUTO_DISMISS_MS);
    return () => clearTimeout(t);
  }, [summary, isSuccess, onDismiss]);

  if (!summary) return null;

  const { models, totalRows, duration, errors } = summary;
  const builtCount = models ? models.filter((m) => m.result === "built").length : 0;
  const skippedCount = models ? models.filter((m) => m.result === "skipped").length : 0;
  // Ephemeral models are inlined into their consumers, never built, so they
  // belong in neither the built count nor the skipped one.
  const inlinedCount = models ? models.filter((m) => m.result === "inlined").length : 0;
  const errorCount = errors || (models ? models.filter((m) => m.result === "error").length : 0);

  return (
    <div className="havn-run-summary" style={{
      ...st.container,
      borderColor: isSuccess ? "var(--havn-green)" : "var(--havn-red)",
    }}>
      <div style={st.header}>
        <span style={{
          ...st.statusBadge,
          background: isSuccess ? "var(--havn-green)" : "var(--havn-red)",
          color: isSuccess ? "var(--havn-on-green)" : "var(--havn-on-red)",
        }}>
          {isSuccess ? "Pipeline Complete" : "Pipeline Failed"}
        </span>
        <button onClick={onDismiss} style={st.dismiss}>Dismiss</button>
      </div>

      <div className="havn-wrap" style={st.stats}>
        {builtCount > 0 && (
          <div style={st.stat}>
            <span style={st.statValue}>{builtCount}</span>
            <span style={st.statLabel}>model{builtCount !== 1 ? "s" : ""} built</span>
          </div>
        )}
        {skippedCount > 0 && (
          <div style={st.stat}>
            <span style={{ ...st.statValue, color: "var(--havn-text-secondary)" }}>{skippedCount}</span>
            <span style={st.statLabel}>skipped</span>
          </div>
        )}
        {inlinedCount > 0 && (
          <div style={st.stat}>
            <span style={{ ...st.statValue, color: "var(--havn-text-secondary)" }}>{inlinedCount}</span>
            <span style={st.statLabel}>inlined</span>
          </div>
        )}
        {errorCount > 0 && (
          <div style={st.stat}>
            <span style={{ ...st.statValue, color: "var(--havn-red)" }}>{errorCount}</span>
            <span style={st.statLabel}>error{errorCount !== 1 ? "s" : ""}</span>
          </div>
        )}
        {totalRows > 0 && (
          <div style={st.stat}>
            <span style={st.statValue}>{totalRows.toLocaleString()}</span>
            <span style={st.statLabel}>rows</span>
          </div>
        )}
        {duration > 0 && (
          <div style={st.stat}>
            <span style={st.statValue}>{duration < 1000 ? `${duration}ms` : `${(duration / 1000).toFixed(1)}s`}</span>
            <span style={st.statLabel}>duration</span>
          </div>
        )}
      </div>

      {/* Built models list (top 5) */}
      {models && models.filter((m) => m.result === "built").length > 0 && (
        <div className="havn-wide-only" style={st.modelList}>
          {models.filter((m) => m.result === "built").slice(0, 5).map((m) => (
            <span key={m.name} style={st.modelChip}>{m.name}</span>
          ))}
          {models.filter((m) => m.result === "built").length > 5 && (
            <span style={st.moreChip}>+{models.filter((m) => m.result === "built").length - 5} more</span>
          )}
        </div>
      )}

      <div style={st.actions}>
        <button onClick={() => onNavigate("Tables")} style={st.actionBtn}>
          View tables
        </button>
        <button onClick={() => onNavigate("Query")} style={st.actionBtn}>
          Query data
        </button>
        <button onClick={() => onNavigate("DAG")} style={st.actionBtn}>
          See DAG
        </button>
        <button onClick={() => onNavigate("Runs")} style={st.actionBtn}>
          Runs
        </button>
      </div>
    </div>
  );
}

const st = {
  container: {
    margin: "8px 12px",
    padding: "12px 16px",
    background: "var(--havn-bg-secondary)",
    border: "1px solid",
    borderRadius: "var(--havn-radius-lg)",
  },
  header: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    marginBottom: "10px",
  },
  statusBadge: {
    padding: "3px 10px",
    borderRadius: "var(--havn-radius)",
    fontSize: "12px",
    fontWeight: 600,
  },
  dismiss: {
    background: "none",
    border: "none",
    color: "var(--havn-text-dim)",
    cursor: "pointer",
    fontSize: "11px",
  },
  stats: {
    display: "flex",
    gap: "20px",
    marginBottom: "10px",
  },
  stat: {
    display: "flex",
    alignItems: "baseline",
    gap: "4px",
  },
  statValue: {
    fontSize: "16px",
    fontWeight: 700,
    color: "var(--havn-text)",
    fontFamily: "var(--havn-font-mono)",
  },
  statLabel: {
    fontSize: "11px",
    color: "var(--havn-text-secondary)",
  },
  modelList: {
    display: "flex",
    flexWrap: "wrap",
    gap: "4px",
    marginBottom: "10px",
  },
  modelChip: {
    fontSize: "11px",
    fontFamily: "var(--havn-font-mono)",
    padding: "2px 8px",
    background: "var(--havn-bg-tertiary)",
    borderRadius: "var(--havn-radius)",
    color: "var(--havn-text)",
  },
  moreChip: {
    fontSize: "11px",
    padding: "2px 8px",
    color: "var(--havn-text-dim)",
  },
  actions: {
    display: "flex",
    gap: "6px",
  },
  actionBtn: {
    padding: "4px 12px",
    background: "var(--havn-btn-bg)",
    border: "1px solid var(--havn-btn-border)",
    borderRadius: "var(--havn-radius-lg)",
    color: "var(--havn-accent)",
    cursor: "pointer",
    fontSize: "12px",
    fontWeight: 500,
  },
};
