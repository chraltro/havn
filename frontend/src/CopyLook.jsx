import React, { useState } from "react";
import FocusTrap from "./FocusTrap";
import { useDashboard } from "./DashboardContext";
import { canTakeLook, withLook } from "./widgetLook";
import { widgetName } from "./widgetSource";

/** Gives the widgets that are ticked the look of one of them. */
export default function CopyLook({ widget, pages = [], onClose }) {
  const { dashboard, widgetData, updateWidgets, showToast } = useDashboard();
  const [ticked, setTicked] = useState([]);
  const [numbers, setNumbers] = useState(false);
  const [saving, setSaving] = useState(false);
  const others = (dashboard?.widgets || []).filter((w) => w.id !== widget.id && canTakeLook(w));
  const nameOf = (w) => widgetName(w, widgetData[w.id]?.tile?.title);
  const pageOf = (w) => pages.find((p) => p.id === w.config?.page_id) || pages[0];
  const all = others.length > 0 && ticked.length === others.length;

  async function copy() {
    setSaving(true);
    const chosen = others.filter((w) => ticked.includes(w.id));
    const changes = chosen.map((w) => ({ id: w.id, updates: { config: withLook(w, widget, { data: widgetData[widget.id], numbers }) } }));
    if (await updateWidgets(changes)) {
      showToast?.(`${chosen.length === 1 ? "1 widget has" : `${chosen.length} widgets have`} the same look now`, "success");
      onClose();
    } else setSaving(false);
  }

  return (
    <FocusTrap labelledBy="havn-copy-look-title" style={st.overlay} onClick={(e) => e.target === e.currentTarget && onClose()} onEscape={onClose}>
      <div style={st.panel}>
        <h3 id="havn-copy-look-title" style={st.heading}>Copy the look of “{nameOf(widget)}”</h3>
        <p style={st.text}>Colors, background, text size, grid, legend and labels. What each one shows, its title and its place stay as they are.</p>
        <div style={st.list}>
          {others.length === 0 && <span style={st.text}>There is nothing else on this dashboard.</span>}
          {others.length > 1 && (
            <label style={{ ...st.row, fontWeight: 600 }}>
              <input type="checkbox" checked={all} onChange={() => setTicked(all ? [] : others.map((w) => w.id))} style={st.tick} />
              All of them
            </label>
          )}
          {others.map((w) => (
            <label key={w.id} style={st.row}>
              <input type="checkbox" checked={ticked.includes(w.id)} style={st.tick}
                onChange={(e) => setTicked(e.target.checked ? [...ticked, w.id] : ticked.filter((id) => id !== w.id))} />
              <span>{nameOf(w)}</span>
              {pages.length > 1 && <span style={st.page}>{pageOf(w)?.name}</span>}
            </label>
          ))}
        </div>
        <label style={{ ...st.row, padding: "0 20px 12px" }}>
          <input type="checkbox" checked={numbers} onChange={(e) => setNumbers(e.target.checked)} style={st.tick} />
          Also how numbers are written (decimals, currency)
        </label>
        <div style={st.footer}>
          <button style={st.cancel} onClick={onClose}>Cancel</button>
          <button style={{ ...st.save, ...(ticked.length && !saving ? {} : { opacity: 0.5, cursor: "default" }) }} disabled={!ticked.length || saving} onClick={copy}>
            {ticked.length ? `Copy to ${ticked.length}` : "Copy"}
          </button>
        </div>
      </div>
    </FocusTrap>
  );
}

const st = {
  overlay: { position: "fixed", inset: 0, background: "rgba(0,0,0,0.5)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 10000 },
  panel: { background: "var(--havn-bg)", border: "1px solid var(--havn-border)", borderRadius: 12, width: 460, maxWidth: "90vw", maxHeight: "80vh", display: "flex", flexDirection: "column", color: "var(--havn-text)" },
  heading: { margin: 0, padding: "16px 20px 0", fontSize: 16, fontWeight: 600 },
  text: { margin: 0, padding: "6px 20px 0", fontSize: 12.5, color: "var(--havn-text-secondary)" },
  list: { flex: 1, overflow: "auto", padding: "12px 20px", display: "flex", flexDirection: "column", gap: 8 },
  row: { display: "flex", alignItems: "center", gap: 8, fontSize: 13, cursor: "pointer" },
  page: { marginLeft: "auto", fontSize: 11, color: "var(--havn-text-secondary)" },
  tick: { accentColor: "var(--havn-accent)" },
  footer: { display: "flex", gap: 8, justifyContent: "flex-end", padding: "12px 20px", borderTop: "1px solid var(--havn-border)" },
  cancel: { background: "none", border: "1px solid var(--havn-border)", color: "var(--havn-text-secondary)", borderRadius: 6, padding: "8px 18px", cursor: "pointer", fontSize: 13 },
  save: { background: "var(--havn-accent)", color: "var(--havn-on-accent)", border: "none", borderRadius: 6, padding: "8px 18px", cursor: "pointer", fontSize: 13, fontWeight: 600 },
};
