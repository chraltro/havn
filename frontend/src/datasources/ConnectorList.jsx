import React, { useEffect, useState } from "react";
import { api } from "../api";
import { useCan } from "../AuthContext";
import { describeCron } from "../orchestration/cron";
import { onItsClock } from "../orchestration/format";
import { ConnectorEdit, ScriptChange } from "./ConnectorEdit";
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

/** When a connection runs by itself next, and why it does not when it does not. */
function NextRun({ schedule, starts, stream }) {
  if (!schedule) return <div style={st.healthInfo}>No schedule. It runs when you press Sync, or in a job.</div>;
  const own = starts?.starts.find((e) => e.kind === "stream" && e.name === stream);
  const next = !starts ? "" : !starts.scheduler_runs ? "No scheduler is running, so it does not start now."
    : own?.problem ? own.problem : own?.next_run ? `Next run ${onItsClock(own.next_run, own.timezone)}.` : "";
  return <div style={st.healthInfo}>{describeCron(schedule)}. {next}</div>;
}

export function ConnectorList({ configured, available = [], syncing, health, doSync, doRemove, doRegenerate, onChanged }) {
  const mayChange = useCan()("execute");
  const [starts, setStarts] = useState(null);
  // What is open under a connection: its form, or what writing its script again would change.
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.getStarts().then(setStarts).catch(() => {}); }, [configured]);

  async function askRegenerate(name) {
    setBusy(true);
    try {
      setOpen({ name, what: "script", change: (await api.previewConnectorScript(name)).change });
    } catch (e) {
      setOpen({ name, what: "script", error: e.message || "Request failed" });
    } finally {
      setBusy(false);
    }
  }
  async function regenerate(name) {
    setBusy(true);
    await doRegenerate(name);
    setBusy(false);
    setOpen(null);
  }

  return (
    <div style={st.connectorList}>
      {configured.map((c) => {
        const h = health[c.script_path];
        const mine = open?.name === c.name ? open : null;
        return (
        <div key={c.name}>
        <div className="havn-connector" style={st.connectorItem}>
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
            <NextRun schedule={c.schedule} stream={c.stream} starts={starts} />
            {c.own_copy && (
              <div style={st.healthInfo}>
                This script has its own copy of the connector's code and gets no corrections from havn. Regenerate makes a new one, with the same tables and start date.
              </div>
            )}
          </div>
          <div className="havn-wrap" style={st.connectorActions}>
            <button onClick={() => doSync(c.name)} disabled={syncing === c.name || !c.has_script} style={st.btn}>
              {syncing === c.name ? "Syncing..." : "Sync"}
            </button>
            <button onClick={() => setOpen(mine?.what === "edit" ? null : { name: c.name, what: "edit" })} disabled={!mayChange} aria-expanded={mine?.what === "edit"} style={st.btn}>Edit</button>
            <button onClick={() => askRegenerate(c.name)} disabled={busy || !mayChange} title={`Writes ${c.script_path} again. You see what is lost first.`} style={st.btn}>Regenerate</button>
            <button onClick={() => doRemove(c.name)} style={st.btnDanger}>Remove</button>
          </div>
        </div>
        {mine?.what === "edit" && (
          <ConnectorEdit
            connector={c} type={available.find((a) => a.name === c.type)} onCancel={() => setOpen(null)}
            onSaved={() => { setOpen(null); onChanged?.(c.name); }}
          />
        )}
        {mine?.error && <div style={{ ...st.testError, padding: 8 }} role="alert">{mine.error}</div>}
        {mine?.change && (
          <ScriptChange path={c.script_path} change={mine.change} busy={busy} button="Write the script again" onWrite={() => regenerate(c.name)} onCancel={() => setOpen(null)} />
        )}
        {mine?.what === "script" && !mine.error && !mine.change && (
          <p role="status" style={{ ...st.healthInfo, padding: "8px 16px" }}>{c.script_path} is already as havn would write it. There is nothing to do.</p>
        )}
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
        const h = health[c.script_path];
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
