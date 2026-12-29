import React, { useEffect, useState } from "react";
import { api } from "../api";
import Name from "../Name";
import { st } from "./styles";

const TYPES = ["VARCHAR", "BIGINT", "DOUBLE", "DECIMAL(18,2)", "DATE", "TIMESTAMP", "BOOLEAN"];

/** `zip: VARCHAR, payslips.amount: DECIMAL(18,2)` as pairs, and back. */
export const readTypes = (text) => String(text || "").split(/,(?![^()]*\))/).filter((p) => p.trim()).map((p) => {
  const at = p.lastIndexOf(":");
  return [p.slice(0, at).trim(), p.slice(at + 1).trim()];
});
const written = (pairs) => pairs.map(([name, type]) => `${name}: ${type}`).join(", ");

/**
 * The columns of one table, their types and the first rows, before anything is loaded.
 * `onTypes` is there for a source whose types can be chosen, and gets the setting `types`.
 */
export function ResourceColumns({ type, config, table, onTypes }) {
  const [found, setFound] = useState(null);
  const [error, setError] = useState(null);
  const asked = JSON.stringify(config);

  useEffect(() => {
    let alive = true;
    api.previewConnector(type, JSON.parse(asked), table)
      .then((r) => { if (alive) { setFound(r); setError(null); } })
      .catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [type, asked, table]);

  const choose = (column, chosen) => {
    const name = `${table}.${column}`;
    onTypes(written([...readTypes(config.types).filter(([n]) => n !== name && n !== column), ...(chosen ? [[name, chosen]] : [])]));
  };
  const isSet = (column) => readTypes(config.types).find(([n]) => n === `${table}.${column}` || n === column)?.[1];

  if (!found && !error) return <div style={st.dimText}>Reading the columns…</div>;
  return (
    <div style={{ padding: "4px 0 8px" }}>
      {error && <div role={onTypes ? "alert" : "note"} style={onTypes ? st.testError : st.dimText}>{error}</div>}
      {found && (
        <div style={{ overflow: "auto", border: "1px solid var(--havn-border)", borderRadius: 4 }}>
          <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
            <thead>
              <tr>
                {found.columns.map((c) => (
                  <th key={c.name} style={{ padding: "4px 8px", textAlign: "left", verticalAlign: "top", whiteSpace: "nowrap", borderBottom: "1px solid var(--havn-border)" }}>
                    <Name>{c.name}</Name>
                    <div>
                      {onTypes ? (
                        <select aria-label={`Type of ${c.name}`} value={isSet(c.name) || ""} onChange={(e) => choose(c.name, e.target.value)} style={{ fontSize: 11 }}>
                          <option value="">{isSet(c.name) ? "As found" : c.type}</option>
                          {[...new Set([...TYPES, isSet(c.name)])].filter((t) => t && (t !== c.type || isSet(c.name))).map((t) => <option key={t} value={t}>{t}</option>)}
                        </select>
                      ) : <span style={{ fontWeight: 400, color: "var(--havn-text-dim)", fontSize: 11 }}>{c.type}</span>}
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {found.rows.map((row, i) => (
                <tr key={i}>{row.map((v, at) => <td key={at} style={{ padding: "2px 8px", whiteSpace: "nowrap" }}>{v == null ? "NULL" : String(v)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
