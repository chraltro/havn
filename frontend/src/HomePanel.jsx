import { $said, $t } from "./words";
import { many } from "./plural";
import React, { useState, useEffect, useCallback } from "react";
import Waiting from "./Waiting";
import { api } from "./api";
import { btn } from "./buttonStyle";
import { runName, startedText } from "./runOrigin";
import { clockText } from "./timeAgo";
import { useCan } from "./AuthContext";
import Name from "./Name";
import { runLabel, runSays } from "./runSteps";
import { whileSeen } from "./whileSeen";

/*
 * Home: "is my data OK, and if not, what do I click?" Four health tiles, a
 * ranked attention queue with the next action on each row, the last 24 hours
 * of runs, and every model per layer with its status. One GET /api/home.
 * Before the warehouse has any data it shows the first-run panel instead.
 */

export function timeAgo(dateStr) {
  if (!dateStr) return "";
  const d = new Date(/[TZ]/.test(dateStr) ? dateStr : dateStr.replace(" ", "T"));
  const s = Math.floor((Date.now() - d.getTime()) / 1000);
  if (Number.isNaN(s)) return "";
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export function fmtDuration(ms) {
  if (ms == null) return "–";
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)}s`;
  return `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
}

export function fmtBytes(n) {
  if (n == null) return "–";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return { value: v >= 10 || i === 0 ? v.toFixed(0) : v.toFixed(1), unit: units[i] };
}

const STATUS = {
  failing: { color: "var(--havn-red)", label: $t("failing") },
  blocked: { color: "var(--havn-red)", label: $t("blocked") },
  changed: { color: "var(--havn-yellow)", label: $t("changed") },
  never_built: { color: "var(--havn-text-dim)", label: $t("not built") },
  fresh: { color: "var(--havn-green)", label: $t("fresh") },
  // Branch warehouses: not built on this branch, read from the base.
  deferred: { color: "var(--havn-text-dim)", label: $t("from base") },
  source: { color: "transparent", ring: "var(--havn-accent)", label: $t("loaded table") },
};

// What the word for each colour means, in the order of the legend.
const MEANS = {
  failing: "the last build or a check failed",
  blocked: "not built, since something it reads from failed",
  changed: "the file is newer than the table",
  never_built: "no table yet",
  deferred: "not built on this branch, read from the base",
  fresh: "built from the file as it is now",
  source: "raw data from a source, no file of its own",
};

const LAYER_PREVIEW = 8;
const LOOK_AGAIN = 60_000;

