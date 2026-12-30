import React, { useEffect, useState } from "react";
import { api } from "./api";
import { safeGetItem, safeSetItem } from "./safeStorage";
import { useCan } from "./AuthContext";

/** "gold.a, gold.b and 3 more", and a load by the script that would have to run. */
export function namesOf(tables, most = 3) {
  const said = tables.map((t) => (t.script ? `${t.name} (loaded by ${t.script})` : t.name));
  return said.length <= most ? said.join(", ") : `${said.slice(0, most).join(", ")} and ${said.length - most} more`;
}

/**
 * One line when a dashboard has numbers that no schedule refreshes. `version`
 * changes when the widgets do. Nothing while it is not known, or all is well.
 */
export default function NotScheduled({ dashboardId, version, style }) {
  const [found, setFound] = useState(null);
  useEffect(() => {
    let here = true;
    setFound(null);
    if (!dashboardId) return undefined;
    api.getStandingStill?.(dashboardId)?.then((r) => { if (here) setFound(r); }).catch(() => {});
    return () => { here = false; };
  }, [dashboardId, version]);

  const can = useCan();
  const [hidden, setHidden] = useState(false);

  // Whoever only reads the dashboard can do nothing about it.
  if (!found || hidden || !can("write")) return null;
  const { tables = [], reads = [], scheduler_runs: runs } = found;
  if (tables.length === 0 && (runs || reads.length === 0)) return null;
  // Put away for these tables: it is back when there are others.
  const about = tables.map((t) => t.name).sort().join(",") || "scheduler";
  const key = `havn_not_scheduled_${dashboardId}`;
  if (safeGetItem(key) === about) return null;
  const all = tables.map((t) => (t.script ? `${t.name}, loaded by ${t.script}` : t.name)).join("\n");
  return (
    <p role="note" style={{ ...line, ...style }} title={all || undefined}>
      <span style={{ flex: 1, minWidth: 0 }}>
      {tables.length > 0
        ? <>Not scheduled: {namesOf(tables)}. These numbers change only when somebody runs it. Add it to a job under Build, Orchestration.</>
        : <>No scheduler is running, so these numbers change only when somebody runs a job.</>}
      </span>
      <button type="button" style={away} onClick={() => { safeSetItem(key, about); setHidden(true); }} title="Home still has it, under Needs attention">Hide</button>
    </p>
  );
}

const away = { flexShrink: 0, padding: 0, border: "none", background: "none", color: "inherit", font: "inherit", textDecoration: "underline", cursor: "pointer" };
const line = {
  display: "flex", alignItems: "baseline", gap: 12, margin: 0, padding: "6px 16px", fontSize: 12, color: "var(--havn-text-secondary)", overflowWrap: "anywhere",
  borderLeft: "3px solid var(--havn-yellow)", background: "color-mix(in srgb, var(--havn-yellow) 6%, transparent)",
};
