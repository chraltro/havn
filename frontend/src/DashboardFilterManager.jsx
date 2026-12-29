import React, { useCallback, useState, useEffect } from "react";
import { api } from "./api";
import { useDashboard } from "./DashboardContext";
import FocusTrap from "./FocusTrap";
import ColumnPicker from "./ColumnPicker";
import { tableInValues, valuesOf } from "./columnChoices";
import { plainName } from "./plainName";
import FilterPlace from "./filters/FilterPlace";

const LISTS = ["dropdown", "multi_select"];

/**
 * Filter management modal — add, edit, remove dashboard-level filters.
 * Each filter has: id, label, type, column, options_sql (optional).
 */

const FILTER_TYPES = [
  { value: "dropdown", label: "Dropdown", desc: "Single-select from values" },
  { value: "multi_select", label: "Multi-select", desc: "Check multiple values" },
  { value: "date_range", label: "Date range", desc: "From/to with presets" },
  { value: "text", label: "Text search", desc: "Free-text filter" },
  { value: "number_range", label: "Number range", desc: "Min/max numeric" },
  { value: "toggle", label: "Toggle", desc: "On/off boolean switch" },
];

const blank = () => ({ id: `filter_${Date.now()}`, label: "", type: "dropdown", column: "", options_sql: "" });
/** One nobody has filled in yet is no filter. */
const filledIn = (filters) => filters.filter((f) => f.column || f.label || f.options_sql);

