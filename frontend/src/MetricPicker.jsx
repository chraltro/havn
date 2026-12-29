import React from "react";

/*
 * The figures of `metrics/` in the widget editor. A widget keeps the name of
 * the figure and how it is split; the server reads the rest from the file each
 * time, so the widget follows when the figure is changed there.
 */

const STEPS = ["day", "week", "month", "quarter", "year"];

const words = (name) => String(name).replace(/_/g, " ").replace(/^./, (ch) => ch.toUpperCase());

/** What a figure is called: its label, or its name in words. */
export const metricName = (m) => m?.label || words(m?.name ?? "");

/** How a figure is split until somebody chooses: per month, or by the first name it can be split by. */
export const usualSplit = (m) => (m.time_dimension ? { dimensions: [], grain: "month" } : { dimensions: m.dimensions.slice(0, 1), grain: null });

/** The figures that hold what is searched for, in their name, label or description. */
export function metricsFound(metrics, term) {
  const asked = term.trim().toLowerCase();
  return asked ? metrics.filter((m) => [m.name, m.label, m.description, m.model].some((t) => String(t || "").toLowerCase().includes(asked))) : metrics;
}

export function MetricList({ metrics, chosen, onChoose, tr, st }) {
  if (!metrics.length) return <div style={st.emptyMsg}>{tr("No metrics found")}</div>;
  return (
    <div>
      {metrics.map((m) => (
        <button key={m.name} type="button" aria-pressed={chosen === m.name} title={m.description || undefined}
          style={{ ...st.tableItem, ...(chosen === m.name ? st.tableItemActive : {}) }} onClick={() => onChoose(m)}>
          <span aria-hidden="true" style={st.tableIcon}>Σ</span>
          {metricName(m)}
        </button>
      ))}
    </div>
  );
}

export function MetricSplit({ metric, spec, setSpec, tr, st }) {
  const { dimensions = [], grain = null } = spec || usualSplit(metric);
  // The simple view draws one split beside the time, so there is one to choose.
  const by = dimensions[0] || "";
  return (
    <div style={st.formSection}>
      <div style={st.formLabel}>{metricName(metric)}</div>
      {metric.description && <p style={{ ...st.linkedNote, borderBottom: "none", padding: "0 0 8px" }}>{metric.description}</p>}
      {metric.time_dimension && (
        <>
          <div style={{ ...st.formLabel, marginTop: 4 }}>{tr("Per")}</div>
          <div style={st.limitRow}>
            {[...STEPS, null].map((step) => (
              <button key={step || "none"} type="button" aria-pressed={grain === step} style={{ ...st.limitBtn, ...(grain === step ? st.limitBtnActive : {}) }}
                onClick={() => setSpec({ dimensions, grain: step })}>{step ? tr(step.replace(/^./, (ch) => ch.toUpperCase())) : tr("No dates")}</button>
            ))}
          </div>
        </>
      )}
      {metric.dimensions.length > 0 && (
        <>
          <div style={{ ...st.formLabel, marginTop: 10 }}>{tr("Split by")}</div>
          <div style={st.limitRow}>
            {["", ...metric.dimensions].map((d) => (
              <button key={d} type="button" aria-pressed={by === d} style={{ ...st.limitBtn, ...(by === d ? st.limitBtnActive : {}) }}
                onClick={() => setSpec({ dimensions: d ? [d] : [], grain })}>{d ? words(d) : tr("Nothing")}</button>
            ))}
          </div>
        </>
      )}
      <p style={{ ...st.linkedNote, borderBottom: "none", padding: "8px 0 0" }}>{tr("Follows the file: when the figure is changed in {file}, it is changed here.", { file: metric.source_path || "metrics/" })}</p>
    </div>
  );
}
