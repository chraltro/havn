import React, { useState, useEffect, useRef } from "react";

/* ------------------------------------------------------------------ */
/* Pipeline Run Menu (replaces 5 separate action buttons)              */
/* ------------------------------------------------------------------ */

export function PipelineMenu({ running, onRunPipeline, onLint, onContracts, onCancel }) {
  const [open, setOpen] = useState(false);
  const [selectedSteps, setSelectedSteps] = useState(["ingest", "transform", "export"]);
  // Default is "skip unchanged & honor schedule pragmas" — the regular
  // Run click should be safe to press repeatedly (schedule=once scripts
  // don't re-ingest, change-detected transforms don't rebuild). To force
  // a full refresh, uncheck this in the dropdown.
  const [onlyChanged, setOnlyChanged] = useState(true);
  const [autoFix, setAutoFix] = useState(true);
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return;
    const handler = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  function toggleStep(step) {
    setSelectedSteps(prev =>
      prev.includes(step)
        ? prev.filter(s => s !== step)
        : [...prev, step]
    );
  }

  const defaultRun = () => {
    onRunPipeline(["ingest", "transform", "export"], !onlyChanged);
  };

  return (
    <div ref={ref} style={pmStyles.wrapper}>
      {running ? (
        <button onClick={onCancel} aria-label="Cancel pipeline" style={{...pmStyles.btn, background: "var(--havn-red)", color: "var(--havn-on-red)", borderColor: "var(--havn-red)", borderRadius: "var(--havn-radius-lg)"}}>
          {"\u25A0"} Cancel
        </button>
      ) : (
        <>
          <button onClick={defaultRun} disabled={running} aria-label="Run pipeline" style={pmStyles.btn}>
            {"\u25B6"} Run
          </button>
          <button
            onClick={() => setOpen(!open)}
            disabled={running}
            style={pmStyles.chevron}
            aria-label="Open run menu"
            aria-expanded={open}
            aria-haspopup="menu"
          >
            {"\u25BE"}
          </button>
        </>
      )}
      {open && (
        <div style={pmStyles.menu} role="menu" aria-label="Pipeline actions">
          <div style={pmStyles.groupLabel}>Steps</div>
          <div style={pmStyles.pillRow}>
            {["ingest", "transform", "export"].map((step) => {
              const active = selectedSteps.includes(step);
              return (
                <button
                  key={step}
                  onClick={() => toggleStep(step)}
                  style={active ? pmStyles.pillActive : pmStyles.pillInactive}
                  aria-pressed={active}
                >
                  {step.charAt(0).toUpperCase() + step.slice(1)}
                </button>
              );
            })}
          </div>

          <label style={pmStyles.checkboxRow}>
            <input
              type="checkbox"
              checked={onlyChanged}
              onChange={(e) => setOnlyChanged(e.target.checked)}
              style={{ margin: 0 }}
            />
            <span style={{ fontSize: "12px", color: "var(--havn-text)" }}>Skip unchanged &amp; schedule=once</span>
          </label>
          <div style={pmStyles.hintText}>
            Default. Skip transforms whose inputs haven't changed and skip
            ingest scripts marked <code>{"# @havn: schedule=once"}</code>.
            Uncheck to force a full refresh.
          </div>

          <button
            style={pmStyles.runSelectedBtn}
            disabled={running || selectedSteps.length === 0}
            onClick={() => {
              onRunPipeline(selectedSteps, !onlyChanged);
              setOpen(false);
            }}
          >
            {"\u25B6"} Run{selectedSteps.length < 3 ? " Selected" : ""}
          </button>

          <div style={pmStyles.divider} />
          <div style={pmStyles.groupLabel}>Validate</div>
          <div style={{ padding: "4px 12px", display: "flex", alignItems: "center", gap: "8px" }}>
            <button style={{ ...pmStyles.item, flex: 1, textAlign: "center", background: "var(--havn-btn-bg)", borderRadius: "var(--havn-radius)", padding: "5px 0" }} disabled={running} onClick={() => { onLint(autoFix); setOpen(false); }}
              onMouseEnter={(e) => e.currentTarget.style.filter = "brightness(1.15)"}
              onMouseLeave={(e) => e.currentTarget.style.filter = ""}
            >Lint</button>
            <button style={{ ...pmStyles.item, flex: 1, textAlign: "center", background: "var(--havn-btn-bg)", borderRadius: "var(--havn-radius)", padding: "5px 0" }} disabled={running} onClick={() => { onContracts(); setOpen(false); }}
              onMouseEnter={(e) => e.currentTarget.style.filter = "brightness(1.15)"}
              onMouseLeave={(e) => e.currentTarget.style.filter = ""}
            >Contracts</button>
          </div>
          <label style={{ ...pmStyles.checkboxRow, paddingTop: "2px" }}>
            <input
              type="checkbox"
              checked={autoFix}
              onChange={(e) => setAutoFix(e.target.checked)}
              style={{ margin: 0 }}
            />
            <span style={{ fontSize: "11px", color: "var(--havn-text-secondary)" }}>Auto-fix lint issues</span>
          </label>
        </div>
      )}
    </div>
  );
}

