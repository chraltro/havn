import React, { useEffect, useState } from "react";
import { api } from "./api";
import { useCan } from "./AuthContext";
import { fmtBytes } from "./HomePanel";
import { clockText } from "./timeAgo";
import WideTable from "./WideTable";

const size = (n) => {
  const s = fmtBytes(n);
  return typeof s === "string" ? s : `${s.value} ${s.unit}`;
};

/** The nightly backup, a button for one now, and the backups there are. */
export default function BackupsSection({ sec }) {
  const can = useCan();
  const admin = can("manage_users");
  const [state, setState] = useState(null);
  const [backups, setBackups] = useState([]);
  const [nightly, setNightly] = useState(true);
  const [at, setAt] = useState("");
  const [keep, setKeep] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const take = (s) => {
    setState(s);
    setNightly(s.nightly);
    setAt(s.at);
    setKeep(String(s.keep));
  };
  const list = () => api.listBackups().then((all) =>
    setBackups(all.filter((b) => b.exists).sort((a, b) => b.timestamp.localeCompare(a.timestamp))));
  useEffect(() => {
    Promise.all([api.getNightlyBackup().then(take), list()]).catch((e) => setError(e.message || "Could not load the backups"));
  }, []);

  const work = (promise, what) => {
    setBusy(true);
    setError("");
    promise.catch((e) => setError(e.message || what)).finally(() => setBusy(false));
  };
  const save = () => work(api.setNightlyBackup({ nightly, at, keep: Number(keep) }).then(take), "Could not save");
  const backUp = () => work(api.takeBackup().then(list), "The backup failed");

  if (state && !state.supported) return null;
  const good = /^([01]\d|2[0-3]):[0-5]\d$/.test(at) && Number.isInteger(Number(keep)) && Number(keep) >= 1 && Number(keep) <= 365;
  const changed = state && (nightly !== state.nightly || at !== state.at || keep !== String(state.keep));
  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Backups</h3>
      <p style={sec.desc}>
        A backup is a checked copy of the warehouse in the folder <code style={sec.code}>_backups</code>. Copy it to another machine as well: a backup on the same disk goes when the disk goes.
      </p>
      {state?.problem && <p role="alert" style={{ ...sec.desc, color: "var(--havn-yellow)" }}>The nightly backup was skipped. {state.problem}</p>}
      {state && !admin && <p style={sec.desc}>{state.nightly ? `Taken every night at ${state.at}. The last ${state.keep} are kept.` : "The nightly backup is off."}</p>}
      {state && admin && (
        <div style={{ display: "flex", gap: 12, alignItems: "flex-end", flexWrap: "wrap", marginBottom: 12 }}>
          <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 13, paddingBottom: 8 }}>
            <input type="checkbox" checked={nightly} onChange={(e) => setNightly(e.target.checked)} />
            Every night
          </label>
          <div>
            <label htmlFor="settings-backup-at" style={sec.label}>At</label>
            <input id="settings-backup-at" type="time" style={{ ...sec.input, flex: "none", width: 110 }} value={at} onChange={(e) => setAt(e.target.value)} />
          </div>
          <div>
            <label htmlFor="settings-backup-keep" style={sec.label}>Nightly ones to keep</label>
            <input id="settings-backup-keep" inputMode="numeric" style={{ ...sec.input, flex: "none", width: 80 }} value={keep} onChange={(e) => setKeep(e.target.value)} />
          </div>
          <button type="button" style={{ ...sec.addBtn, opacity: changed && good ? 1 : 0.5 }} disabled={busy || !changed || !good} onClick={save}>Save</button>
        </div>
      )}
      {backups.length > 0 && (
        <WideTable style={sec.table}>
          <thead>
            <tr><th style={sec.th}>Taken</th><th style={sec.th}>Size</th><th style={sec.th}>Checked</th><th style={sec.th}>File</th></tr>
          </thead>
          <tbody>
            {backups.map((b) => (
              <tr key={b.path}>
                <td style={sec.td}>{clockText(b.timestamp)}{b.nightly ? " · nightly" : ""}</td>
                <td style={sec.td}>{size(b.size_bytes)}</td>
                <td style={sec.td}>{b.verified ? "Yes" : <span style={{ color: "var(--havn-yellow)" }}>No</span>}</td>
                <td style={sec.td}><code style={sec.code}>{b.filename}</code></td>
              </tr>
            ))}
          </tbody>
        </WideTable>
      )}
      {can("write") && <button type="button" style={sec.addBtn} disabled={busy || !state} onClick={backUp}>{busy ? "Working…" : "Back up now"}</button>}
      {backups.length > 0 && (
        <p style={{ ...sec.desc, margin: "8px 0 0" }}>
          To go back to one, stop the server and run <code style={sec.code}>havn backup-restore _backups/FILE</code>.
        </p>
      )}
      {error && <p role="alert" style={{ color: "var(--havn-red)", fontSize: "12px", margin: "8px 0 0" }}>{error}</p>}
    </div>
  );
}
