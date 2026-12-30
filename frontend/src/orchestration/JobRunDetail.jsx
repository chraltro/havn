import { duration } from "../units";
import { clockText } from "../timeAgo";
import { many } from "../plural";
import { useState, useEffect } from "react";
import Waiting from "../Waiting";
import { api } from "../api";
import { mayBuildHere } from "../sharedBuild";
import { clickable } from "../a11y";
import { s } from "./styles";
import { MID_DOT } from "./format";
import { StatusBadge, TypeBadge } from "./badges";

export function JobRunDetail({ run: initialRun, onBack, onRerun }) {
  const [run, setRun] = useState(initialRun);
  const [rerunError, setRerunError] = useState(null);
  const [rerunning, setRerunning] = useState(false);

  // Auto-refresh while the run is still in progress
  useEffect(() => {
    if (run.status !== "running") return;
    const id = setInterval(async () => {
      try {
        const updated = await api.getJobRun(run.id);
        setRun(updated);
      } catch (_e) { /* ignore */ }
    }, 2000);
    return () => clearInterval(id);
  }, [run.id, run.status]);

  const completed = run.steps_completed || 0;
  const failed = run.steps_failed || 0;
  const total = run.steps_total || 0;
  const skipped = run.steps_skipped || 0;

  const handleRerun = async () => {
    // Disabled while the request is in flight, so a double click is one run.
    if (rerunning) return;
    setRerunning(true);
    setRerunError(null);
    try {
      if (!(await mayBuildHere())) return;
      await api.runJob(run.job_name);
      if (onRerun) onRerun();
      onBack();
    } catch (e) {
      setRerunError(e.message || "Failed to rerun job");
    } finally {
      setRerunning(false);
    }
  };

  return (
    <div style={s.content}>
      <div style={s.toolbar}>
        <button style={s.btn} onClick={onBack}>← Back</button>
        <button style={s.btnPrimary} onClick={handleRerun} disabled={rerunning}>
          {rerunning ? "Starting…" : "Rerun"}
        </button>
      </div>

      {rerunError && (
        <div role="alert" style={{ padding: "8px 12px", marginBottom: 12, border: "1px solid var(--havn-red)", borderRadius: 4, color: "var(--havn-red)", fontSize: 12, background: "color-mix(in srgb, var(--havn-red) 10%, transparent)" }}>
          {rerunError}
        </div>
      )}

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", padding: "12px 16px", border: "1px solid var(--havn-border)", borderRadius: 4, marginBottom: 12 }}>
        <div>
          <div style={{ fontSize: 16, fontWeight: 600 }}>{run.job_name}</div>
          <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginTop: 4 }}>
            {run.started_at && clockText(run.started_at)} {MID_DOT} {run.trigger || "manual"}
          </div>
          {run.code && <div style={{ fontSize: 12, color: "var(--havn-text-secondary)", marginTop: 4 }}>Ran {run.code}.</div>}
        </div>
        <div style={{ textAlign: "right" }}>
          <StatusBadge status={run.status} />
          <div style={{ fontSize: 12, color: "var(--havn-text-dim)", marginTop: 4 }}>
            {duration(run.duration_ms)}
          </div>
        </div>
      </div>

      <div style={{ padding: "8px 16px", fontSize: 13, marginBottom: 12, background: "color-mix(in srgb, var(--havn-text) 4%, transparent)", borderRadius: 4 }}>
        <strong>{completed}</strong>/<strong>{total}</strong> completed
        {failed > 0 && <span style={{ color: "var(--havn-red)", marginLeft: 8 }}>{failed} failed</span>}
        {skipped > 0 && <span style={{ color: "var(--havn-text-dim)", marginLeft: 8 }}>{skipped} skipped</span>}
      </div>

      {run.error && (
        <div style={s.errorBanner}>{run.error}</div>
      )}

      <div style={{ border: "1px solid var(--havn-border)", borderRadius: 4, overflow: "hidden" }}>
        {(run.step_details || []).length === 0 ? (
          <div style={{ padding: 16, textAlign: "center", color: "var(--havn-text-dim)" }}>
            No steps yet
          </div>
        ) : (
          (run.step_details || []).map((step, i) => <StepDetailRow key={i} step={step} />)
        )}
      </div>
    </div>
  );
}

function RowDelta({ current, previous }) {
  if (previous == null || current == null) return null;
  const delta = current - previous;
  if (delta === 0) return <span style={{ fontSize: 10, color: "var(--havn-text-dim)", marginLeft: 4 }}>{"\u00B1"}0</span>;
  const color = delta > 0 ? "var(--havn-green)" : "var(--havn-red)";
  const sign = delta > 0 ? "+" : "";
  return <span style={{ fontSize: 10, color, marginLeft: 4, fontWeight: 500 }}>{sign}{delta.toLocaleString()}</span>;
}

