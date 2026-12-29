export const NODE_W = 190;
export const NODE_H = 56;
const LAYER_GAP_X = 250;
const NODE_GAP_Y = 78;

// Where a kind of table stands from left to right, also when nothing between them is there.
const ORDER = { ingest: 0, import: 0, landing: 1, source: 1, seed: 1, seeds: 1, bronze: 2, silver: 3, gold: 4, exposure: 5 };

/**
 * A column for each node, with the columns of one layer beside each other: every bronze model is left of every silver one.
 * Null when the project does not have layers, or a table reads from one that belongs further to the right.
 */
function layerColumns(nodes, edges) {
  const rank = {};
  for (const n of nodes) {
    const at = ORDER[n.schema] ?? ORDER[n.type];
    if (at === undefined) return null;
    rank[n.id] = at;
  }
  const inside = {};
  const into = {};
  for (const e of edges) {
    if (rank[e.source] === undefined || rank[e.target] === undefined) continue;
    if (rank[e.source] > rank[e.target]) return null;
    if (rank[e.source] === rank[e.target]) (into[e.target] ||= []).push(e.source);
  }
  const deep = (id, seen = new Set()) => {
    if (inside[id] !== undefined) return inside[id];
    if (seen.has(id)) return 0;
    seen.add(id);
    return (inside[id] = Math.max(-1, ...(into[id] || []).map((s) => deep(s, seen))) + 1);
  };
  const width = [];
  for (const n of nodes) width[rank[n.id]] = Math.max(width[rank[n.id]] || 0, deep(n.id) + 1);
  const start = [];
  let x = 0;
  for (let r = 0; r < width.length; r++) { start[r] = x; x += width[r] || 0; }
  return Object.fromEntries(nodes.map((n) => [n.id, start[rank[n.id]] + inside[n.id]]));
}

