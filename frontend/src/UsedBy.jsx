import React, { useEffect, useState } from "react";
import { api } from "./api";
import { dashboardPath, tabToPath } from "./navigation";

/*
 * Who sees it when a model changes: the dashboards, reports, answers, metrics
 * and exports that read it, or read something made from it.
 */

const TITLES = {
  dashboard: ["dashboard", "Dashboards"], report: ["subscription", "Subscriptions"], answer: ["saved answer", "Saved answers"], metric: ["metric", "Metrics"],
  export: ["export", "Exports"], notebook: ["notebook", "Notebooks"], exposure: ["declared use", "Declared in exposures.yml"],
};

/** The uses of `tables`: null while they are read, `{failed}` when they could not be. Read again when `version` changes. */
export function useUsedBy(tables, version) {
  const [found, setFound] = useState(null);
  const key = tables.join("\n");
  useEffect(() => {
    setFound(null);
    if (!key) return undefined;
    let here = true;
    Promise.resolve(api.getUsedBy?.(key.split("\n")))
      .then((r) => { if (here) setFound(r || null); })
      .catch((e) => { if (here) setFound({ uses: [], downstream: [], failed: e.message || "Request failed" }); });
    return () => { here = false; };
  }, [key, version]);
  return found;
}

/** "2 dashboards, 1 metric", or an empty string. */
export function usesInWords(uses) {
  return Object.entries(TITLES).map(([kind, [one]]) => {
    const n = uses.filter((u) => u.kind === kind).length;
    return n ? `${n} ${one}${n === 1 ? "" : "s"}` : null;
  }).filter(Boolean).join(", ");
}

function Name({ use, onOpenFile }) {
  if (use.kind === "dashboard" || use.kind === "report") {
    const href = use.kind === "dashboard" ? dashboardPath(use.id) : tabToPath("Reports");
    const go = (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
      e.preventDefault();
      history.pushState({}, "", href);
      window.dispatchEvent(new PopStateEvent("popstate"));
    };
    return <a href={href} onClick={go} style={s.link}>{use.name}</a>;
  }
  if (use.kind === "answer") return <a href={`/simple/a/${encodeURIComponent(use.id)}`} style={s.link}>{use.name}</a>;
  if (use.path && onOpenFile) return <button type="button" onClick={() => onOpenFile(use.path)} style={s.link} title={`Open ${use.path}`}>{use.name}</button>;
  if (/^https?:\/\//.test(use.url || "")) return <a href={use.url} target="_blank" rel="noreferrer" style={s.link}>{use.name}</a>;
  return <span>{use.name}</span>;
}

/** The uses by kind, each a link to where it is. `plain` leaves the links out. */
export function UseList({ uses, onOpenFile, plain }) {
  return Object.entries(TITLES).map(([kind, [, title]]) => {
    const here = uses.filter((u) => u.kind === kind);
    if (!here.length) return null;
    return (
      <div key={kind} style={s.kind}>
        <div style={s.title}>{title}</div>
        <ul style={s.list}>
          {here.map((u, i) => (
            <li key={u.id || u.path || i} style={s.row}>
              {plain ? u.name : <Name use={u} onOpenFile={onOpenFile} />}
              {u.through && <span style={s.through}> through {u.through}</span>}
            </li>
          ))}
        </ul>
      </div>
    );
  });
}

const s = {
  kind: { marginBottom: 12 },
  title: { fontSize: 12, fontWeight: 600, color: "var(--havn-text-secondary)", marginBottom: 2 },
  list: { listStyle: "none", margin: 0, padding: 0 },
  row: { padding: "3px 0", fontSize: 13, color: "var(--havn-text)", overflowWrap: "anywhere" },
  link: { background: "none", border: "none", padding: 0, font: "inherit", color: "var(--havn-accent)", cursor: "pointer", textAlign: "left", textDecoration: "none" },
  through: { color: "var(--havn-text-secondary)", fontSize: 12 },
};
