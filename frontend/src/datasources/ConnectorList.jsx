import React from "react";
import { st } from "./styles";
import { timeAgo } from "../timeAgo";

export function NoConnectors({ goHome }) {
  return (
    <div style={st.emptyState}>
      <div style={st.emptyIcon}>
        <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 2L2 7l10 5 10-5-10-5z" />
          <path d="M2 17l10 5 10-5" />
          <path d="M2 12l10 5 10-5" />
        </svg>
      </div>
      <div style={st.emptyTitle}>No connectors configured</div>
      <div style={st.emptyHint}>Set up a recurring connector to sync data from databases, APIs, or other sources on a schedule.</div>
      <button style={{ ...st.btnPrimary, marginTop: 12, padding: '6px 16px', fontSize: '12px' }} onClick={goHome}>Add a connector</button>
    </div>
  );
}

export function ConnectorList({ configured, syncing, health, doSync, doRemove, doRegenerate }) {
  return (
    <div style={st.connectorList}>
      {configured.map((c) => {
        const scriptKey = `ingest/${c.name}.py`;
        const h = health[scriptKey];
        return (
        <div key={c.name} className="havn-connector" style={st.connectorItem}>
          <div style={st.connectorMain}>
            <div className="havn-wrap" style={st.connectorNameRow}>
              <span style={st.connectorName}>{c.name}</span>
              <span style={st.connectorType}>{c.type}</span>
              <span style={{ ...st.statusDot, background: h ? (h.status === "success" ? "var(--havn-green)" : "var(--havn-red)") : (c.has_script ? "var(--havn-yellow)" : "var(--havn-text-dim)") }} />
              {h ? (
                <span style={{ ...st.healthInfo, color: h.status === "success" ? "var(--havn-text-secondary)" : "var(--havn-red)" }}>
                  {h.status === "success" ? `Synced ${timeAgo(h.started_at)}` : `Failed ${timeAgo(h.started_at)}`}
                </span>
              ) : (
                <span style={st.healthInfo}>{c.has_script ? "Not yet synced" : "No script"}</span>
              )}
            </div>
            <div style={st.connectorParams}>
              {Object.entries(c.params || {}).filter(([k]) => k !== "type").map(([k, v]) => (
                <span key={k} style={st.paramChip}>{k}: {v}</span>
              ))}
            </div>
          </div>
          <div className="havn-wrap" style={st.connectorActions}>
            <button onClick={() => doSync(c.name)} disabled={syncing === c.name || !c.has_script} style={st.btn}>
              {syncing === c.name ? "Syncing..." : "Sync"}
            </button>
            <button onClick={() => doRegenerate(c.name)} style={st.btn}>Regenerate</button>
            <button onClick={() => doRemove(c.name)} style={st.btnDanger}>Remove</button>
          </div>
        </div>
      );
      })}
    </div>
  );
}

export function ActiveConnectors({ setView, configured, syncing, health, doSync }) {
  return (
    <div style={st.configuredSection} data-havn-hint="connector-list">
      <div style={st.configuredHeader} data-havn-hint="connector-health">Active Connectors</div>
      {configured.map((c) => {
        const scriptKey = `ingest/${c.name}.py`;
        const h = health[scriptKey];
        return (
          <div key={c.name} style={st.configuredRow}>
            <span style={{ ...st.statusDot, background: h ? (h.status === "success" ? "var(--havn-green)" : "var(--havn-red)") : (c.has_script ? "var(--havn-yellow)" : "var(--havn-text-dim)") }} />
            <span style={st.connectorName}>{c.name}</span>
            <span style={st.connectorType}>{c.type}</span>
            {h ? (
              <span style={{ ...st.healthInfo, color: h.status === "success" ? "var(--havn-text-secondary)" : "var(--havn-red)" }}>
                {h.status === "success" ? `synced ${timeAgo(h.started_at)}` : `failed ${timeAgo(h.started_at)}`}
              </span>
            ) : (
              <span style={st.healthInfo}>{c.has_script ? "not yet synced" : "no script"}</span>
            )}
            <button onClick={() => doSync(c.name)} disabled={syncing === c.name || !c.has_script} style={st.btnSmall}>
              {syncing === c.name ? "..." : "Sync"}
            </button>
          </div>
        );
      })}
      <button onClick={() => setView("manage")} style={st.manageLink}>
        Manage all connectors
      </button>
    </div>
  );
}
