import React, { useEffect, useRef } from "react";
import { checksInWords } from "./PipelineContext";

const SUCCESS_AUTO_DISMISS_MS = 12000;

/**
 * Post-pipeline-run summary card.
 * Shown in the output area after a stream/transform completes,
 * bridging the user from "it ran" to "here's what to do next."
 */
const SHOWN_FAILURES = 3;
// Said about a model only because something above it failed: the cause is the one to show.
const FOLLOWS_ANOTHER = /upstream .* failed|upstream blocked/i;

/** One entry per thing that failed, with the first reason given for it and a line when one was named. */
export function failedThings(failures) {
  const byName = new Map();
  for (const f of failures || []) {
    const seen = byName.get(f.name);
    if (!seen) byName.set(f.name, { ...f });
    else if (seen.line == null && f.line != null) seen.line = f.line;
  }
  const all = [...byName.values()];
  const causes = all.filter((f) => !FOLLOWS_ANOTHER.test(f.error));
  return causes.length ? causes : all;
}

/** Whether a run says something about `model`: it was built in it, or it is what failed. True for a run without models. */
export function concerns(summary, model) {
  if (!model) return true;
  // Started from this page: a failure above it is the answer to what was pressed.
  if (summary?.asked && summary.asked.replace(/^[@\d]*\+?|\+?\d*$/g, "") === model) return true;
  const failed = failedThings(summary?.failures).map((f) => f.name).filter(Boolean);
  if (summary?.status !== "success" && failed.length) return failed.includes(model);
  return !summary?.models?.length || summary.models.some((m) => m.name === model);
}

/** An error with DuckDB's excerpt under it, where the ^ stands under the word it points at. */
function ErrorText({ text }) {
  const at = text.search(/^LINE \d+: /m);
  if (at < 0) return <span style={st.failureText}>{text}</span>;
  return (
    <>
      <span style={st.failureText}>{text.slice(0, at).trim()}</span>
      <pre style={st.excerpt}>{text.slice(at).trimEnd()}</pre>
    </>
  );
}

export default function RunSummary({ summary, onNavigate, onDismiss, onOpenFailure }) {
  const isSuccess = summary?.status === "success";

  // Auto-dismiss the success card after a bit so it doesn't linger across
  // unrelated sections. Failures stay until manually dismissed so the user
  // always sees what broke. The timer resets whenever a new summary arrives.
  // The caller's onDismiss is a new function on every render, so it is read
  // through a ref: as a dependency it restarted the timer each time the app
  // re-rendered, and the card stayed for as long as the user kept working.
  const dismiss = useRef(onDismiss);
  dismiss.current = onDismiss;
  useEffect(() => {
    if (!summary || !isSuccess) return;
    const t = setTimeout(() => dismiss.current?.(), SUCCESS_AUTO_DISMISS_MS);
    return () => clearTimeout(t);
  }, [summary, isSuccess]);

  if (!summary) return null;

  const { models, totalRows, duration, errors } = summary;
  const builtCount = models ? models.filter((m) => m.result === "built").length : 0;
  const skippedCount = models ? models.filter((m) => m.result === "skipped").length : 0;
  // Ephemeral models are inlined into their consumers, never built, so they
  // belong in neither the built count nor the skipped one.
  const inlinedCount = models ? models.filter((m) => m.result === "inlined").length : 0;
  const errorCount = errors || (models ? models.filter((m) => m.result === "error").length : 0);
  const failed = isSuccess ? [] : failedThings(summary.failures);

  return (
    <div className="havn-run-summary" style={{
      ...st.container,
      borderColor: isSuccess ? "var(--havn-green)" : "var(--havn-red)",
    }}>
      <div className="havn-run-summary-head" style={st.header}>
        <span style={{
          ...st.statusBadge,
          background: isSuccess ? "var(--havn-green)" : "var(--havn-red)",
          color: isSuccess ? "var(--havn-on-green)" : "var(--havn-on-red)",
        }}>
          {isSuccess ? "Pipeline Complete" : "Pipeline Failed"}
        </span>
        <button className="havn-run-summary-dismiss" onClick={onDismiss} style={st.dismiss}>Dismiss</button>
      </div>

      <div className="havn-wrap havn-run-summary-stats" style={st.stats}>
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
        {summary.checks ? (
          <div style={st.stat}>
            <button type="button" onClick={() => onNavigate("Quality")} title="Open Quality"
                    style={{ ...st.checks, color: summary.checks.failed ? "var(--havn-red)" : "var(--havn-green)" }}>
              {checksInWords(summary.checks)}
            </button>
          </div>
        ) : builtCount > 0 && summary.type !== "script" && (
          <div style={st.stat}><span style={st.statLabel}>no checks on {builtCount === 1 ? "it" : "them"}</span></div>
        )}
        {duration > 0 && (
          <div style={st.stat}>
            <span style={st.statValue}>{duration < 1000 ? `${duration}ms` : `${(duration / 1000).toFixed(1)}s`}</span>
            <span style={st.statLabel}>duration</span>
          </div>
        )}
      </div>

      {failed.length > 0 && (
        <ul className="havn-run-summary-failures" style={st.failures}>
          {failed.slice(0, SHOWN_FAILURES).map((f) => {
            const where = f.name ? `${f.name}${f.line != null ? `:${f.line}` : ""}` : "";
            return (
              <li key={`${f.name}|${f.error}`} style={st.failure}>
                {where && (onOpenFailure
                  ? <button type="button" style={st.failureName} onClick={() => onOpenFailure(f)} title={`Open ${f.name}`}>{where}</button>
                  : <span style={{ ...st.failureName, cursor: "default" }}>{where}</span>)}
                <ErrorText text={f.error} />
              </li>
            );
          })}
          {failed.length > SHOWN_FAILURES && (
            <li style={st.failureMore}>and {failed.length - SHOWN_FAILURES} more in the output below</li>
          )}
        </ul>
      )}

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

      <div className="havn-run-summary-actions" style={st.actions}>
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
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    fontSize: "12px",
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
  failures: {
    listStyle: "none",
    margin: "0 0 10px",
    padding: 0,
    display: "grid",
    gap: "6px",
  },
  failure: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "baseline",
    gap: "2px 10px",
    minWidth: 0,
  },
  failureName: {
    background: "none",
    border: "none",
    padding: 0,
    color: "var(--havn-accent)",
    cursor: "pointer",
    fontFamily: "var(--havn-font-mono)",
    fontSize: "12px",
    fontWeight: 600,
    textAlign: "left",
    overflowWrap: "anywhere",
  },
  failureText: {
    color: "var(--havn-text)",
    fontSize: "12px",
    lineHeight: 1.45,
    overflowWrap: "anywhere",
    minWidth: 0,
  },
  excerpt: {
    margin: 0,
    flexBasis: "100%",
    overflowX: "auto",
    color: "var(--havn-text-secondary)",
    fontFamily: "var(--havn-font-mono)",
    fontSize: "12px",
    lineHeight: 1.4,
  },
  checks: {
    background: "none",
    border: "none",
    padding: 0,
    cursor: "pointer",
    fontFamily: "inherit",
    fontSize: "12px",
    fontWeight: 600,
  },
  failureMore: {
    color: "var(--havn-text-secondary)",
    fontSize: "11px",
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
