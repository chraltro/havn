import { many } from "../plural";
import React, { useState, useEffect, useMemo } from "react";
import Waiting from "../Waiting";
import { api } from "../api";
import { clickable } from "../a11y";
import FocusTrap from "../FocusTrap";
import { parseSelector, buildSelector } from "./targetSelectors";
import { s } from "./styles";
import { MID_DOT } from "./format";
import { timeAgoSeconds } from "../timeAgo";

/* ------------------------------------------------------------------ */
/* DAG Picker Modal                                                    */
/* ------------------------------------------------------------------ */

const SCHEMA_COLORS = {
  ingest:  "cyan",
  landing: "#64748b",
  bronze:  "#a16207",
  silver:  "#64748b",
  gold:    "#eab308",
  export:  "orchid",
};
function schemaColor(schema) {
  return SCHEMA_COLORS[schema] || "var(--havn-accent)";
}

export function DagPickerModal({ initialTargets, resolve = "none", onCancel, onSave }) {
  const [dag, setDag] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  // Selection is keyed by the BARE node id. Selector markers (+prefix/suffix)
  // are stored separately so a single node can have both.
  const [selection, setSelection] = useState(() => {
    const m = new Map();
    for (const t of initialTargets || []) {
      const { up, down, inner } = parseSelector(t);
      m.set(inner, { up, down });
    }
    return m;
  });
  const [filter, setFilter] = useState("");
  const [hover, setHover] = useState(null);
  const [planPreview, setPlanPreview] = useState(null);

  // Close on Escape, matching the backdrop-click dismiss.
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onCancel(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onCancel]);

  useEffect(() => {
    (async () => {
      setLoading(true);
      try {
        const data = await api.getOrchestrationDag();
        setDag(data);
      } catch (e) {
        setError(e.message || "Failed to load DAG");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const byId = useMemo(() => {
    if (!dag) return new Map();
    const m = new Map();
    for (const n of dag.nodes) m.set(n.id, n);
    return m;
  }, [dag]);

  // Group nodes into columns for layout: Ingests / schemas / Exports
  const columns = useMemo(() => {
    if (!dag) return [];
    const ingests = dag.nodes.filter((n) => n.kind === "ingest");
    const exports_ = dag.nodes.filter((n) => n.kind === "export");
    const schemas = dag.schemas || [];
    const byschema = {};
    for (const sch of schemas) byschema[sch] = [];
    for (const n of dag.nodes) {
      if (n.kind === "transform" && byschema[n.schema] != null) {
        byschema[n.schema].push(n);
      }
    }
    const cols = [];
    if (ingests.length) cols.push({ id: "ingest", label: "Ingest", color: "cyan", nodes: ingests });
    for (const sch of schemas) {
      if ((byschema[sch] || []).length) {
        cols.push({ id: sch, label: sch.toUpperCase(), color: schemaColor(sch), nodes: byschema[sch] });
      }
    }
    if (exports_.length) cols.push({ id: "export", label: "Export", color: "orchid", nodes: exports_ });
    return cols;
  }, [dag]);

  // Filtered nodes
  const lf = filter.toLowerCase();
  const isVisible = (n) => {
    if (!lf) return true;
    return (
      (n.id || "").toLowerCase().includes(lf) ||
      (n.label || "").toLowerCase().includes(lf) ||
      (n.schema || "").toLowerCase().includes(lf)
    );
  };

  const toggleNode = (id) => {
    setSelection((prev) => {
      const next = new Map(prev);
      if (next.has(id)) next.delete(id);
      else next.set(id, { up: false, down: false });
      return next;
    });
  };

  // Click the left arrow of a box: toggle the "include upstream" flag on
  // that node's selection. Adds the node to the selection if it wasn't
  // already selected.
  const toggleUpstream = (id) => {
    setSelection((prev) => {
      const next = new Map(prev);
      const cur = next.get(id) || { up: false, down: false };
      next.set(id, { ...cur, up: !cur.up });
      return next;
    });
  };

  const toggleDownstream = (id) => {
    setSelection((prev) => {
      const next = new Map(prev);
      const cur = next.get(id) || { up: false, down: false };
      next.set(id, { ...cur, down: !cur.down });
      return next;
    });
  };

  const clearAll = () => setSelection(new Map());

  // Build dbt-style selector strings for each selected node
  const buildTargets = () => {
    const result = [];
    for (const [id, markers] of selection) {
      result.push(buildSelector(id, markers.up, markers.down));
    }
    return result;
  };

  // Build adjacency lists for upstream/downstream traversal
  const { upstreamOf, downstreamOf } = useMemo(() => {
    if (!dag) return { upstreamOf: {}, downstreamOf: {} };
    const up = {};   // nodeId -> Set of upstream node ids
    const down = {}; // nodeId -> Set of downstream node ids
    for (const n of dag.nodes) {
      up[n.id] = new Set();
      down[n.id] = new Set();
    }
    for (const e of dag.edges || []) {
      // e.source flows INTO e.target (source is upstream of target)
      if (up[e.target]) up[e.target].add(e.source);
      if (down[e.source]) down[e.source].add(e.target);
    }
    // Transitive closure helper
    const collect = (start, adj) => {
      const result = new Set();
      const queue = [start];
      while (queue.length) {
        const cur = queue.pop();
        for (const nb of adj[cur] || []) {
          if (!result.has(nb)) { result.add(nb); queue.push(nb); }
        }
      }
      return result;
    };
    // Pre-compute full transitive sets
    const upFull = {};
    const downFull = {};
    for (const n of dag.nodes) {
      upFull[n.id] = collect(n.id, up);
      downFull[n.id] = collect(n.id, down);
    }
    return { upstreamOf: upFull, downstreamOf: downFull };
  }, [dag]);

  // Compute the set of nodes "affected" by selector expansion (highlighted)
  const affectedNodes = useMemo(() => {
    const affected = new Set();
    for (const [id, markers] of selection) {
      if (markers.up) {
        for (const n of upstreamOf[id] || []) affected.add(n);
      }
      if (markers.down) {
        for (const n of downstreamOf[id] || []) affected.add(n);
      }
    }
    return affected;
  }, [selection, upstreamOf, downstreamOf]);

  // What the selection runs, from the server: it reads which models a script feeds, which the edges here may lack.
  const asked = JSON.stringify([...selection].map(([id, m]) => buildSelector(id, m.up, m.down)));
  const [plan, setPlan] = useState(null);
  useEffect(() => {
    let alive = true;
    setPlan(null);
    const targets = JSON.parse(asked);
    if (!targets.length || !api.planJob) return undefined;
    const later = setTimeout(() => {
      api.planJob({ targets, resolve }).then((p) => { if (alive) setPlan(p); }).catch(() => { /* the counts below stand */ });
    }, 200);
    return () => { alive = false; clearTimeout(later); };
  }, [asked, resolve]);
  const willRun = useMemo(() => new Set(plan ? plan.steps.map((step) => step.target) : affectedNodes), [plan, affectedNodes]);

  // Until the plan is here: the boxes selected, by kind.
  useEffect(() => {
    if (selection.size === 0) {
      setPlanPreview(null);
      return;
    }
    const counts = { ingest: 0, transform: 0, export: 0 };
    for (const id of selection.keys()) {
      const n = byId.get(id);
      if (n) counts[n.kind] = (counts[n.kind] || 0) + 1;
    }
    setPlanPreview(counts);
  }, [selection, byId]);

  return (
    <FocusTrap
      labelledBy="havn-dag-picker-title"
      style={s.modalOverlay}
      onClick={(e) => e.target === e.currentTarget && onCancel()}
      onEscape={onCancel}
    >
      <div style={{ ...s.modalCard, width: "min(1200px, 95vw)", maxHeight: "92vh" }}>
        <div className="havn-wrap" style={s.modalHeader}>
          <div id="havn-dag-picker-title" style={{ fontSize: 15, fontWeight: 600 }}>Pick targets from the DAG</div>
          <input
            style={{ ...s.filterInput, width: 260 }}
            placeholder="Filter nodes..."
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
          <div style={{ flex: 1 }} />
          <span style={{ fontSize: 12, color: "var(--havn-text-dim)" }}>
            {selection.size} selected
          </span>
          <button style={s.btn} onClick={clearAll} disabled={selection.size === 0}>
            Clear
          </button>
        </div>

        <div style={s.dagHint}>
          <strong>Click</strong> a box to toggle it {MID_DOT}{" "}
          <strong>Click the ◀ on the left</strong> to include all upstream (+prefix){" "}
          {MID_DOT} <strong>Click the ▶ on the right</strong> to include all downstream (suffix+){" "}
          {MID_DOT} selectors resolve at run time
        </div>

        <div style={s.dagCanvas}>
          {loading && <div style={{ padding: 40, textAlign: "center", color: "var(--havn-text-dim)" }}><Waiting label="Loading DAG" /></div>}
          {error && <div style={s.errorBanner}>{error}</div>}
          {!loading && !error && (
            <div style={{ display: "flex", gap: 14, padding: "12px 16px", minWidth: "fit-content" }}>
              {columns.map((col) => {
                const visibleNodes = col.nodes.filter(isVisible);
                return (
                  <div key={col.id} style={s.dagColumn}>
                    <div style={{ ...s.dagColumnHeader, color: col.color }}>
                      {col.label}
                      <span style={{ fontSize: 10, color: "var(--havn-text-dim)", fontWeight: 400, marginLeft: 6 }}>
                        {visibleNodes.length}/{col.nodes.length}
                      </span>
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                      {visibleNodes.map((n) => {
                        const markers = selection.get(n.id);
                        const selected = markers != null;
                        const isHover = hover === n.id;
                        const isAffected = !selected && willRun.has(n.id);
                        return (
                          <div
                            key={n.id}
                            style={{
                              ...s.dagBox,
                              borderColor: selected ? col.color : isAffected ? col.color : "var(--havn-border)",
                              borderStyle: isAffected ? "dashed" : "solid",
                              background: selected
                                ? `color-mix(in srgb, ${col.color} 18%, var(--havn-bg-secondary))`
                                : isAffected
                                  ? `color-mix(in srgb, ${col.color} 8%, var(--havn-bg-secondary))`
                                  : isHover
                                    ? "var(--havn-bg-tertiary)"
                                    : "var(--havn-bg-secondary)",
                              boxShadow: isHover ? `0 0 0 1px ${col.color}` : "none",
                              opacity: isAffected ? 0.85 : 1,
                            }}
                            onMouseEnter={() => setHover(n.id)}
                            onMouseLeave={() => setHover((h) => (h === n.id ? null : h))}
                          >
                            <button
                              type="button"
                              title="Toggle '+upstream' selector on this target"
                              aria-label={`Include upstream of ${n.id}`}
                              aria-pressed={!!markers?.up}
                              className="havn-dag-zone" style={{
                                ...s.dagZoneLeft,
                                background: markers?.up
                                  ? `color-mix(in srgb, ${col.color} 40%, transparent)`
                                  : s.dagZoneLeft.background,
                                color: markers?.up ? col.color : s.dagZoneLeft.color,
                                fontWeight: markers?.up ? 700 : 400,
                              }}
                              onClick={(e) => { e.stopPropagation(); toggleUpstream(n.id); }}
                            >
                              {markers?.up ? "+" : "\u25C0"}
                            </button>
                            <div
                              style={s.dagBoxCenter}
                              onClick={() => toggleNode(n.id)}
                              {...clickable(() => toggleNode(n.id), n.id)}
                              aria-pressed={selected}
                            >
                              {isAffected && <div style={{ float: "right", fontSize: 10, color: col.color }}>runs too</div>}
                              <div style={{ fontSize: 11, fontWeight: 600, color: col.color }}>
                                {n.kind === "ingest" ? "ING" : n.kind === "export" ? "EXP" : n.schema.toUpperCase()}
                              </div>
                              <div style={{ fontSize: 12, fontWeight: 500, color: "var(--havn-text)", marginTop: 2 }}>
                                {n.label}
                              </div>
                              {n.row_count != null && (
                                <div style={{ fontSize: 10, color: "var(--havn-text-dim)", marginTop: 2 }}>
                                  {many(n.row_count, "row")}
                                </div>
                              )}
                              {n.kind === "transform" && n.last_run_at && (
                                <div style={{ fontSize: 10, color: "var(--havn-green)", marginTop: 2 }}>
                                  ran {timeAgoSeconds(n.last_run_at)}
                                </div>
                              )}
                            </div>
                            <button
                              type="button"
                              title="Toggle 'downstream+' selector on this target"
                              aria-label={`Include downstream of ${n.id}`}
                              aria-pressed={!!markers?.down}
                              className="havn-dag-zone" style={{
                                ...s.dagZoneRight,
                                background: markers?.down
                                  ? `color-mix(in srgb, ${col.color} 40%, transparent)`
                                  : s.dagZoneRight.background,
                                color: markers?.down ? col.color : s.dagZoneRight.color,
                                fontWeight: markers?.down ? 700 : 400,
                              }}
                              onClick={(e) => { e.stopPropagation(); toggleDownstream(n.id); }}
                            >
                              {markers?.down ? "+" : "\u25B6"}
                            </button>
                          </div>
                        );
                      })}
                      {visibleNodes.length === 0 && (
                        <div style={{ fontSize: 11, color: "var(--havn-text-dim)", padding: "8px 4px", textAlign: "center" }}>
                          no matches
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
              {columns.length === 0 && (
                <div style={{ padding: 40, color: "var(--havn-text-dim)", fontSize: 13 }}>
                  No DAG nodes. Create ingest scripts or transform models first.
                </div>
              )}
            </div>
          )}
        </div>

        {selection.size > 0 && (
          <div style={s.dagSelectionSummary}>
            <div style={{ flex: 1 }}>
              <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginBottom: 4, textTransform: "uppercase", letterSpacing: "0.3px" }}>
                Selection ({selection.size})
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                {[...selection.entries()].slice(0, 20).map(([id, markers]) => (
                  <span key={id} style={s.selectedChip}>
                    <code style={{ fontSize: 10 }}>
                      {buildSelector(id, markers.up, markers.down)}
                    </code>
                    <button style={s.chipRemove} onClick={() => toggleNode(id)} aria-label={`Remove ${buildSelector(id, markers.up, markers.down)}`}>×</button>
                  </span>
                ))}
                {selection.size > 20 && (
                  <span style={{ fontSize: 11, color: "var(--havn-text-dim)", alignSelf: "center" }}>
                    + {selection.size - 20} more
                  </span>
                )}
              </div>
            </div>
            {planPreview && (
              <div role="status" style={{ fontSize: 11, color: "var(--havn-text-dim)", alignSelf: "flex-start", textAlign: "right" }}>
                <div>
                  {plan ? "Runs " : ""}
                  {plan ? plan.ingest_count : planPreview.ingest || 0} ingest {MID_DOT} {plan ? plan.transform_count : planPreview.transform || 0} transform {MID_DOT} {plan ? plan.export_count : planPreview.export || 0} export
                </div>
                <div style={{ marginTop: 2 }}>The boxes marked "runs too" come along</div>
              </div>
            )}
          </div>
        )}

        <div style={s.modalActions}>
          <button style={s.btn} onClick={onCancel}>Cancel</button>
          <button
            style={s.btnPrimary}
            onClick={() => onSave(buildTargets())}
            disabled={selection.size === 0}
          >
            Use {selection.size} target{selection.size === 1 ? "" : "s"}
          </button>
        </div>
      </div>
    </FocusTrap>
  );
}
