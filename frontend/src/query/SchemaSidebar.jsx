import React, { useState } from "react";
import { api } from "../api";
import LoadError from "../LoadError";
import { isSystemSchema, schemaCompare } from "../schemaOrder";
import { MOD_KEY } from "../platform";
import { clickable } from "../a11y";
import Waiting from "../Waiting";
import Name, { FOLDS } from "../Name";

/**
 * Schema sidebar — lists schemas/tables. Click table name to insert
 * `schema.table` at cursor. Expand to see columns.
 */
export function SchemaSidebar({ tables, waiting, tablesError, onRetryTables, onInsert, onInsertTable = onInsert, maskingPolicies, onOpenModel, onDrop }) {
  const [expanded, setExpanded] = useState({});
  const [columnErrors, setColumnErrors] = useState({});
  const [search, setSearch] = useState("");
  // System schemas (_havn, information_schema, ...) start collapsed so the
  // user's own data is what the list shows; a search still reaches them.
  const [openSystem, setOpenSystem] = useState({});

  const schemas = {};
  for (const t of tables) {
    if (!schemas[t.schema]) schemas[t.schema] = [];
    schemas[t.schema].push(t);
  }
  const schemaNames = Object.keys(schemas).sort(schemaCompare);

  // Filter tables by search query (matches table name or column names)
  const query = search.trim().toLowerCase();
  const filteredSchemas = {};
  if (query) {
    for (const schema of schemaNames) {
      const matching = schemas[schema].filter((t) => {
        if (t.name.toLowerCase().includes(query)) return true;
        // Check column names if table is expanded
        const key = `${t.schema}.${t.name}`;
        const cols = expanded[key];
        if (cols && cols.length > 0) {
          return cols.some((c) => c.name.toLowerCase().includes(query));
        }
        return false;
      });
      if (matching.length > 0) filteredSchemas[schema] = matching;
    }
  }
  const displaySchemas = query ? filteredSchemas : schemas;
  const displaySchemaNames = Object.keys(displaySchemas).sort(schemaCompare);

  async function toggleExpand(key) {
    if (expanded[key]) {
      setExpanded((prev) => ({ ...prev, [key]: null }));
      return;
    }
    const [schema, table] = key.split(".");
    setColumnErrors((prev) => ({ ...prev, [key]: null }));
    try {
      const info = await api.describeTable(schema, table);
      setExpanded((prev) => ({ ...prev, [key]: info.columns || [] }));
    } catch (e) {
      setColumnErrors((prev) => ({ ...prev, [key]: e.message || "Request failed" }));
    }
  }

  if (tables.length === 0) {
    if (tablesError) {
      return <LoadError what="tables" error={tablesError} onRetry={onRetryTables} style={{ margin: "8px" }} />;
    }
    return <div style={sbSt.empty}>{waiting ? <Waiting label="Loading tables" /> : "No tables in warehouse"}</div>;
  }

  return (
    <div style={sbSt.container}>
      <div style={sbSt.header}>Tables</div>
      <div style={sbSt.searchRow}>
        <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="var(--havn-text-dim)" strokeWidth="1.5" style={{ flexShrink: 0 }}>
          <circle cx="6.5" cy="6.5" r="5"/>
          <path d="M10.5 10.5L14.5 14.5"/>
        </svg>
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter tables..."
          aria-label="Filter tables"
          style={sbSt.searchInput}
        />
        {search && (
          <button onClick={() => setSearch("")} style={sbSt.searchClear} aria-label="Clear table filter" title="Clear filter">&times;</button>
        )}
      </div>
      <div style={sbSt.list}>
        {displaySchemaNames.length === 0 && query && (
          <div style={sbSt.empty}>No tables matching '{search}'</div>
        )}
        {displaySchemaNames.map((schema) => {
          const sys = isSystemSchema(schema);
          const open = !sys || query || openSystem[schema];
          return (
          <div key={schema}>
            {sys ? (
              <button
                type="button"
                onClick={() => setOpenSystem((prev) => ({ ...prev, [schema]: !prev[schema] }))}
                style={{ ...sbSt.schemaRow, ...sbSt.schemaRowButton }}
                aria-expanded={Boolean(open)}
                title="System schema (introspection)"
              >
                <span style={{ ...sbSt.schemaName, ...sbSt.schemaNameSystem }}>{open ? "▾" : "▸"} {schema}</span>
                <span style={sbSt.schemaCount}>{displaySchemas[schema].length}</span>
              </button>
            ) : (
              <div style={sbSt.schemaRow}>
                <span style={sbSt.schemaName}>{schema}</span>
                <span style={sbSt.schemaCount}>{displaySchemas[schema].length}</span>
              </div>
            )}
            {open && displaySchemas[schema].map((t) => {
              const key = `${t.schema}.${t.name}`;
              const cols = expanded[key];
              return (
                <div key={key}>
                  <div style={sbSt.tableRow}>
                    <button
                      onClick={() => toggleExpand(key)}
                      style={sbSt.expandBtn}
                      aria-expanded={Boolean(cols)}
                      aria-label={`${cols ? "Hide" : "Show"} columns of ${key}`}
                    >
                      {cols ? "\u25BE" : "\u25B8"}
                    </button>
                    <button onClick={(e) => { if ((e.ctrlKey || e.metaKey) && onOpenModel) { e.preventDefault(); onOpenModel(key); } else { onInsertTable(key); } }} style={sbSt.tableName} title={`Insert ${key} (${MOD_KEY}+click to open model)`}>
                      <Name>{t.name}</Name>
                    </button>
                  </div>
                  {columnErrors[key] && (
                    <LoadError what="columns" error={columnErrors[key]} onRetry={() => toggleExpand(key)} style={{ margin: "2px 8px 4px 22px" }} />
                  )}
                  {cols && cols.length > 0 && (
                    <div style={sbSt.colList}>
                      {cols.map((c) => {
                        const maskMethod = maskingPolicies && maskingPolicies[`${key}.${c.name}`];
                        return (
                          <div
                            key={c.name}
                            style={sbSt.colItem}
                            onClick={() => onInsert(c.name)}
                            {...clickable(() => onInsert(c.name), `Insert column ${c.name}`)}
                            title={maskMethod ? `Insert ${c.name} (masked: ${maskMethod})` : `Insert ${c.name}`}
                          >
                            {maskMethod && <span style={sbSt.maskIcon} title={`Masked: ${maskMethod}`}>&#x1F6E1;</span>}
                            <span style={sbSt.colName}>{c.name}</span>
                            <span style={sbSt.colType}>{c.type}</span>
                          </div>
                        );
                      })}
                    </div>
                  )}
                  {cols && onDrop && !sys && (
                    <button type="button" onClick={() => onDrop(t)} style={sbSt.drop} aria-label={`Drop ${key}`}>Drop...</button>
                  )}
                </div>
              );
            })}
          </div>
          );
        })}
      </div>
    </div>
  );
}

const sbSt = {
  drop: { margin: "2px 8px 6px 22px", padding: 0, background: "none", border: "none", color: "var(--havn-red)", cursor: "pointer", fontSize: "11px" },
  // Only the list scrolls, so the header and the filter box stay in reach
  // however far down a long table list the user is.
  container: { width: "100%", height: "100%", display: "flex", flexDirection: "column", overflow: "hidden", background: "var(--havn-bg-tertiary)", fontSize: "12px" },
  header: { padding: "8px 10px 4px", fontWeight: 600, fontSize: "11px", color: "var(--havn-text-secondary)", textTransform: "uppercase", letterSpacing: "0.3px", flexShrink: 0 },
  searchRow: { display: "flex", alignItems: "center", gap: "6px", padding: "2px 8px 6px", borderBottom: "1px solid var(--havn-border)", flexShrink: 0 },
  searchInput: { flex: 1, padding: "3px 6px", background: "var(--havn-bg)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "11px", fontFamily: "var(--havn-font-mono)", outline: "none", minWidth: 0 },
  searchClear: { background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "14px", padding: "0 2px", lineHeight: 1, flexShrink: 0 },
  list: { padding: "4px 0", flex: 1, minHeight: 0, overflow: "auto" },
  empty: { padding: "16px 10px", color: "var(--havn-text-dim)", fontSize: "12px", textAlign: "center" },
  schemaRow: { display: "flex", alignItems: "center", justifyContent: "space-between", padding: "5px 10px 2px", marginTop: "4px" },
  schemaName: { fontWeight: 600, color: "var(--havn-accent)", fontSize: "11px", textTransform: "uppercase", letterSpacing: "0.3px" },
  schemaRowButton: { width: "100%", background: "none", border: "none", cursor: "pointer", font: "inherit", textAlign: "left" },
  schemaNameSystem: { color: "var(--havn-text-dim)" },
  schemaCount: { fontSize: "10px", color: "var(--havn-text-dim)" },
  tableRow: { display: "flex", alignItems: "center", padding: "2px 6px 2px 8px" },
  expandBtn: { background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "10px", padding: "2px 4px", width: "18px" },
  tableName: { background: "none", border: "none", color: "var(--havn-text)", cursor: "pointer", fontSize: "12px", fontFamily: "var(--havn-font-mono)", padding: "2px 4px", textAlign: "left", flex: 1, ...FOLDS },
  colList: { paddingLeft: "30px", paddingBottom: "2px" },
  colItem: { display: "flex", justifyContent: "space-between", gap: "6px", padding: "1px 8px", cursor: "pointer", borderRadius: "var(--havn-radius)" },
  colName: { fontFamily: "var(--havn-font-mono)", color: "var(--havn-text-secondary)", fontSize: "11px", ...FOLDS },
  colType: { color: "var(--havn-text-dim)", fontSize: "10px", flexShrink: 0 },
  maskIcon: { fontSize: "9px", opacity: 0.7, flexShrink: 0, marginRight: "2px" },
};
