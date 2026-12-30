import { dateAndTime } from "../units";
import { useState, useEffect, useMemo } from "react";
import FocusTrap from "../FocusTrap";
import { afterWhich, isIntervalSchedule, isValidSchedule, describeCron, nextRunsForSchedule } from "./cron";
import { s } from "./styles";
import { AfterTab, CommonTab, IntervalTab, FieldTab, DomTab, MonthTab, DowTab, AdvancedTab } from "./CronWizardTabs";
import { MID_DOT, formatIn } from "./format";

/* ------------------------------------------------------------------ */
/* Cron Wizard Modal                                                   */
/* ------------------------------------------------------------------ */

const CRON_TABS = [
  { id: "common",   label: "Common" },
  { id: "interval", label: "Every N" },
  { id: "after",    label: "After a job" },
  { id: "minute",   label: "Minutes" },
  { id: "hour",     label: "Hours" },
  { id: "dom",      label: "Day of Month" },
  { id: "month",    label: "Month" },
  { id: "dow",      label: "Day of Week" },
  { id: "advanced", label: "Advanced" },
];

export function CronWizardModal({ initial, jobs = [], onCancel, onSave }) {
  const initialIsInterval = isIntervalSchedule(initial || "");
  const initialIsAfter = !!afterWhich(initial);
  // `parts` holds the 5-field cron state; `intervalExpr` holds what is not
  // cron: an interval, or the job this one starts after. Exactly one of them is
  // "active" depending on the active tab / mode.
  const [parts, setParts] = useState(() => {
    if (initialIsInterval || initialIsAfter) return ["*", "*", "*", "*", "*"];
    const t = (initial || "").trim().split(/\s+/);
    if (t.length === 5) return t;
    return ["*", "*", "*", "*", "*"];
  });
  const [intervalExpr, setIntervalExpr] = useState(() => initialIsInterval || initialIsAfter ? initial : "");
  const [activeTab, setActiveTab] = useState(initialIsAfter ? "after" : initialIsInterval ? "interval" : "common");

  // Close on Escape, matching the backdrop-click dismiss.
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onCancel(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onCancel]);

  // Final expression: interval mode wins whenever intervalExpr is set
  // On these two pages the five fields are not shown, so they must not be what is saved.
  const expr = intervalExpr || (activeTab === "after" || activeTab === "interval" ? "" : parts.join(" "));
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
              aria-pressed={activeTab === t.id}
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
          {activeTab === "interval" && <IntervalTab  intervalExpr={intervalExpr} setIntervalExpr={setIntervalExpr} />}
          {activeTab === "after"    && <AfterTab     jobs={jobs} afterExpr={intervalExpr} setAfterExpr={setIntervalExpr} />}
          {activeTab === "minute"   && <FieldTab     idx={0} label="Minutes"      min={0} max={59} parts={parts} setField={setField} />}
          {activeTab === "hour"     && <FieldTab     idx={1} label="Hours"        min={0} max={23} parts={parts} setField={setField} />}
          {activeTab === "dom"      && <DomTab       parts={parts} setParts={setPartsAndClearInterval} />}
          {activeTab === "month"    && <MonthTab     parts={parts} setField={setField} />}
          {activeTab === "dow"      && <DowTab       parts={parts} setField={setField} />}
          {activeTab === "advanced" && <AdvancedTab  parts={parts} setParts={setPartsAndClearInterval} />}
        </div>

        {/* Preview footer */}
        <div className="havn-one-col" style={s.cronPreview}>
          <div style={s.cronExprBox}>
            {expr && <code style={s.cronExprCode}>{expr}</code>}
            <span style={s.cronExprDesc}>{expr ? description : "Nothing chosen yet"}</span>
          </div>
          <div style={s.cronNextRuns}>
            <div style={{ fontSize: 11, textTransform: "uppercase", color: "var(--havn-text-dim)", letterSpacing: "0.3px", marginBottom: 4 }}>
              Next 5 runs
            </div>
            {upcoming.length === 0 ? (
              <div style={{ fontSize: 12, color: "var(--havn-text-dim)" }}>
                {afterWhich(expr) ? "Whenever the other job succeeds" : "No upcoming runs match this expression"}
              </div>
            ) : (
              <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
                {upcoming.map((d, i) => (
                  <li key={i} style={{ fontSize: 12, color: "var(--havn-text)", padding: "2px 0" }}>
                    {dateAndTime(d.toISOString())} {MID_DOT}{" "}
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
            disabled={!isValidSchedule(expr)}
          >
            Use this schedule
          </button>
        </div>
      </div>
    </FocusTrap>
  );
}