const pmStyles = {
  wrapper: { position: "relative", display: "inline-flex" },
  btn: {
    padding: "5px 14px", background: "var(--havn-green)", border: "1px solid var(--havn-green-border)",
    borderRadius: "var(--havn-radius-lg) 0 0 var(--havn-radius-lg)", color: "var(--havn-on-green)", cursor: "pointer",
    fontSize: "12px", fontWeight: 600, letterSpacing: "0.3px",
  },
  chevron: {
    padding: "5px 7px", background: "var(--havn-green)", border: "1px solid var(--havn-green-border)",
    borderRadius: "0 var(--havn-radius-lg) var(--havn-radius-lg) 0", color: "var(--havn-on-green)", cursor: "pointer",
    fontSize: "10px", borderLeft: "1px solid rgba(255,255,255,0.2)", marginLeft: "-1px",
  },
  menu: {
    position: "absolute", top: "100%", right: 0, marginTop: "4px",
    background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius)", zIndex: 10000, minWidth: "220px",
    boxShadow: "0 4px 16px rgba(0,0,0,0.3)", padding: "4px 0",
  },
  groupLabel: {
    padding: "6px 12px 2px", fontSize: "10px", fontWeight: 600,
    color: "var(--havn-text-dim)", textTransform: "uppercase", letterSpacing: "0.5px",
  },
  item: {
    display: "block", width: "100%", padding: "6px 12px", background: "none",
    border: "none", color: "var(--havn-text)", cursor: "pointer", fontSize: "12px",
    textAlign: "left", whiteSpace: "nowrap",
  },
  divider: { height: "1px", background: "var(--havn-border)", margin: "4px 0" },
  pillRow: {
    display: "flex", gap: "6px", padding: "6px 12px",
  },
  pillActive: {
    padding: "4px 12px", fontSize: "11px", fontWeight: 600, cursor: "pointer",
    background: "var(--havn-accent)", color: "var(--havn-bg)", border: "1px solid var(--havn-accent)",
    borderRadius: "var(--havn-radius-lg)",
  },
  pillInactive: {
    padding: "4px 12px", fontSize: "11px", fontWeight: 600, cursor: "pointer",
    background: "transparent", color: "var(--havn-text-secondary)", border: "1px solid var(--havn-border-light)",
    borderRadius: "var(--havn-radius-lg)",
  },
  checkboxRow: {
    display: "flex", alignItems: "center", gap: "6px", padding: "6px 12px 0",
    cursor: "pointer",
  },
  hintText: {
    padding: "2px 12px 6px", fontSize: "10px", color: "var(--havn-text-dim)",
    lineHeight: 1.3,
  },
  runSelectedBtn: {
    display: "block", width: "calc(100% - 24px)", margin: "4px 12px 8px",
    padding: "6px 0", background: "var(--havn-green)", border: "1px solid var(--havn-green-border)",
    borderRadius: "var(--havn-radius)", color: "var(--havn-on-green)", cursor: "pointer",
    fontSize: "12px", fontWeight: 600, textAlign: "center",
  },
};
