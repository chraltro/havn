import React, { useEffect, useMemo, useRef, useState } from "react";
import Chart from "./charts/Chart";
import { analyzeColumns, detectBestChart, pivotByColor, splitBy } from "./charts/columns";
import { png, svgMarkup } from "./charts/export";
import { PALETTES } from "./charts/style";
import { CHART_TYPES } from "./charts/types";

const TYPES = CHART_TYPES.filter((t) => t.group === "Basic");
const PIES = new Set(["pie", "donut"]);

function ChartIcon({ type }) {
  const p = { width: 16, height: 14, viewBox: "0 0 16 14", fill: "currentColor", style: { display: "block" } };
  switch (type) {
    case "bar":
      return <svg {...p}><rect x="1" y="6" width="3" height="8" rx="0.5" /><rect x="6.5" y="2" width="3" height="12" rx="0.5" /><rect x="12" y="4" width="3" height="10" rx="0.5" /></svg>;
    case "line":
      return <svg {...p} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="1,10 5,4 9,8 15,2" /></svg>;
    case "area":
      return <svg {...p}><path d="M1,10 L5,4 L9,8 L15,2 L15,14 L1,14 Z" opacity="0.3" /><polyline points="1,10 5,4 9,8 15,2" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>;
    case "scatter":
      return <svg {...p}><circle cx="3" cy="10" r="1.5" /><circle cx="6" cy="5" r="1.5" /><circle cx="10" cy="8" r="1.5" /><circle cx="13" cy="3" r="1.5" /></svg>;
    case "pie":
      return <svg {...p} viewBox="0 0 16 16"><path d="M8,8 L8,1 A7,7 0 1,1 2,11 Z" opacity="0.7" /><path d="M8,8 L2,11 A7,7 0 0,1 8,1 Z" opacity="0.3" /></svg>;
    case "donut":
      return <svg {...p} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="3"><path d="M8,1 A7,7 0 1,1 2,11" opacity="0.7" /><path d="M2,11 A7,7 0 0,1 8,1" opacity="0.3" /></svg>;
    case "hbar":
      return <svg {...p}><rect x="0" y="1" width="10" height="3" rx="0.5" /><rect x="0" y="5.5" width="14" height="3" rx="0.5" /><rect x="0" y="10" width="8" height="3" rx="0.5" /></svg>;
    case "stacked":
      return <svg {...p}><rect x="1" y="5" width="3" height="4" opacity="0.7" /><rect x="1" y="9" width="3" height="5" opacity="0.35" /><rect x="6.5" y="2" width="3" height="5" opacity="0.7" /><rect x="6.5" y="7" width="3" height="7" opacity="0.35" /><rect x="12" y="3" width="3" height="4" opacity="0.7" /><rect x="12" y="7" width="3" height="7" opacity="0.35" /></svg>;
    case "stacked100":
      return <svg {...p}><rect x="1" y="0" width="3" height="6" opacity="0.7" /><rect x="1" y="6" width="3" height="8" opacity="0.35" /><rect x="6.5" y="0" width="3" height="8" opacity="0.7" /><rect x="6.5" y="8" width="3" height="6" opacity="0.35" /><rect x="12" y="0" width="3" height="5" opacity="0.7" /><rect x="12" y="5" width="3" height="9" opacity="0.35" /></svg>;
    case "grouped":
      return <svg {...p}><rect x="0.5" y="5" width="3" height="9" opacity="0.7" /><rect x="3.5" y="8" width="3" height="6" opacity="0.35" /><rect x="9.5" y="1" width="3" height="13" opacity="0.7" /><rect x="12.5" y="6" width="3" height="8" opacity="0.35" /></svg>;
    case "stacked_area":
      return <svg {...p}><path d="M1,7 L6,3 L10,5 L15,1 L15,8 L10,10 L6,8 L1,11 Z" opacity="0.7" /><path d="M1,11 L6,8 L10,10 L15,8 L15,14 L1,14 Z" opacity="0.35" /></svg>;
    default:
      return null;
  }
}

function save(blob, name) {
  const a = document.createElement("a");
  a.download = name;
  a.href = URL.createObjectURL(blob);
  a.click();
  URL.revokeObjectURL(a.href);
}

/** Saves the chart as it looks on the page, theme colours and legend included. */
async function exportChart(svg, format) {
  if (!svg) return;
  const keys = [...svg.closest(".hv-chart").querySelectorAll(".hv-keys li")].map((li) => ({
    name: li.querySelector(".hv-key-name").textContent,
    color: li.querySelector(".hv-key").style.background,
  }));
  if (format === "svg") save(new Blob([svgMarkup(svg, keys).text], { type: "image/svg+xml" }), "chart.svg");
  else save(await png(svg, keys), "chart.png");
}

/**
 * A chart of a query result. On its own it has a toolbar for the type, the
 * columns and saving a picture; `compact` leaves the chart alone. With `wide`
 * every column after the first is a series.
 */
