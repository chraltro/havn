import React, { useState, useEffect, useRef } from "react";
import { clickable } from "../a11y";
import { isSystemSchema, schemaCompare } from "../schemaOrder";
import Waiting from "../Waiting";

/* ------------------------------------------------------------------ */
/* Schema tree (sidebar)                                               */
/* ------------------------------------------------------------------ */

function groupBySchema(tables) {
  const schemas = {};
  for (const t of tables) {
    if (!schemas[t.schema]) schemas[t.schema] = [];
    schemas[t.schema].push(t);
  }
  return schemas;
}

export function SchemaTree({ tables, selectedTable, onSelectTable, filter, loadFailed, waiting }) {
  const allSchemas = groupBySchema(tables);
  // Apply filter to table names
  const schemas = {};
  for (const [schema, tbls] of Object.entries(allSchemas)) {
    const filtered = filter ? tbls.filter(t => t.name.toLowerCase().includes(filter.toLowerCase())) : tbls;
    if (filtered.length > 0) schemas[schema] = filtered;
  }
  const schemaNames = Object.keys(schemas).sort(schemaCompare);
  // System schemas (_havn, information_schema, main, __ducklake_*) always
  // start collapsed and stay out of the `expanded` map until the user clicks
  // them. User schemas start expanded. The click handler toggles either way.
  const [expanded, setExpanded] = useState(() => {
    const m = {};
    for (const s of schemaNames) {
      if (!isSystemSchema(s)) m[s] = true;
    }
    return m;
  });
  const activeTableRef = useRef(null);

  useEffect(() => {
    setExpanded((prev) => {
      const next = { ...prev };
      for (const s of schemaNames) {
        if (!(s in next) && !isSystemSchema(s)) {
          next[s] = true;
        }
      }
      return next;
    });
  }, [tables]);

  // Auto-scroll to selected table
  useEffect(() => {
    if (selectedTable && activeTableRef.current) {
      activeTableRef.current.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }, [selectedTable]);

  if (tables.length === 0 && waiting) return <div style={stStyles.empty}><Waiting label="Loading tables" /></div>;
  if (tables.length === 0) {
    // After a failed load the error above says what happened; "No tables
    // yet" under it would contradict it.
    return loadFailed ? null : <div style={stStyles.empty}>No tables yet</div>;
  }

  return (
    <div>
      {schemaNames.map((schema) => {
        const sys = isSystemSchema(schema);
        return (
          <div key={schema} style={sys ? { opacity: 0.55 } : undefined}>
            <div
              style={stStyles.schemaRow}
              onClick={() => setExpanded((prev) => ({ ...prev, [schema]: !prev[schema] }))}
              {...clickable(() => setExpanded((prev) => ({ ...prev, [schema]: !prev[schema] })), `Schema ${schema}`)}
              aria-expanded={Boolean(expanded[schema])}
              title={sys ? "System schema (introspection)" : undefined}
            >
              <span style={{ ...stStyles.arrow, transform: expanded[schema] ? "rotate(0deg)" : "rotate(-90deg)" }}>
                {"▾"}
              </span>
              <span style={{ ...stStyles.schemaName, ...(sys && { color: "var(--havn-text-dim)" }) }}>{schema}</span>
              <span style={stStyles.schemaCount}>{schemas[schema].length}</span>
            </div>
            {expanded[schema] && schemas[schema].map((t) => {
              const key = `${t.schema}.${t.name}`;
              const isActive = selectedTable === key;
              return (
                <div
                  data-havn-file=""
                  key={key}
                  ref={isActive ? activeTableRef : undefined}
                  style={{
                    ...stStyles.tableRow,
                    background: isActive ? "var(--havn-bg-secondary)" : "transparent",
                    borderLeft: isActive ? "2px solid var(--havn-accent)" : "2px solid transparent",
                  }}
                  onClick={() => onSelectTable(t.schema, t.name)}
                  {...clickable(() => onSelectTable(t.schema, t.name), `Open table ${key}`)}
                  aria-current={isActive ? "true" : undefined}
                  // Long names are cut off with an ellipsis; the tooltip has all of it.
                  title={key}
                >
                  <span style={{
                    ...stStyles.typeIcon,
                    color: t.type === "VIEW" ? "var(--havn-purple)" : "var(--havn-accent)",
                  }}>{t.type === "VIEW" ? "V" : "T"}</span>
                  <span style={isActive ? stStyles.tableNameActive : stStyles.tableName}>{t.name}</span>
                </div>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}

// A failed load used to leave an empty tree ("No tables yet"), which reads
// as an empty project rather than a server that did not answer.
export function SidebarLoadError({ message, what, onRetry }) {
  return (
    <div role="alert" style={stStyles.loadError}>
      <span>Could not load {what}: {message}</span>
      <button onClick={onRetry} style={stStyles.loadErrorRetry}>Retry</button>
    </div>
  );
}

const stStyles = {
  loadError: { margin: "6px 8px", padding: "6px 8px", fontSize: "11px", color: "var(--havn-red)", background: "color-mix(in srgb, var(--havn-red) 8%, transparent)", borderRadius: "var(--havn-radius)", display: "flex", flexDirection: "column", gap: "4px", wordBreak: "break-word" },
  loadErrorRetry: { alignSelf: "flex-start", background: "none", border: "1px solid currentColor", borderRadius: "var(--havn-radius)", color: "inherit", cursor: "pointer", fontSize: "10px", padding: "1px 8px" },
  empty: { padding: "12px", color: "var(--havn-text-dim)", fontSize: "12px", textAlign: "center" },
  schemaRow: { display: "flex", alignItems: "center", gap: "6px", padding: "5px 8px", cursor: "pointer", margin: "0 4px", borderRadius: "3px" },
  arrow: { fontSize: "10px", color: "var(--havn-text-dim)", width: "10px", display: "inline-block", transition: "transform 0.12s ease" },
  schemaName: { fontSize: "11.5px", fontWeight: 600, color: "var(--havn-text-secondary)", fontFamily: "var(--havn-font-mono)", letterSpacing: "0.02em" },
  schemaCount: { fontSize: "10px", color: "var(--havn-text-dim)", marginLeft: "auto" },
  tableRow: { display: "flex", alignItems: "center", gap: "6px", padding: "3px 8px 3px 28px", cursor: "pointer", fontSize: "11.5px", fontFamily: "var(--havn-font-mono)", margin: "0 4px", borderRadius: "3px" },
  typeIcon: { fontSize: "9px", fontWeight: 700, flexShrink: 0 },
  tableName: { color: "var(--havn-text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  tableNameActive: { color: "var(--havn-accent)", fontWeight: 500, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
};