export default function HomePanel({
  running, refreshKey, onNavigate, onOpenFile, onRunPipeline, onQuery, onClearSample,
  onAttentionCount, firstRun, showConfirm,
}) {
  const can = useCan();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  const show = useCallback((d) => {
    setData(d);
    setError(null);
    onAttentionCount?.((d.attention || []).filter((a) => a.severity === "error").length);
  }, [onAttentionCount]);

  const load = useCallback(async () => {
    try {
      show(await api.getHome());
    } catch (e) {
      setError(e.message);
    }
  }, [show]);

  const [restoring, setRestoring] = useState(null);
  const [restoreError, setRestoreError] = useState(null);

  async function restoreDeploy(item) {
    const ok = showConfirm
      ? await showConfirm(
          `Restore ${item.subject}?`,
          `${$said(item.title)}. Restoring puts the models it touched back as they were before it started. Data loaded into them since is replaced.`,
          "Restore", true,
        )
      : window.confirm(`Restore ${item.subject} to how it was before this deploy?`);
    if (!ok) return;
    setRestoring(item.deploy_id);
    setRestoreError(null);
    try {
      await api.restoreDeploy(item.deploy_id);
      await load();
    } catch (e) {
      setRestoreError(`Restore failed: ${e.message}`);
    } finally {
      setRestoring(null);
    }
  }

  async function release(item) {
    setRestoreError(null);
    try {
      await api.releaseModel(item.subject);
      await load();
    } catch (e) {
      setRestoreError(`Release failed: ${e.message}`);
    }
  }

  const [backingUp, setBackingUp] = useState(false);
  async function backUp() {
    setBackingUp(true);
    setRestoreError(null);
    try {
      await api.takeBackup();
      await load();
    } catch (e) {
      setRestoreError(`Backup failed: ${e.message}`);
    } finally {
      setBackingUp(false);
    }
  }

  /** Put an entry away until it goes wrong again, or bring it back. */
  async function dismiss(item, away) {
    setRestoreError(null);
    try {
      show(await api.dismissAttention(item.key, away));
    } catch (e) {
      setRestoreError(e.message);
      load();
    }
  }

  // Reload when a run finishes (the parent bumps refreshKey) or stops, and now
  // and then for what a job or somebody else has put right.
  useEffect(() => {
    if (running) return undefined;
    load();
    return whileSeen(load, LOOK_AGAIN);
  }, [load, running, refreshKey]);

  if (error && !data) {
    return (
      <div className="havn-page" style={s.page}>
        <div style={s.errorBox}>
          Could not load pipeline health: {error}
          <button style={{ ...s.btn, marginLeft: 12 }} onClick={load}>Retry</button>
        </div>
      </div>
    );
  }
  if (!data) return <div className="havn-page" style={s.page}><div style={s.dim}><Waiting label="Loading the state of the project" /></div></div>;
  if (!data.has_data) return firstRun;

  const t = data.tiles;
  const last = t.last_run;
  const totalChecks = t.checks.passed + t.checks.failed + t.checks.warned + (t.checks.not_run || 0);
  const size = fmtBytes(t.warehouse.size_bytes);

  return (
    <div className="havn-page" style={s.page}>
      {data.is_sample && (
        <div style={s.banner}>
          <span>You're running the sample earthquake project.</span>
          {data.can_start_fresh && can("write") && <button style={s.btn} onClick={onClearSample}>Start fresh</button>}
        </div>
      )}

      <div style={s.head}>
        <div>
          <h1 style={s.h1}>Pipeline health</h1>
          <div style={s.sub}>
            {last
              ? <span title={clockText(last.started_at, true)}>Last run {timeAgo(last.started_at)} · {runName(last)}{startedText(last) && ` · ${startedText(last)}`}</span>
              : "No pipeline runs yet"}
          </div>
        </div>
        {can("execute") && (
          <div style={s.run}>
            <button style={s.btnPrimary} onClick={onRunPipeline} disabled={running} aria-describedby="havn-run-says"
                    title={running ? "A run is already in progress" : undefined}>
              {running ? "Running…" : `▶ ${data.steps?.export ? runLabel(data.steps) : "Run pipeline"}`}
            </button>
            <span id="havn-run-says" style={s.runSays}>{runSays(data.steps)}</span>
          </div>
        )}
      </div>

      {/* Tiles */}
      <section className="havn-two-col" style={s.tiles} aria-label="Health summary">
        <Tile
          label="Models"
          value={t.models.total}
          detail={t.models.total === 0 ? "No models yet"
            : [
                t.models.failing ? <span key="f" style={s.bad}>{t.models.failing} failing</span> : null,
                t.models.skipped ? <span key="s" style={s.warn}>{t.models.skipped} skipped</span> : null,
                t.models.changed ? <span key="c" style={s.warn}>{t.models.changed} changed</span> : null,
                t.models.never_built ? <span key="n">{t.models.never_built} not built</span> : null,
                t.models.deferred ? <span key="d">{t.models.deferred} from {data.branch?.base || "base"}</span> : null,
                <span key="u">{t.models.up_to_date} up to date</span>,
              ].filter(Boolean).reduce((acc, el, i) => (i ? [...acc, " · ", el] : [el]), [])}
          onClick={() => onNavigate("DAG")}
        />
        <Tile
          label="Checks passing"
          value={t.checks.passed}
          unit={totalChecks ? ` / ${totalChecks}` : null}
          detail={
            t.checks.failed || t.checks.warned || t.checks.not_run || t.checks.contracts_failed
              ? [
                  t.checks.failed ? <span key="f" style={s.bad}>{t.checks.failed} failing</span> : null,
                  t.checks.warned ? <span key="w" style={s.warn}>{t.checks.warned} warning{t.checks.warned === 1 ? "" : "s"}</span> : null,
                  t.checks.not_run ? <span key="r" style={s.warn}>{t.checks.not_run} not run</span> : null,
                  t.checks.contracts_failed ? <span key="k" style={s.bad}>{t.checks.contracts_failed} contract{t.checks.contracts_failed === 1 ? "" : "s"} broken</span> : null,
                ].filter(Boolean).reduce((acc, el, i) => (i ? [...acc, " · ", el] : [el]), [])
              : totalChecks ? <span style={s.ok}>{"✓"} all passing</span> : "No checks yet · add @assert to a model"
          }
          onClick={() => onNavigate("Quality")}
        />
        <Tile
          label="Last run"
          value={last ? fmtDuration(last.duration_ms) : "–"}
          detail={last
            ? <>
                <span style={last.status === "success" ? s.ok : s.bad}>
                  {outcomeText(last)}
                </span>
                {last.rows ? ` · ${many(last.rows, "row")}` : ""}
              </>
            : "Run the pipeline to see results"}
          onClick={() => onNavigate("Runs")}
        />
        <Tile
          label="Warehouse"
          value={typeof size === "string" ? size : size.value}
          unit={typeof size === "string" ? null : ` ${size.unit}`}
          detail={t.warehouse.last_backup
            ? <>last backup {timeAgo(t.warehouse.last_backup.timestamp)} · {t.warehouse.last_backup.verified
                ? <span style={s.ok}>verified</span> : <span style={s.warn}>unverified</span>}</>
            : t.warehouse.backup?.running && !t.warehouse.backup.problem
              ? "first backup soon"
              : <span style={s.warn}>no backup yet</span>}
          onClick={() => onNavigate("Settings")}
          action={t.warehouse.backup?.supported && can("write") && (
            <button type="button" style={s.tileAction} disabled={backingUp} onClick={backUp}>
              {backingUp ? "Backing up…" : "Back up now"}
            </button>
          )}
        />
      </section>

      <div className="havn-one-col" style={s.grid2}>
        <Attention items={data.attention} dismissed={data.dismissed || []} onDismiss={dismiss} total={data.attention_total || data.attention.length}
                   onOpenFile={onOpenFile} onQuery={onQuery} onNavigate={onNavigate}
                   onRestoreDeploy={restoreDeploy} onRelease={release} restoring={restoring} restoreError={restoreError} />
        <RunsChart runs={data.runs} onNavigate={onNavigate} />
      </div>

      <Layers layers={data.layers} onOpenFile={onOpenFile} />
    </div>
  );
}