export default function ChartPanel({ columns, rows, forcedType, compact, wide, onDataClick, config }) {
  const best = useMemo(() => {
    const found = detectBestChart(analyzeColumns(columns, rows), rows.length);
    return wide ? { ...found, x: 0, y: columns.slice(1).map((_, i) => i + 1) } : found;
  }, [columns, rows, wide]);
  const [chosen, setChosen] = useState({});
  const svg = useRef(null);
  // What was chosen for one result says nothing about the next.
  useEffect(() => setChosen({}), [columns, rows]);

  // A single row has one number to show, and a column is the plainest way here.
  const type = chosen.type ?? forcedType ?? (best.type === "kpi" ? "bar" : best.type);
  const pick = wide || chosen.x !== undefined || chosen.y !== undefined;
  const x = chosen.x ?? best.x;
  const y = useMemo(() => chosen.y ?? best.y.filter((i) => i !== x), [chosen.y, best, x]);

  // A row per month and category becomes a line per category.
  const split = useMemo(
    () => (wide || y.length > 1 ? null : pivotByColor(columns, rows, splitBy(type, columns, rows, pick && y.length ? { x: columns[x], y: columns[y[0]] } : null))),
    [wide, type, columns, rows, pick, x, y],
  );

  if (columns.length === 0 || rows.length === 0 || (columns.length < 2 && best.type !== "histogram")) {
    return <div style={st.empty}>Need at least 2 columns and 1 row to chart.</div>;
  }
  return (
    <div style={st.container}>
      {!compact && <Toolbar columns={columns} rows={rows} type={type} x={x} y={y} choose={(more) => setChosen({ ...chosen, ...more })} onExport={(format) => exportChart(svg.current, format)} />}
      <div style={compact ? st.area : { ...st.area, padding: "12px 16px" }}>
        <Chart type={type} columns={split?.columns ?? columns} rows={split?.rows ?? rows} x={split ? 0 : pick ? x : undefined} y={split ? split.columns.slice(1).map((_, i) => i + 1) : pick && y.length ? y : undefined} config={config} onPick={onDataClick} height={80} fill svg={svg} />
      </div>
    </div>
  );
}

