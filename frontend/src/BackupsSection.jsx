import { useEffect, useState } from "react";
import { api } from "./api";
import { useCan } from "./AuthContext";
import { together } from "./parts";
import { size } from "./units";
import { clockText } from "./timeAgo";
import { WENT_BACK_EVENT } from "./useWentBack";
import WideTable from "./WideTable";

/** A button for a backup now, and the backups there are, each to go back to. */
export default function BackupsSection({ sec, showConfirm }) {
  const can = useCan();
  const admin = can("manage_users");
  const [backups, setBackups] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  const list = () => api.listBackups().then((all) =>
    setBackups(all.filter((b) => b.exists).sort((a, b) => b.timestamp.localeCompare(a.timestamp))));
  useEffect(() => {
    list().catch((e) => setError(e.message || "Could not load the backups"));
  }, []);

  const work = (promise, what) => {
    setBusy(true);
    setError("");
    promise.catch((e) => setError(e.message || what)).finally(() => setBusy(false));
  };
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

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Backups</h3>
      <p style={sec.desc}>
        A backup is a checked copy of the warehouse in the folder <code style={sec.code}>_backups</code>. Copy it to another machine as well: a backup on the same disk goes when the disk goes.
      </p>
      {together.NightlyBackup && <together.NightlyBackup sec={sec} admin={admin} />}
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
      {can("write") && <button type="button" style={sec.addBtn} disabled={busy} onClick={backUp}>{busy ? "Working…" : "Back up now"}</button>}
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
