import { clockText } from "../timeAgo";
import React, { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { mayBuildHere } from "../sharedBuild";
import Waiting from "../Waiting";
import WideTable from "../WideTable";
import { useCan } from "../AuthContext";
import { describeCron, isValidSchedule } from "./cron";
import { StatusBadge } from "./badges";
import { onItsClock } from "./format";
import { s } from "./styles";

const KIND = { stream: "Stream", job: "Job", report: "Report", backup: "Backup", live: "Live", care: "Housekeeping" };
const RUN = { stream: (name) => api.runStream(name), job: (name) => api.runJob(name) };

/** When something starts, in words. What is not a schedule is a sentence already. */
const inWords = (when) => (isValidSchedule(when) ? describeCron(when) : when);

function state(entry) {
  if (entry.paused) return "Paused";
  if (entry.problem) return null;
  if (!entry.on) return entry.kind === "live" ? "Not running" : "Waits for a scheduler";
  return null;
}

/** Everything that starts by itself: streams, jobs, reports, the nightly backup and the live models. */
export default function StartsList() {
  const [got, setGot] = useState(null);
  const [error, setError] = useState(null);
  const [running, setRunning] = useState(null);
  const mayRun = useCan()("execute");

  const load = useCallback(async () => {
    try {
      setGot(await api.getStarts());
    } catch (e) {
      setError(e.message || "Could not load what starts by itself");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  async function runNow(entry) {
    setRunning(entry.kind + entry.name);
    setError(null);
    try {
      if (await mayBuildHere()) {
        await RUN[entry.kind](entry.name);
        await load();
      }
    } catch (e) {
      setError(`Could not run ${KIND[entry.kind].toLowerCase()} "${entry.name}": ${e.message || e}`);
    }
    setRunning(null);
  }

  const starts = got?.starts || [];
  const needScheduler = starts.some((e) => RUN[e.kind] || e.kind === "report");
  return (
    <>
      {error && <p role="alert" style={st.error}>{error}</p>}
      {got?.runs?.branch && <p style={st.off}>These run {got.runs.branch} as it is committed. The project's folder is on another branch, and that is what Run now uses.</p>}
      {got?.runs?.error && <p role="alert" style={st.error}>Nothing starts by itself: {got.runs.error}.</p>}
      {got && !got.scheduler_runs && needScheduler && (
        <p style={st.off}>
          No scheduler is running, so nothing with a time starts now. Start the server with <code style={s.codeSm}>havn serve --schedule</code>.
        </p>
      )}
      {!got && !error && <p style={st.dim}><Waiting label="Loading the starts of the job" /></p>}
      {got && starts.length === 0 && <p style={st.dim}>Nothing starts by itself. Give a job a schedule under Orchestration, or a stream in project.yml.</p>}
      {starts.length > 0 && (
        <WideTable style={st.table}>
          <thead>
            <tr>{["What", "When", "Time zone", "Next", "Last run", ""].map((h, i) => <th key={i} style={s.th}>{h}</th>)}</tr>
          </thead>
          <tbody>
            {starts.map((e) => (
              <tr key={e.kind + e.name}>
                <td style={s.td}>
                  <div style={{ fontWeight: 500, overflowWrap: "anywhere" }}><span>{e.name}</span> <span style={st.kind}>{KIND[e.kind]}</span></div>
                  {e.description && <div style={st.small}>{e.description}</div>}
                </td>
                <td style={s.td}>
                  {e.when.map((w) => (
                    <div key={w}>{inWords(w)}{inWords(w) !== w && !w.startsWith("after ") && <> <code style={s.codeSm}>{w}</code></>}</div>
                  ))}
                  {e.problem && <div style={st.problem}>{e.problem}</div>}
                </td>
                <td style={s.td}>{e.timezone || "–"}</td>
                <td style={s.td}>{state(e) || onItsClock(e.next_run, e.timezone) || "–"}</td>
                <td style={s.td}>
                  {e.last_run ? <>{clockText(e.last_run)} <StatusBadge status={e.last_status} /></> : "–"}
                </td>
                <td style={{ ...s.td, textAlign: "right" }}>
                  {RUN[e.kind] && mayRun && (
                    <button type="button" style={s.btn} onClick={() => runNow(e)} disabled={running !== null}>
                      {running === e.kind + e.name ? "Running..." : "Run now"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </WideTable>
      )}
      {got?.standing_still?.length > 0 && (
        <details style={st.still}>
          <summary style={{ cursor: "pointer" }}>
            {got.standing_still.length === 1 ? "1 table is" : `${got.standing_still.length} tables are`} not in any schedule
          </summary>
          <p style={st.dim}>They change only when somebody runs them. Add them to a job, or give a job of theirs a schedule.</p>
          <ul style={st.names}>
            {got.standing_still.map((t) => <li key={t.name}><code style={s.codeSm}>{t.name}</code>{t.script && <span style={st.kind}>loaded by {t.script}</span>}</li>)}
          </ul>
        </details>
      )}
    </>
  );
}

const st = {
  table: { width: "100%", borderCollapse: "collapse", fontSize: 12 },
  dim: { color: "var(--havn-text-secondary)", fontSize: 13 },
  small: { fontSize: 11, color: "var(--havn-text-dim)", marginTop: 2 },
  kind: { fontSize: 11, fontWeight: 400, color: "var(--havn-text-dim)", marginLeft: 4 },
  error: { color: "var(--havn-red)", fontSize: 12, margin: "4px 0" },
  off: { fontSize: 13, color: "var(--havn-text)", margin: "4px 0 12px", padding: "8px 10px", border: "1px solid var(--havn-yellow)", borderRadius: "var(--havn-radius)" },
  still: { margin: "16px 0 0", fontSize: 13, color: "var(--havn-text)" },
  names: { margin: "6px 0", paddingLeft: 18, columns: "260px auto", fontSize: 12, lineHeight: 1.8 },
  problem: { fontSize: 12, color: "var(--havn-red)", marginTop: 2 },
};
