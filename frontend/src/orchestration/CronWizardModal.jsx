import React, { useState, useEffect, useMemo } from "react";
import FocusTrap from "../FocusTrap";
import { isIntervalSchedule, describeCron, nextRunsForSchedule, parseCron } from "./cron";
import { s } from "./styles";
import { CommonTab, IntervalTab, FieldTab, DomTab, MonthTab, DowTab, AdvancedTab } from "./CronWizardTabs";
import { formatAbsolute, MID_DOT, formatIn } from "./format";

/* ------------------------------------------------------------------ */
/* Cron Wizard Modal                                                   */
/* ------------------------------------------------------------------ */

const CRON_TABS = [
  { id: "common",   label: "Common" },
  { id: "interval", label: "Every N" },
  { id: "minute",   label: "Minutes" },
  { id: "hour",     label: "Hours" },
  { id: "dom",      label: "Day of Month" },
  { id: "month",    label: "Month" },
  { id: "dow",      label: "Day of Week" },
  { id: "advanced", label: "Advanced" },
];

export function CronWizardModal({ initial, onCancel, onSave }) {
  const initialIsInterval = isIntervalSchedule(initial || "");
  // `parts` holds the 5-field cron state; `intervalExpr` holds the interval
  // string when the wizard is in interval mode. Exactly one of them is
  // "active" depending on the active tab / mode.
  const [parts, setParts] = useState(() => {
    if (initialIsInterval) return ["*", "*", "*", "*", "*"];
    const t = (initial || "").trim().split(/\s+/);
    if (t.length === 5) return t;
    return ["*", "*", "*", "*", "*"];
  });
  const [intervalExpr, setIntervalExpr] = useState(() => initialIsInterval ? initial : "");
  const [activeTab, setActiveTab] = useState(initialIsInterval ? "interval" : "common");

  // Close on Escape, matching the backdrop-click dismiss.
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onCancel(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onCancel]);

  // Final expression: interval mode wins whenever intervalExpr is set
  const expr = intervalExpr || parts.join(" ");
  const description = useMemo(() => describeCron(expr), [expr]);
  const upcoming = useMemo(() => nextRunsForSchedule(expr, 5), [expr]);

  const setField = (idx, value) => {
    setIntervalExpr("");  // leaving interval mode
    setParts((p) => {
      const next = [...p];
      next[idx] = value;
      return next;
    });
  };

  // Wrapper that clears interval mode when any cron-based tab writes
  const setPartsAndClearInterval = (next) => {
    setIntervalExpr("");
    setParts(typeof next === "function" ? next : next);
  };

  return (
    <FocusTrap
      labelledBy="havn-cron-wizard-title"
      style={s.modalOverlay}
      onClick={(e) => e.target === e.currentTarget && onCancel()}
      onEscape={onCancel}
    >
      <div style={s.modalCard}>
        <div style={s.modalHeader}>
          <div id="havn-cron-wizard-title" style={{ fontSize: 15, fontWeight: 600 }}>Cron Schedule Wizard</div>
          <button style={s.btn} onClick={onCancel}>Cancel</button>
        </div>

        {/* Tab bar */}
        <div style={s.cronTabs}>
          {CRON_TABS.map((t) => (
            <button
              key={t.id}
              style={{ ...s.cronTab, ...(activeTab === t.id ? s.cronTabActive : {}) }}
              onClick={() => setActiveTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>

        {/* Tab content */}
        <div style={s.cronBody}>
          {activeTab === "common"   && <CommonTab    parts={parts} setParts={setPartsAndClearInterval} />}
          {activeTab === "interval" && <IntervalTab  intervalExpr={intervalExpr} setIntervalExpr={setIntervalExpr} setParts={setPartsAndClearInterval} />}
          {activeTab === "minute"   && <FieldTab     idx={0} label="Minutes"      min={0} max={59} parts={parts} setField={setField} />}
          {activeTab === "hour"     && <FieldTab     idx={1} label="Hours"        min={0} max={23} parts={parts} setField={setField} />}
          {activeTab === "dom"      && <DomTab       parts={parts} setParts={setPartsAndClearInterval} />}
          {activeTab === "month"    && <MonthTab     parts={parts} setField={setField} />}
          {activeTab === "dow"      && <DowTab       parts={parts} setField={setField} />}
          {activeTab === "advanced" && <AdvancedTab  parts={parts} setParts={setPartsAndClearInterval} intervalExpr={intervalExpr} setIntervalExpr={setIntervalExpr} />}
        </div>

        {/* Preview footer */}
        <div style={s.cronPreview}>
          <div style={s.cronExprBox}>
            <code style={s.cronExprCode}>{expr}</code>
            <span style={s.cronExprDesc}>{description}</span>
          </div>
          <div style={s.cronNextRuns}>
            <div style={{ fontSize: 11, textTransform: "uppercase", color: "var(--havn-text-dim)", letterSpacing: "0.3px", marginBottom: 4 }}>
              Next 5 runs
            </div>
            {upcoming.length === 0 ? (
              <div style={{ fontSize: 12, color: "var(--havn-text-dim)" }}>
                No upcoming runs match this expression
              </div>
            ) : (
              <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
                {upcoming.map((d, i) => (
                  <li key={i} style={{ fontSize: 12, color: "var(--havn-text)", padding: "2px 0" }}>
                    {formatAbsolute(d.toISOString())} {MID_DOT}{" "}
                    <span style={{ color: "var(--havn-text-dim)" }}>{formatIn(d.toISOString())}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        <div style={s.modalActions}>
          <button style={s.btn} onClick={onCancel}>Cancel</button>
          <button
            style={s.btnPrimary}
            onClick={() => onSave(expr)}
            disabled={!parseCron(expr)}
          >
            Use this schedule
          </button>
        </div>
      </div>
    </FocusTrap>
  );
}
