import React, { useEffect, useState } from "react";
import { api } from "./api";
import { useMe, useSignInOn } from "./AuthContext";
import FocusTrap from "./FocusTrap";
import { simpleDashboardPath } from "./simple/entry";
import { asSeenBy } from "./viewAs";

const ROLES = { viewer: "Somebody who can only look", editor: "Somebody who can make and change things" };

/** Whether the person here can see pages as somebody else: an administrator, where people sign in. */
export function useMayViewAs() {
  const signIn = useSignInOn();
  return useMe()?.role === "admin" && signIn;
}

/** Choose whom to see a dashboard as, before that person sees it. The page opens in a tab of its own. */
export default function ViewAsDialog({ dashboard, onClose }) {
  const [users, setUsers] = useState([]);
  const [who, setWho] = useState("role:viewer");
  useEffect(() => {
    api.listUsers().then((u) => setUsers(u || []), () => {});
  }, []);
  return (
    <FocusTrap labelledBy="havn-viewas-title" style={st.overlay} onClick={(e) => e.target === e.currentTarget && onClose()} onEscape={onClose}>
      <div style={st.panel}>
        <h3 id="havn-viewas-title" style={st.heading}>See “{dashboard.name}” as somebody else</h3>
        <p style={st.text}>The page opens in a new tab in the simple view, with the rows and the values that person gets there. Nothing can be changed. A column that is hidden from the language model only is shown to people there; Settings, Masking says which.</p>
        <label style={st.label} htmlFor="havn-viewas-who">See it as</label>
        <select id="havn-viewas-who" style={st.select} value={who} onChange={(e) => setWho(e.target.value)}>
          <optgroup label="Anybody with a role">
            {Object.entries(ROLES).map(([role, text]) => <option key={role} value={`role:${role}`}>{text} ({role})</option>)}
          </optgroup>
          {users.length > 0 && (
            <optgroup label="A person">
              {users.map((u) => <option key={u.username} value={`user:${u.username}`}>{u.display_name || u.username} ({u.role})</option>)}
            </optgroup>
          )}
        </select>
        <div style={st.row}>
          <button type="button" style={st.secondary} onClick={onClose}>Cancel</button>
          <a style={st.primary} href={asSeenBy(simpleDashboardPath(dashboard.id), who)} target="_blank" rel="noopener noreferrer" onClick={onClose}>Open</a>
        </div>
      </div>
    </FocusTrap>
  );
}

const st = {
  overlay: { position: "fixed", inset: 0, background: "rgba(0,0,0,0.5)", zIndex: 10000, display: "flex", alignItems: "center", justifyContent: "center", padding: 16 },
  panel: { background: "var(--havn-bg)", border: "1px solid var(--havn-border)", borderRadius: 12, width: 460, maxWidth: "100%", padding: 20, boxShadow: "0 12px 40px rgba(0,0,0,0.35)" },
  heading: { margin: 0, fontSize: 16, fontWeight: 600, color: "var(--havn-text)" },
  text: { margin: "8px 0 14px", fontSize: 13, lineHeight: 1.5, color: "var(--havn-text-secondary)" },
  label: { display: "block", marginBottom: 4, fontSize: 12, color: "var(--havn-text-secondary)" },
  select: { width: "100%", background: "var(--havn-bg-secondary, var(--havn-bg))", border: "1px solid var(--havn-border)", borderRadius: 6, color: "var(--havn-text)", padding: "7px 8px", fontSize: 13, fontFamily: "inherit" },
  row: { display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 18 },
  primary: { background: "var(--havn-accent)", color: "var(--havn-bg)", borderRadius: 6, padding: "8px 16px", fontSize: 13, fontWeight: 600, textDecoration: "none" },
  secondary: { background: "none", border: "1px solid var(--havn-border)", color: "var(--havn-text)", borderRadius: 6, padding: "7px 14px", fontSize: 13, cursor: "pointer", fontFamily: "inherit" },
};
