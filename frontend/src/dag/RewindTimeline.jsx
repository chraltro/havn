import React from "react";
import { styles } from "./styles";
import { clockText } from "../timeAgo";

export function RewindTimeline({ runs, sliderIndex, setSliderIndex, currentRun }) {
  const sorted = runs.slice().reverse(); // oldest first
  const earliest = new Date(sorted[0].started_at).getTime();
  const latest = new Date(sorted[sorted.length - 1].started_at).getTime();
  const span = latest - earliest || 1;
  const fmtDate = (s) => clockText(s).slice(0, 10);
  const fmtTime = (s) => clockText(s).slice(11, 16);
  // Map sliderIndex (0=newest in runs[]) to position in sorted array
  const selectedSortedIdx = sorted.length - 1 - sliderIndex;

  return (
    <div style={styles.sliderContainer}>
      <span style={{ fontSize: 10, color: "var(--havn-text-dim)", whiteSpace: "nowrap", flexShrink: 0 }}>
        {fmtDate(sorted[0].started_at)}<br />{fmtTime(sorted[0].started_at)}
      </span>
      <div
        role="group"
        aria-label="Pipeline runs, oldest to newest. Left and right arrow keys move between runs."
        style={{ flex: 1, position: "relative", height: 32, cursor: "pointer", margin: "0 8px" }}
        onKeyDown={(e) => {
          if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
          const target = Math.min(sorted.length - 1, Math.max(0, selectedSortedIdx + (e.key === "ArrowRight" ? 1 : -1)));
          e.preventDefault();
          setSliderIndex(sorted.length - 1 - target);
          const track = e.currentTarget;
          requestAnimationFrame(() => track.querySelector(`[data-run-index="${target}"]`)?.focus());
        }}
        onClick={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const pct = (e.clientX - rect.left) / rect.width;
          // Find closest run by position
          let bestIdx = 0;
          let bestDist = Infinity;
          sorted.forEach((r, i) => {
            const t = new Date(r.started_at).getTime();
            const pos = sorted.length === 1 ? 0.5 : (t - earliest) / span;
            const d = Math.abs(pos - pct);
            if (d < bestDist) { bestDist = d; bestIdx = i; }
          });
          setSliderIndex(sorted.length - 1 - bestIdx);
        }}
      >
        {/* Track line */}
        <div style={{ position: "absolute", top: 14, left: 0, right: 0, height: 2, background: "var(--havn-border)", borderRadius: 1 }} />
        {/* Run dots */}
        {sorted.map((r, i) => {
          const t = new Date(r.started_at).getTime();
          const pct = sorted.length === 1 ? 50 : ((t - earliest) / span) * 100;
          const isSelected = i === selectedSortedIdx;
          const statusColor = r.status === "success" ? "var(--havn-green)" : r.status === "failed" ? "var(--havn-red)" : "var(--havn-yellow)";
          const failed = r.status === "failed";
          // A failed run carries a cross as well as a colour, the way the
          // run history marks it.
          return (
            <button
              key={r.run_id}
              type="button"
              data-run-index={i}
              aria-label={`Run ${i + 1} of ${sorted.length}, ${r.status}, ${clockText(r.started_at)}`}
              aria-current={isSelected ? "true" : undefined}
              tabIndex={isSelected ? 0 : -1}
              title={`${clockText(r.started_at, true)}, ${r.status} (${r.trigger})`}
              onClick={(e) => { e.stopPropagation(); setSliderIndex(sorted.length - 1 - i); }}
              style={{
                position: "absolute",
                left: `${pct}%`,
                top: isSelected ? 7 : failed ? 8 : 10,
                width: isSelected ? 14 : failed ? 12 : 8,
                height: isSelected ? 14 : failed ? 12 : 8,
                padding: 0,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                boxSizing: "border-box",
                borderRadius: "50%",
                background: isSelected ? "var(--havn-accent, #3ECFB4)" : failed ? "none" : statusColor,
                color: isSelected ? "var(--havn-on-accent)" : statusColor,
                fontSize: isSelected ? 9 : 12,
                fontWeight: 700,
                lineHeight: 1,
                cursor: "pointer",
                border: isSelected ? "2px solid #fff" : failed ? "none" : "1px solid var(--havn-bg)",
                transform: "translateX(-50%)",
                transition: "all 0.15s ease",
                zIndex: isSelected ? 2 : 1,
                boxShadow: isSelected ? "0 0 6px rgba(62,207,180,0.45)" : "none",
              }}
            >
              {failed ? "✗" : null}
            </button>
          );
        })}
      </div>
      <span style={{ fontSize: 10, color: "var(--havn-text-dim)", whiteSpace: "nowrap", flexShrink: 0, textAlign: "right" }}>
        {fmtDate(sorted[sorted.length - 1].started_at)}<br />{fmtTime(sorted[sorted.length - 1].started_at)}
      </span>
      {/* Selected run info */}
      {currentRun && (
        <div style={{ marginLeft: 12, fontSize: 11, whiteSpace: "nowrap", flexShrink: 0 }}>
          <span style={{ fontWeight: 600 }}>{clockText(currentRun.started_at, true).slice(11)}</span>
          <span style={{
            marginLeft: 6, fontSize: 10, fontWeight: 600,
            color: currentRun.status === "success" ? "var(--havn-green)" : currentRun.status === "failed" ? "var(--havn-red)" : "var(--havn-yellow)",
          }}>
            {currentRun.status}
          </span>
          <span style={{ color: "var(--havn-text-dim)", marginLeft: 6, fontSize: 10 }}>
            {currentRun.trigger}
          </span>
        </div>
      )}
    </div>
  );
}