function Tile({ label, value, unit, detail, onClick, action }) {
  const tile = (
    <button type="button" style={s.tile} onClick={onClick}>
      <div style={s.tileLabel}>{label}</div>
      <div style={s.tileValue}>{value}{unit && <small style={s.tileUnit}>{unit}</small>}</div>
      <div style={s.tileDetail}>{detail}</div>
    </button>
  );
  if (!action) return tile;
  return <div style={s.tileWithAction}>{tile}{action}</div>;
}

const KIND_ICON = { answer: "?", deploy: "↺", build: "!", assertion: "!", contract: "!", freshness: "⏱", anomaly: "~", held: "‖", backup: "!", unscheduled: "⏱" };

function Attention({ items, dismissed, onDismiss, total, onOpenFile, onQuery, onNavigate, onRestoreDeploy, onRelease, restoring, restoreError }) {
  const can = useCan();
  const [showAway, setShowAway] = useState(false);
  return (
    <section aria-labelledby="havn-attention-h">
      <h2 id="havn-attention-h" style={s.h2}>Needs attention</h2>
      {restoreError && <div role="alert" style={s.errorBox}>{restoreError}</div>}
      {items.length === 0 ? (
        <div style={{ ...s.card, ...s.empty }}>
          <span style={{ ...s.ok, fontSize: 18 }}>{"✓"}</span>
          <div>
            <div style={{ fontWeight: 500 }}>Nothing needs attention</div>
            <div style={s.dim}>No failed builds, checks, contracts, late sources, anomalies or saved answers to look at.</div>
          </div>
        </div>
      ) : (
        <ul style={{ ...s.card, ...s.list }}>
          {items.map((a, i) => {
            const bad = a.severity === "error";
            return (
              <li key={i} style={s.item}>
                <span
                  style={{ ...s.sev, color: bad ? "var(--havn-red)" : "var(--havn-yellow)",
                           background: bad ? "color-mix(in srgb, var(--havn-red) 13%, transparent)" : "color-mix(in srgb, var(--havn-yellow) 13%, transparent)" }}
                  aria-label={bad ? "error" : "warning"}
                >
                  {KIND_ICON[a.kind] || "!"}
                </span>
                <div style={{ minWidth: 0 }}>
                  <div style={s.itemTitle}>{$said(a.title)}</div>
                  <div style={s.itemDetail}>
                    {$said(a.detail)}
                    {a.at && <span style={{ color: "var(--havn-text-dim)" }}> · {timeAgo(a.at)}</span>}
                  </div>
                </div>
                <div style={s.acts}>
                  {a.sql && <button style={s.btnSm} onClick={() => onQuery(a.sql)}>See rows</button>}
                  {a.kind === "unscheduled" && can("write") && <button style={s.btnSm} onClick={() => onNavigate("Orchestration")}>Orchestration</button>}
                  {a.kind === "deploy" && can("write") && (
                    <>
                      <button style={s.btnSm} onClick={() => onNavigate("Ship")}>Ship</button>
                      <button
                        style={s.btnSmPrimary}
                        disabled={restoring === a.deploy_id}
                        onClick={() => onRestoreDeploy(a)}
                      >
                        {restoring === a.deploy_id ? "Restoring…" : "Restore"}
                      </button>
                    </>
                  )}
                  {a.kind === "held" && can("execute") && <button style={s.btnSm} onClick={() => onRelease(a)}>Release</button>}
                  {a.kind === "backup" && <button style={s.btnSm} onClick={() => onNavigate("Settings")}>Settings</button>}
                  {a.kind === "anomaly" && <button style={s.btnSm} onClick={() => onNavigate("Quality")}>Quality</button>}
                  {a.kind === "build" && !a.path && <button style={s.btnSm} onClick={() => onNavigate("Runs")}>Runs</button>}
                  {(a.kind === "build" || a.kind === "assertion") && bad && a.at && !isExport(a) && (
                    <button style={s.btnSm} title="Open the tables as they were after the last good run before this"
                      onClick={() => onNavigate(`DAG:Rewind:${Date.parse(a.at)}`)}>Rewind</button>
                  )}
                  {a.kind === "answer" && <a style={{ ...s.btnSm, textDecoration: "none" }} href={`/simple/a/${encodeURIComponent(a.subject)}`}>Open the answer</a>}
                  {a.key && can("write") && (
                    <button style={s.btnSm} onClick={() => onDismiss(a, true)} aria-label={`Dismiss: ${$said(a.title)}`}
                      title="Put this away until it goes wrong again">Dismiss</button>
                  )}
                  {a.path && <button style={bad ? s.btnSmPrimary : s.btnSm} onClick={() => (a.line ? onOpenFile(a.path, a.line) : onOpenFile(a.path))}>Open</button>}
                </div>
              </li>
            );
          })}
          {total > items.length && (
            <li style={{ ...s.item, gridTemplateColumns: "1fr" }}>
              <button style={s.link} onClick={() => onNavigate("Quality")}>
                {total - items.length} more in Observe
              </button>
            </li>
          )}
        </ul>
      )}
      {dismissed.length > 0 && (
        <div style={{ marginTop: 8 }}>
          <button type="button" style={s.link} aria-expanded={showAway} onClick={() => setShowAway(!showAway)}>
            {showAway ? "Hide" : "Show"} {dismissed.length} dismissed
          </button>
          {showAway && (
            <ul style={{ ...s.card, ...s.list, marginTop: 8 }}>
              {dismissed.map((a) => (
                <li key={a.key} style={{ ...s.item, gridTemplateColumns: "minmax(0, 1fr) auto" }}>
                  <div>
                    <div style={{ ...s.itemTitle, fontWeight: 400 }}>{$said(a.title)}</div>
                    <div style={s.itemDetail}>{$said(a.detail)}{a.dismissed_by && ` · dismissed by ${a.dismissed_by}`}</div>
                  </div>
                  {can("write") && <button style={s.btnSm} onClick={() => onDismiss(a, false)} aria-label={`Bring back: ${$said(a.title)}`}>Bring back</button>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}

/** What an export did is outside havn, where Rewind does not reach. */
const isExport = (a) => (a.path || "").startsWith("export/");

/** How a run ended, with a mark. */
function outcomeText(run) {
  if (run.status === "success") return `✓ ${$t("success")}`;
  return run.status === "cancelled" ? "– stopped" : `✗ ${run.error_count || ""} failed`.replace("  ", " ");
}

function RunsChart({ runs, onNavigate }) {
  const [hover, setHover] = useState(null);
  const max = Math.max(1, ...runs.map((r) => r.duration_ms || 0));
  const recent = [...runs].reverse().slice(0, 3);
  return (
    <section aria-labelledby="havn-runs-h">
      <h2 id="havn-runs-h" style={s.h2}>Runs · last 24h</h2>

      <div style={{ ...s.card, padding: 16 }}>
        {runs.length === 0 ? (
          <div style={s.dim}>No pipeline runs in the last 24 hours.</div>
        ) : (
          <>
            <div style={s.unit}>How long each run took. The tallest bar is {fmtDuration(max)}.</div>
            <div style={s.chartWrap}>
              <div style={s.bars} role="img"
                   aria-label={`${many(runs.length, "run")}, ${runs.filter((r) => r.status !== "success").length} failed. Bar height is duration.`}
                   onMouseLeave={() => setHover(null)}>
                {runs.map((r, i) => {
                  const failed = r.status !== "success";
                  const h = Math.max(4, Math.round(((r.duration_ms || 0) / max) * 100));
                  return (
                    <div key={r.pipeline_run_id} style={s.barSlot} onMouseEnter={() => setHover(i)}>
                      {failed && <span style={s.barMark} aria-hidden="true">{"✗"}</span>}
                      <div style={{
                        ...s.bar, height: `${h}%`,
                        background: failed ? "var(--havn-red)" : "var(--havn-accent)",
                        opacity: hover == null || hover === i ? 1 : 0.55,
                      }} />
                    </div>
                  );
                })}
              </div>
              {hover != null && runs[hover] && (
                <div style={{ ...s.tooltip, left: `${((hover + 0.5) / runs.length) * 100}%` }} role="status">
                  <b>{runName(runs[hover])}</b>
                  <div>{outcomeText(runs[hover])}</div>
                  <div>{fmtDuration(runs[hover].duration_ms)} · {runs[hover].model_count} step{runs[hover].model_count === 1 ? "" : "s"}</div>
                  <div style={{ color: "var(--havn-text-dim)" }}>{[clockText(runs[hover].started_at, true), startedText(runs[hover])].filter(Boolean).join(" · ")}</div>
                </div>
              )}
            </div>
            <div style={s.axis}>
              <span>{clockText(runs[0].started_at).slice(11)}</span>
              <span>{runs.length > 1 ? clockText(runs[runs.length - 1].started_at).slice(11) : ""}</span>
            </div>
          </>
        )}
        {recent.map((r) => (
          <div key={r.pipeline_run_id} style={s.runRow}>
            <span style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              <b style={{ fontWeight: 500, color: "var(--havn-text)" }}>{runName(r)}</b> · <span title={timeAgo(r.started_at)}>{clockText(r.started_at).slice(11)}</span>{startedText(r) && ` · ${startedText(r)}`}
            </span>
            <span style={r.status === "success" ? s.ok : s.bad}>
              {r.status === "success" ? `✓ ${fmtDuration(r.duration_ms)}` : outcomeText(r)}
            </span>
          </div>
        ))}
        {runs.length > 0 && <button style={{ ...s.link, marginTop: 8 }} onClick={() => onNavigate("Runs")}>All runs</button>}
      </div>
    </section>
  );
}

function Layers({ layers, onOpenFile }) {
  const [expanded, setExpanded] = useState({});
  if (!layers.length) return null;
  const used = new Set(layers.flatMap((l) => l.models.map((m) => (STATUS[m.status] ? m.status : "fresh"))));
  return (
    <section aria-labelledby="havn-layers-h">
      <h2 id="havn-layers-h" style={s.h2}>Layers</h2>
      <ul style={s.legend} aria-label="What the colours mean">
        {Object.keys(MEANS).filter((k) => used.has(k)).map((k) => (
          <li key={k} style={s.legendItem}>
            <span style={dot(STATUS[k])} aria-hidden="true" />
            <span><b style={{ fontWeight: 500, color: "var(--havn-text)" }}>{STATUS[k].label}</b>: {MEANS[k]}</span>
          </li>
        ))}
      </ul>
      <div style={{ ...s.card, ...s.flow, gridTemplateColumns: `repeat(${Math.min(layers.length, 4)}, minmax(0, 1fr))` }} className="havn-layers">
        {layers.map((layer) => {
          const open = expanded[layer.schema];
          const shown = open ? layer.models : layer.models.slice(0, LAYER_PREVIEW);
          return (
            <div key={layer.schema} style={s.lane}>
              <h3 style={s.h3}>{layer.schema}<span style={s.count}>{layer.models.length}</span></h3>
              {shown.map((m) => {
                const st = STATUS[m.status] || STATUS.fresh;
                const chipStyle = { ...s.chip, ...(m.status === "failing" || m.status === "blocked" ? s.chipBad : null) };
                const title = `${m.full_name} · ${st.label}${m.last_run_at ? ` · built ${timeAgo(m.last_run_at)}` : ""}${m.row_count != null ? ` · ${many(m.row_count, "row")}` : ""}`;
                const inner = (
                  <>
                    <span style={dot(st)} aria-hidden="true" />
                    <span style={s.chipName}><Name>{m.name}</Name></span>
                    {m.status !== "source" && <span style={s.chipMeta}>{m.status === "fresh" ? timeAgo(m.last_run_at) : st.label}</span>}
                  </>
                );
                // Landing tables have no file to open, so they are not buttons.
                return m.path
                  ? <button key={m.full_name} type="button" onClick={() => onOpenFile(m.path)}
                            style={{ ...chipStyle, cursor: "pointer" }} title={title}>{inner}</button>
                  : <div key={m.full_name} style={chipStyle} title={title}>{inner}</div>;
              })}
              {layer.models.length > LAYER_PREVIEW && (
                <button style={s.link} onClick={() => setExpanded((e) => ({ ...e, [layer.schema]: !open }))}>
                  {open ? "Show fewer" : `+ ${layer.models.length - LAYER_PREVIEW} more`}
                </button>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

const dot = (st) => ({ ...s.dot, background: st.color, boxShadow: st.ring && `inset 0 0 0 1.5px ${st.ring}` });

const s = {
  page: { padding: "24px 28px 48px", overflow: "auto", height: "100%", boxSizing: "border-box" },
  banner: {
    display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12,
    padding: "10px 14px", marginBottom: 18, fontSize: 13, color: "var(--havn-text-secondary)",
    border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius-lg)", background: "var(--havn-bg-secondary)",
  },
  head: { display: "flex", justifyContent: "space-between", alignItems: "flex-end", gap: 16, marginBottom: 20, flexWrap: "wrap" },
  h1: { fontSize: 20, fontWeight: 500, margin: 0 },
  h2: { fontSize: 12, fontWeight: 500, color: "var(--havn-text-secondary)", textTransform: "uppercase", letterSpacing: ".06em", margin: "0 0 10px" },
  h3: { margin: "0 0 10px", fontSize: 13, fontWeight: 500, display: "flex", justifyContent: "space-between" },
  sub: { color: "var(--havn-text-secondary)", fontSize: 13, marginTop: 2 },
  dim: { color: "var(--havn-text-secondary)", fontSize: 13 },
  ok: { color: "var(--havn-green)" },
  warn: { color: "var(--havn-yellow)" },
  bad: { color: "var(--havn-red)" },
  card: { background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius-lg)" },
  tiles: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: 12, marginBottom: 24 },
  tile: {
    textAlign: "left", padding: "14px 16px", background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text)", cursor: "pointer", fontFamily: "inherit",
  },
  tileLabel: { fontSize: 12, color: "var(--havn-text-secondary)" },
  tileValue: { fontSize: 24, fontWeight: 500, marginTop: 2, fontVariantNumeric: "tabular-nums" },
  tileUnit: { fontSize: 13, color: "var(--havn-text-secondary)", fontWeight: 400 },
  tileWithAction: { position: "relative", display: "grid" },
  tileAction: {
    position: "absolute", top: 10, right: 10, padding: "3px 9px", fontSize: 11, fontFamily: "inherit", cursor: "pointer",
    background: "transparent", color: "var(--havn-text)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)",
  },
  tileDetail: { fontSize: 12, marginTop: 4, color: "var(--havn-text-secondary)" },
  grid2: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))", gap: 20, marginBottom: 24, alignItems: "start" },
  list: { listStyle: "none", margin: 0, padding: 0 },
  item: { display: "grid", gridTemplateColumns: "26px minmax(0, 1fr) auto", gap: 10, padding: "12px 14px", borderBottom: "1px solid var(--havn-border)", alignItems: "start" },
  sev: { width: 22, height: 22, borderRadius: 6, display: "grid", placeItems: "center", fontSize: 12, fontWeight: 600 },
  itemTitle: { fontWeight: 500, fontSize: 13.5, overflowWrap: "anywhere" },
  itemDetail: { fontSize: 12.5, color: "var(--havn-text-secondary)", marginTop: 2, overflowWrap: "anywhere" },
  acts: { display: "flex", gap: 6, flexWrap: "wrap", justifyContent: "flex-end" },
  empty: { display: "flex", gap: 12, alignItems: "center", padding: "16px 18px" },
  chartWrap: { position: "relative" },
  bars: { display: "flex", alignItems: "flex-end", gap: 2, height: 96, borderBottom: "1px solid var(--havn-border)" },
  barSlot: { flex: 1, height: "100%", display: "flex", flexDirection: "column", justifyContent: "flex-end", alignItems: "center", cursor: "default", minWidth: 0 },
  bar: { width: "100%", maxWidth: 28, borderRadius: "4px 4px 0 0", transition: "opacity .1s" },
  barMark: { fontSize: 10, color: "var(--havn-red)", lineHeight: 1, marginBottom: 2 },
  tooltip: {
    position: "absolute", bottom: "100%", transform: "translate(-50%, -6px)", pointerEvents: "none",
    background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)",
    padding: "6px 9px", fontSize: 12, whiteSpace: "nowrap", boxShadow: "0 4px 14px rgba(0,0,0,.25)", zIndex: 5,
  },
  unit: { fontSize: 11, color: "var(--havn-text-dim)", marginBottom: 8 },
  axis: { display: "flex", justifyContent: "space-between", fontSize: 11, color: "var(--havn-text-dim)", marginTop: 6, fontFamily: "var(--havn-font-mono)" },
  runRow: { display: "flex", justifyContent: "space-between", gap: 12, fontSize: 12.5, padding: "8px 0", borderTop: "1px solid var(--havn-border)", marginTop: 10, color: "var(--havn-text-secondary)" },
  flow: { display: "grid", overflow: "hidden" },
  lane: { padding: 14, borderRight: "1px solid var(--havn-border)", minWidth: 0 },
  count: { color: "var(--havn-text-dim)", fontWeight: 400, fontFamily: "var(--havn-font-mono)", fontSize: 12 },
  chip: {
    display: "flex", alignItems: "center", gap: 7, width: "100%", padding: "5px 8px", marginBottom: 4,
    borderRadius: "var(--havn-radius)", border: "1px solid transparent", background: "var(--havn-bg)",
    color: "var(--havn-text)", fontFamily: "var(--havn-font-mono)", fontSize: 12, textAlign: "left",
  },
  chipBad: { background: "color-mix(in srgb, var(--havn-red) 12%, transparent)", borderColor: "color-mix(in srgb, var(--havn-red) 30%, transparent)" },
  chipName: { minWidth: 0, overflowWrap: "anywhere" },
  legend: { listStyle: "none", margin: "0 0 10px", padding: 0, display: "flex", flexWrap: "wrap", gap: "4px 18px", fontSize: 12, color: "var(--havn-text-secondary)" },
  legendItem: { display: "flex", alignItems: "center", gap: 6 },
  run: { display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 4 },
  runSays: { fontSize: 12, color: "var(--havn-text-secondary)" },
  chipMeta: { marginLeft: "auto", color: "var(--havn-text-dim)", fontSize: 11, whiteSpace: "nowrap", paddingLeft: 6 },
  dot: { width: 7, height: 7, borderRadius: "50%", flexShrink: 0 },
  errorBox: { color: "var(--havn-red)", fontSize: 13 },
  link: { background: "none", border: "none", padding: 0, color: "var(--havn-accent)", cursor: "pointer", fontSize: 12.5, fontFamily: "inherit" },
  btn,
  btnPrimary: { ...btn, background: "var(--havn-accent)", borderColor: "var(--havn-accent)", color: "var(--havn-on-accent)", fontWeight: 500 },
  btnSm: { ...btn, padding: "3px 9px", fontSize: 12 },
  btnSmPrimary: { ...btn, padding: "3px 9px", fontSize: 12, background: "var(--havn-accent)", borderColor: "var(--havn-accent)", color: "var(--havn-on-accent)" },
};