function Menu({ label, button, children, right }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return;
    const away = (e) => !ref.current?.contains(e.target) && setOpen(false);
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  return (
    <div ref={ref} style={{ position: "relative", marginLeft: right ? "auto" : undefined }}>
      <button onClick={() => setOpen(!open)} style={right ? st.exportBtn : st.addBtn} aria-label={label} title={label} aria-expanded={open}>
        {button}
      </button>
      {open && (
        <div style={right ? { ...st.dropdown, right: 0, left: "auto" } : st.dropdown}>
          {children.map(({ name, act }) => (
            <button
              key={name}
              style={st.dropdownItem}
              onClick={() => {
                act();
                setOpen(false);
              }}
              onMouseEnter={(e) => (e.currentTarget.style.background = "var(--havn-btn-bg)")}
              onMouseLeave={(e) => (e.currentTarget.style.background = "none")}
            >
              {name}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function Column({ label, columns, value, onChange }) {
  return (
    <label style={st.axisGroup}>
      <span style={st.axisLabel}>{label}</span>
      <select value={value} onChange={(e) => onChange(Number(e.target.value))} style={st.select}>
        {columns.map((c, i) => (
          <option key={i} value={i}>
            {c}
          </option>
        ))}
      </select>
    </label>
  );
}

function Toolbar({ columns, rows, type, x, y, choose, onExport }) {
  const free = useMemo(() => analyzeColumns(columns, rows).filter((c) => c.isNumeric && !y.includes(c.index) && c.index !== x), [columns, rows, x, y]);
  return (
    <div style={st.toolbar}>
      <div style={st.typeGroup}>
        {TYPES.map((t) => (
          <button key={t.id} onClick={() => choose({ type: t.id })} title={t.label} aria-pressed={type === t.id} style={type === t.id ? st.typeBtnActive : st.typeBtn}>
            <ChartIcon type={t.id} />
          </button>
        ))}
      </div>
      <div style={st.sep} />
      {PIES.has(type) ? (
        <>
          <Column label="Label" columns={columns} value={x} onChange={(i) => choose({ x: i, y })} />
          <Column label="Value" columns={columns} value={y[0]} onChange={(i) => choose({ x, y: [i] })} />
        </>
      ) : (
        <>
          <Column label="X" columns={columns} value={x} onChange={(i) => choose({ x: i, y: y.filter((c) => c !== i) })} />
          <div style={st.axisGroup}>
            <span style={st.axisLabel}>Y</span>
            {y.map((ci, i) => (
              <span key={ci} style={st.yTag}>
                <span style={{ ...st.yTagDot, background: y.length === 1 ? "var(--havn-accent)" : (PALETTES.default[i] ?? "var(--hv-rest)") }} />
                {columns[ci]}
                {y.length > 1 && (
                  <button onClick={() => choose({ x, y: y.filter((c) => c !== ci) })} style={st.yTagClose} aria-label={`Remove ${columns[ci]} from Y axis`} title="Remove">
                    &times;
                  </button>
                )}
              </span>
            ))}
            {free.length > 0 && (
              <Menu label="Add Y column" button="+">
                {free.map((c) => ({ name: c.name, act: () => choose({ x, y: [...y, c.index] }) }))}
              </Menu>
            )}
          </div>
        </>
      )}
      <Menu
        right
        label="Export chart"
        button={
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
            <path d="M7 2v8M4 7l3 3 3-3M2 12h10" />
          </svg>
        }
      >
        {[
          { name: "Download PNG", act: () => onExport("png") },
          { name: "Download SVG", act: () => onExport("svg") },
        ]}
      </Menu>
    </div>
  );
}

const st = {
  container: {
    display: "flex",
    flexDirection: "column",
    height: "100%",
    overflow: "hidden",
  },
  empty: {
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    height: "100%",
    color: "var(--havn-text-dim)",
    fontSize: "13px",
  },
  toolbar: {
    display: "flex",
    alignItems: "center",
    gap: "8px",
    padding: "6px 10px",
    borderBottom: "1px solid var(--havn-border)",
    background: "var(--havn-bg-secondary)",
    flexShrink: 0,
    flexWrap: "wrap",
    minHeight: "36px",
  },
  typeGroup: {
    display: "flex",
    gap: "1px",
    background: "var(--havn-border)",
    borderRadius: "var(--havn-radius-lg)",
    overflow: "hidden",
  },
  typeBtn: {
    padding: "5px 8px",
    background: "var(--havn-btn-bg)",
    border: "none",
    color: "var(--havn-text-dim)",
    cursor: "pointer",
    display: "flex",
    alignItems: "center",
  },
  typeBtnActive: {
    padding: "5px 8px",
    background: "var(--havn-bg)",
    border: "none",
    color: "var(--havn-accent)",
    cursor: "pointer",
    display: "flex",
    alignItems: "center",
  },
  sep: {
    width: "1px",
    height: "20px",
    background: "var(--havn-border)",
    flexShrink: 0,
  },
  axisGroup: {
    display: "flex",
    alignItems: "center",
    gap: "4px",
  },
  axisLabel: {
    fontSize: "10px",
    fontWeight: 600,
    color: "var(--havn-text-dim)",
    textTransform: "uppercase",
    letterSpacing: "0.5px",
    flexShrink: 0,
  },
  select: {
    padding: "3px 6px",
    background: "var(--havn-bg-tertiary)",
    border: "1px solid var(--havn-border-light)",
    borderRadius: "var(--havn-radius)",
    color: "var(--havn-text)",
    fontSize: "11px",
    fontFamily: "var(--havn-font-mono)",
    maxWidth: "140px",
  },
  yTag: {
    display: "inline-flex",
    alignItems: "center",
    gap: "4px",
    padding: "2px 8px 2px 4px",
    background: "var(--havn-bg-tertiary)",
    border: "1px solid var(--havn-border-light)",
    borderRadius: "var(--havn-radius)",
    fontSize: "11px",
    fontFamily: "var(--havn-font-mono)",
    color: "var(--havn-text)",
  },
  yTagDot: {
    width: "6px",
    height: "6px",
    borderRadius: "50%",
    flexShrink: 0,
  },
  yTagClose: {
    background: "none",
    border: "none",
    color: "var(--havn-text-dim)",
    cursor: "pointer",
    fontSize: "14px",
    lineHeight: 1,
    padding: "0 0 0 2px",
  },
  addBtn: {
    padding: "2px 8px",
    background: "var(--havn-btn-bg)",
    border: "1px solid var(--havn-border-light)",
    borderRadius: "var(--havn-radius)",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    fontSize: "12px",
    fontWeight: 600,
  },
  exportBtn: {
    padding: "4px 8px",
    background: "var(--havn-btn-bg)",
    border: "1px solid var(--havn-btn-border)",
    borderRadius: "var(--havn-radius)",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    display: "flex",
    alignItems: "center",
  },
  dropdown: {
    position: "absolute",
    top: "100%",
    left: 0,
    marginTop: "4px",
    background: "var(--havn-bg-secondary)",
    border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius)",
    zIndex: 100,
    minWidth: "120px",
    boxShadow: "0 4px 16px rgba(0,0,0,0.3)",
    overflow: "hidden",
  },
  dropdownItem: {
    display: "block",
    width: "100%",
    padding: "6px 12px",
    background: "none",
    border: "none",
    borderBottom: "1px solid var(--havn-border)",
    color: "var(--havn-text)",
    cursor: "pointer",
    fontSize: "12px",
    fontFamily: "var(--havn-font-mono)",
    textAlign: "left",
    whiteSpace: "nowrap",
  },
  area: { flex: 1, minHeight: 0, display: "flex", flexDirection: "column" },
};