function StepPreview({ target }) {
  const [preview, setPreview] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    // The preview belongs to one target: a previous target's rows or error must not carry over.
    setPreview(null);
    setError(null);
    const parts = target.split(".");
    if (parts.length !== 2) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    api.getStepPreview(parts[0], parts[1], 8)
      .then((data) => { if (!cancelled) setPreview(data); })
      .catch((e) => { if (!cancelled) setError(e.message || "Preview unavailable"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [target]);

  if (loading) return <div style={{ padding: "6px 0", fontSize: 11, color: "var(--havn-text-dim)" }}><Waiting label="Loading preview" /></div>;
  if (error) return null;
  if (!preview || !preview.rows?.length) return null;

  return (
    <div style={{ marginTop: 8 }}>
      <div style={{ fontSize: 10, color: "var(--havn-text-dim)", marginBottom: 4, textTransform: "uppercase", letterSpacing: "0.3px" }}>
        Data preview ({many(preview.rows.length, "row")})
      </div>
      <div style={{ overflow: "auto", maxHeight: 200, border: "1px solid var(--havn-border)", borderRadius: 3 }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 11, fontFamily: "var(--havn-font-mono)" }}>
          <thead>
            <tr>
              {preview.columns.map((col) => (
                <th key={col} style={{ padding: "3px 8px", borderBottom: "1px solid var(--havn-border)", background: "var(--havn-bg-secondary)", color: "var(--havn-text-secondary)", textAlign: "left", fontWeight: 600, whiteSpace: "nowrap", position: "sticky", top: 0 }}>
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {preview.rows.map((row, ri) => (
              <tr key={ri}>
                {row.map((cell, ci) => (
                  <td key={ci} title={cell == null ? undefined : String(cell)} style={{ padding: "2px 8px", borderBottom: "1px solid var(--havn-border)", color: cell == null ? "var(--havn-text-dim)" : "var(--havn-text)", whiteSpace: "nowrap", maxWidth: 200, overflow: "hidden", textOverflow: "ellipsis" }}>
                    {cell == null ? "NULL" : String(cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function StepDetailRow({ step }) {
  const [expanded, setExpanded] = useState(false);
  const hasError = step.status === "error" && step.error;
  const hasOutput = !!(step.log_output);
  const isTransform = step.type === "transform";
  const canExpand = hasError || hasOutput || (isTransform && step.status === "success");
  const rows = step.rows_affected;
  const prevRows = step.previous_row_count;
  const toggle = () => setExpanded((v) => !v);
  return (
    <div style={{ borderBottom: "1px solid var(--havn-border)" }}>
      <div
        style={{ display: "flex", alignItems: "center", padding: "8px 12px", fontSize: 13, cursor: canExpand ? "pointer" : "default" }}
        onClick={() => canExpand && toggle()}
        // Only a step with an error, output or preview behind it expands, and
        // only then is the row a keyboard-operable button.
        {...(canExpand ? { ...clickable(toggle, `Step ${step.step}: ${step.target} (${step.status})`), "aria-expanded": expanded } : {})}
      >
        <span style={{ color: "var(--havn-text-dim)", width: 28, flexShrink: 0, textAlign: "right", marginRight: 8 }}>{step.step}.</span>
        <span style={{ width: 40, flexShrink: 0, marginRight: 8 }}><TypeBadge type={step.type} /></span>
        <code style={{ ...s.codeSm, flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={step.target}>{step.target}</code>
        <span style={{ width: 72, flexShrink: 0, textAlign: "center", marginLeft: 8 }}><StatusBadge status={step.status} /></span>
        <span style={{ width: 64, flexShrink: 0, textAlign: "right", fontSize: 11, color: "var(--havn-text-dim)", marginLeft: 8 }}>
          {step.duration_ms != null ? duration(step.duration_ms) : ""}
        </span>
        <span style={{ width: 100, flexShrink: 0, textAlign: "right", fontSize: 11, color: "var(--havn-text-dim)", marginLeft: 8, display: "flex", alignItems: "center", justifyContent: "flex-end" }}>
          {rows != null && (rows > 0 || (isTransform && step.status === "success")) && <span>{many(rows, "row")}</span>}
          <RowDelta current={rows} previous={prevRows} />
        </span>
        <span style={{ width: 16, flexShrink: 0, textAlign: "center", fontSize: 10, color: "var(--havn-text-dim)", marginLeft: 4 }}>
          {canExpand ? (expanded ? "\u25BE" : "\u25B8") : ""}
        </span>
      </div>
      {expanded && (
        <div style={{ padding: "8px 16px 10px 84px" }}>
          {hasError && (
            <div style={{ fontFamily: "var(--havn-font-mono)", fontSize: 11, whiteSpace: "pre-wrap", color: "var(--havn-red)", padding: "6px 8px", background: "color-mix(in srgb, var(--havn-red) 4%, transparent)", borderRadius: 3, marginBottom: hasOutput ? 6 : 0 }}>
              {step.error}
            </div>
          )}
          {hasOutput && (
            <div style={{ fontFamily: "var(--havn-font-mono)", fontSize: 11, whiteSpace: "pre-wrap", color: "var(--havn-text-secondary)", padding: "6px 8px", background: "color-mix(in srgb, var(--havn-text) 3%, transparent)", borderRadius: 3 }}>
              {step.log_output}
            </div>
          )}
          {isTransform && step.status === "success" && step.target.includes(".") && (
            <StepPreview target={step.target} />
          )}
        </div>
      )}
    </div>
  );
}
