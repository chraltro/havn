import { many } from "../plural";
import React, { useState, useEffect, useRef, useCallback, useMemo } from "react";
import Waiting from "../Waiting";
import { api } from "../api";
import { useHintTriggerFn } from "../HintSystem";
import { usePipeline } from "../PipelineContext";
import LoadError from "../LoadError";
import { layoutDAG, NODE_W, NODE_H } from "./layout";
import { styles } from "./styles";
import { DetailPanel } from "./DetailPanel";
import { useHolds } from "./HeldNotice";
import { useColumnLineage } from "./useColumnLineage";
import { useRewind } from "./useRewind";
import { drawDag } from "./drawDag";
import { DagToolbar } from "./DagToolbar";
import { RewindTimeline } from "./RewindTimeline";
import { ZoomControls } from "./ZoomControls";
import { LineagePanel } from "./LineagePanel";
import useTouchPan from "./useTouchPan";

/** Below this zoom the model names on the nodes can no longer be read. */
const READABLE_SCALE = 0.7;

// ---------------------------------------------------------------------------
// Main DAG Panel
// ---------------------------------------------------------------------------

export default function DAGPanel({ onOpenFile, showConfirm }) {
  const canvasRef = useRef(null);
  const [dag, setDag] = useState(null);
  // Live models' lag and status, keyed by model, for the badge on their node.
  const [liveInfo, setLiveInfo] = useState({});
  const [hovered, setHovered] = useState(null);
  const setHintTrigger = useHintTriggerFn();
  const [error, setError] = useState(null);
  const [dagSearch, setDagSearch] = useState("");
  const [selectedNode, setSelectedNode] = useState(null);
  const [holds, loadHolds] = useHolds();

  // Selector preview: null means "no preview active", a Set means "these are
  // the nodes the selector matched". An empty Set is a real answer (nothing
  // matched) and still dims the graph, which is the honest reading.
  const [selector, setSelector] = useState("");
  const [selectorMatches, setSelectorMatches] = useState(null);
  const [selectorError, setSelectorError] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const { runSelection } = usePipeline();

  // Zoom & pan state
  const [scale, setScale] = useState(1.0);
  const [offsetX, setOffsetX] = useState(0);
  const [offsetY, setOffsetY] = useState(0);
  const isPanning = useRef(false);
  const panStart = useRef({ x: 0, y: 0, ox: 0, oy: 0 });
  const needsFit = useRef(true);

  const [rewindMode, setRewindMode] = useState(false);
  // From a run that went wrong, or the search box: rewind, on the last good run before that time.
  const [rewindBefore, setRewindBefore] = useState(null);
  useEffect(() => {
    const open = (e) => {
      if (e.detail?.tab !== "DAG" || e.detail.subTab !== "Rewind") return;
      setRewindBefore(Number(e.detail.filter) || null);
      setRewindMode(true);
    };
    window.addEventListener("havn-subtab", open);
    return () => window.removeEventListener("havn-subtab", open);
  }, []);

  const loadDAG = useCallback(() => {
    setError(null);
    api.getDAG().then(setDag).catch((e) => setError(e.message || "Failed to load DAG"));
  }, []);

  useEffect(() => {
    loadDAG();
    setHintTrigger("dagOpened", true);
  }, []);

  // Live models: poll their lag while the DAG shows any. Cheap (one status
  // read every few seconds) and only runs when there is something to show.
  const hasLive = useMemo(() => !!dag?.nodes?.some((n) => n.live), [dag]);
  useEffect(() => {
    if (!hasLive) { setLiveInfo({}); return; }
    let cancelled = false;
    const load = () => api.getLiveStatus()
      .then((s) => {
        if (cancelled) return;
        const map = {};
        for (const m of s.models || []) map[m.model] = { lag: m.lag_seconds, status: m.status, view: m.materialized === "view" };
        setLiveInfo(map);
      })
      .catch(() => {});
    load();
    const t = setInterval(load, 3000);
    return () => { cancelled = true; clearInterval(t); };
  }, [hasLive]);

  // Auto-refresh when pipeline completes
  useEffect(() => {
    const handler = () => loadDAG();
    window.addEventListener("havn-data-changed", handler);
    return () => window.removeEventListener("havn-data-changed", handler);
  }, [loadDAG]);

  const { columnLineage, highlightedColumn, setHighlightedColumn, columnEdgeSet } = useColumnLineage({ dag, selectedNode, rewindMode });
  const {
    runs, setRuns, setSnapshots, sliderIndex, setSliderIndex, rewindError, setRewindReload,
    snapshotsByRun, currentSnaps, prevSnaps,
  } = useRewind({ rewindMode, before: rewindBefore });

  // Memoize layout
  const layout = useMemo(() => {
    if (!dag || dag.nodes.length === 0) return null;
    return layoutDAG(dag.nodes, dag.edges);
  }, [dag]);

  // Fit-to-view: calculate scale and offset to show entire DAG
  const fitToView = useCallback(() => {
    if (!layout || !canvasRef.current) return;
    const container = canvasRef.current.parentElement;
    if (!container) return;
    const cw = container.clientWidth;
    const ch = container.clientHeight;
    const { width: dagW, height: dagH } = layout;
    const pad = 40;
    const sx = (cw - pad * 2) / dagW;
    const sy = (ch - pad * 2) / dagH;
    const s = Math.min(sx, sy, 3.0);
    const clampedScale = Math.max(0.2, Math.min(3.0, s));
    setScale(clampedScale);
    setOffsetX((cw - dagW * clampedScale) / 2);
    setOffsetY((ch - dagH * clampedScale) / 2);
  }, [layout]);

  // The first view: the whole graph while its names can still be read,
  // otherwise its start at a size that can (a phone, or a very wide graph).
  const openView = useCallback(() => {
    const container = canvasRef.current?.parentElement;
    if (!layout || !container) return;
    const cw = container.clientWidth;
    const ch = container.clientHeight;
    const fit = Math.min((cw - 80) / layout.width, (ch - 80) / layout.height);
    if (fit >= READABLE_SCALE) return fitToView();
    setScale(READABLE_SCALE);
    setOffsetX(16);
    setOffsetY(Math.max(16, (ch - layout.height * READABLE_SCALE) / 2));
  }, [layout, fitToView]);

  // Auto fit-to-view on initial render and DAG data changes
  useEffect(() => {
    if (layout && needsFit.current) {
      // Small delay to ensure container has been laid out
      requestAnimationFrame(() => {
        openView();
        needsFit.current = false;
      });
    }
  }, [layout, openView]);

  // Mark that we need to re-fit only on first load (not mode toggles)
  useEffect(() => {
    if (!dag) needsFit.current = true;
  }, [dag]);

  const draw = useCallback(() => {
    if (!layout || !canvasRef.current) return;
    const canvas = canvasRef.current;
    drawDag({
      dag, liveInfo, hovered, dagSearch, selectedNode, selectorMatches, scale, offsetX, offsetY,
      rewindMode, columnEdgeSet, currentSnaps, prevSnaps, layout, canvas,
    });
  }, [dag, layout, hovered, rewindMode, currentSnaps, prevSnaps, selectedNode, scale, offsetX, offsetY, dagSearch, columnEdgeSet, selectorMatches, liveInfo]);

  useEffect(() => {
    draw();
  }, [draw]);

  // Redraw on container resize
  useEffect(() => {
    if (!canvasRef.current) return;
    const container = canvasRef.current.parentElement;
    if (!container || !window.ResizeObserver) return;
    const ro = new ResizeObserver(() => draw());
    ro.observe(container);
    return () => ro.disconnect();
  }, [draw]);

  // Convert screen coordinates to DAG coordinates (accounting for pan/zoom)
  function screenToDAG(e) {
    const rect = canvasRef.current.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;
    const mx = (sx - offsetX) / scale;
    const my = (sy - offsetY) / scale;
    return { mx, my, sx, sy };
  }

  function findNodeAt(mx, my) {
    const { positions } = layout;
    for (const n of dag.nodes) {
      const p = positions[n.id];
      if (p && mx >= p.x && mx <= p.x + NODE_W && my >= p.y && my <= p.y + NODE_H) {
        return n;
      }
    }
    return null;
  }

  function handleMouseDown(e) {
    if (!layout || !canvasRef.current) return;
    const { mx, my, sx, sy } = screenToDAG(e);
    const node = findNodeAt(mx, my);
    if (!node) {
      isPanning.current = true;
      panStart.current = { x: sx, y: sy, ox: offsetX, oy: offsetY };
      canvasRef.current.style.cursor = "grabbing";
    }
  }

  function handleMouseMove(e) {
    if (!layout || !canvasRef.current) return;

    if (isPanning.current) {
      const rect = canvasRef.current.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      setOffsetX(panStart.current.ox + (sx - panStart.current.x));
      setOffsetY(panStart.current.oy + (sy - panStart.current.y));
      return;
    }

    const { mx, my } = screenToDAG(e);
    const node = findNodeAt(mx, my);
    setHovered(node ? node.id : null);
    canvasRef.current.style.cursor = node ? "pointer" : "grab";
  }

  function handleMouseUp() {
    isPanning.current = false;
    if (canvasRef.current) {
      canvasRef.current.style.cursor = "grab";
    }
  }

  const lastClickRef = useRef({ time: 0, nodeId: null });

  function handleClick(e) {
    if (!layout || !canvasRef.current) return;
    const { mx, my } = screenToDAG(e);
    const node = findNodeAt(mx, my);

    if (node) {
      const now = Date.now();
      const last = lastClickRef.current;
      // Double-click: open file
      if (last.nodeId === node.id && now - last.time < 400) {
        if (onOpenFile && node.path) onOpenFile(node.path);
        lastClickRef.current = { time: 0, nodeId: null };
        return;
      }
      lastClickRef.current = { time: now, nodeId: node.id };

      if (rewindMode) {
        setSelectedNode(selectedNode === node.id ? null : node.id);
      } else {
        // Single click: select node to show column lineage panel
        setSelectedNode(selectedNode === node.id ? null : node.id);
        setHighlightedColumn(null);
      }
      return;
    }
    setSelectedNode(null);
    setHighlightedColumn(null);
  }

  function handleWheel(e) {
    if (!canvasRef.current) return;
    e.preventDefault();
    const rect = canvasRef.current.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;

    const zoomFactor = e.deltaY < 0 ? 1.1 : 0.9;
    const newScale = Math.max(0.2, Math.min(3.0, scale * zoomFactor));

    // Zoom toward cursor position
    const ratio = newScale / scale;
    setOffsetX(mx - (mx - offsetX) * ratio);
    setOffsetY(my - (my - offsetY) * ratio);
    setScale(newScale);
  }

  const touch = useTouchPan({ canvasRef, scale, offsetX, offsetY, setScale, setOffsetX, setOffsetY });

  async function handlePreviewSelector() {
    const text = selector.trim();
    if (!text) { setSelectorMatches(null); setSelectorError(null); return; }
    setPreviewing(true);
    setSelectorError(null);
    try {
      const matched = await api.listModels(text);
      setSelectorMatches(new Set((matched || []).map((m) => m.full_name)));
    } catch (e) {
      setSelectorMatches(null);
      setSelectorError(e.message || "Selector failed");
    } finally {
      setPreviewing(false);
    }
  }

  function clearSelector() {
    setSelector("");
    setSelectorMatches(null);
    setSelectorError(null);
  }

  async function handleRestore(runId, modelName, hold) {
    // Use the app's themed dialog instead of a blocking native alert(); both
    // paths fall back to alert() only if showConfirm wasn't provided.
    const notify = (title, body) =>
      showConfirm ? showConfirm(title, body, "OK", false, true) : alert(`${title}\n\n${body}`);
    try {
      const result = await api.restoreSnapshot(runId, modelName, true, hold);
      if (result.status === "success") {
        const downstream = result.cascade_results
          ? `${many(Object.keys(result.cascade_results).length, "downstream model")} rebuilt.`
          : "";
        loadHolds();
        await notify("Snapshot restored", `Restored ${modelName}. ${downstream}`.trim());
        // Refresh rewind data
        const [r, s] = await Promise.all([api.getRewindRuns(), api.getRewindSnapshots()]);
        setRuns(r);
        setSnapshots(s);
      }
    } catch (err) {
      await notify("Restore failed", err.message || String(err));
    }
  }

  if (error) {
    return <div style={styles.errorState}>{error}</div>;
  }

  if (!dag) {
    return <div style={styles.loading}><Waiting label="Loading dependency graph" /></div>;
  }

  if (dag.nodes.length === 0) {
    return (
      <div style={styles.empty}>
        <div style={styles.emptyTitle}>No models in the DAG</div>
        <div style={styles.emptyHint}>
          Add <code style={styles.emptyCode}>*.sql</code> files to the <code style={styles.emptyCode}>transform/</code> directory to build your dependency graph.
        </div>
      </div>
    );
  }

  const currentRun = runs[sliderIndex];

  return (
    <div style={styles.container}>
      <DagToolbar
        dag={dag} dagSearch={dagSearch} setDagSearch={setDagSearch}
        setSelectedNode={setSelectedNode} selector={selector} setSelector={setSelector}
        selectorMatches={selectorMatches} selectorError={selectorError} previewing={previewing}
        runSelection={runSelection} rewindMode={rewindMode} setRewindMode={setRewindMode}
        handlePreviewSelector={handlePreviewSelector} clearSelector={clearSelector}
      />

      {/* Timeline — placed above the canvas so it's always visible */}
      {rewindMode && runs.length > 0 && (
        <RewindTimeline
          runs={runs} sliderIndex={sliderIndex} setSliderIndex={setSliderIndex}
          currentRun={currentRun}
        />
      )}
      {rewindMode && runs.length > 0 && !selectedNode && (
        <div style={{ ...styles.sliderContainer, fontSize: 12, color: "var(--havn-text-secondary)", padding: "6px 14px" }}>
          Click a model to see its table as it was after this run, and to put it back.
        </div>
      )}

      {rewindMode && rewindError && (
        <div style={styles.sliderContainer}>
          <LoadError what="pipeline runs" error={rewindError} onRetry={() => setRewindReload((n) => n + 1)} />
        </div>
      )}

      {rewindMode && !rewindError && runs.length === 0 && (
        <div style={styles.sliderContainer}>
          <span style={{ color: "var(--havn-text-dim)", fontSize: 12 }}>
            No pipeline runs recorded. Run a transform to start capturing snapshots.
          </span>
        </div>
      )}

      <div className="havn-dag-main" style={styles.mainArea}>
        <div style={{ flex: 1, overflow: "hidden", background: "var(--havn-bg-tertiary)", position: "relative" }} data-havn-hint="dag-canvas">
          <canvas
            ref={canvasRef}
            onMouseDown={handleMouseDown}
            onMouseMove={handleMouseMove}
            onMouseUp={handleMouseUp}
            onMouseLeave={() => { setHovered(null); isPanning.current = false; }}
            onClick={handleClick}
            onWheel={handleWheel}
            {...touch}
            // The highlight itself is painted on the canvas, so this attribute
            // is the only place it is observable from the DOM. It is what the
            // preview test asserts on.
            data-selector-matches={selectorMatches ? [...selectorMatches].sort().join(",") : undefined}
            style={{ ...styles.canvas, cursor: "grab", width: "100%", height: "100%", touchAction: "none" }}
          />
          {/* Zoom controls */}
          <ZoomControls
            canvasRef={canvasRef} scale={scale} setScale={setScale} offsetX={offsetX}
            setOffsetX={setOffsetX} offsetY={offsetY} setOffsetY={setOffsetY} fitToView={fitToView}
          />
        </div>

        {/* Column lineage panel */}
        {!rewindMode && selectedNode && columnLineage && (
          <LineagePanel
            onOpenFile={onOpenFile} dag={dag} selectedNode={selectedNode}
            setSelectedNode={setSelectedNode} columnLineage={columnLineage}
            highlightedColumn={highlightedColumn} setHighlightedColumn={setHighlightedColumn}
            held={holds[selectedNode]} onReleased={loadHolds}
          />
        )}

        {/* Rewind detail panel */}
        {rewindMode && selectedNode && currentRun && (
          <DetailPanel
            modelName={selectedNode}
            runId={currentRun.run_id}
            runs={runs}
            snapshotsByRun={snapshotsByRun}
            onClose={() => setSelectedNode(null)}
            onRestore={handleRestore}
            showConfirm={showConfirm}
            held={holds[selectedNode]} onReleased={loadHolds}
          />
        )}
      </div>
    </div>
  );
}
