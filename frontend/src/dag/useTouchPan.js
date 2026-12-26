import { useRef } from "react";

const MIN_SCALE = 0.2;
const MAX_SCALE = 3.0;
// A finger is never quite still. Under this many pixels it is a tap, and the
// click that follows picks a node.
const TAP_SLOP = 6;

/**
 * One finger moves the graph, two fingers zoom it around the point between
 * them. Returns the touch handlers for the canvas, which needs
 * `touch-action: none` so that the browser leaves the gesture alone.
 */
export default function useTouchPan({ canvasRef, scale, offsetX, offsetY, setScale, setOffsetX, setOffsetY }) {
  const start = useRef(null);

  function points(e) {
    const rect = canvasRef.current.getBoundingClientRect();
    return Array.from(e.touches, (t) => ({ x: t.clientX - rect.left, y: t.clientY - rect.top }));
  }

  // Also called when a finger is lifted: the fingers left are a new gesture.
  function begin(e) {
    const p = points(e);
    start.current = p.length ? { p, scale, offsetX, offsetY, moved: false } : null;
  }

  function onTouchMove(e) {
    const s = start.current;
    if (!s) return;
    const p = points(e);
    if (p.length !== s.p.length) return;
    if (p.length === 1) {
      const dx = p[0].x - s.p[0].x;
      const dy = p[0].y - s.p[0].y;
      if (!s.moved && Math.hypot(dx, dy) < TAP_SLOP) return;
      s.moved = true;
      setOffsetX(s.offsetX + dx);
      setOffsetY(s.offsetY + dy);
      return;
    }
    const gap = (q) => Math.hypot(q[0].x - q[1].x, q[0].y - q[1].y) || 1;
    const mid = (q) => ({ x: (q[0].x + q[1].x) / 2, y: (q[0].y + q[1].y) / 2 });
    const next = Math.max(MIN_SCALE, Math.min(MAX_SCALE, s.scale * (gap(p) / gap(s.p))));
    const from = mid(s.p);
    const to = mid(p);
    setScale(next);
    setOffsetX(to.x - (from.x - s.offsetX) * (next / s.scale));
    setOffsetY(to.y - (from.y - s.offsetY) * (next / s.scale));
  }

  return { onTouchStart: begin, onTouchMove, onTouchEnd: begin, onTouchCancel: begin };
}
