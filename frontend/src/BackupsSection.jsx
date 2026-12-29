import React, { useEffect, useState } from "react";
import { api } from "./api";
import { useCan } from "./AuthContext";
import { fmtBytes } from "./HomePanel";
import { clockText } from "./timeAgo";
import { WENT_BACK_EVENT } from "./useWentBack";
import WideTable from "./WideTable";

const size = (n) => {
  const s = fmtBytes(n);
  return typeof s === "string" ? s : `${s.value} ${s.unit}`;
};

/** The nightly backup, a button for one now, and the backups there are, each to go back to. */
export default function BackupsSection({ sec, showConfirm }) {
  const can = useCan();
  const admin = can("manage_users");
  const [state, setState] = useState(null);
  const [backups, setBackups] = useState([]);
  const [nightly, setNightly] = useState(true);
  const [at, setAt] = useState("");
  const [keep, setKeep] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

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

  const goBack = async (b) => {
    const taken = clockText(b.timestamp);
    const sure = await showConfirm(
      `Go back to the backup from ${taken}?`,
      `Every table becomes what it was ${taken}, for everybody. What was loaded or built since is gone from the tables until it is run again. People, masks, dashboards, answers and the list of runs stay as they are, and so do the files.\n\nThe warehouse as it is now is backed up first, so you can go forward again. Everybody is told on every page.`,
      "Go back", true,
    );
    if (!sure) return;
    setDone("");
    work(api.putBack(b.path).then((r) => {
      setDone(`The tables are as they were ${taken}.${r.kept ? ` The warehouse of a moment ago is ${r.kept.filename} in the list.` : ""}`);
      window.dispatchEvent(new Event(WENT_BACK_EVENT));
      return list();
    }), "Going back failed, and nothing was changed");
  };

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
            <tr><th style={sec.th}>Taken</th><th style={sec.th}>Size</th><th style={sec.th}>Checked</th><th style={sec.th}>File</th>{admin && <th style={sec.th} />}</tr>
          </thead>
          <tbody>
            {backups.map((b) => (
              <tr key={b.path}>
                <td style={sec.td}>{clockText(b.timestamp)}{b.nightly ? " · nightly" : b.note ? ` · ${b.note}` : ""}</td>
                <td style={{ ...sec.td, whiteSpace: "nowrap" }}>{size(b.size_bytes)}</td>
                <td style={sec.td}>{b.verified ? "Yes" : <span style={{ color: "var(--havn-yellow)" }}>No</span>}</td>
                <td style={sec.td}><code style={sec.code}>{b.filename}</code></td>
                {admin && (
                  <td style={{ ...sec.td, whiteSpace: "nowrap" }}>
                    <button type="button" style={{ padding: "2px 10px", fontSize: 12, cursor: "pointer", color: "var(--havn-text)", background: "none", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius)" }} disabled={busy} onClick={() => goBack(b)} aria-label={`Go back to the backup from ${clockText(b.timestamp)}`}>Go back to this</button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </WideTable>
      )}
      {can("write") && <button type="button" style={sec.addBtn} disabled={busy || !state} onClick={backUp}>{busy ? "Working…" : "Back up now"}</button>}
      {backups.length > 0 && (
        <p style={{ ...sec.desc, margin: "8px 0 0" }}>
          {admin ? "If the server does not start, go back" : "An administrator can go back to one here. With the server stopped, it is done"} with <code style={sec.code}>havn backup-restore _backups/FILE</code>, which puts the whole file back: people, masks and dashboards as well.
        </p>
      )}
      {done && <p role="status" style={{ ...sec.desc, margin: "8px 0 0" }}>{done}</p>}
      {error && <p role="alert" style={{ color: "var(--havn-red)", fontSize: "12px", margin: "8px 0 0" }}>{error}</p>}
    </div>
  );
}
