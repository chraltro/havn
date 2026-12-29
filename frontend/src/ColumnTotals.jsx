import React, { useState } from "react";
import { useTr } from "./widgetEditorCopy";

export const HOWS = [["sum", "Sum"], ["avg", "Average"], ["again", "Worked out again"], ["none", "Nothing"]];

/**
 * How each column of a table is totalled: `totals` by the names of the columns, and `now` what the server has done with
 * them, `{ columns, by, problems }`. `formulas` is false for a saved answer, where the metric is the formula.
 */
export default function ColumnTotals({ columns, totals, now, formulas = true, onChange, st }) {
  const tr = useTr();
  const [open, setOpen] = useState({});
  const set = (column, value) => {
    const { [column]: _, ...others } = totals || {};
    const all = value ? { ...others, [column]: value } : others;
    onChange(Object.keys(all).length ? all : undefined);
  };
  const text = { fontSize: 11, color: "var(--havn-text-secondary)" };
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 8 }}>
      {columns.map((c) => {
        const { how, sql } = totals?.[c] || {};
        const used = now?.by?.[now.columns.indexOf(c)];
        const said = HOWS.find(([id]) => id === used)?.[1];
        const problem = now?.problems?.[c];
        const says = problem === "unknown" ? tr("The formula cannot be read out of the query. Write it here.")
          : problem === "one" ? tr("Write one formula, such as sum(variance) / sum(budget).")
          : problem === "apart" ? tr("Left out: some rows have no number here, and the total would not follow from the others.") : problem;
        return (
          <div key={c}>
            <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12 }}>
              <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={c}>{c}</span>
              <select aria-label={tr("Total of {col}", { col: c })} style={{ ...st.select, flex: "0 0 58%", width: "58%" }} value={how || ""} onChange={(e) => set(c, e.target.value ? { how: e.target.value } : null)}>
                <option value="">{said ? tr("Auto ({way})", { way: tr(said).toLowerCase() }) : tr("Auto")}</option>
                {HOWS.map(([id, name]) => <option key={id} value={id}>{tr(name)}</option>)}
              </select>
            </label>
            {how === "again" && formulas && (sql || problem || open[c] ? (
              <input
                aria-label={tr("Formula for the total of {col}", { col: c })}
                style={{ ...st.input, marginTop: 4, fontFamily: "var(--havn-font-mono)" }}
                value={sql || ""}
                placeholder="sum(variance) / sum(budget)"
                spellCheck={false}
                onChange={(e) => { setOpen({ ...open, [c]: true }); set(c, { how, ...(e.target.value ? { sql: e.target.value } : {}) }); }}
              />
            ) : (
              <button type="button" style={{ ...st.addSmallBtn, marginTop: 4 }} onClick={() => setOpen({ ...open, [c]: true })}>{tr("Write the formula yourself")}</button>
            ))}
            {(how === "again" || problem === "apart") && says && <div role="note" style={{ ...text, color: "var(--havn-yellow)" }}>{says}</div>}
          </div>
        );
      })}
      <div style={text}>{tr("A share or an average is worked out again for all the rows, with the same formula as in the query.")}</div>
    </div>
  );
}
