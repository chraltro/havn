import { $t } from "./words";
import React, { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { clockText } from "./timeAgo";
import WideTable from "./WideTable";

// Each kind of check: where it is written, when it runs by itself, and its own page.
const KINDS = [
  { id: "assertion", label: "Assertions", where: $t("@assert and @grain in a model"), when: "After every build of the model", to: "Quality:Assertions" },
  { id: "contract", label: "Contracts", where: "Files in contracts/", when: "With Check in the Run menu, or havn contracts", to: "Quality:Contracts" },
  { id: "unit", label: "Unit tests", where: "Files in tests/unit/", when: "Before the model is built, and with havn test", to: "Unit Tests" },
  { id: "anomaly", label: "Unusual numbers", where: "Every model, nothing to write", when: "After every build of the model", to: "Quality:Anomalies" },
  { id: "drift", label: "Schema drift", where: "Every table loaded from outside, nothing to write", when: "Before havn transform, and by hand", to: "Schema drift" },
  { id: "fresh", label: "Freshness", where: "Every model, nothing to write", when: "All the time", to: "Quality:Freshness" },
];
const LABEL = Object.fromEntries(KINDS.map((k) => [k.id, k.label]));
const STATUS = {
  fail: { label: "Failed", color: "var(--havn-red)" },
  warn: { label: "Warning", color: "var(--havn-yellow)" },
  not_run: { label: "Not run", color: "var(--havn-text-secondary)" },
  pass: { label: "Holds", many: $t("hold"), color: "var(--havn-green)" },
};
const ORDER = Object.keys(STATUS);
const go = { marginLeft: 6, padding: "2px 10px", fontSize: 12, cursor: "pointer", color: "var(--havn-text)", background: "none", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius)" };
const DAY = 24 * 3600 * 1000;
const latest = (times) => times.filter(Boolean).map(String).sort().pop() || null;
const held = (passed) => (passed == null ? "not_run" : passed ? "pass" : "fail");

/** Every check of every kind as one list: `{kind, table, check, status, says, at}`. */
export function allChecks({ assertions = [], contracts = [], tests = [], watched, anomalies = [], sources = [], freshness = [] }, now = Date.now()) {
  const rows = [];
  for (const a of assertions) rows.push({ kind: "assertion", table: a.model, check: a.expression, status: a.passed === false && a.severity === "warn" ? "warn" : held(a.passed), says: a.passed ? "" : a.not_run || a.detail, at: a.checked_at, sql: a.sql, file: a.file });
  for (const c of contracts) rows.push({ kind: "contract", table: c.model, check: c.name, status: c.passed === false && c.severity === "warn" ? "warn" : held(c.passed), says: c.passed ? "" : c.detail, at: c.checked_at, file: c.file });
  for (const t of tests) rows.push({ kind: "unit", table: t.model, check: t.name, status: t.last ? held(t.last.status === "pass") : "not_run", says: t.last?.status === "pass" ? "" : t.last?.message, at: t.last?.at, file: t.source_path });
  if (watched?.enabled) {
    for (const m of watched.models) {
      // A strange number is news for a day; the log of them is on the page of their own.
      const lately = anomalies.filter((a) => a.model === m.model && now - new Date(a.detected_at).getTime() < DAY);
      const found = lately.filter((a) => !a.settled_at);
      const learning = m.builds < watched.builds_needed;
      rows.push({
        kind: "anomaly", table: m.model, check: ["rows, empty cells, distinct values", ...m.summed].join(", "),
        status: found.length ? "warn" : learning ? "not_run" : "pass",
        says: found.length ? found.map((a) => a.message).join("; ")
          : learning ? `Starts after ${watched.builds_needed} builds (${m.builds} so far)`
            : lately.length ? `Back to normal ${clockText(lately[0].settled_at)}: ${lately[0].metric}` : "",
        at: found[0]?.detected_at || m.checked_at || null,
      });
    }
  }
  for (const s of sources) {
    if (!s.exists) continue;
    rows.push({ kind: "drift", table: s.name, check: "Columns and their types", status: !s.checked_at ? "not_run" : s.breaking ? "fail" : s.changes ? "warn" : "pass", says: s.changes ? `${s.changes} ${s.changes === 1 ? "change" : "changes"} in the last check` : "", at: s.checked_at });
  }
  for (const m of freshness) {
    if (m.kind === "gone") continue;
    rows.push({ kind: "fresh", table: m.model, check: "Built in the last 24 hours", status: m.is_stale ? "warn" : m.last_run_at ? "pass" : "not_run", says: "", at: m.last_run_at });
  }
  return rows.sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || String(a.table).localeCompare(String(b.table)));
}

/** "1 warning, 59 hold", the worst first. */
function Counts({ rows }) {
  return ORDER.map((id) => [id, rows.filter((r) => r.status === id).length]).filter(([, n]) => n)
    .map(([id, n], i) => <React.Fragment key={id}>{i > 0 && ", "}<span style={{ color: STATUS[id].color, fontWeight: 500 }}>{n.toLocaleString()} {(n > 1 && STATUS[id].many) || STATUS[id].label.toLowerCase()}</span></React.Fragment>);
}

