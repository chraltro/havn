import { many } from "./plural";
import React, { useState, useEffect, useRef, useCallback } from "react";
import Waiting from "./Waiting";
import { api } from "./api";
import { clickable } from "./a11y";
import WideTable from "./WideTable";
import { clockText } from "./timeAgo";
import RunningNow from "./RunningNow";
import PlannedNotRun from "./PlannedNotRun";
import { plannedText, runName, startedText } from "./runOrigin";
import Name, { FOLDS } from "./Name";

const PAGE_SIZE = 50;

function timeAgo(dateStr) {
  if (!dateStr) return "";
  const now = Date.now();
  const then = new Date(dateStr).getTime();
  const diffMs = now - then;
  if (diffMs < 0) return "just now";
  const seconds = Math.floor(diffMs / 1000);
  if (seconds < 10) return "just now";
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

function formatDuration(ms) {
  if (ms == null) return "";
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

function formatRows(n) {
  if (n == null || n === 0) return "";
  return n.toLocaleString();
}

function statusStyle(status) {
  if (status === "success") {
    return { background: "color-mix(in srgb, var(--havn-green) 12%, transparent)", color: "var(--havn-green)" };
  }
  if (status === "error" || status === "failed") {
    return { background: "color-mix(in srgb, var(--havn-red) 12%, transparent)", color: "var(--havn-red)" };
  }
  if (status === "running") {
    return { background: "color-mix(in srgb, var(--havn-accent) 12%, transparent)", color: "var(--havn-accent)" };
  }
  // skipped, cancelled, or unknown
  return { background: "color-mix(in srgb, var(--havn-text-dim) 12%, transparent)", color: "var(--havn-text-secondary)" };
}

function statusIcon(status) {
  if (status === "success") return "\u2713";
  if (status === "error" || status === "failed") return "\u2717";
  if (status === "running") return "\u25CB";
  return "\u2013";
}

/** Its job or stream, else what it touched ("gold.orders + 2 more"). */
function runTitle(run) {
  return run.name || run.target || runName(run);
}

export default function HistoryPanel({ onOpenFile, onNavigate }) {
  // Grouped runs view
  const [runs, setRuns] = useState([]);
  const [expandedRun, setExpandedRun] = useState(null);
  const [runDetail, setRunDetail] = useState(null);
  const [runDetailError, setRunDetailError] = useState(null);
  const [comparison, setComparison] = useState(null);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState("all");
  const [viewMode, setViewMode] = useState("all"); // "grouped" | "all"
  // The first load picks a view; after that the view is the user's, so a refresh
  // after a pipeline run does not switch it back.
  const viewModeSettledRef = useRef(false);

  // Flat history fallback
  const [flatHistory, setFlatHistory] = useState([]);
  const [flatLoading, setFlatLoading] = useState(false);
  const [visibleCount, setVisibleCount] = useState(PAGE_SIZE);

  const [error, setError] = useState(null);
  const [targetFilter, setTargetFilter] = useState("");

  // Sorting
  const [sortKey, setSortKey] = useState("started_at");
  const [sortDir, setSortDir] = useState("desc"); // "asc" | "desc"

  function toggleSort(key) {
    if (sortKey === key) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(key === "started_at" ? "desc" : "asc");
    }
  }

  function sortItems(items, key, dir) {
    return [...items].sort((a, b) => {
      let va = a[key], vb = b[key];
      if (va == null) va = key === "started_at" ? "" : -Infinity;
      if (vb == null) vb = key === "started_at" ? "" : -Infinity;
      if (typeof va === "string") {
        const cmp = va.localeCompare(vb);
        return dir === "asc" ? cmp : -cmp;
      }
      return dir === "asc" ? va - vb : vb - va;
    });
  }

  useEffect(() => {
    loadRuns();
    loadFlatHistory();
  }, []);

  // Auto-refresh when pipeline completes
  useEffect(() => {
    const handler = () => { loadRuns(); loadFlatHistory(); };
    window.addEventListener("havn-data-changed", handler);
    return () => window.removeEventListener("havn-data-changed", handler);
  }, []);

  const runEnded = useCallback(() => { loadRuns(true); }, []);

  async function loadRuns(quiet = false) {
    if (!quiet) setLoading(true);
    setError(null);
    try {
      const data = await api.getPipelineRuns(100);
      setRuns(data);
      // If grouped runs exist, switch to grouped view
      if (data && data.length > 0 && !viewModeSettledRef.current) {
        setViewMode("grouped");
      }
    } catch (e) {
      // Endpoint might not exist yet — fall back to flat view
      if (!viewModeSettledRef.current) setViewMode("all");
      await loadFlatHistory();
    } finally {
      viewModeSettledRef.current = true;
      setLoading(false);
    }
  }

  async function loadFlatHistory() {
    setFlatLoading(true);
    setError(null);
    try {
      const data = await api.getHistory(500);
      setFlatHistory(data);
    } catch (e) {
      setError(e.message || "Failed to load history");
    } finally {
      setFlatLoading(false);
    }
  }

  // Tracks which run's detail fetch is current, so a slow response for a
  // run the user already collapsed (or replaced) can't overwrite the state.
  const expandRequestRef = useRef(null);

  async function toggleExpand(pipelineRunId) {
    if (expandedRun === pipelineRunId) {
      expandRequestRef.current = null;
      setExpandedRun(null);
      setRunDetail(null);
      setRunDetailError(null);
      setComparison(null);
      return;
    }
    expandRequestRef.current = pipelineRunId;
    setExpandedRun(pipelineRunId);
    setRunDetail(null);
    setRunDetailError(null);
    setComparison(null);
    try {
      const [detail, comp] = await Promise.all([
        api.getPipelineRunDetail(pipelineRunId),
        api.getRunComparison(pipelineRunId).catch(() => null),
      ]);
      if (expandRequestRef.current !== pipelineRunId) return;
      setRunDetail(detail);
      setComparison(comp);
    } catch (e) {
      // Shown in place of "Loading..." in the expanded row, which would
      // otherwise spin forever.
      if (expandRequestRef.current !== pipelineRunId) return;
      setRunDetailError(e.message || "Failed to load run detail");
    }
  }

  function handleRefresh() {
    if (viewMode === "grouped") {
      loadRuns();
    } else {
      loadFlatHistory();
    }
  }

  function switchView(mode) {
    viewModeSettledRef.current = true;
    setViewMode(mode);
    if (mode === "all" && flatHistory.length === 0) {
      loadFlatHistory();
    }
  }

  // Filter runs
  const filteredRuns = runs.filter((run) => {
    if (statusFilter === "success" && run.status !== "success") return false;
    if (statusFilter === "failed" && run.status !== "error" && run.status !== "failed") return false;
    if (statusFilter === "cancelled" && run.status !== "cancelled") return false;
    if (targetFilter) {
      // A run's label names only its job or first model; search every model it built, and who started it.
      const needle = targetFilter.toLowerCase();
      const names = [run.name, startedText(run), ...(run.targets && run.targets.length ? run.targets : [run.target])];
      if (!names.some((n) => (n || "").toLowerCase().includes(needle))) return false;
    }
    return true;
  });

  // Filter flat history
  const filteredFlat = flatHistory.filter((row) => {
    if (statusFilter === "success" && row.status !== "success") return false;
    if (statusFilter === "failed" && row.status !== "error" && row.status !== "failed") return false;
    if (statusFilter === "cancelled" && row.status !== "cancelled") return false;
    if (targetFilter && !(row.target || "").toLowerCase().includes(targetFilter.toLowerCase())) return false;
    return true;
  });
  const visibleFlat = filteredFlat.slice(0, visibleCount);
  const hasMoreFlat = visibleCount < filteredFlat.length;

  const isLoading = loading || flatLoading;

  // Build comparison lookup by target
  const compLookup = {};
  if (comparison && comparison.models) {
    for (const m of comparison.models) {
      compLookup[m.target] = m;
    }
  }

  function openModelFile(target) {
    if (!onOpenFile || !target) return;
    let t = target;
    if (t.includes(":")) t = t.split(":").pop();
    if (/^(bronze|silver|gold)\.\w+$/.test(t)) {
      const [schema, model] = t.split(".");
      onOpenFile(`transform/${schema}/${model}.sql`, 1, 1);
    } else {
      onOpenFile(t, 1, 1);
    }
  }

  return (
    <div style={styles.container}>
      {/* Header */}
      <div style={styles.header}>
        <div className="havn-run-filters" style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          <div style={styles.viewToggle}>
            <button
              aria-pressed={viewMode === "grouped"}
              onClick={() => switchView("grouped")}
              style={viewMode === "grouped" ? styles.viewBtnActive : styles.viewBtn}
            >
              Grouped
            </button>
            <button
              aria-pressed={viewMode === "all"}
              onClick={() => switchView("all")}
              style={viewMode === "all" ? styles.viewBtnActive : styles.viewBtn}
            >
              All entries
            </button>
          </div>
          <select
            style={styles.filterSelect}
            value={statusFilter}
            aria-label="Filter by status"
            onChange={(e) => { setStatusFilter(e.target.value); setVisibleCount(PAGE_SIZE); }}
          >
            <option value="all">All Statuses</option>
            <option value="success">Success</option>
            <option value="failed">Failed</option>
            <option value="cancelled">Cancelled</option>
          </select>
          <input
            style={styles.filterInput}
            placeholder="Search job, target, person..."
            aria-label="Search job, target or person"
            value={targetFilter}
            onChange={(e) => { setTargetFilter(e.target.value); setVisibleCount(PAGE_SIZE); }}
          />
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          <span style={{ fontSize: "11px", color: "var(--havn-text-dim)" }}>
            {isLoading ? "" : viewMode === "grouped"
              ? `${filteredRuns.length} run${filteredRuns.length !== 1 ? "s" : ""}`
              : `${filteredFlat.length} entr${filteredFlat.length !== 1 ? "ies" : "y"}`}
          </span>
          <button onClick={handleRefresh} style={styles.refreshBtn}>
            Refresh
          </button>
        </div>
      </div>

      <RunningNow empty={<div style={styles.idle}>Nothing is running now.</div>} onEnded={runEnded} />
      <PlannedNotRun />

      {/* Loading */}
      {isLoading && <div style={styles.loadingMsg}><Waiting label="Loading runs" /></div>}

      {/* Error */}
      {!isLoading && error && <div style={styles.errorMsg}>{error}</div>}

      {/* Empty */}
      {!isLoading && !error && viewMode === "grouped" && filteredRuns.length === 0 && (
        <div style={styles.emptyState}>
          {runs.length === 0 ? (
            <>
              <div style={styles.emptyTitle}>No pipeline runs yet</div>
              <div style={styles.emptyHint}>
                Run <code style={styles.code}>havn transform</code> or <code style={styles.code}>havn jobs run</code> to build models and see run history here.
              </div>
            </>
          ) : (
            <>
              <div style={styles.emptyTitle}>No matching runs</div>
              <div style={styles.emptyHint}>Try adjusting your filters.</div>
            </>
          )}
        </div>
      )}

      {/* Grouped runs view */}
      {!isLoading && viewMode === "grouped" && filteredRuns.length > 0 && (
        <div style={styles.listWrap}>
          {/* Sort header */}
          <div className="havn-run-sort" style={styles.sortHeader}>
            {[
              { key: "run_type", label: "Type", flex: "0 0 80px" },
              { key: "called", label: "Job or target", flex: "1 1 auto" },
              { key: "started", label: "Started by", flex: "0 1 150px" },
              { key: "model_count", label: "Steps", flex: "0 0 60px" },
              { key: "total_duration_ms", label: "Duration", flex: "0 0 70px" },
              { key: "status", label: "Status", flex: "0 0 80px" },
              { key: "started_at", label: "Started", flex: "0 0 190px" },
            ].map((col) => (
              <React.Fragment key={col.key}>
                {/* Rows carry a 44px error-count cell before Time. Without
                    the same spacer here every label after Target sat 54px
                    (cell + gap) to the right of its column. */}
                {col.key === "started_at" && <span style={styles.errorCount} aria-hidden="true" />}
                <button
                  type="button"
                  style={{ ...styles.sortBtn, ...styles.sortCol, flex: col.flex }}
                  onClick={() => toggleSort(col.key)}
                  aria-label={`Sort by ${col.label}${sortKey === col.key ? (sortDir === "asc" ? ", ascending" : ", descending") : ""}`}
                >
                  {col.label}
                  {sortKey === col.key && (
                    <span style={{ marginLeft: "3px", opacity: 0.7 }} aria-hidden="true">{sortDir === "asc" ? "\u25B4" : "\u25BE"}</span>
                  )}
                </button>
              </React.Fragment>
            ))}
          </div>
          {sortItems(filteredRuns.map((r) => ({ ...r, called: runTitle(r), started: startedText(r) })), sortKey, sortDir).map((run) => {
            const isExpanded = expandedRun === run.pipeline_run_id;
            const hasErrors = run.error_count > 0;

            return (
              <div key={run.pipeline_run_id}>
                {/* Pipeline run row */}
                <div
                  className="havn-run-row" style={styles.runRow}
                  onClick={() => toggleExpand(run.pipeline_run_id)}
                  {...clickable(() => toggleExpand(run.pipeline_run_id))}
                  aria-expanded={isExpanded}
                  onMouseEnter={(e) => { e.currentTarget.style.background = "color-mix(in srgb, var(--havn-accent) 6%, transparent)"; }}
                  onMouseLeave={(e) => { e.currentTarget.style.background = ""; }}
                >
                  <span style={styles.expandArrow} aria-hidden="true">{isExpanded ? "\u25BC" : "\u25B6"}</span>
                  <span style={styles.runTypeBadge}>{run.run_type}</span>
                  <span style={styles.runTarget} title={run.name && run.target ? `${run.name}: ${run.target}` : run.called || undefined}><Name>{run.called}</Name></span>
                  <span style={styles.runStarted} title={run.started || undefined}>{run.started}</span>
                  <span style={styles.runModels}>{run.model_count} step{run.model_count !== 1 ? "s" : ""}</span>
                  <span style={styles.runDuration}>{formatDuration(run.total_duration_ms)}</span>
                  <span style={{
                    ...styles.statusBadge,
                    ...statusStyle(run.status),
                  }}>
                    {statusIcon(run.status)} {run.status}
                  </span>
                  {/* Always rendered, so the columns line up whether or not
                      a run has errors. */}
                  <span style={styles.errorCount}>{hasErrors ? `${run.error_count} err` : ""}</span>
                  <span style={styles.startedAt} title={timeAgo(run.started_at)}>
                    {clockText(run.started_at, true)}
                    {run.planned_for && <span style={styles.planned}>{plannedText(run)}</span>}
                  </span>
                </div>

                {/* Expanded detail */}
                {isExpanded && (
                  <div style={styles.detailContainer}>
                    {run.code && <div style={styles.ranCode}>Ran {run.code}.</div>}
                    {hasErrors && onNavigate && run.started_at && (
                      <div style={styles.wayBack}>
                        <button type="button" style={styles.wayBackBtn} onClick={() => onNavigate(`DAG:Rewind:${new Date(run.started_at).getTime()}`)}>
                          Go back to before this run
                        </button>
                        <span>Shows the tables as they were, and you choose what to put back.</span>
                      </div>
                    )}
                    {!runDetail && !runDetailError && (
                      <div style={{ padding: "8px 16px 8px 40px", color: "var(--havn-text-dim)", fontSize: "11px" }}><Waiting label="Loading the run" /></div>
                    )}
                    {runDetailError && (
                      <div role="alert" style={{ padding: "8px 16px 8px 40px", color: "var(--havn-red)", fontSize: "11px" }}>
                        Failed to load run detail: {runDetailError}
                      </div>
                    )}
                    {runDetail && runDetail.length === 0 && (
                      <div style={{ padding: "8px 16px 8px 40px", color: "var(--havn-text-dim)", fontSize: "11px" }}>No model details available.</div>
                    )}
                    {runDetail && runDetail.length > 0 && runDetail.map((row, idx) => {
                      const isLast = idx === runDetail.length - 1;
                      const comp = compLookup[row.target];
                      const rowSuccess = row.status === "success";
                      const rowFailed = row.status === "error" || row.status === "failed";

                      // Delta calculations
                      let rowDelta = null;
                      let durDelta = null;
                      let isNew = comp?.is_new || false;

                      if (comp && !isNew && rowSuccess) {
                        if (row.rows_affected != null && comp.prev_rows_affected != null) {
                          rowDelta = row.rows_affected - comp.prev_rows_affected;
                        }
                        if (row.duration_ms != null && comp.prev_duration_ms != null) {
                          durDelta = row.duration_ms - comp.prev_duration_ms;
                        }
                      }

                      return (
                        <div key={row.run_id || idx} className="havn-run-detail" style={styles.detailRow}>
                          <span style={styles.treeLine}>{isLast ? "\u2514" : "\u251C"}</span>
                          <span
                            style={styles.detailTarget}
                            onClick={(e) => { e.stopPropagation(); openModelFile(row.target); }}
                            {...clickable(() => openModelFile(row.target), `Open ${row.target}`)}
                            onMouseEnter={(e) => { e.currentTarget.style.color = "var(--havn-accent)"; e.currentTarget.style.textDecoration = "underline"; }}
                            onMouseLeave={(e) => { e.currentTarget.style.color = ""; e.currentTarget.style.textDecoration = ""; }}
                            title={`Open ${row.target}`}
                          >
                            <Name>{row.target}</Name>
                          </span>
                          <span style={{
                            ...styles.detailStatus,
                            color: rowFailed ? "var(--havn-red)" : rowSuccess ? "var(--havn-green)" : "var(--havn-text-secondary)",
                          }}>
                            {rowFailed ? "\u2717" : rowSuccess ? "\u2713" : "\u2013"}
                          </span>
                          <span style={styles.detailDuration}>
                            {formatDuration(row.duration_ms)}
                          </span>
                          <span style={styles.detailRows}>
                            {rowSuccess && row.rows_affected != null ? many(row.rows_affected, "row") : ""}
                          </span>

                          {/* Deltas */}
                          {isNew && (
                            <span style={{ ...styles.delta, color: "var(--havn-accent)" }}>(new)</span>
                          )}
                          {!isNew && rowDelta !== null && rowDelta !== 0 && (
                            <span style={{
                              ...styles.delta,
                              color: rowDelta > 0 ? "var(--havn-green)" : "var(--havn-red)",
                            }}>
                              ({rowDelta > 0 ? "+" : ""}{rowDelta.toLocaleString()})
                            </span>
                          )}
                          {!isNew && durDelta !== null && Math.abs(durDelta) >= 100 && (
                            <span style={{
                              ...styles.delta,
                              color: durDelta < 0 ? "var(--havn-green)" : "var(--havn-red)",
                            }}>
                              {durDelta < 0
                                ? `${formatDuration(Math.abs(durDelta))} faster`
                                : `${formatDuration(durDelta)} slower`}
                            </span>
                          )}

                          {/* Error message */}
                          {rowFailed && row.error && (
                            <span style={styles.detailError} title={row.error}>
                              {row.error.length > 80 ? row.error.slice(0, 80) + "..." : row.error}
                            </span>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Flat history view (fallback) */}
      {!isLoading && viewMode === "all" && (
        <div style={styles.tableWrap}>
          {filteredFlat.length === 0 && !error && (
            <div style={styles.emptyState}>
              {flatHistory.length === 0 ? (
                <>
                  <div style={styles.emptyTitle}>No pipeline runs yet</div>
                  <div style={styles.emptyHint}>
                    Run <code style={styles.code}>havn transform</code> or <code style={styles.code}>havn jobs run</code> to build models and see run history here.
                  </div>
                </>
              ) : (
                <>
                  <div style={styles.emptyTitle}>No matching entries</div>
                  <div style={styles.emptyHint}>Try adjusting your filters.</div>
                </>
              )}
            </div>
          )}
          {filteredFlat.length > 0 && (
            <>
              <WideTable style={styles.table}>
                <thead>
                  <tr>
                    {[
                      { key: "run_type", label: "Type" },
                      { key: "target", label: "Target" },
                      { key: "status", label: "Status" },
                      { key: "started_at", label: "Time" },
                      { key: "duration_ms", label: "Duration" },
                      { key: "rows_affected", label: "Rows" },
                      { key: null, label: "Error" },
                    ].map((col, i) => (
                      <th
                        key={i}
                        style={styles.th}
                        aria-sort={col.key && sortKey === col.key ? (sortDir === "asc" ? "ascending" : "descending") : undefined}
                      >
                        {col.key ? (
                          <button type="button" style={styles.sortBtn} onClick={() => toggleSort(col.key)}>
                            {col.label}
                            {sortKey === col.key && (
                              <span style={{ marginLeft: "3px", opacity: 0.7 }} aria-hidden="true">{sortDir === "asc" ? "\u25B4" : "\u25BE"}</span>
                            )}
                          </button>
                        ) : col.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {sortItems(visibleFlat, sortKey, sortDir).map((row) => (
                    <tr
                      key={row.run_id}
                      onMouseEnter={(e) => { e.currentTarget.style.background = "color-mix(in srgb, var(--havn-accent) 8%, transparent)"; }}
                      onMouseLeave={(e) => { e.currentTarget.style.background = ""; }}
                    >
                      <td style={styles.td}>
                        <span style={styles.typeBadge}>{row.run_type}</span>
                      </td>
                      <td style={{ ...styles.td, fontFamily: "var(--havn-font-mono)", fontWeight: 500 }}>
                        {onOpenFile && row.target ? (
                          <button
                            type="button"
                            style={styles.fileLink}
                            onClick={() => openModelFile(row.target)}
                            onMouseEnter={(e) => { e.currentTarget.style.color = "var(--havn-accent)"; e.currentTarget.style.textDecoration = "underline"; }}
                            // Back to "inherit", not "": a button with no color of
                            // its own falls back to the browser's button text color.
                            onMouseLeave={(e) => { e.currentTarget.style.color = "inherit"; e.currentTarget.style.textDecoration = ""; }}
                            title={`Open ${row.target}`}
                          >
                            <Name>{row.target}</Name>
                          </button>
                        ) : row.target}
                      </td>
                      <td style={styles.td}>
                        <span style={{
                          ...styles.statusBadge,
                          ...statusStyle(row.status),
                        }}>{statusIcon(row.status)} {row.status}</span>
                      </td>
                      <td
                        style={{ ...styles.td, color: "var(--havn-text-secondary)" }}
                        title={timeAgo(row.started_at)}
                      >
                        {clockText(row.started_at, true)}
                      </td>
                      <td style={{ ...styles.td, textAlign: "right", fontFamily: "var(--havn-font-mono)" }}>
                        {formatDuration(row.duration_ms)}
                      </td>
                      <td style={{ ...styles.td, textAlign: "right", fontFamily: "var(--havn-font-mono)" }}>
                        {row.status === "success" && row.rows_affected === 0 ? "0" : formatRows(row.rows_affected)}
                      </td>
                      <td style={{ ...styles.td, color: "var(--havn-red)", maxWidth: "300px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={row.error || undefined}>
                        {row.error || ""}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </WideTable>
              {hasMoreFlat && (
                <div style={{ textAlign: "center", padding: "12px" }}>
                  <button
                    onClick={() => setVisibleCount((c) => c + PAGE_SIZE)}
                    style={styles.refreshBtn}
                  >
                    Load More ({filteredFlat.length - visibleCount} remaining)
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

const styles = {
  container: { display: "flex", flexDirection: "column", height: "100%", overflow: "hidden" },
  header: { display: "flex", alignItems: "center", justifyContent: "space-between", padding: "8px 12px", borderBottom: "1px solid var(--havn-border)", gap: "8px", flexWrap: "wrap" },
  refreshBtn: { background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text)", padding: "4px 12px", cursor: "pointer", fontSize: "11px", fontWeight: 500 },
  loadingMsg: { padding: "24px", color: "var(--havn-text-secondary)", textAlign: "center" },
  emptyState: { padding: "48px 24px", textAlign: "center" },
  emptyTitle: { color: "var(--havn-text-secondary)", fontSize: "13px", fontWeight: 600, marginBottom: "6px" },
  emptyHint: { color: "var(--havn-text-dim)", fontSize: "12px", lineHeight: "1.5" },
  code: { fontFamily: "var(--havn-font-mono)", fontSize: "11px", background: "var(--havn-bg-tertiary)", padding: "1px 5px", borderRadius: "var(--havn-radius)" },
  errorMsg: { padding: "24px", color: "var(--havn-red)", textAlign: "center" },

  // View toggle
  viewToggle: { display: "flex", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", overflow: "hidden" },
  viewBtn: { padding: "4px 10px", background: "none", border: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "11px", fontWeight: 500 },
  viewBtnActive: { padding: "4px 10px", background: "var(--havn-btn-bg)", border: "none", color: "var(--havn-text)", cursor: "pointer", fontSize: "11px", fontWeight: 600 },

  // Filter
  filterSelect: { padding: "4px 8px", background: "var(--havn-bg-tertiary)", color: "var(--havn-text)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", fontSize: "11px" },
  filterInput: { padding: "4px 10px", background: "var(--havn-bg-tertiary)", color: "var(--havn-text)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", fontSize: "11px", width: "160px" },

  // Sort header
  sortHeader: {
    display: "flex", alignItems: "center", gap: "10px", padding: "6px 12px 6px 34px",
    borderBottom: "2px solid var(--havn-border-light)", fontSize: "11px", fontWeight: 600,
    color: "var(--havn-text-secondary)", position: "sticky", top: 0,
    background: "var(--havn-bg-secondary)", zIndex: 1, userSelect: "none",
  },
  sortCol: { fontSize: "11px", fontWeight: 600, whiteSpace: "nowrap" },
  // Sort controls are buttons that look like the plain header text.
  sortBtn: { background: "none", border: "none", padding: 0, font: "inherit", color: "inherit", cursor: "pointer", textAlign: "left", userSelect: "none" },

  // Grouped runs list
  listWrap: { flex: 1, overflow: "auto" },
  runRow: {
    display: "flex", alignItems: "center", gap: "10px", padding: "8px 12px",
    borderBottom: "1px solid var(--havn-border)", cursor: "pointer",
    fontSize: "12px", transition: "background 0.1s",
  },
  expandArrow: { fontSize: "9px", color: "var(--havn-text-dim)", width: "12px", flexShrink: 0 },
  runTypeBadge: { flex: "0 0 80px", background: "var(--havn-btn-bg)", padding: "2px 8px", borderRadius: "var(--havn-radius)", fontSize: "11px", fontWeight: 500, textTransform: "capitalize", boxSizing: "border-box" },
  runTarget: { flex: "1 1 auto", fontFamily: "var(--havn-font-mono)", fontWeight: 500, color: "var(--havn-text)", ...FOLDS },
  runStarted: { flex: "0 1 150px", color: "var(--havn-text-secondary)", fontSize: "11px", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  runModels: { flex: "0 0 60px", color: "var(--havn-text-secondary)", fontSize: "11px", whiteSpace: "nowrap" },
  runDuration: { flex: "0 0 70px", fontFamily: "var(--havn-font-mono)", color: "var(--havn-text-secondary)", fontSize: "11px" },
  statusBadge: { flex: "0 0 80px", padding: "2px 8px", borderRadius: "var(--havn-radius)", fontSize: "11px", fontWeight: 600, whiteSpace: "nowrap", boxSizing: "border-box" },
  errorCount: { fontSize: "11px", color: "var(--havn-red)", fontWeight: 600, flexShrink: 0, width: "44px" },
  startedAt: { flex: "0 0 190px", color: "var(--havn-text-secondary)", fontSize: "11px", whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums" },
  planned: { display: "block", color: "var(--havn-text-dim)" },
  idle: { padding: "7px 12px", fontSize: "11px", color: "var(--havn-text-dim)", borderBottom: "1px solid var(--havn-border)" },

  // Expanded detail rows
  ranCode: { padding: "8px 16px 0 40px", fontSize: 12, color: "var(--havn-text-secondary)" },
  wayBack: { display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", padding: "8px 12px 4px 28px", fontSize: 12, color: "var(--havn-text-secondary)" },
  wayBackBtn: { padding: "4px 12px", background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", cursor: "pointer", fontSize: 12, fontWeight: 500 },
  detailContainer: { background: "color-mix(in srgb, var(--havn-bg-tertiary) 50%, transparent)", borderBottom: "1px solid var(--havn-border)" },
  detailRow: {
    display: "flex", alignItems: "center", gap: "8px", padding: "5px 12px 5px 28px",
    fontSize: "12px",
  },
  treeLine: { color: "var(--havn-text-dim)", fontFamily: "var(--havn-font-mono)", fontSize: "12px", width: "14px", flexShrink: 0 },
  detailTarget: { fontFamily: "var(--havn-font-mono)", fontWeight: 500, cursor: "pointer", transition: "color 0.15s", ...FOLDS },
  detailStatus: { fontSize: "12px", flexShrink: 0, width: "14px", textAlign: "center" },
  detailDuration: { fontFamily: "var(--havn-font-mono)", color: "var(--havn-text-secondary)", fontSize: "11px", flexShrink: 0, minWidth: "40px" },
  detailRows: { fontFamily: "var(--havn-font-mono)", color: "var(--havn-text-secondary)", fontSize: "11px", flexShrink: 0, minWidth: "60px" },
  delta: { fontSize: "11px", fontFamily: "var(--havn-font-mono)", flexShrink: 0 },
  detailError: { color: "var(--havn-red)", fontSize: "11px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: "300px" },

  // Flat table view
  tableWrap: { flex: 1, overflow: "auto" },
  table: { width: "100%", borderCollapse: "collapse", fontSize: "12px" },
  th: { textAlign: "left", padding: "6px 12px", borderBottom: "2px solid var(--havn-border-light)", color: "var(--havn-text-secondary)", fontSize: "11px", fontWeight: 600, position: "sticky", top: 0, background: "var(--havn-bg-secondary)", userSelect: "none" },
  td: { padding: "5px 12px", borderBottom: "1px solid var(--havn-border)", color: "var(--havn-text)", fontSize: "12px" },
  typeBadge: { background: "var(--havn-btn-bg)", padding: "2px 8px", borderRadius: "var(--havn-radius)", fontSize: "11px", fontWeight: 500, textTransform: "capitalize" },
  fileLink: { background: "none", border: "none", padding: 0, font: "inherit", color: "inherit", cursor: "pointer", textAlign: "left", transition: "color 0.15s" },
};
