import React, { useState, useEffect, useCallback, useRef } from "react";
import Waiting from "../Waiting";
import { api } from "../api";
import { usePipeline } from "../PipelineContext";
import { clickable } from "../a11y";
import { JobRunDetail } from "./JobRunDetail";
import { s } from "./styles";
import { StatusBadge } from "./badges";
import { formatDuration } from "./format";
import { timeAgoSeconds } from "../timeAgo";
import WideTable from "../WideTable";

/* ------------------------------------------------------------------ */
/* Job Results Tab                                                     */
/* ------------------------------------------------------------------ */

export function JobResultsTab({ showConfirm }) {
  const [runs, setRuns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [selectedRun, setSelectedRun] = useState(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const [error, setError] = useState(null);
  const { running: pipelineRunning } = usePipeline();

  const loadRuns = useCallback(async () => {
    try {
      const data = await api.listJobRuns(100);
      setRuns(Array.isArray(data) ? data : []);
    } catch (e) {
      setError(e.message || "Failed to load runs");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadRuns(); }, [loadRuns]);

  // Poll while any job is running (fast) or pipeline is active (medium).
  // Also do a background poll every 10s so new runs always appear.
  useEffect(() => {
    const hasRunning = runs.some((r) => r.status === "running");
    const interval = hasRunning ? 2000 : pipelineRunning ? 3000 : 10000;
    const id = setInterval(loadRuns, interval);
    return () => clearInterval(id);
  }, [runs, loadRuns, pipelineRunning]);

  // Refresh immediately when pipeline stops (a run just finished)
  const prevPipelineRunning = useRef(pipelineRunning);
  useEffect(() => {
    if (prevPipelineRunning.current && !pipelineRunning) {
      loadRuns();
    }
    prevPipelineRunning.current = pipelineRunning;
  }, [pipelineRunning, loadRuns]);

  const openRun = async (run) => {
    try {
      const detail = await api.getJobRun(run.id);
      setSelectedRun(detail);
    } catch (e) {
      setError(e.message || "Failed to load run detail");
    }
  };

  const handleCancel = async (run) => {
    const msg = `Stop the running "${run.job_name}" job? Steps that have not finished yet will not run.`;
    if (showConfirm && !(await showConfirm("Cancel Job Run", msg, "Stop run", true))) return;
    if (!showConfirm && !confirm(msg)) return;
    try {
      await api.cancelJobRun(run.id);
      await loadRuns();
    } catch (e) {
      setError(e.message || "Failed to cancel run");
    }
  };

  const filteredRuns = statusFilter === "all" ? runs : runs.filter((r) => r.status === statusFilter);

  if (selectedRun) {
    return <JobRunDetail run={selectedRun} onBack={() => setSelectedRun(null)} onRerun={loadRuns} />;
  }

  return (
    <div style={s.content}>
      <div style={s.toolbar}>
        <select
          style={s.filterSelect}
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="all">All statuses</option>
          <option value="success">Success</option>
          <option value="failure">Failure</option>
          <option value="running">Running</option>
          <option value="cancelled">Cancelled</option>
          <option value="timeout">Timeout</option>
        </select>
        <button style={s.btn} onClick={loadRuns} disabled={loading}>
          Refresh
        </button>
        <span style={s.count}>{filteredRuns.length} of {runs.length}</span>
      </div>

      {error && (
        <div style={s.errorBanner}>
          <span>{error}</span>
          <button style={s.errorClose} onClick={() => setError(null)} aria-label="Dismiss error">×</button>
        </div>
      )}

      {loading && runs.length === 0 ? (
        <div style={s.emptyState}><div style={s.emptyTitle}><Waiting label="Loading job runs" /></div></div>
      ) : filteredRuns.length === 0 ? (
        <div style={s.emptyState}>
          <div style={s.emptyTitle}>No job runs yet</div>
          <div style={s.emptyText}>Run a job from the Plan Jobs tab to see results here.</div>
        </div>
      ) : (
        <WideTable style={{ ...s.table, tableLayout: "fixed" }}>
          <colgroup>
            <col style={{ width: "auto" }} />
            <col style={{ width: 90 }} />
            <col style={{ width: 140 }} />
            <col style={{ width: 80 }} />
            <col style={{ width: 72 }} />
            <col style={{ width: 90 }} />
            <col style={{ width: 72 }} />
          </colgroup>
          <thead>
            <tr>
              <th style={s.th}>Job</th>
              <th style={s.th}>Status</th>
              <th style={s.th}>Steps</th>
              <th style={s.th}>Duration</th>
              <th style={s.th}>Trigger</th>
              <th style={s.th}>Started</th>
              <th style={{ ...s.th, textAlign: "right" }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {filteredRuns.map((run) => (
              <tr
                key={run.id}
                style={{ cursor: "pointer" }}
                onClick={() => openRun(run)}
                {...clickable(() => openRun(run), `Open run of ${run.job_name} (${run.status})`)}
              >
                <td style={{ ...s.td, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={run.job_name}><strong>{run.job_name}</strong></td>
                <td style={s.td}><StatusBadge status={run.status} /></td>
                <td style={s.td}>
                  {run.steps_completed}/{run.steps_total}
                  {run.steps_failed > 0 && (
                    <span style={{ color: "var(--havn-red)", marginLeft: 6, fontSize: 11 }}>
                      ({run.steps_failed} failed)
                    </span>
                  )}
                  {run.held > 0 && (
                    <span style={{ color: "var(--havn-yellow)", fontWeight: 600, marginLeft: 6, fontSize: 11 }} title="Somebody holds the table, so it was not built. Open the run to see who.">
                      {run.held} held
                    </span>
                  )}
                  {run.steps_skipped > (run.held || 0) && (
                    <span style={{ color: "var(--havn-text-dim)", marginLeft: 6, fontSize: 11 }}>
                      ({run.steps_skipped - (run.held || 0)} skipped)
                    </span>
                  )}
                </td>
                <td style={s.td}>{formatDuration(run.duration_ms)}</td>
                <td style={s.td}>{run.trigger || "-"}</td>
                <td style={s.td}>
                  <div style={{ fontSize: 11 }}>{timeAgoSeconds(run.started_at)}</div>
                </td>
                <td style={{ ...s.td, textAlign: "right" }}>
                  {run.status === "running" && (
                    <button
                      style={s.btnDanger}
                      onClick={(e) => { e.stopPropagation(); handleCancel(run); }}
                    >
                      Cancel
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </WideTable>
      )}
    </div>
  );
}
