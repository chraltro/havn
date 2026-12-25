import type { ReactNode } from "react";

/** The box at the pointer. It stays inside the chart, and out from under the finger. */
export default function Tooltip({ x, y, width, children }: { x: number; y: number; width: number; children: ReactNode }) {
  const side = x < width * 0.3 ? "start" : x > width * 0.7 ? "end" : "middle";
  return (
    <div className={`hv-tip hv-tip-${side}`} style={{ left: x, top: y }} aria-hidden="true">
      {children}
    </div>
  );
}