/** What is checked, when, and how it went: every kind of check on one page. */
export default function AllChecks({ assertions, contracts, watched, anomalies, freshness, failures, onNavigate, onQuery, onOpenFile, styles: s }) {
  const [tests, setTests] = useState([]);
  const [sources, setSources] = useState([]);
  const [unread, setUnread] = useState([]);
  const [text, setText] = useState("");
  const [kind, setKind] = useState("all");
  const [status, setStatus] = useState("all");

  useEffect(() => {
    let gone = false;
    Promise.allSettled([api.getUnitTests(), api.getSentinelSources()]).then(([t, d]) => {
      if (gone) return;
      if (t.status === "fulfilled") setTests(t.value?.tests || []);
      if (d.status === "fulfilled") setSources(d.value || []);
      setUnread([t.status === "rejected" && "unit", d.status === "rejected" && "drift"].filter(Boolean));
    });
    return () => { gone = true; };
  }, [assertions]);

  const rows = useMemo(
    () => allChecks({ assertions, contracts, tests, watched, anomalies, sources, freshness }),
    [assertions, contracts, tests, watched, anomalies, sources, freshness],
  );
  const missing = [...failures, ...unread];
  const shown = rows.filter((r) => (kind === "all" || r.kind === kind) && (status === "all" || r.status === status)
    && `${r.table} ${r.check}`.toLowerCase().includes(text.toLowerCase()));
  const mark = (id) => <span style={{ color: STATUS[id].color, fontWeight: 500 }}>{STATUS[id].label}</span>;

  return (
    <>
      <p style={{ margin: "0 0 14px", fontSize: 17, fontWeight: 600 }}>
        {rows.length === 0 ? "Nothing is checked yet" : <Counts rows={rows} />}
      </p>
      {missing.length > 0 && <p role="status" style={{ margin: "-6px 0 14px", color: "var(--havn-red)" }}>{missing.map((id) => LABEL[id]).join(", ")}: Could not be read</p>}
      <details className="havn-fold">
        <summary>What is checked, and when</summary>
        <WideTable style={s.table}>
          <thead><tr>{["Kind", "Where it is written", "When it is checked", "Result", "Last checked"].map((h) => <th key={h} style={s.th}>{h}</th>)}</tr></thead>
          <tbody>
            {KINDS.map((k) => {
              const own = rows.filter((r) => r.kind === k.id);
              return (
                <tr key={k.id}>
                  <td style={s.td}><button type="button" style={s.expander} onClick={() => onNavigate?.(k.to)}>{k.label}</button></td>
                  <td style={{ ...s.td, color: "var(--havn-text-secondary)" }}>{k.where}</td>
                  <td style={{ ...s.td, color: "var(--havn-text-secondary)" }}>{k.when}</td>
                  <td style={s.td}>
                    {missing.includes(k.id) ? "Could not be read" : own.length === 0 ? <span style={{ color: "var(--havn-text-dim)" }}>None</span>
                      : <Counts rows={own} />}
                  </td>
                  <td style={{ ...s.td, whiteSpace: "nowrap" }}>{clockText(latest(own.map((r) => r.at))) || "–"}</td>
                </tr>
              );
            })}
          </tbody>
        </WideTable>
      </details>
      <div style={s.toolbar}>
        <input style={s.filterInput} placeholder="Filter by table or check..." aria-label="Filter checks by table or check" value={text} onChange={(e) => setText(e.target.value)} />
        <select style={s.filterSelect} aria-label="Kind of check" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="all">All kinds</option>
          {KINDS.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
        </select>
        <select style={s.filterSelect} aria-label="Result of the check" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="all">All results</option>
          {ORDER.map((id) => <option key={id} value={id}>{STATUS[id].label}</option>)}
        </select>
        <span style={s.count}>{shown.length.toLocaleString()} of {rows.length.toLocaleString()}</span>
      </div>
      <WideTable style={s.table} className="havn-lines">
        <thead><tr>{["Table", "Kind", "Check", "Result", "When", ""].map((h) => <th key={h} style={s.th}>{h}</th>)}</tr></thead>
        <tbody>
          {shown.length === 0 && <tr><td colSpan={6} style={{ ...s.td, color: "var(--havn-text-dim)" }}>No checks match.</td></tr>}
          {shown.map((r, i) => (
            <tr key={i}>
              <td style={{ ...s.td, fontWeight: 500 }}>{r.table}</td>
              <td data-label="Kind" style={{ ...s.td, whiteSpace: "nowrap", color: "var(--havn-text-secondary)" }}>{LABEL[r.kind]}</td>
              <td data-label="Check" style={{ ...s.td, fontFamily: r.kind === "assertion" ? "var(--havn-font-mono)" : undefined }}>{r.check}</td>
              <td data-label="Result" style={s.td}><span>{mark(r.status)}{r.says && <span style={{ color: "var(--havn-text-secondary)" }}> {r.says}</span>}</span></td>
              <td data-label="When" style={{ ...s.td, whiteSpace: "nowrap" }}>{clockText(r.at) || "–"}</td>
              <td style={{ ...s.td, whiteSpace: "nowrap", textAlign: "right" }}>
                {r.sql && onQuery && <button type="button" style={go} onClick={() => onQuery(r.sql)}>See rows</button>}
                {r.status !== "pass" && r.file && onOpenFile && <button type="button" style={go} onClick={() => onOpenFile(r.file)}>Open</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </WideTable>
    </>
  );
}
