import { $locale } from "./words";
import { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { useDismiss, inWindow } from "./a11y";
import { api } from "./api";
import { useDashboard } from "./DashboardContext";
import { pickedText } from "./widgetSource";
import { displayNames } from "./charts/SavedChart";
import { plainName } from "./plainName";
import Slicer from "./filters/Slicer";
import { EMPTY, optionText, shownAs } from "./filters/words";
import { inStrip } from "./filters/onPage";

/**
 * Global filter bar rendered above the dashboard canvas.
 * Supports: dropdown, multi_select, date_range, text, number_range, schema.
 */

// Shared cache for options_sql results, keyed by SQL string: { opts, at }.
// Entries go stale after a minute, so values that reach the warehouse later
// show up the next time the filter loads instead of only after a page reload.
const _optionsSqlCache = new Map();
const OPTIONS_TTL_MS = 60 * 1000;

export default function DashboardFilterBar() {
  const { dashboard, globalFilters, setFilter, parameters, setParameter, clearCrossFilter, crossFilters, loadFilterOptions, loadChoices, resetFilters } = useDashboard();

  const all = dashboard?.filters || [];
  // The others stand on the page.
  const filters = inStrip(all, dashboard?.widgets);
  const params = dashboard?.settings?.parameters || [];

  // What the column that was pressed is called: its filter's label, or its name in the chart.
  const clickedName = (pressed) => all.find((f) => f.column === pressed.column)?.label
    || plainName(displayNames([pressed.column], dashboard?.widgets?.find((w) => w.id === pressed.sourceWidgetId)?.config, $locale())[0]);

  // Determine if any filter is active
  const hasActiveFilters = useMemo(() => {
    const hasGlobal = Object.values(globalFilters).some(v => v !== null && v !== undefined && v !== "");
    return hasGlobal || crossFilters.length > 0;
  }, [globalFilters, crossFilters]);

  const starts = Object.fromEntries(Object.entries(dashboard?.starts || {}).filter(([, v]) => v !== null));
  const moved = Object.keys(starts).length > 0 && (crossFilters.length > 0 || JSON.stringify(Object.entries(starts).sort()) !== JSON.stringify(Object.entries(globalFilters).sort()));

  if (filters.length === 0 && params.length === 0 && !hasActiveFilters && !moved) return null;

  return (
    <div style={st.bar}>
      {/* Global filters */}
      {filters.map(f => ["buttons", "slider"].includes(shownAs(f)) && loadChoices ? (
        <div key={f.id} style={{ maxWidth: "100%", ...(shownAs(f) === "slider" && { width: 240 }) }}>
          <Slicer filter={f} value={globalFilters[f.column] ?? null} set={(val) => setFilter(f.column, val)} load={() => loadChoices(f)} locale={$locale()} />
        </div>
      ) : (
        <FilterControl key={f.id} filter={f} value={globalFilters[f.column] ?? null} onChange={(val) => setFilter(f.column, val)} loadOptions={loadFilterOptions} />
      ))}

      {/* Parameters */}
      {params.map(p => (
        <ParamControl key={p.name} param={p} value={parameters[p.name] ?? ""} onChange={(val) => setParameter(p.name, val)} />
      ))}

      {/* Cross-filter indicator */}
      {crossFilters.map((pressed) => (
        <div key={`${pressed.sourceWidgetId} ${pressed.column}`} style={st.crossIndicator} title="Pressed in a chart. Everything else follows it">
          <span style={{ fontSize: 11 }}>
            {clickedName(pressed)}: {pickedText(pressed.column, pressed.value)}
          </span>
          <button style={st.clearBtn} onClick={() => clearCrossFilter(pressed.sourceWidgetId, pressed.column)} title="Clear cross-filter">×</button>
        </div>
      ))}

      {/* Reset all filters */}
      {hasActiveFilters && (
        <button style={st.resetAllBtn} onClick={() => resetFilters()} title="Reset all filters">
          Reset all
        </button>
      )}
      {moved && (
        <button style={st.resetAllBtn} onClick={() => resetFilters(true)} title="Set the filters to what the dashboard opens with">
          Back to the start
        </button>
      )}

      {/* Saved views */}
    </div>
  );
}

// ---------- Saved views ----------

/** The choices somebody has kept under a name, in the line over the dashboard. */
export function SavedViews({ showConfirm, buttonStyle }) {
  const { savedViews = [], saveView: onSave, loadView: onLoad, deleteView: onDelete } = useDashboard();
  const [open, setOpen] = useState(false);
  const [naming, setNaming] = useState(false);
  const [viewName, setViewName] = useState("");
  const ref = useRef(null);

  useDismiss(open, () => { setOpen(false); setNaming(false); }, [ref]);

  const handleSave = () => {
    if (viewName.trim()) {
      onSave(viewName.trim());
      setViewName("");
      setNaming(false);
    }
  };

  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button style={buttonStyle} aria-expanded={open} title="Keep the filters and what is pressed under a name" onClick={() => setOpen(prev => !prev)}>
        Views {savedViews.length > 0 && <span style={{ opacity: 0.6 }}>({savedViews.length})</span>}
        <span style={{ fontSize: 10, marginLeft: 4 }}>{open ? "\u25B2" : "\u25BC"}</span>
      </button>
      {open && (
        <div ref={inWindow} className="havn-menu" style={st.viewsDropdown}>
          {savedViews.map(v => (
            <div key={v.id} style={st.viewItem}>
              <button
                style={st.viewNameBtn}
                onClick={() => { onLoad(v.id); setOpen(false); }}
                title={`Load "${v.name}"`}
              >
                {v.name}
              </button>
              <button
                style={st.viewDeleteBtn}
                onClick={async (e) => {
                  e.stopPropagation();
                  // The published page has no app confirm dialog; ask with the
                  // browser's there.
                  const message = `Delete the saved view "${v.name}"?`;
                  const ok = showConfirm ? await showConfirm("Delete view", message, "Delete", true) : window.confirm(message);
                  if (ok) onDelete(v.id);
                }}
                title="Delete view"
                aria-label={`Delete view ${v.name}`}
              >
                ×
              </button>
            </div>
          ))}
          {savedViews.length === 0 && (
            <div style={{ padding: "6px 10px", fontSize: 11, color: "var(--havn-text-secondary)" }}>No saved views</div>
          )}
          <div style={{ borderTop: "1px solid var(--havn-border)", padding: 4 }}>
            {naming ? (
              <div style={{ display: "flex", gap: 4 }}>
                <input
                  style={{ ...st.filterInput, flex: 1, minWidth: 80 }}
                  value={viewName}
                  onChange={(e) => setViewName(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") handleSave(); if (e.key === "Escape") setNaming(false); }}
                  placeholder="View name"
                  autoFocus
                />
                <button style={st.viewSaveConfirmBtn} onClick={handleSave}>Save</button>
              </div>
            ) : (
              <button style={st.viewSaveBtn} onClick={() => setNaming(true)}>
                Save current view
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// ---------- Date preset helpers ----------

function startOfMonth(d) {
  return new Date(d.getFullYear(), d.getMonth(), 1);
}

function startOfQuarter(d) {
  const q = Math.floor(d.getMonth() / 3) * 3;
  return new Date(d.getFullYear(), q, 1);
}

function fmtDate(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function daysAgo(n) {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d;
}

const DATE_PRESETS = [
  { label: "Last 7d", calc: () => ({ from: fmtDate(daysAgo(7)), to: fmtDate(new Date()) }) },
  { label: "Last 30d", calc: () => ({ from: fmtDate(daysAgo(30)), to: fmtDate(new Date()) }) },
  { label: "This month", calc: () => ({ from: fmtDate(startOfMonth(new Date())), to: fmtDate(new Date()) }) },
  { label: "This quarter", calc: () => ({ from: fmtDate(startOfQuarter(new Date())), to: fmtDate(new Date()) }) },
  { label: "YTD", calc: () => ({ from: fmtDate(new Date(new Date().getFullYear(), 0, 1)), to: fmtDate(new Date()) }) },
  { label: "All time", calc: () => null },
];

// ---------- Filter Controls ----------

function FilterControl({ filter, value, onChange, loadOptions }) {
  const [every, setOptions] = useState([]);
  // An empty text cannot be told from having chosen nothing.
  const options = every.filter((o) => o !== "");
  const [optionsError, setOptionsError] = useState(null);
  const [retry, setRetry] = useState(0);
  const cacheRef = useRef(_optionsSqlCache);

  // Load options from SQL (cached) or static list. A published view has no
  // SQL: it asks the server to run the filter's saved options query.
  useEffect(() => {
    let cancelled = false;
    // A failed load used to leave an empty list that looked like "no values".
    const failed = (e) => {
      console.error(`Failed to load options for filter "${filter.label}":`, e);
      if (!cancelled) setOptionsError(e?.message || "Couldn't load the options");
    };
    setOptionsError(null);
    if (loadOptions) {
      if (!filter.has_options && !filter.options) return undefined;
      loadOptions(filter).then(opts => { if (!cancelled) setOptions(opts || []); }).catch(failed);
      return () => { cancelled = true; };
    }
    if (filter.options_sql) {
      const cached = cacheRef.current.get(filter.options_sql);
      if (cached) setOptions(cached.opts);
      if (cached && Date.now() - cached.at < OPTIONS_TTL_MS) return undefined;
      // Missing or stale: (re)load, showing any stale values meanwhile.
      api.runQuery(filter.options_sql).then(result => {
        const opts = (result?.rows || []).map(r => String(r[0] ?? EMPTY));
        cacheRef.current.set(filter.options_sql, { opts, at: Date.now() });
        if (!cancelled) setOptions(opts);
      }).catch(failed);
      return () => { cancelled = true; };
    } else if (filter.options) {
      setOptions(filter.options);
    }
    return undefined;
  }, [filter.options_sql, filter.options, filter.id, filter.has_options, loadOptions, retry]); // eslint-disable-line react-hooks/exhaustive-deps

  const optionsNote = optionsError && (
    <span role="alert" style={st.optionsError} title={optionsError}>
      Options didn't load.{" "}
      <button style={st.optionsRetryBtn} onClick={() => setRetry(n => n + 1)}>Retry</button>
    </span>
  );

  switch (filter.type) {
    case "dropdown":
      return (
        <div style={st.filterGroup}>
          <label style={st.filterLabel}>{filter.label}</label>
          <span style={{ position: "relative", display: "inline-flex" }}>
            <select
              style={st.filterSelect}
              value={value || ""}
              onChange={(e) => onChange(e.target.value || null)}
              aria-label={filter.label}
            >
              <option value="">All</option>
              {options.map(opt => <option key={opt} value={opt}>{optionText($locale(), String(opt))}</option>)}
            </select>
            <span aria-hidden="true" style={st.arrow}>{"\u25BC"}</span>
          </span>
          {optionsNote}
        </div>
      );

    case "multi_select":
      return <MultiSelectFilter filter={filter} options={options} value={value} onChange={onChange} note={optionsNote} />;

    case "date_range":
      return <DateRangeFilter filter={filter} value={value} onChange={onChange} />;

    case "text":
      return (
        <div style={st.filterGroup}>
          <label style={st.filterLabel}>{filter.label}</label>
          <input
            type="text"
            style={st.filterInput}
            placeholder={filter.placeholder || "Search..."}
            value={value || ""}
            onChange={(e) => onChange(e.target.value || null)}
          />
        </div>
      );

    case "number_range":
      return <NumberRangeFilter filter={filter} value={value} onChange={onChange} />;

    case "toggle":
      return (
        <div style={st.filterGroup}>
          <label style={st.filterLabel}>{filter.label}</label>
          <button
            style={{
              ...st.toggleBtn,
              background: value ? "var(--havn-accent)" : "var(--havn-border)",
            }}
            onClick={() => onChange(value ? null : true)}
            title={value ? "On: click to turn off" : "Off: click to turn on"}
          >
            <span style={{
              ...st.toggleKnob,
              transform: value ? "translateX(16px)" : "translateX(0)",
            }} />
          </button>
        </div>
      );

    default:
      return (
        <div style={st.filterGroup}>
          <label style={st.filterLabel}>{filter.label}</label>
          <input
            style={st.filterInput}
            value={value || ""}
            onChange={(e) => onChange(e.target.value || null)}
          />
        </div>
      );
  }
}

// ---------- DateRangeFilter ----------

function DateRangeFilter({ filter, value, onChange }) {
  const from = value?.from || "";
  const to = value?.to || "";

  const handleFrom = useCallback((e) => {
    const v = e.target.value;
    if (!v && !to) { onChange(null); return; }
    onChange({ from: v || "", to });
  }, [to, onChange]);

  const handleTo = useCallback((e) => {
    const v = e.target.value;
    if (!v && !from) { onChange(null); return; }
    onChange({ from, to: v || "" });
  }, [from, onChange]);

  const applyPreset = useCallback((preset) => {
    const result = preset.calc();
    onChange(result);
  }, [onChange]);

  return (
    <div style={st.filterGroup}>
      <label style={st.filterLabel}>{filter.label}</label>
      <div style={st.datePresets}>
        {DATE_PRESETS.map(p => (
          <button
            key={p.label}
            style={{
              ...st.presetPill,
              ...(isPresetActive(p, value) ? st.presetPillActive : {}),
            }}
            onClick={() => applyPreset(p)}
          >
            {p.label}
          </button>
        ))}
      </div>
      <div style={st.dateRow}>
        <input
          type="date"
          style={{ ...st.filterInput, minWidth: 120 }}
          value={from}
          onChange={handleFrom}
          placeholder="From"
          aria-label={`${filter.label} from`}
        />
        <span style={{ fontSize: 11, color: "var(--havn-text-secondary)" }}>/</span>
        <input
          type="date"
          style={{ ...st.filterInput, minWidth: 120 }}
          value={to}
          onChange={handleTo}
          placeholder="To"
          aria-label={`${filter.label} to`}
        />
      </div>
    </div>
  );
}

function isPresetActive(preset, value) {
  const calc = preset.calc();
  if (!calc) return value == null;
  if (!value) return false;
  return calc && calc.from === value.from && calc.to === value.to;
}

// ---------- MultiSelectFilter ----------

function MultiSelectFilter({ filter, options, value, onChange, note }) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const ref = useRef(null);
  const selected = Array.isArray(value) ? value : [];
  const showSearch = options.length > 10;
  const filteredOptions = showSearch && search
    ? options.filter(o => optionText($locale(), String(o)).toLowerCase().includes(search.toLowerCase()))
    : options;

  useDismiss(open, () => setOpen(false), [ref]);

  const toggle = useCallback((opt) => {
    let next;
    if (selected.includes(opt)) {
      next = selected.filter(v => v !== opt);
    } else {
      next = [...selected, opt];
    }
    onChange(next.length === 0 ? null : next);
  }, [selected, onChange]);

  const selectAll = useCallback(() => {
    onChange(null);
    setOpen(false);
  }, [onChange]);

  const label = !value || selected.length === 0
    ? "All"
    : selected.length === 1
      ? optionText($locale(), String(selected[0]))
      : `${selected.length} selected`;

  return (
    <div style={st.filterGroup}>
      <label style={st.filterLabel}>{filter.label}</label>
      <div ref={ref} style={{ position: "relative" }}>
        <button
          style={st.multiSelectBtn}
          onClick={() => setOpen(prev => !prev)}
          title={selected.map((v) => optionText($locale(), String(v))).join(", ") || "All"}
        >
          <span style={st.multiSelectLabel}>{label}</span>
          <span aria-hidden="true" style={st.arrow}>{open ? "\u25B2" : "\u25BC"}</span>
        </button>
        {open && (
          <div ref={inWindow} className="havn-menu" style={st.multiSelectPopover}>
            {showSearch && (
              <input
                type="text"
                style={{ ...st.filterInput, margin: 4, minWidth: 0, width: "calc(100% - 8px)", fontSize: 11 }}
                placeholder="Search..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                autoFocus
              />
            )}
            <button style={st.multiSelectAllBtn} onClick={selectAll}>
              Select all ({options.length})
            </button>
            <div style={st.multiSelectList}>
              {filteredOptions.map(opt => (
                <label key={opt} style={st.multiSelectOption}>
                  <input
                    type="checkbox"
                    checked={selected.includes(opt)}
                    onChange={() => toggle(opt)}
                    style={{ marginRight: 6 }}
                  />
                  <span style={{ fontSize: 12 }}>{optionText($locale(), String(opt))}</span>
                </label>
              ))}
              {filteredOptions.length === 0 && (
                <span style={{ fontSize: 11, color: "var(--havn-text-secondary)", padding: 4 }}>No matches</span>
              )}
            </div>
          </div>
        )}
      </div>
      {note}
    </div>
  );
}

// ---------- NumberRangeFilter ----------

function NumberRangeFilter({ filter, value, onChange }) {
  const min = value?.min ?? "";
  const max = value?.max ?? "";

  const handleMin = useCallback((e) => {
    const raw = e.target.value;
    const v = raw === "" ? null : Number(raw);
    const newMax = max === "" ? null : max;
    if (v == null && newMax == null) { onChange(null); return; }
    onChange({ min: v, max: newMax });
  }, [max, onChange]);

  const handleMax = useCallback((e) => {
    const raw = e.target.value;
    const v = raw === "" ? null : Number(raw);
    const newMin = min === "" ? null : min;
    if (v == null && newMin == null) { onChange(null); return; }
    onChange({ min: newMin, max: v });
  }, [min, onChange]);

  return (
    <div style={st.filterGroup}>
      <label style={st.filterLabel}>{filter.label}</label>
      <div style={st.numberRow}>
        <input
          type="number"
          style={{ ...st.filterInput, width: 80, minWidth: 60 }}
          placeholder="Min"
          value={min ?? ""}
          onChange={handleMin}
        />
        <span style={{ fontSize: 11, color: "var(--havn-text-secondary)" }}>/</span>
        <input
          type="number"
          style={{ ...st.filterInput, width: 80, minWidth: 60 }}
          placeholder="Max"
          value={max ?? ""}
          onChange={handleMax}
        />
      </div>
    </div>
  );
}

// ---------- ParamControl (unchanged) ----------

function ParamControl({ param, value, onChange }) {
  return (
    <div style={st.filterGroup}>
      <label style={st.filterLabel}>{param.label || param.name}</label>
      {param.type === "date" ? (
        <input type="date" style={st.filterInput} value={value || ""} onChange={(e) => onChange(e.target.value)} aria-label={param.label || param.name} />
      ) : param.type === "number" ? (
        <input type="number" style={{ ...st.filterInput, width: 80 }} value={value || ""} onChange={(e) => onChange(e.target.value)} aria-label={param.label || param.name} />
      ) : (
        <input style={st.filterInput} value={value || ""} onChange={(e) => onChange(e.target.value)} placeholder={param.name} aria-label={param.label || param.name} />
      )}
    </div>
  );
}

// ---------- Styles ----------

const st = {
  bar: {
    display: "flex",
    alignItems: "flex-end",
    gap: 12,
    padding: "8px 16px",
    borderBottom: "1px solid var(--havn-border)",
    flexShrink: 0,
    flexWrap: "wrap",
    background: "var(--havn-bg)",
  },
  filterGroup: {
    display: "flex",
    flexDirection: "column",
    gap: 2,
  },
  filterLabel: {
    fontSize: 10,
    fontWeight: 600,
    color: "var(--havn-text-secondary)",
    textTransform: "uppercase",
    letterSpacing: 0.3,
  },
  // Every control in the bar is as high, and the two that open a list have the same arrow.
  arrow: { position: "absolute", right: 8, top: "50%", transform: "translateY(-50%)", fontSize: 9, pointerEvents: "none", color: "var(--havn-text-secondary)" },
  filterSelect: {
    height: 28,
    boxSizing: "border-box",
    appearance: "none",
    padding: "4px 24px 4px 8px",
    border: "1px solid var(--havn-border)",
    borderRadius: 4,
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    color: "var(--havn-text)",
    fontSize: 12,
    outline: "none",
    minWidth: 100,
  },
  filterInput: {
    height: 28,
    boxSizing: "border-box",
    padding: "4px 8px",
    border: "1px solid var(--havn-border)",
    borderRadius: 4,
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    color: "var(--havn-text)",
    fontSize: 12,
    outline: "none",
    minWidth: 100,
  },
  crossIndicator: {
    display: "flex",
    alignItems: "center",
    gap: 6,
    padding: "4px 10px",
    background: "var(--havn-accent)",
    color: "var(--havn-on-accent)",
    borderRadius: 12,
    fontSize: 12,
  },
  clearBtn: {
    background: "none",
    border: "none",
    color: "var(--havn-on-accent)",
    cursor: "pointer",
    fontSize: 16,
    padding: "0 2px",
    lineHeight: 1,
    opacity: 0.8,
  },
  optionsError: {
    fontSize: 10,
    color: "var(--havn-red)",
  },
  optionsRetryBtn: {
    background: "none",
    border: "none",
    padding: 0,
    fontSize: 10,
    color: "var(--havn-accent)",
    cursor: "pointer",
    textDecoration: "underline",
  },

  // Date range
  datePresets: {
    display: "flex",
    gap: 3,
    flexWrap: "wrap",
    marginBottom: 2,
  },
  presetPill: {
    padding: "1px 7px",
    fontSize: 10,
    border: "1px solid var(--havn-border)",
    borderRadius: 10,
    background: "transparent",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    whiteSpace: "nowrap",
    lineHeight: "18px",
  },
  presetPillActive: {
    background: "var(--havn-accent)",
    color: "var(--havn-on-accent)",
    border: "1px solid var(--havn-accent)",
  },
  dateRow: {
    display: "flex",
    alignItems: "center",
    gap: 4,
  },

  // Number range
  numberRow: {
    display: "flex",
    alignItems: "center",
    gap: 4,
  },

  // Multi-select
  multiSelectBtn: {
    display: "flex",
    alignItems: "center",
    height: 28,
    boxSizing: "border-box",
    padding: "4px 24px 4px 8px",
    border: "1px solid var(--havn-border)",
    borderRadius: 4,
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    color: "var(--havn-text)",
    fontSize: 12,
    cursor: "pointer",
    minWidth: 100,
    outline: "none",
  },
  multiSelectLabel: {
    flex: 1,
    textAlign: "left",
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  },
  multiSelectPopover: {
    position: "absolute",
    top: "100%",
    left: 0,
    zIndex: 100,
    marginTop: 2,
    minWidth: 160,
    maxHeight: 240,
    border: "1px solid var(--havn-border)",
    borderRadius: 4,
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    boxShadow: "0 4px 12px rgba(0,0,0,0.15)",
    display: "flex",
    flexDirection: "column",
  },
  multiSelectAllBtn: {
    padding: "4px 8px",
    fontSize: 11,
    border: "none",
    borderBottom: "1px solid var(--havn-border)",
    background: "transparent",
    color: "var(--havn-accent)",
    cursor: "pointer",
    textAlign: "left",
  },
  multiSelectList: {
    overflowY: "auto",
    padding: 4,
    display: "flex",
    flexDirection: "column",
    gap: 1,
  },
  multiSelectOption: {
    display: "flex",
    alignItems: "center",
    padding: "3px 4px",
    borderRadius: 3,
    cursor: "pointer",
    fontSize: 12,
  },

  // Toggle
  toggleBtn: {
    width: 36,
    height: 20,
    borderRadius: 10,
    border: "none",
    cursor: "pointer",
    position: "relative",
    padding: 2,
    transition: "background 0.15s",
  },
  toggleKnob: {
    display: "block",
    width: 16,
    height: 16,
    borderRadius: "50%",
    background: "#fff",
    transition: "transform 0.15s",
    boxShadow: "0 1px 2px rgba(0,0,0,0.2)",
  },

  // Reset all button
  resetAllBtn: {
    background: "none",
    border: "none",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    fontSize: 11,
    padding: "4px 8px",
    alignSelf: "flex-end",
    textDecoration: "underline",
    opacity: 0.8,
  },

  // Saved views
  viewsDropdown: {
    position: "absolute",
    top: "100%",
    right: 0,
    zIndex: 100,
    marginTop: 2,
    width: 240,
    maxHeight: 280,
    border: "1px solid var(--havn-border)",
    borderRadius: 4,
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    boxShadow: "0 4px 12px rgba(0,0,0,0.15)",
    display: "flex",
    flexDirection: "column",
    overflow: "hidden",
  },
  viewItem: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    padding: "0 4px",
    borderBottom: "1px solid var(--havn-border)",
  },
  viewNameBtn: {
    flex: 1,
    background: "none",
    border: "none",
    color: "var(--havn-text)",
    cursor: "pointer",
    padding: "6px 6px",
    fontSize: 12,
    textAlign: "left",
  },
  viewDeleteBtn: {
    background: "none",
    border: "none",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    fontSize: 14,
    padding: "2px 4px",
    opacity: 0.6,
  },
  viewSaveBtn: {
    width: "100%",
    background: "none",
    border: "none",
    color: "var(--havn-accent)",
    cursor: "pointer",
    padding: "6px 8px",
    fontSize: 12,
    textAlign: "left",
  },
  viewSaveConfirmBtn: {
    padding: "4px 8px",
    border: "1px solid var(--havn-accent)",
    borderRadius: 4,
    background: "var(--havn-accent)",
    color: "var(--havn-on-accent)",
    fontSize: 11,
    cursor: "pointer",
    whiteSpace: "nowrap",
  },
};
