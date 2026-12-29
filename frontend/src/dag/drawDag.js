import {  } from "../plural";
import { STATUS_META as LIVE_STATUS, fmtLag } from "../LivePanel";
import { NODE_W, NODE_H } from "./layout";

// A name too long for its box keeps both ends and loses the middle: models that
// share a prefix differ at the end, and squeezed letters cannot be read at all.
export function fitLabel(ctx, text, maxWidth) {
  if (!text || ctx.measureText(text).width <= maxWidth) return text;
  let keep = text.length - 1;
  while (keep > 2) {
    const head = Math.ceil(keep / 2);
    const cut = `${text.slice(0, head)}\u2026${text.slice(text.length - (keep - head))}`;
    if (ctx.measureText(cut).width <= maxWidth) return cut;
    keep -= 1;
  }
  return `${text.slice(0, 1)}\u2026`;
}

/** The lines of a name in a box: folded after "_", "." or "-" but not before the file ending, at most `most` of them, the last one cut when it still does not fit. */
export function foldLabel(ctx, text, maxWidth, most = 2) {
  const lines = [];
  let rest = text || "";
  while (rest && lines.length < most - 1 && ctx.measureText(rest).width > maxWidth) {
    const parts = rest.split(/(?<=[_-])(?=.)|(?<=\.)(?=.)(?!\w{1,5}$)/);
    let line = "";
    while (parts.length > 1 && ctx.measureText(line + parts[0]).width <= maxWidth) line += parts.shift();
    if (!line) break;
    lines.push(line);
    rest = parts.join("");
  }
  return rest ? [...lines, fitLabel(ctx, rest, maxWidth)] : lines;
}
import { SCHEMA_COLORS } from "./colors";
import { formatRowDelta } from "./rowDelta";

function getCV(prop) {
  return getComputedStyle(document.documentElement).getPropertyValue(prop).trim();
}

