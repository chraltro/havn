import React, { useEffect, useState } from "react";
import { api } from "./api";
import { clockText } from "./timeAgo";

const EVERY = 10000;
const DAYS = 2;
const SHOWN = 6;

const WORDS = {
  queued: "waiting", skipped_overlap: "skipped", missed: "missed", interrupted: "broken off", cancelled: "stopped",
};

/** One line per schedule and reason, the newest first, with how many times. */
export function gathered(fires, now = Date.now()) {
  const lines = new Map();
  for (const fire of fires) {
    if (now - new Date(fire.scheduled_for) > DAYS * 86400000) continue;
    const key = [fire.kind, fire.name, fire.status, fire.error].join("\n");
    const line = lines.get(key);
    if (line) line.times += 1;
    else lines.set(key, { ...fire, key, times: 1 });
  }
  return [...lines.values()].sort((a, b) => (b.status === "queued") - (a.status === "queued"));
}

/** Planned runs that wait, or that never came to anything, and why. Nothing when there are none. */
export default function PlannedNotRun() {
  const [lines, setLines] = useState([]);

  useEffect(() => {
    let left = false;
    async function load() {
      try {
        const got = await api.getPlannedNotRun();
        if (!left) setLines(gathered(got?.history || []));
      } catch {
        if (!left) setLines([]);
      }
    }
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, EVERY);
    return () => { left = true; clearInterval(timer); };
  }, []);

  if (lines.length === 0) return null;
  return (
    <section aria-label="Planned, not run" style={s.box}>
      <div style={s.title}>Planned, not run</div>
      {lines.slice(0, SHOWN).map((f) => (
        <div key={f.key} style={s.row}>
          <span style={s.word}>{WORDS[f.status] || f.status}</span>
          <span style={s.name}>{f.name}</span>
          <span style={s.why}>
            {f.times > 1 ? `${f.times} times, last planned ` : "planned "}{clockText(f.scheduled_for)}{f.error && `. ${f.error}`}
          </span>
        </div>
      ))}
      {lines.length > SHOWN && <div style={s.why}>and {lines.length - SHOWN} more in the last {DAYS} days</div>}
    </section>
  );
}

const s = {
  box: { padding: "8px 12px", borderBottom: "1px solid var(--havn-border)", fontSize: "12px" },
  title: { color: "var(--havn-text-secondary)", fontSize: "11px", marginBottom: "4px" },
  row: { display: "flex", gap: "10px", padding: "2px 0", flexWrap: "wrap", alignItems: "baseline" },
  word: { minWidth: "62px", color: "var(--havn-yellow)", fontWeight: 600, fontSize: "11px" },
  name: { fontFamily: "var(--havn-font-mono)", overflowWrap: "anywhere" },
  why: { color: "var(--havn-text-secondary)", fontSize: "11px" },
};
