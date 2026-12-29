import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import Elapsed from "./Elapsed";
import { plannedText, startedText } from "./runOrigin";

const EVERY = 2000;

/**
 * What runs at this moment: runs and queries, who started each, for how long,
 * and Stop for those who may. `empty` is shown when nothing runs.
 */
export default function RunningNow({ empty = null, onEnded }) {
  const [running, setRunning] = useState([]);
  const [problem, setProblem] = useState("");
  const before = useRef(0);

  const load = useCallback(async () => {
    try {
      const got = (await api.getRunning()) || [];
      const seen = Date.now();
      setRunning(got.map((r) => ({ ...r, since: seen - r.seconds * 1000 })));
      const runs = got.filter((r) => r.kind === "run").length;
      if (runs < before.current) onEnded?.();
      before.current = runs;
    } catch {
      setRunning([]);
    }
  }, [onEnded]);

  useEffect(() => {
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, EVERY);
    return () => clearInterval(timer);
  }, [load]);

  async function stop(run) {
    setProblem("");
    setRunning((all) => all.map((r) => (r.id === run.id ? { ...r, stopping: true } : r)));
    try {
      await api.stopRunning(run.id);
    } catch (e) {
      setProblem(e.message || "It could not be stopped");
    }
    load();
  }

  if (running.length === 0) return empty;
  return (
    <section aria-label="Running now" style={s.box}>
      {running.map((r) => (
        <div key={r.id} style={s.row}>
          <Elapsed since={r.since} style={s.clock} />
          <span style={s.label} title={r.label}>{r.label}</span>
          <span style={s.who}>
            {r.waiting && "waits for its turn, "}
            {r.kind === "query" ? r.started_by || "havn" : startedText(r)}
            {r.planned_for && ` (${plannedText({ planned_for: r.planned_for, started_at: r.since })})`}
          </span>
          {r.stopping
            ? <span style={s.who} title="The table being built stays as it was">Stopping...</span>
            : r.can_stop && <button type="button" style={s.stop} onClick={() => stop(r)} aria-label={`Stop ${r.label}`}>Stop</button>}
        </div>
      ))}
      {problem && <div role="alert" style={s.problem}>{problem}</div>}
    </section>
  );
}

const s = {
  box: { borderBottom: "1px solid var(--havn-border)", background: "color-mix(in srgb, var(--havn-accent) 6%, transparent)" },
  row: { display: "flex", alignItems: "center", gap: "10px", padding: "7px 12px", fontSize: "12px", flexWrap: "wrap" },
  clock: { fontFamily: "var(--havn-font-mono)", minWidth: "44px", color: "var(--havn-accent)", fontWeight: 600 },
  label: { flex: "1 1 160px", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontFamily: "var(--havn-font-mono)", fontWeight: 500 },
  who: { color: "var(--havn-text-secondary)", fontSize: "11px" },
  stop: { background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text)", padding: "3px 12px", cursor: "pointer", fontSize: "11px", fontWeight: 500 },
  problem: { padding: "0 12px 8px", color: "var(--havn-red)", fontSize: "12px" },
};
