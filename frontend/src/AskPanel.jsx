import React, { useState, useEffect, useRef, useMemo } from "react";
import { api } from "./api";
import ChartPanel from "./ChartPanel";
import { pivotByColor } from "./charts/columns";
import SortableTable from "./SortableTable";
import { formatNumber, reportStyle } from "./table/cells";
import { TYPE_NUMBER } from "./table/columnTypes";
import { plainName } from "./plainName";
import LoadError from "./LoadError";
import Waiting from "./Waiting";
import { useSimpleViewEnabled } from "./shell/SimpleViewLink";
import { ask as askInConversation, comeBack, draft, keepDraft, open, showNumbers, startOver, useAskConversation } from "./askStore";
import { clockText, timeAgo } from "./timeAgo";

/*
 * Ask: a question box over the semantic layer. The model only picks metrics,
 * dimensions, grain, filters and a range from metrics/*.yml; havn compiles
 * and runs the query. Every answer shows how it was produced.
 */

/** What a column of an answer is called: the label and unit in the metric's file, else its name in plain words. */
export function called(metrics) {
  const by = new Map((metrics || []).filter((m) => m.label || m.unit).map((m) => [m.name, [m.label || plainName(m.name).replace(/, %$/, m.unit ? "" : ", %"), m.unit].filter(Boolean).join(", ")]));
  return (column) => by.get(column) ?? plainName(column);
}

function specSummary(spec, metrics) {
  if (!spec) return "";
  const name = called(metrics);
  const parts = [(spec.metrics || []).map(name).join(", ")];
  if (spec.dimensions?.length) parts.push(`by ${spec.dimensions.map(name).join(", ")}`);
  if (spec.grain) parts.push(`per ${spec.grain}`);
  for (const f of spec.filters || []) {
    const v = Array.isArray(f.value) ? f.value.join(", ") : String(f.value);
    parts.push(`${name(f.dimension)} ${f.op} ${v}`);
  }
  if (spec.start || spec.end) parts.push(`${spec.start || "…"} to ${spec.end || "…"}`);
  if (spec.limit) parts.push(`limit ${spec.limit}`);
  return parts.join(" · ");
}

/** Wide rows for a chart with a series dimension: one column per series value. */
export function pivotForChart(result, chart) {
  const { columns, rows } = result;
  const xi = columns.indexOf(chart.x);
  if (!chart.series || chart.y.length !== 1) {
    const yi = chart.y.map((y) => columns.indexOf(y));
    return { columns: [chart.x, ...chart.y], rows: rows.map((r) => [r[xi], ...yi.map((i) => r[i])]) };
  }
  return pivotByColor(columns, rows, { x: chart.x, y: chart.y[0], color: chart.series });
}

function AnswerChart({ result, chart, name }) {
  const data = useMemo(
    () => (chart && (chart.type === "bar" || chart.type === "line") ? pivotForChart(result, chart) : null),
    [result, chart],
  );
  if (!chart || !result?.rows?.length) return null;
  if (chart.type === "number") {
    const i = result.columns.indexOf(chart.y[0]);
    const v = result.rows[0][i];
    return (
      <div style={st.kpi}>
        <div style={st.kpiValue}>{typeof v === "number" ? formatNumber(v, reportStyle([v], TYPE_NUMBER)) : String(v ?? "–")}</div>
        <div style={st.dim}>{name(chart.y[0])}</div>
      </div>
    );
  }
  if (!data) return null;
  return (
    <div style={st.chartBox}>
      <ChartPanel columns={chart.series ? [name(data.columns[0]), ...data.columns.slice(1)] : data.columns.map(name)} rows={data.rows} forcedType={chart.type} wide={!!chart.series} compact />
    </div>
  );
}