/** Paint the whole graph on `canvas` for the current pan, zoom, hover, search and mode. */
export function drawDag({
  dag, liveInfo, hovered, dagSearch, selectedNode, selectorMatches, scale, offsetX, offsetY,
  rewindMode, columnEdgeSet, currentSnaps, prevSnaps, layout, canvas,
}) {
  const ctx = canvas.getContext("2d");
  // jsdom (and any environment without a 2D backend) hands back null here.
  if (!ctx) return;
  const { nodes, edges } = dag;
  const { positions, edgeRoutes } = layout;

  // Size canvas to fill container
  const container = canvas.parentElement;
  const cw = container ? container.clientWidth : 800;
  const ch = container ? container.clientHeight : 600;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = cw * dpr;
  canvas.height = ch * dpr;
  canvas.style.width = cw + "px";
  canvas.style.height = ch + "px";
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, cw, ch);

  // Apply pan and zoom
  ctx.save();
  ctx.translate(offsetX, offsetY);
  ctx.scale(scale, scale);

  // Compute full transitive lineage for hovered node
  let lineageSet = null;
  if (hovered) {
    lineageSet = new Set([hovered]);
    // Upstream (ancestors): follow edges backwards
    const upQueue = [hovered];
    while (upQueue.length > 0) {
      const cur = upQueue.pop();
      for (const e of edges) {
        if (e.target === cur && !lineageSet.has(e.source)) {
          lineageSet.add(e.source);
          upQueue.push(e.source);
        }
      }
    }
    // Downstream (descendants): follow edges forwards
    const downQueue = [hovered];
    while (downQueue.length > 0) {
      const cur = downQueue.pop();
      for (const e of edges) {
        if (e.source === cur && !lineageSet.has(e.target)) {
          lineageSet.add(e.target);
          downQueue.push(e.target);
        }
      }
    }
  }

  // Draw edges
  for (const e of edges) {
    const from = positions[e.source];
    const to = positions[e.target];
    if (!from || !to) continue;

    const edgeKey = `${e.source}|${e.target}`;
    const isColumnHighlighted = columnEdgeSet ? columnEdgeSet.has(edgeKey) : false;
    const isHighlighted = isColumnHighlighted || (lineageSet ? (lineageSet.has(e.source) && lineageSet.has(e.target)) : false);
    ctx.strokeStyle = isColumnHighlighted ? getCV("--havn-purple") : isHighlighted ? getCV("--havn-accent") : getCV("--havn-border-light");
    ctx.lineWidth = isColumnHighlighted ? 3 : isHighlighted ? 2 : 1.5;
    ctx.globalAlpha = isColumnHighlighted ? 1 : isHighlighted ? 1 : (columnEdgeSet ? 0.15 : (hovered ? 0.3 : 0.8));

    const x1 = from.x + NODE_W;
    const y1 = from.y + NODE_H / 2;
    const x2 = to.x;
    const y2 = to.y + NODE_H / 2;

    const routeKey = e.source + "|" + e.target;
    const waypoints = edgeRoutes[routeKey];

    if (waypoints && waypoints.length > 0) {
      const pts = [{ x: x1, y: y1 }, ...waypoints, { x: x2, y: y2 }];
      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].y);
      const tension = 0.5;
      for (let i = 0; i < pts.length - 1; i++) {
        const p0 = pts[Math.max(i - 1, 0)];
        const p1 = pts[i];
        const p2 = pts[i + 1];
        const p3 = pts[Math.min(i + 2, pts.length - 1)];
        const cp1x = p1.x + (p2.x - p0.x) / (6 / tension);
        const cp1y = p1.y + (p2.y - p0.y) / (6 / tension);
        const cp2x = p2.x - (p3.x - p1.x) / (6 / tension);
        const cp2y = p2.y - (p3.y - p1.y) / (6 / tension);
        ctx.bezierCurveTo(cp1x, cp1y, cp2x, cp2y, p2.x, p2.y);
      }
      ctx.stroke();
    } else {
      ctx.beginPath();
      const cpx = (x1 + x2) / 2;
      ctx.moveTo(x1, y1);
      ctx.bezierCurveTo(cpx, y1, cpx, y2, x2, y2);
      ctx.stroke();
    }

    // Arrowhead — orient along the edge direction
    const arrowLen = 8;
    const arrowW = 4;
    // Get the direction from the last segment of the edge
    let dx, dy;
    if (waypoints && waypoints.length > 0) {
      const prev = waypoints[waypoints.length - 1];
      dx = x2 - prev.x;
      dy = y2 - prev.y;
    } else {
      // Bezier: approximate tangent at endpoint
      const cpx = (x1 + x2) / 2;
      dx = x2 - cpx;
      dy = y2 - y2; // horizontal tangent for simple bezier
      dx = 1; dy = 0; // fallback horizontal
    }
    const len = Math.sqrt(dx * dx + dy * dy) || 1;
    const ux = dx / len;
    const uy = dy / len;
    ctx.fillStyle = ctx.strokeStyle;
    ctx.beginPath();
    ctx.moveTo(x2, y2);
    ctx.lineTo(x2 - ux * arrowLen + uy * arrowW, y2 - uy * arrowLen - ux * arrowW);
    ctx.lineTo(x2 - ux * arrowLen - uy * arrowW, y2 - uy * arrowLen + ux * arrowW);
    ctx.closePath();
    ctx.fill();
  }

  ctx.globalAlpha = 1;

  // Draw nodes
  const fontFamily = getCV("--havn-font") || "-apple-system, sans-serif";
  const monoFamily = getCV("--havn-font-mono") || "monospace";

  for (const n of nodes) {
    const pos = positions[n.id];
    if (!pos) continue;

    const color = SCHEMA_COLORS[n.schema] || getCV("--havn-accent");
    const isHovered = hovered === n.id;
    const isSelected = selectedNode === n.id;
    const isSearchMatch = dagSearch && n.id.toLowerCase().includes(dagSearch.toLowerCase());
    const isSelectorMatch = selectorMatches ? selectorMatches.has(n.id) : false;
    const isTable = n.type === "table";
    // Ephemeral models are never materialized: they are inlined into their
    // consumers as a CTE. A dashed outline says "nothing on disk here".
    const isEphemeral = n.type === "ephemeral";
    const snap = rewindMode ? currentSnaps[n.id] : null;
    const prevSnap = rewindMode ? prevSnaps[n.id] : null;

    // Compute if node is in the column trace path
    const isInColumnTrace = columnEdgeSet ? (
      n.id === selectedNode ||
      [...columnEdgeSet].some(k => { const [s, t] = k.split("|"); return s === n.id || t === n.id; })
    ) : false;

    if (columnEdgeSet && !isInColumnTrace && !isHovered) {
      ctx.globalAlpha = 0.15;
    } else if (dagSearch && !isSearchMatch) {
      ctx.globalAlpha = 0.15;
    } else if (selectorMatches && !isSelectorMatch) {
      ctx.globalAlpha = 0.15;
    } else if (lineageSet && !isHovered) {
      ctx.globalAlpha = lineageSet.has(n.id) ? 1 : 0.25;
    } else {
      ctx.globalAlpha = 1;
    }

    // Node background. Active nodes (hovered/selected) get the schema color
    // for both border and glow so the highlight matches the box itself,
    // rather than a generic theme accent. Search matches stay accent-colored
    // so they read as a distinct "found it" affordance.
    ctx.fillStyle = isHovered || isSelected ? getCV("--havn-bg") : getCV("--havn-bg-secondary");
    ctx.strokeStyle = isSearchMatch || isSelectorMatch ? getCV("--havn-accent") : color;
    ctx.lineWidth =
      isHovered || isSelected || isSearchMatch || isSelectorMatch ? 2.5 : (isTable ? 2 : 1.5);

    const r = 7;
    if (isHovered || isSelected) {
      ctx.shadowColor = color;
      ctx.shadowBlur = 12;
      ctx.shadowOffsetX = 0;
      ctx.shadowOffsetY = 2;
    }
    if (isEphemeral) ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.roundRect(pos.x, pos.y, NODE_W, NODE_H, r);
    ctx.fill();
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.shadowColor = "transparent";
    ctx.shadowBlur = 0;

    // Schema accent stripe (left edge)
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.roundRect(pos.x, pos.y, 3, NODE_H, [r, 0, 0, r]);
    ctx.fill();

    // Label — active nodes get the schema color to match their border/glow.
    ctx.fillStyle = isHovered || isSelected ? color : getCV("--havn-text");
    ctx.font = `600 14px ${fontFamily}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const label = foldLabel(ctx, n.label, NODE_W - 28);
    // Up from the middle when the number of rows stands under it.
    const first = rewindMode && snap ? 17 : NODE_H / 2 - 3 - (label.length - 1) * 8;
    label.forEach((line, i) => ctx.fillText(line, pos.x + NODE_W / 2, pos.y + first + i * 16));

    // Rewind mode: show row count + delta
    if (rewindMode && snap) {
      const rowStr = snap.row_count?.toLocaleString() ?? "?";
      ctx.fillStyle = getCV("--havn-text-secondary") || "#8b949e";
      ctx.font = `500 12px ${monoFamily}`;
      ctx.textAlign = "center";
      ctx.fillText(`${rowStr} ${rowStr === "1" ? "row" : "rows"}`, pos.x + NODE_W / 2, pos.y + NODE_H - 14, NODE_W - 16);

      // Delta from previous run
      const delta = formatRowDelta(snap.row_count, prevSnap?.row_count);
      if (delta) {
        ctx.fillStyle = delta.startsWith("+") ? "#3fb950" : "#f85149";
        ctx.font = `bold 11px ${monoFamily}`;
        ctx.textAlign = "right";
        ctx.fillText(delta, pos.x + NODE_W - 6, pos.y + NODE_H - 4);
      }

      // Schema change indicator
      if (prevSnap && snap.schema_hash && prevSnap.schema_hash && snap.schema_hash !== prevSnap.schema_hash) {
        ctx.fillStyle = "#d29922";
        ctx.beginPath();
        ctx.arc(pos.x + 10, pos.y + 10, 4, 0, Math.PI * 2);
        ctx.fill();
      }

      // Restorable indicator
      if (!snap.file_path) {
        ctx.globalAlpha = 0.5;
        ctx.fillStyle = "#8b949e";
        ctx.font = `11px ${monoFamily}`;
        ctx.textAlign = "left";
        ctx.fillText("expired", pos.x + 4, pos.y + NODE_H - 4);
        ctx.globalAlpha = 1;
      }
    } else if (!rewindMode) {
      // Type badge
      const badge = n.type === "ingest" ? "I" : n.type === "import" ? "\u2191" : n.type === "source" ? "S" : n.type === "seed" ? "D" : n.type === "exposure" ? "E" : n.type === "table" ? "T" : n.type === "ephemeral" ? "\u25ca" : n.type === "snapshot" ? "\u29d6" : n.type === "incremental" ? "\u0394" : "V";
      ctx.fillStyle = color;
      ctx.font = `bold 11px ${monoFamily}`;
      ctx.textAlign = "right";
      ctx.fillText(badge, pos.x + NODE_W - 6, pos.y + 12);

      // A Python model: built by a function, not a query. Marked in the
      // footer so it reads at a glance without crowding the label or the type.
      // Bottom-left, where the package line goes; that line moves right.
      let footX = pos.x + 8;
      if (n.language === "python") {
        ctx.fillStyle = getCV("--havn-green") || "#3fb950";
        ctx.font = `bold 11px ${monoFamily}`;
        ctx.textAlign = "left";
        ctx.fillText("python", footX, pos.y + NODE_H - 9);
        footX += ctx.measureText("python ").width + 4;
      }

      // Live models: lag (or state) in the bottom-right corner, colored
      // like the Live view, so a stalled chain is visible on the graph.
      if (n.live) {
        const info = liveInfo[n.id];
        const meta = LIVE_STATUS[info?.status] || LIVE_STATUS.live;
        const text = !info ? "live"
          : info.status === "failing" || info.status === "paused" || info.status === "waiting" ? info.status
          : info.view ? "live" : `lag ${fmtLag(info.lag)}`;
        ctx.font = `600 11px ${monoFamily}`;
        ctx.textAlign = "right";
        const tw = ctx.measureText(text).width;
        const cx = pos.x + NODE_W - 8 - tw - 8;
        ctx.fillStyle = getCV(meta.color.slice(4, -1)) || "#3fb950";
        ctx.beginPath();
        ctx.arc(cx, pos.y + NODE_H - 12, 3, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillText(text, pos.x + NODE_W - 8, pos.y + NODE_H - 11);
      }

      // Package provenance. A model from havn_packages/ is not this
      // project's to edit, so it says where it came from — quietly, since
      // the point is orientation, not a warning.
      if (n.package) {
        const prevAlpha = ctx.globalAlpha;
        ctx.globalAlpha = prevAlpha * 0.6;
        ctx.fillStyle = getCV("--havn-text-secondary") || "#8b949e";
        ctx.font = `11px ${monoFamily}`;
        ctx.textAlign = "left";
        ctx.fillText(`pkg:${n.package}`, footX, pos.y + NODE_H - 9, NODE_W - 12 - (footX - pos.x));
        ctx.globalAlpha = prevAlpha;
      }
    }
  }

  ctx.globalAlpha = 1;
  ctx.restore();
}
