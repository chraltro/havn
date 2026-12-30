import { $tag } from "./words";
import React, { useEffect, useState } from "react";
import { api } from "./api";
import { csvText, fileName, saveFile } from "./csv";
import FocusTrap from "./FocusTrap";
import SortableTable from "./SortableTable";
import { plainError } from "./widgetSource";

/** The rows that one mark of a widget is made of. `ask` is what the page shows around it. */
export default function MarkRows({ dashboardId, widget, title, mark, ask, onClose }) {
  const [got, setGot] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let gone = false;
    api.markRows(dashboardId, widget.id, { mark: { column: mark.column, value: mark.value }, ...ask }).then((r) => { if (!gone) setGot(r); }, (e) => { if (!gone) setError(e.message); });
    return () => { gone = true; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const count = got?.rows.length ?? 0;
  return (
    <FocusTrap labelledBy="havn-mark-rows-title" style={st.overlay} onClick={(e) => e.target === e.currentTarget && onClose()} onEscape={onClose}>
      <div style={st.panel}>
        <div style={st.head}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <h3 id="havn-mark-rows-title" style={st.heading}>The rows behind {mark.name}</h3>
            <p style={st.of}>{title}{got ? `, ${got.truncated ? `the first ${count.toLocaleString($tag())} rows` : count === 1 ? "1 row" : `${count.toLocaleString($tag())} rows`}` : ""}</p>
          </div>
          {count > 0 && <button type="button" style={st.button} onClick={() => saveFile(fileName(`${title} ${mark.name}`), csvText(got.columns, got.rows))}>Export CSV</button>}
          <button type="button" style={st.button} onClick={onClose}>Close</button>
        </div>
        {error && <p role="alert" style={{ ...st.of, padding: 20 }}>{plainError(error)}</p>}
        {!got && !error && <p role="status" style={{ ...st.of, padding: 20 }}>Loading</p>}
        {got && !count && <p style={{ ...st.of, padding: 20 }}>There are no rows.</p>}
        {count > 0 && (
          <div style={st.table}>
            <SortableTable fill columns={got.columns} columnTypes={got.column_types} hiddenColumns={got.masked} rows={got.rows} truncated={got.truncated} />
          </div>
        )}
      </div>
    </FocusTrap>
  );
}

const st = {
  overlay: { position: "fixed", inset: 0, background: "rgba(0,0,0,0.5)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 10000 },
  panel: { background: "var(--havn-bg)", border: "1px solid var(--havn-border)", borderRadius: 12, width: 1100, maxWidth: "94vw", height: "min(760px, 86vh)", display: "flex", flexDirection: "column", color: "var(--havn-text)", overflow: "hidden" },
  head: { display: "flex", alignItems: "center", gap: 8, padding: "14px 20px", borderBottom: "1px solid var(--havn-border)" },
  heading: { margin: 0, fontSize: 16, fontWeight: 600 },
  of: { margin: 0, fontSize: 12.5, color: "var(--havn-text-secondary)" },
  button: { background: "none", border: "1px solid var(--havn-border)", color: "var(--havn-text)", borderRadius: 6, padding: "6px 14px", cursor: "pointer", fontSize: 13, whiteSpace: "nowrap" },
  table: { flex: 1, minHeight: 0, display: "flex", flexDirection: "column" },
};
