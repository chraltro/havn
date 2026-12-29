import React from "react";
import { st } from "./styles";

/** Databases that are read by a connector, which can also be run again on a schedule. */
export const WAREHOUSES = ["snowflake", "bigquery", "databricks", "redshift"];

export function DatabaseImportForm({
  targetSchema, setTargetSchema, targetTable, setTargetTable, importing, connType, setConnType,
  connParams, setConnParams, connTables, connTested, setConnTested, sourceTable, setSourceTable,
  testConnection, doDbImport, available = [], startSetup,
}) {
  const others = available.filter((c) => WAREHOUSES.includes(c.name));
  return (
    <div style={st.wizard}>
      <div style={st.formGroup}>
        <label style={st.label}>Connection Type</label>
        <select value={connType} onChange={(e) => {
          const other = others.find((c) => c.name === e.target.value);
          if (other) return startSetup(other);
          setConnType(e.target.value); setConnTested(false);
        }} style={st.select}>
          <optgroup label="Import one table now">
            <option value="postgres">PostgreSQL</option>
            <option value="mysql">MySQL</option>
            <option value="sqlite">SQLite</option>
          </optgroup>
          {others.length > 0 && (
            <optgroup label="Set up as a connector">
              {others.map((c) => <option key={c.name} value={c.name}>{c.display_name}</option>)}
            </optgroup>
          )}
        </select>
      </div>
      {connType !== "sqlite" ? (
        <>
          <div style={st.formRow}>
            <div style={st.formGroup}>
              <label style={st.label}>Host</label>
              <input value={connParams.host} onChange={(e) => setConnParams({ ...connParams, host: e.target.value })} style={st.input} />
            </div>
            <div style={{ ...st.formGroup, maxWidth: "100px" }}>
              <label style={st.label}>Port</label>
              <input value={connParams.port} onChange={(e) => setConnParams({ ...connParams, port: e.target.value })} style={st.input} />
            </div>
          </div>
          <div style={st.formRow}>
            <div style={st.formGroup}>
              <label style={st.label}>Database</label>
              <input value={connParams.database} onChange={(e) => setConnParams({ ...connParams, database: e.target.value })} style={st.input} />
            </div>
            <div style={st.formGroup}>
              <label style={st.label}>User</label>
              <input value={connParams.user} onChange={(e) => setConnParams({ ...connParams, user: e.target.value })} style={st.input} />
            </div>
          </div>
          <div style={st.formGroup}>
            <label style={st.label}>Password</label>
            <input type="password" value={connParams.password} onChange={(e) => setConnParams({ ...connParams, password: e.target.value })} style={st.input} />
          </div>
        </>
      ) : (
        <div style={st.formGroup}>
          <label style={st.label}>Database Path</label>
          <input value={connParams.database} onChange={(e) => setConnParams({ ...connParams, database: e.target.value })} style={st.input} placeholder="/path/to/db.sqlite" />
        </div>
      )}
      <div style={st.actions}>
        <button onClick={testConnection} style={st.btn}>Test connection</button>
      </div>
      {connTested && connTables.length > 0 && (
        <div style={st.formGroup}>
          <label style={st.label}>Source Table</label>
          <select value={sourceTable} onChange={(e) => setSourceTable(e.target.value)} style={st.select}>
            <option value="">Select a table...</option>
            {connTables.map((t) => (
              <option key={`${t.schema}.${t.name}`} value={`${t.schema}.${t.name}`}>
                {t.schema}.{t.name}
              </option>
            ))}
          </select>
        </div>
      )}
      {connTested && sourceTable && (
        <>
          <div style={st.formRow}>
            <div style={st.formGroup}>
              <label style={st.label}>Target Schema</label>
              <input value={targetSchema} onChange={(e) => setTargetSchema(e.target.value)} style={st.input} />
            </div>
            <div style={st.formGroup}>
              <label style={st.label}>Table Name</label>
              <input value={targetTable} onChange={(e) => setTargetTable(e.target.value)} style={st.input} placeholder="auto" />
            </div>
          </div>
          <div style={st.actions}>
            <button onClick={doDbImport} disabled={importing} style={st.btnPrimary}>
              {importing ? "Importing..." : "Import"}
            </button>
          </div>
        </>
      )}
    </div>
  );
}