export function layoutDAG(nodes, edges) {
  const adj = {};
  const radj = {};
  const inDeg = {};
  for (const n of nodes) {
    adj[n.id] = [];
    radj[n.id] = [];
    inDeg[n.id] = 0;
  }
  for (const e of edges) {
    if (adj[e.source]) adj[e.source].push(e.target);
    if (radj[e.target]) radj[e.target].push(e.source);
    if (inDeg[e.target] !== undefined) inDeg[e.target]++;
  }

  const layer = {};
  const queue = nodes.filter((n) => inDeg[n.id] === 0).map((n) => n.id);
  for (const id of queue) layer[id] = 0;

  const visited = new Set();
  const stack = [...queue];
  while (stack.length > 0) {
    const id = stack.shift();
    if (visited.has(id)) continue;
    visited.add(id);
    for (const next of adj[id] || []) {
      layer[next] = Math.max(layer[next] || 0, (layer[id] || 0) + 1);
      inDeg[next]--;
      if (inDeg[next] === 0) stack.push(next);
    }
  }

  Object.assign(layer, layerColumns(nodes, edges));

  const layers = {};
  for (const n of nodes) {
    const l = layer[n.id] || 0;
    if (!layers[l]) layers[l] = [];
    layers[l].push(n);
  }

  const maxLayer = Math.max(...Object.keys(layers).map(Number), 0);

  const posIndex = {};
  for (let l = 0; l <= maxLayer; l++) {
    const group = layers[l] || [];
    group.forEach((n, i) => { posIndex[n.id] = i; });
  }

  for (let sweep = 0; sweep < 4; sweep++) {
    if (sweep % 2 === 0) {
      for (let l = 1; l <= maxLayer; l++) {
        const group = layers[l] || [];
        for (const n of group) {
          const preds = radj[n.id] || [];
          if (preds.length > 0) {
            posIndex[n.id] = preds.reduce((s, p) => s + (posIndex[p] || 0), 0) / preds.length;
          }
        }
        group.sort((a, b) => (posIndex[a.id] || 0) - (posIndex[b.id] || 0));
        group.forEach((n, i) => { posIndex[n.id] = i; });
        layers[l] = group;
      }
    } else {
      for (let l = maxLayer - 1; l >= 0; l--) {
        const group = layers[l] || [];
        for (const n of group) {
          const succs = adj[n.id] || [];
          if (succs.length > 0) {
            posIndex[n.id] = succs.reduce((s, c) => s + (posIndex[c] || 0), 0) / succs.length;
          }
        }
        group.sort((a, b) => (posIndex[a.id] || 0) - (posIndex[b.id] || 0));
        group.forEach((n, i) => { posIndex[n.id] = i; });
        layers[l] = group;
      }
    }
  }

  const positions = {};
  const maxNodes = Math.max(...Object.values(layers).map((g) => g.length), 1);
  const canvasH = 80 + maxNodes * (NODE_H + NODE_GAP_Y);

  for (let l = 0; l <= maxLayer; l++) {
    const group = layers[l] || [];
    const totalH = group.length * (NODE_H + NODE_GAP_Y) - NODE_GAP_Y;
    const startY = Math.max(40, (canvasH - totalH) / 2);
    group.forEach((n, i) => {
      positions[n.id] = {
        x: 60 + l * LAYER_GAP_X,
        y: startY + i * (NODE_H + NODE_GAP_Y),
      };
    });
  }

  const edgeRoutes = {};
  const ROUTE_MARGIN = 20;
  for (const e of edges) {
    const srcLayer = layer[e.source] || 0;
    const tgtLayer = layer[e.target] || 0;
    const span = tgtLayer - srcLayer;
    if (span < 2) continue;

    const from = positions[e.source];
    const to = positions[e.target];
    if (!from || !to) continue;

    const y1 = from.y + NODE_H / 2;
    const y2 = to.y + NODE_H / 2;
    const waypoints = [];

    for (let il = srcLayer + 1; il < tgtLayer; il++) {
      const layerX = 60 + il * LAYER_GAP_X;
      const wpXBefore = layerX - (LAYER_GAP_X - NODE_W) / 2;
      const wpXAfter = layerX + NODE_W + (LAYER_GAP_X - NODE_W) / 2;

      const t = (il - srcLayer) / span;
      const naturalY = y1 + (y2 - y1) * t;
      const group = layers[il] || [];

      let blocked = false;
      for (const n of group) {
        const np = positions[n.id];
        if (np && naturalY >= np.y - ROUTE_MARGIN && naturalY <= np.y + NODE_H + ROUTE_MARGIN) {
          blocked = true;
          break;
        }
      }

      if (!blocked) {
        waypoints.push({ x: wpXBefore, y: naturalY });
        waypoints.push({ x: wpXAfter, y: naturalY });
        continue;
      }

      const ys = group.map((n) => positions[n.id].y).sort((a, b) => a - b);
      let bestGapY = null;
      let bestDist = Infinity;

      const aboveY = ys[0] - ROUTE_MARGIN - 5;
      if (aboveY > 0) {
        const d = Math.abs(naturalY - aboveY);
        if (d < bestDist) { bestDist = d; bestGapY = aboveY; }
      }
      for (let i = 0; i < ys.length - 1; i++) {
        const gapTop = ys[i] + NODE_H + ROUTE_MARGIN;
        const gapBot = ys[i + 1] - ROUTE_MARGIN;
        if (gapBot > gapTop) {
          const mid = (gapTop + gapBot) / 2;
          const d = Math.abs(naturalY - mid);
          if (d < bestDist) { bestDist = d; bestGapY = mid; }
        }
      }
      const belowY = ys[ys.length - 1] + NODE_H + ROUTE_MARGIN + 5;
      const d = Math.abs(naturalY - belowY);
      if (d < bestDist) { bestDist = d; bestGapY = belowY; }

      const safeY = bestGapY ?? naturalY;
      waypoints.push({ x: wpXBefore, y: safeY });
      waypoints.push({ x: wpXAfter, y: safeY });
    }

    if (waypoints.length > 0) {
      edgeRoutes[e.source + "|" + e.target] = waypoints;
    }
  }

  const width = 120 + (maxLayer + 1) * LAYER_GAP_X;

  return { positions, width, height: canvasH, edgeRoutes };
}