function Provenance({ answer }) {
  const [open, setOpen] = useState(false);
  return (
    <div style={st.prov}>
      <button style={st.linkBtn} onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? "▾" : "▸"} How this was answered
      </button>
      {open && (
        <div style={st.provBody}>
          <div style={st.provLabel}>Query spec</div>
          <pre style={st.pre}>{JSON.stringify(answer.spec, null, 2)}</pre>
          <div style={st.provLabel}>Compiled SQL</div>
          <pre style={st.pre}>{answer.sql}</pre>
          <div style={st.provLabel}>Metrics</div>
          {(answer.metrics || []).map((m) => (
            <div key={m.name} style={st.mono}>
              {m.name} = {m.measure} on {m.model}
              {m.filters?.length ? ` where ${m.filters.join(" and ")}` : ""}
              <span style={st.dim}> ({m.source_path})</span>
            </div>
          ))}
          <div style={st.provLabel}>Lineage</div>
          {(answer.lineage || []).map((l) => (
            <div key={l.root} style={st.mono}>
              {l.nodes.map((n) => n.name).join(" ← ")}
              {l.sources?.length ? <span style={st.dim}>  sources: {l.sources.join(", ")}</span> : null}
            </div>
          ))}
          {answer.freshness && <div style={st.provLabel}>Freshness</div>}
          {(answer.freshness || []).map((f) => (
            <div key={f.model} style={st.mono}>
              <span style={{ color: f.is_stale ? "var(--havn-yellow)" : f.never_built ? "var(--havn-red)" : "var(--havn-green)" }}>●</span>{" "}
              {f.model}: {f.never_built ? "never built" : `built ${clockText(f.last_run_at)} (${f.hours_since_run}h ago)${f.is_stale ? ", stale" : ""}`}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Unanswerable({ answer, onAsk, onAccepted }) {
  const [saved, setSaved] = useState(null);
  const [error, setError] = useState(null);
  const sug = answer.suggested_metric;
  const accept = async () => {
    setError(null);
    try {
      const r = await api.acceptSuggestedMetric(sug.definition, sug.path);
      setSaved(r.path);
      onAccepted?.();
    } catch (e) {
      setError(e.message);
    }
  };
  return (
    <div>
      <div style={st.notice}>No defined metric answers this. {answer.explanation}</div>
      {answer.closest_metrics?.length > 0 && (
        <div style={st.row}>
          <span style={st.dim}>Closest metrics:</span>
          {answer.closest_metrics.map((c) => (
            <span key={c.name} style={st.chip} title={c.description}>{c.name}</span>
          ))}
        </div>
      )}
      {sug?.yaml && (
        <div style={st.suggestion}>
          <div style={st.provLabel}>A metric you could add ({sug.path})</div>
          <pre style={st.pre}>{sug.yaml}</pre>
          {saved ? (
            <div style={{ color: "var(--havn-green)" }}>Saved {saved}. Ask again to use it.</div>
          ) : (
            <button style={st.btn} onClick={accept}>Add to metrics/</button>
          )}
          {error && <div style={st.err}>{error}</div>}
        </div>
      )}
      {answer.exploratory_available && !answer.exploratory && (
        <button style={st.btnGhost} onClick={() => onAsk(answer.question, { exploratory: true })}>
          Try exploratory SQL (unverified)
        </button>
      )}
      {answer.exploratory && (
        <div style={st.exploratory}>
          <div style={st.unverified}>Unverified exploratory SQL, not from the semantic layer</div>
          <pre style={st.pre}>{answer.exploratory.sql}</pre>
          {answer.exploratory.error && <div style={st.err}>{answer.exploratory.error}</div>}
          {answer.exploratory.result && (
            <SortableTable maxHeight={280} columns={answer.exploratory.result.columns} rows={answer.exploratory.result.rows} />
          )}
        </div>
      )}
    </div>
  );
}

/** What was asked before, to go on with. */
function Earlier({ list, onCleared }) {
  const [sure, setSure] = useState(false);
  const [error, setError] = useState(null);
  const clear = () => {
    if (!sure) return setSure(true);
    api.clearAskConversations().then(onCleared).catch((e) => setError(e.message));
  };
  return (
    <section aria-labelledby="ask-earlier" style={st.earlier}>
      <div style={st.row}>
        <h3 id="ask-earlier" style={{ ...st.provLabel, margin: 0 }}>Earlier conversations</h3>
        <button style={st.linkBtn} onClick={clear} onBlur={() => setSure(false)}>{sure ? `Clear all ${list.length}?` : "Clear"}</button>
      </div>
      {error && <div role="alert" style={st.err}>{error}</div>}
      {list.map((c) => (
        <button key={c.id} style={st.earlierRow} onClick={() => open(c)}>
          <span style={st.earlierName}>{c.turns[0].question}</span>
          <span style={st.dim}>{c.turns.length > 1 ? `${c.turns.length} questions, ` : ""}{timeAgo(c.at)}</span>
        </button>
      ))}
    </section>
  );
}

/** The numbers of an answer. One that was kept has none until it is read again. */
function Numbers({ answer: a, turn, onNumbers }) {
  if (!a.result) {
    if (turn.reading) return <div style={st.dim}><Waiting label="Loading the numbers" /></div>;
    return (
      <div style={st.row}>
        <button style={st.btnGhost} onClick={onNumbers}>Show the numbers</button>
        {turn.failed && <span role="alert" style={st.err}>{turn.failed}</span>}
      </div>
    );
  }
  const name = called(a.metrics);
  return (
    <>
      <AnswerChart result={a.result} chart={a.chart} name={name} />
      <div style={st.tableBox}>
        <SortableTable maxHeight={280} report columns={a.result.columns} labels={a.result.columns.map(name)} rows={a.result.rows} columnTypes={a.result.column_types} />
      </div>
      {a.result.truncated && <div style={st.dim}>Result capped at ai.max_rows.</div>}
    </>
  );
}

function Answer({ turn, onAsk, onAccepted, onNumbers }) {
  const a = turn.answer;
  if (!a) return <div style={st.dim}>Thinking…</div>;
  if (a.status === "error") return <div style={st.err}>{a.error || "Something went wrong."}</div>;
  return (
    <div style={st.answer}>
      {a.status === "answered" && (
        <>
          <div style={st.row}>
            <span style={st.verified}>Verified</span>
            <span style={st.specLine}>{specSummary(a.spec, a.metrics)}</span>
          </div>
          {a.explanation && <div style={st.explain}>{a.explanation}</div>}
          {a.summary && <div style={st.explain}>{a.summary}</div>}
          <Numbers answer={a} turn={turn} onNumbers={onNumbers} />
          <Provenance answer={a} />
        </>
      )}
      {a.status === "clarify" && <div style={st.explain}>{a.clarification}</div>}
      {(a.status === "unanswerable" || a.status === "exploratory") && (
        <Unanswerable answer={a} onAsk={onAsk} onAccepted={onAccepted} />
      )}
      {(a.warnings || []).map((w, i) => (
        <div key={i} style={st.warn}>⚠ {w}</div>
      ))}
    </div>
  );
}

export default function AskPanel() {
  const hasSimpleView = useSimpleViewEnabled();
  const [status, setStatus] = useState(null);
  // The status request itself failed: the server is unreachable, which says nothing about the ai: config.
  const [statusError, setStatusError] = useState(null);
  const { turns, busy } = useAskConversation();
  const [input, setText] = useState(draft);
  const setInput = (text) => { setText(text); keepDraft(text); };
  const [earlier, setEarlier] = useState([]);
  const endRef = useRef(null);

  const loadStatus = () => api.getAskStatus()
    .then((s) => { setStatus(s); setStatusError(null); })
    .catch((e) => setStatusError(e.message || "Request failed"));
  useEffect(() => { loadStatus(); comeBack(); }, []);
  const started = turns.length > 0;
  // The list stands on the empty page.
  useEffect(() => {
    if (!started) api.getAskConversations().then((r) => setEarlier(r.conversations)).catch(() => {});
  }, [started]);
  useEffect(() => { endRef.current?.scrollIntoView?.({ behavior: "smooth" }); }, [turns]);

  const ask = async (question, options = {}) => {
    const q = (question ?? input).trim();
    if (!q || busy) return;
    setInput("");
    await askInConversation(q, options);
  };

  const local = status?.is_local;
  return (
    <div style={st.container}>
      <div style={st.header}>
        <div>
          <div style={st.title}>Ask the warehouse</div>
          <div style={st.dim}>
            Answers come from the {status?.metrics ?? "…"} metrics in metrics/*.yml, never from free-form SQL.
          </div>
          <div style={st.dim}>
            {hasSimpleView && <>For a number no metric has, ask in the <a href="/simple" style={st.link}>simple view</a>, which writes a new model. </>}
            To have a change read, use AI review in Ship.
          </div>
        </div>
        {turns.length > 0 && (
          <button style={st.btnGhost} onClick={startOver}>New conversation</button>
        )}
      </div>

      {statusError && <LoadError what="Ask status" error={statusError} onRetry={loadStatus} style={{ margin: "8px 12px" }} />}
      {status && !status.configured && (
        <div style={st.notice}>
          Ask is not configured: {status.error} Set up the <code>ai:</code> section of project.yml (see the Ask wiki page).
        </div>
      )}

      <div style={st.thread}>
        {turns.length === 0 && status?.examples?.length > 0 && (
          <div style={st.empty}>
            <div style={st.dim}>Try:</div>
            {status.examples.map((e) => (
              <button key={e} style={st.chip} onClick={() => setInput(e)}>{e}</button>
            ))}
          </div>
        )}
        {!started && earlier.length > 0 && <Earlier list={earlier} onCleared={() => setEarlier([])} />}
        {turns.map((t, i) => (
          <div key={i} style={st.turn}>
            <div style={st.question}>{t.question}</div>
            <Answer turn={t} onAsk={ask} onAccepted={loadStatus} onNumbers={() => showNumbers(i)} />
          </div>
        ))}
        <div ref={endRef} />
      </div>

      <div style={st.inputRow}>
        <input
          aria-label="Question"
          style={st.input}
          value={input}
          placeholder={turns.length ? "Refine: “now by month”, “only this year”…" : "Ask a question about your metrics"}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") ask(); }}
          disabled={busy || (status && !status.configured)}
        />
        <button style={st.btn} onClick={() => ask()} disabled={busy || !input.trim()}>
          {busy ? "Asking…" : "Ask"}
        </button>
      </div>
      {status?.configured && (
        <div style={st.privacy}>
          {status.provider === "agent" ? `The ${status.agent} CLI (the same agent as the sidebar)` : `${status.provider}:${status.model} ${local ? "(on this machine)" : `at ${status.base_url}`}`} receives catalog metadata only
          {status.share_dimension_values ? " plus distinct dimension values" : ""}
          {status.summarize_results ? "; result rows only when you ask for a summary" : ", never row data"}.
        </div>
      )}
    </div>
  );
}

const st = {
  container: { display: "flex", flexDirection: "column", height: "100%", padding: "16px 20px", gap: 12, overflow: "hidden", boxSizing: "border-box" },
  header: { display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12 },
  title: { fontSize: 16, fontWeight: 600, color: "var(--havn-text)" },
  dim: { color: "var(--havn-text-secondary)", fontSize: 12 },
  thread: { flex: 1, overflowY: "auto", display: "flex", flexDirection: "column", gap: 18, paddingRight: 4 },
  empty: { display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginTop: 8 },
  turn: { display: "flex", flexDirection: "column", gap: 8 },
  question: { alignSelf: "flex-start", background: "var(--havn-bg-tertiary, var(--havn-bg-secondary))", color: "var(--havn-text)", padding: "6px 10px", borderRadius: "var(--havn-radius, 6px)", fontSize: 13, fontWeight: 500 },
  answer: { display: "flex", flexDirection: "column", gap: 8, borderLeft: "2px solid var(--havn-border)", paddingLeft: 12 },
  row: { display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" },
  verified: { fontSize: 10, fontWeight: 700, letterSpacing: 0.5, textTransform: "uppercase", color: "var(--havn-green)", border: "1px solid var(--havn-green)", borderRadius: 4, padding: "1px 6px" },
  unverified: { fontSize: 11, fontWeight: 700, color: "var(--havn-yellow)", marginBottom: 4 },
  specLine: { fontFamily: "var(--havn-font-mono)", fontSize: 12, color: "var(--havn-text-secondary)" },
  explain: { fontSize: 13, color: "var(--havn-text)" },
  chartBox: { height: 260, border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius, 6px)", overflow: "hidden" },
  // The table caps and scrolls itself (header pinned); scrolling this box
  // too made the header scroll away with the rows.
  tableBox: { border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius, 6px)", overflow: "hidden" },
  kpi: { padding: "10px 0" },
  kpiValue: { fontSize: 32, fontWeight: 600, color: "var(--havn-text)", fontVariantNumeric: "tabular-nums" },
  prov: { fontSize: 12 },
  provBody: { display: "flex", flexDirection: "column", gap: 4, marginTop: 6 },
  provLabel: { fontSize: 11, fontWeight: 600, color: "var(--havn-text-secondary)", textTransform: "uppercase", letterSpacing: 0.4, marginTop: 6 },
  pre: { margin: 0, padding: 8, background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: 4, fontFamily: "var(--havn-font-mono)", fontSize: 12, color: "var(--havn-text)", whiteSpace: "pre-wrap", overflowX: "auto" },
  mono: { fontFamily: "var(--havn-font-mono)", fontSize: 12, color: "var(--havn-text)" },
  notice: { fontSize: 13, color: "var(--havn-text)", background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius, 6px)", padding: "8px 10px" },
  suggestion: { display: "flex", flexDirection: "column", gap: 6, marginTop: 6 },
  exploratory: { border: "1px dashed var(--havn-yellow)", borderRadius: "var(--havn-radius, 6px)", padding: 8, marginTop: 6 },
  chip: { fontSize: 12, padding: "3px 8px", borderRadius: 12, border: "1px solid var(--havn-border)", background: "transparent", color: "var(--havn-text)", cursor: "pointer" },
  warn: { fontSize: 12, color: "var(--havn-yellow)" },
  err: { fontSize: 13, color: "var(--havn-red)" },
  inputRow: { display: "flex", gap: 8 },
  input: { flex: 1, padding: "8px 10px", fontSize: 14, background: "var(--havn-bg-secondary)", color: "var(--havn-text)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius, 6px)", outline: "none" },
  btn: { padding: "6px 14px", fontSize: 13, background: "var(--havn-accent)", color: "var(--havn-bg)", border: "none", borderRadius: "var(--havn-radius, 6px)", cursor: "pointer", alignSelf: "flex-start" },
  btnGhost: { padding: "4px 10px", fontSize: 12, background: "transparent", color: "var(--havn-text-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius, 6px)", cursor: "pointer", alignSelf: "flex-start" },
  earlier: { display: "flex", flexDirection: "column", gap: 2, maxWidth: 720 },
  earlierRow: { display: "flex", justifyContent: "space-between", gap: 12, padding: "7px 10px", background: "transparent", border: "none", borderBottom: "1px solid var(--havn-border)", color: "var(--havn-text)", fontSize: 13, textAlign: "left", cursor: "pointer" },
  earlierName: { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  link: { color: "var(--havn-accent)" },
  linkBtn: { background: "none", border: "none", padding: 0, color: "var(--havn-accent)", cursor: "pointer", fontSize: 12 },
  privacy: { fontSize: 11, color: "var(--havn-text-secondary)" },
};