/** `withNew` opens it with a filter to fill in, and `open` says which one it is opened for. A new one stands on `pageId`. */
export default function DashboardFilterManager({ onClose, withNew, open, pageId, showConfirm }) {
  const { dashboard, saveDashboard } = useDashboard();
  const [filters, setFilters] = useState(() => [...(dashboard?.filters || []), ...(withNew ? [{ ...blank(), place: "page", page_id: pageId ?? null }] : [])]);
  const [allColumns, setAllColumns] = useState([]);
  const [used, setUsed] = useState([]);
  const [saving, setSaving] = useState(false);
  const opened = useCallback((el) => el?.scrollIntoView?.({ block: "nearest" }), []);
  const [saveError, setSaveError] = useState(null);

  // Load all warehouse columns for the column picker
  useEffect(() => {
    api.getAutocomplete().then(data => {
      setAllColumns(data?.columns || []);
    }).catch(() => {});
    if (dashboard?.id) api.getStandingStill?.(dashboard.id).then((r) => setUsed(r?.reads || [])).catch(() => {});
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  function addFilter() {
    setFilters(prev => [...prev, blank()]);
  }

  function updateFilter(index, updates) {
    setFilters(prev => prev.map((f, i) => i === index ? { ...f, ...updates } : f));
  }

  function removeFilter(index) {
    setFilters(prev => prev.filter((_, i) => i !== index));
  }

  function moveFilter(index, dir) {
    setFilters(prev => {
      const next = [...prev];
      const target = index + dir;
      if (target < 0 || target >= next.length) return next;
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  }

  async function requestClose() {
    if (JSON.stringify(filledIn(filters)) !== JSON.stringify(dashboard?.filters || [])) {
      const message = "Discard your changes to the filters?";
      if (!(showConfirm ? await showConfirm("Discard changes", message, "Discard", true) : window.confirm(message))) return;
    }
    onClose();
  }

  async function handleSave() {
    if (saving) return;
    const valid = filledIn(filters);
    const unfinished = valid.find((f) => !f.column || !f.label);
    if (unfinished) {
      setSaveError(unfinished.column ? `Give the filter on ${unfinished.column} a label.` : `Choose a column for the filter "${unfinished.label}".`);
      return;
    }
    setSaving(true);
    setSaveError(null);
    const ok = await saveDashboard({ filters: valid });
    setSaving(false);
    // On failure stay open: closing would throw the edits away.
    if (ok) {
      onClose();
      // One that has just been put on the page stands last on it.
      const [put] = valid.filter((f) => f.place === "page").slice(-1);
      if (put) requestAnimationFrame(() => document.querySelector(`[data-filter="${CSS.escape(put.id)}"]`)?.scrollIntoView?.({ block: "center" }));
    }
    else setSaveError("Filters not saved. Your edits are still here; try again.");
  }

  /** Where the filter's values come from. One saved before the table was kept says it in its query. */
  const tableFor = (f) => f.table || tableInValues(f.options_sql, f.column);

  // The label and the values follow the column until somebody writes their own.
  function pickColumn(index, { table, name }) {
    const f = filters[index];
    const updates = { table, column: name };
    if (!f.label || (f.column && f.label === plainName(f.column))) updates.label = plainName(name);
    if (LISTS.includes(f.type) && (!f.options_sql || tableInValues(f.options_sql, f.column))) updates.options_sql = valuesOf(table, name);
    updateFilter(index, updates);
  }

  function pickType(index, type) {
    const f = filters[index];
    const table = tableFor(f);
    updateFilter(index, { type, start: null, ...(LISTS.includes(type) && !f.options_sql && table ? { options_sql: valuesOf(table, f.column) } : {}) });
  }

  return (
    <FocusTrap
      labelledBy="havn-filter-manager-title"
      style={st.overlay}
      onClick={(e) => e.target === e.currentTarget && requestClose()}
      onEscape={requestClose}
    >
      <div style={st.panel}>
        <div style={st.header}>
          <h3 id="havn-filter-manager-title" style={st.heading}>Manage Filters</h3>
          <button style={st.closeBtn} onClick={requestClose} aria-label="Close">×</button>
        </div>

        <div style={st.body}>
          {filters.length === 0 && (
            <div style={st.empty}>
              <div style={{ fontSize: 14, color: "var(--havn-text-secondary)" }}>
                No filters yet. Add a filter to let users slice dashboard data.
              </div>
            </div>
          )}

          {filters.map((f, i) => (
            <div key={f.id || i} ref={f.id === open ? opened : undefined} style={f.id === open ? { ...st.filterCard, borderColor: "var(--havn-accent)" } : st.filterCard}>
              <div style={st.filterRow}>
                <div style={{ flex: 1 }}>
                  <label style={st.fieldLabel}>Label</label>
                  <input
                    style={st.input}
                    value={f.label}
                    placeholder="e.g., Date range, Category"
                    onChange={(e) => updateFilter(i, { label: e.target.value })}
                  />
                </div>
                <div style={{ flex: 1 }}>
                  <label style={st.fieldLabel}>Type</label>
                  <select
                    style={st.select}
                    value={f.type}
                    onChange={(e) => pickType(i, e.target.value)}
                    aria-label="Type"
                  >
                    {FILTER_TYPES.map(t => (
                      <option key={t.value} value={t.value}>{t.label}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div style={st.filterRow}>
                <div style={{ flex: 1 }}>
                  <label style={st.fieldLabel}>Column</label>
                  <ColumnPicker columns={allColumns} used={used} value={{ name: f.column, table: tableFor(f) }} onPick={(c) => pickColumn(i, c)} />
                  {f.column && <div style={st.hint}>Filters everything on the dashboard that has a {f.column} column.</div>}
                </div>
              </div>

              {LISTS.includes(f.type) && (
                <div style={{ marginTop: 6 }}>
                  <label style={st.fieldLabel}>Values to choose from, as SQL</label>
                  <input
                    style={st.input}
                    value={f.options_sql || ""}
                    placeholder="SELECT DISTINCT column FROM schema.table ORDER BY 1"
                    onChange={(e) => updateFilter(i, { options_sql: e.target.value })}
                    aria-label="Values to choose from, as SQL"
                  />
                  {tableFor(f) && f.options_sql !== valuesOf(tableFor(f), f.column) && (
                    <div style={st.hint}>
                      You wrote this list yourself.{" "}
                      <button type="button" style={st.link} onClick={() => updateFilter(i, { options_sql: valuesOf(tableFor(f), f.column) })}>Use the values in {tableFor(f)}.{f.column}</button>
                    </div>
                  )}
                </div>
              )}

              <FilterPlace filter={f} pageId={pageId} onChange={(changes) => updateFilter(i, changes)} st={st} />

              <div style={st.filterActions}>
                <button style={st.moveBtn} onClick={() => moveFilter(i, -1)} disabled={i === 0} title="Move up">↑</button>
                <button style={st.moveBtn} onClick={() => moveFilter(i, 1)} disabled={i === filters.length - 1} title="Move down">↓</button>
                <button style={st.removeBtn} onClick={() => removeFilter(i)} title="Remove">Remove</button>
              </div>
            </div>
          ))}

          <button style={st.addBtn} onClick={addFilter}>+ Add filter</button>
        </div>

        <div style={st.footer}>
          {saveError && <span role="alert" style={st.error}>{saveError}</span>}
          <button style={st.cancelBtn} onClick={requestClose}>Cancel</button>
          <button style={st.saveBtn} onClick={handleSave} disabled={saving}>{saving ? "Saving..." : "Save filters"}</button>
        </div>
      </div>
    </FocusTrap>
  );
}

const st = {
  overlay: { position: "fixed", inset: 0, background: "rgba(0,0,0,0.5)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 10000 },
  panel: { background: "var(--havn-bg)", border: "1px solid var(--havn-border)", borderRadius: 12, width: 600, maxWidth: "90vw", maxHeight: "80vh", display: "flex", flexDirection: "column" },
  header: { display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 20px", borderBottom: "1px solid var(--havn-border)" },
  heading: { margin: 0, fontSize: 16, fontWeight: 600, color: "var(--havn-text)" },
  closeBtn: { background: "none", border: "none", color: "var(--havn-text-secondary)", fontSize: 22, cursor: "pointer" },
  body: { flex: 1, overflow: "auto", padding: 20 },
  empty: { textAlign: "center", padding: 24 },
  filterCard: { border: "1px solid var(--havn-border)", borderRadius: 8, padding: 14, marginBottom: 12, background: "var(--havn-bg-secondary, var(--havn-bg))" },
  filterRow: { display: "flex", gap: 10, marginBottom: 6 },
  fieldLabel: { display: "block", fontSize: 11, fontWeight: 600, color: "var(--havn-text-secondary)", marginBottom: 3 },
  input: { width: "100%", padding: "6px 10px", border: "1px solid var(--havn-border)", borderRadius: 5, background: "var(--havn-bg)", color: "var(--havn-text)", fontSize: 13, outline: "none", boxSizing: "border-box" },
  select: { width: "100%", padding: "6px 10px", border: "1px solid var(--havn-border)", borderRadius: 5, background: "var(--havn-bg)", color: "var(--havn-text)", fontSize: 13, outline: "none" },
  hint: { marginTop: 4, fontSize: 12, color: "var(--havn-text-secondary)" },
  summary: { cursor: "pointer", fontSize: 12, color: "var(--havn-text-secondary)" },
  follow: { display: "flex", flexDirection: "column", gap: 6, marginTop: 6, maxHeight: 180, overflow: "auto" },
  follows: { display: "flex", alignItems: "center", gap: 8, fontSize: 13 },
  link: { background: "none", border: "none", padding: 0, font: "inherit", color: "var(--havn-accent)", cursor: "pointer", textAlign: "left" },
  filterActions: { display: "flex", gap: 6, marginTop: 8, justifyContent: "flex-end" },
  moveBtn: { background: "none", border: "1px solid var(--havn-border)", borderRadius: 4, color: "var(--havn-text-secondary)", cursor: "pointer", padding: "2px 8px", fontSize: 13 },
  removeBtn: { background: "none", border: "1px solid var(--havn-red, #ef4444)", borderRadius: 4, color: "var(--havn-red, #ef4444)", cursor: "pointer", padding: "2px 10px", fontSize: 12 },
  addBtn: { display: "block", width: "100%", padding: 10, border: "1px dashed var(--havn-border)", borderRadius: 8, background: "none", color: "var(--havn-accent)", cursor: "pointer", fontSize: 13, fontWeight: 500 },
  footer: { display: "flex", gap: 8, justifyContent: "flex-end", alignItems: "center", padding: "12px 20px", borderTop: "1px solid var(--havn-border)" },
  error: { flex: 1, fontSize: 12, color: "var(--havn-red)" },
  cancelBtn: { background: "none", border: "1px solid var(--havn-border)", color: "var(--havn-text-secondary)", borderRadius: 6, padding: "8px 18px", cursor: "pointer", fontSize: 13 },
  saveBtn: { background: "var(--havn-accent)", color: "var(--havn-on-accent)", border: "none", borderRadius: 6, padding: "8px 18px", cursor: "pointer", fontSize: 13, fontWeight: 600 },
};
