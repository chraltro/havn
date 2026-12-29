/**
 * Where the widgets of a dashboard stand. The grid is 24 columns wide and grows
 * downwards; a position is { x, y, w, h }, counted from 1.
 */
export const GRID_COLS = 24;
export const MIN_W = 3;
export const MIN_H = 2;
export const ROW_HEIGHT = 64;
export const GAP = 12;
export const PADDING = 16;

/** The room in pixels a widget at `position` has on the dashboard that is open, or null when none is. */
export function sizeOnPage(position) {
  const grid = document.querySelector("[data-dashboard-columns]");
  if (!grid?.clientWidth || !position) return null;
  const columns = Number(grid.dataset.dashboardColumns);
  const { w, h } = at({ position });
  const wide = grid.clientWidth - 2 * PADDING;
  return { width: Math.round(columns === 1 ? wide : ((wide + GAP) / GRID_COLS) * Math.min(w, GRID_COLS) - GAP), height: h * (ROW_HEIGHT + GAP) - GAP };
}

export const at = (w) => ({ x: 1, y: 1, w: 6, h: 4, ...w.position });

const meet = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/** The order they are read in, which is how they are stacked on a narrow screen. */
export function readingOrder(widgets) {
  return [...widgets].sort((a, b) => at(a).y - at(b).y || at(a).x - at(b).x || (a.sort_order ?? 0) - (b.sort_order ?? 0));
}

/**
 * Where a new widget of that size stands: on a row of its own below the others, on top of nothing.
 * A number may stand beside the numbers the page ends with (`beside`).
 */
export function nextPlace(widgets, w, h, beside = false) {
  const all = widgets.map(at);
  const last = beside && readingOrder(widgets).at(-1);
  if (last?.widget_type === "kpi") {
    const next = { x: at(last).x + at(last).w, y: at(last).y, w, h };
    if (next.x + w - 1 <= GRID_COLS && !all.some((p) => meet(p, next))) return next;
  }
  return { x: 1, y: Math.max(1, ...all.map((p) => p.y + p.h)), w, h };
}

/**
 * The positions that change when widget `id` is put at `to`, so that nothing is
 * covered: a widget in the way takes the place that was left if it fits there,
 * and moves down otherwise. Locked widgets stay, and the moved one goes below them.
 * Widgets that covered each other before are left as they were.
 */
export function placed(widgets, id, to) {
  const was = new Map(widgets.map((w) => [w.id, at(w)]));
  const from = was.get(id);
  const now = new Map(was).set(id, { ...to });
  const locked = widgets.filter((w) => w.config?.locked && w.id !== id).map((w) => w.id);
  const below = (box) => {
    for (let hit; (hit = locked.map((k) => now.get(k)).find((b) => meet(b, box))); ) box = { ...box, y: hit.y + hit.h };
    return box;
  };
  now.set(id, below(now.get(id)));
  const others = widgets.map((w) => w.id).filter((k) => k !== id && !locked.includes(k));
  const inWay = (k) => others.filter((o) => o !== k && meet(now.get(o), now.get(k))).sort((a, b) => now.get(a).y - now.get(b).y || now.get(a).x - now.get(b).x);
  const free = (k, box) => box.x + box.w - 1 <= GRID_COLS && [...now].every(([o, b]) => o === k || !meet(b, box));

  const push = [];
  for (const k of inWay(id)) {
    const box = now.get(k);
    const spot = [{ ...box, y: from.y }, { ...box, x: from.x, y: from.y }].find((b) => free(k, b));
    if (spot) now.set(k, spot);
    else push.push(k);
  }
  const queue = push.length ? [id] : [];
  while (queue.length) {
    const k = queue.shift();
    const mover = now.get(k);
    for (const o of inWay(k)) {
      if (k !== id && meet(was.get(o), was.get(k)) && was.get(o).y === now.get(o).y) continue;
      now.set(o, below({ ...now.get(o), y: mover.y + mover.h }));
      queue.push(o);
    }
  }
  const same = (a, b) => a.x === b.x && a.y === b.y && a.w === b.w && a.h === b.h;
  return [...now].filter(([k, b]) => !same(b, was.get(k))).map(([k, b]) => ({ id: k, position: b }));
}
