import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { byTable, tableOf } from "./columnChoices";

const MOST = 200;

/**
 * One column out of all there are. Opens to a search box over the columns by
 * table, the tables in `used` first. `value` is `{table, name}`; `table` can be
 * missing where only the name is known.
 */
export default function ColumnPicker({ columns, used, value, onPick, label = "Column", usedTitle = "In this dashboard" }) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [at, setAt] = useState(0);
  const button = useRef(null);
  const list = useRef(null);
  const id = useId();
  const tables = useMemo(() => (open ? byTable(columns, used, search) : []), [open, columns, used, search]);
  const flat = useMemo(() => tables.flatMap((t) => t.columns), [tables]);
  useEffect(() => setAt(0), [search]);
  useEffect(() => { list.current?.querySelector("[aria-selected=true]")?.scrollIntoView?.({ block: "nearest" }); }, [at, open]);

  function close() {
    setOpen(false);
    setSearch("");
    button.current?.focus();
  }
  function pick(column) {
    onPick({ table: tableOf(column), name: column.name, type: column.type });
    close();
  }
  function keys(e) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      setAt((n) => Math.max(0, Math.min(Math.min(flat.length, MOST) - 1, n + (e.key === "ArrowDown" ? 1 : -1))));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (flat[at]) pick(flat[at]);
    } else if (e.key === "Escape") {
      e.stopPropagation();
      close();
    }
  }

  let n = -1;
  let group = null;
  return (
    <div>
      <button ref={button} type="button" style={st.button} aria-expanded={open} aria-label={`${label}: ${value?.name || "none chosen"}`} onClick={() => (open ? close() : setOpen(true))}>
        <span>{value?.name || "Choose a column"}</span>
        <span style={st.table}>{value?.name ? value.table || "" : ""}</span>
        <span aria-hidden="true" style={st.arrow}>{open ? "▴" : "▾"}</span>
      </button>
      {open && (
        <div style={st.panel}>
          <input
            autoFocus style={st.search} value={search} onChange={(e) => setSearch(e.target.value)} onKeyDown={keys}
            placeholder="Search columns and tables" aria-label={`Search for a ${label.toLowerCase()}`}
            role="combobox" aria-expanded="true" aria-controls={`${id}-list`} aria-activedescendant={flat[at] ? `${id}-${at}` : undefined}
          />
          <div ref={list} role="listbox" id={`${id}-list`} aria-label={label} style={st.list}>
            {tables.map((t) => {
              if (n + 1 >= MOST) return null;
              const title = t.used ? usedTitle : tables[0]?.used ? "Other tables" : null;
              const head = title !== group && title;
              group = title;
              return (
                <React.Fragment key={t.table}>
                  {head && <div style={st.group}>{head}</div>}
                  <div style={st.tableName}>{t.table}</div>
                  {t.columns.map((c) => {
                    n += 1;
                    if (n >= MOST) return null;
                    const mine = n;
                    return (
                      <div
                        key={c.name} id={`${id}-${mine}`} role="option" aria-selected={mine === at}
                        style={{ ...st.column, ...(mine === at ? st.current : {}) }}
                        onMouseMove={() => mine !== at && setAt(mine)}
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => pick(c)}
                      >
                        <span>{c.name}</span>
                        <span style={st.type}>{String(c.type || "").toLowerCase()}</span>
                      </div>
                    );
                  })}
                </React.Fragment>
              );
            })}
            {flat.length === 0 && <div style={st.tableName}>No column fits "{search}"</div>}
            {flat.length > MOST && <div style={st.tableName}>{flat.length - MOST} more. Search to see them.</div>}
          </div>
        </div>
      )}
    </div>
  );
}

const st = {
  button: { width: "100%", display: "flex", gap: 8, alignItems: "baseline", padding: "6px 10px", border: "1px solid var(--havn-border)", borderRadius: 5, background: "var(--havn-bg)", color: "var(--havn-text)", fontSize: 13, textAlign: "left", cursor: "pointer" },
  table: { flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", color: "var(--havn-text-secondary)", fontSize: 12 },
  arrow: { color: "var(--havn-text-secondary)" },
  panel: { border: "1px solid var(--havn-border)", borderRadius: 5, marginTop: 4, background: "var(--havn-bg)" },
  search: { width: "100%", boxSizing: "border-box", padding: "7px 10px", border: "none", borderBottom: "1px solid var(--havn-border)", background: "none", color: "var(--havn-text)", fontSize: 13 },
  list: { maxHeight: 240, overflowY: "auto", padding: "4px 0" },
  group: { padding: "8px 10px 2px", fontSize: 12, fontWeight: 600, color: "var(--havn-text)" },
  tableName: { padding: "6px 10px 2px", fontSize: 12, color: "var(--havn-text-secondary)" },
  column: { display: "flex", justifyContent: "space-between", gap: 12, padding: "4px 10px 4px 20px", fontSize: 13, color: "var(--havn-text)", cursor: "pointer" },
  current: { background: "var(--havn-bg-secondary, rgba(128,128,128,0.12))" },
  type: { fontSize: 11, color: "var(--havn-text-dim)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" },
};
