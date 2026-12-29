import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { parseSelector, buildSelector } from "./targetSelectors";
import { s } from "./styles";

const CHANNEL = { slack: "Slack", webhook: "the webhook", email: "e-mail", log: "the server's log" };
const listed = (names) => (names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0] || "");

/** The channels as one reads them: "Slack and the webhook". */
export const channelNames = (told) => listed(told.map((c) => CHANNEL[c] || c));

/** Said wherever a failure would reach nobody. */
export function NobodyIsTold({ children }) {
  return (
    <div role="note" style={{ fontSize: 12, color: "var(--havn-yellow)" }}>
      {children || "No alert channel is set up. Failures are not sent to anybody. An administrator sets one up in Settings, Alerts."}
    </div>
  );
}

/** The targets as chips, and above them a box to type more in, which stays where it is when they come and go. `resolve` "none" is what the form saves for a new job. */
export function TargetsBox({ targets, onChange, onPick }) {
  const [text, setText] = useState("");
  const [names, setNames] = useState([]);
  const input = useRef(null);

  useEffect(() => {
    let alive = true;
    api.getOrchestrationDag?.()
      ?.then((dag) => { if (alive) setNames((dag?.nodes || []).map((n) => n.id)); })
      .catch(() => { /* typing works without suggestions */ });
    return () => { alive = false; };
  }, []);

  function add() {
    const typed = text.split(/[\s;]+/).filter(Boolean).filter((t) => !targets.includes(t));
    if (typed.length) onChange([...targets, ...new Set(typed)]);
    setText("");
  }
  const change = (i, target) => onChange(targets.map((t, at) => (at === i ? target : t)));

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 4 }}>
        <span style={s.formLabelText}>Targets {targets.length > 0 && `(${targets.length})`}</span>
        <button style={s.btn} onClick={onPick}>Pick from DAG</button>
      </div>
      <div style={{ ...s.chipBox, cursor: "text" }} onClick={(e) => { if (e.target === e.currentTarget) input.current?.focus(); }}>
        {targets.map((t, i) => {
          const { up, down, inner } = parseSelector(t);
          const plus = (on, set, side) => (
            <button
              type="button"
              style={{ ...s.selectorBtn, background: on ? "var(--havn-accent)" : "transparent", color: on ? "var(--havn-on-accent)" : "var(--havn-accent)" }}
              onClick={set}
              title={on ? `Remove ${side}` : `Include ${side}`}
              aria-label={`Include ${side} of ${inner}`}
              aria-pressed={on}
            >
              +
            </button>
          );
          return (
            <span key={`${t}-${i}`} style={s.targetChip}>
              {plus(up, () => change(i, buildSelector(inner, !up, down)), "upstream")}
              <code style={{ fontSize: 11 }}>{inner}</code>
              {plus(down, () => change(i, buildSelector(inner, up, !down)), "downstream")}
              <button type="button" style={s.chipRemove} onClick={() => onChange(targets.filter((_, at) => at !== i))} title="Remove" aria-label={`Remove target ${t}`}>
                ×
              </button>
            </span>
          );
        })}
        <input
          ref={input}
          list="havn-job-targets"
          aria-label="Add a target"
          style={{ order: -1, flex: "1 1 100%", minWidth: 0, border: "none", outline: "none", background: "transparent", color: "var(--havn-text)", font: "12px var(--havn-font-mono)" }}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" || (e.key === " " && text.trim())) { e.preventDefault(); add(); }
            if (e.key === "Backspace" && !text && targets.length) onChange(targets.slice(0, -1));
          }}
          onBlur={add}
          placeholder={targets.length ? "Add another" : "Type a target and press Enter: silver.orders, gold.*, ingest/load.py"}
        />
        <datalist id="havn-job-targets">{names.map((n) => <option key={n} value={n} />)}</datalist>
      </div>
      <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginTop: 4 }}>
        <code style={s.codeSm}>+silver.orders</code> also what it is built from, <code style={s.codeSm}>bronze.orders+</code> also what is built from it,{" "}
        <code style={s.codeSm}>tag:daily</code> by tag.
      </div>
    </div>
  );
}

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** What the targets would run now, in order. */
export function WhatRuns({ targets, resolve }) {
  const [plan, setPlan] = useState(null);
  const asked = JSON.stringify(targets);

  useEffect(() => {
    let alive = true;
    const wanted = JSON.parse(asked);
    if (!wanted.length || !api.planJob) { setPlan(null); return undefined; }
    const later = setTimeout(() => {
      api.planJob({ targets: wanted, resolve })
        .then((p) => { if (alive) setPlan(p); })
        .catch((e) => { if (alive) setPlan({ steps: [], problems: [e.message] }); });
    }, 250);
    return () => { alive = false; clearTimeout(later); };
  }, [asked, resolve]);

  if (!plan) return null;
  const counts = [[plan.ingest_count, "load"], [plan.transform_count, "model"], [plan.export_count, "export"]]
    .filter(([n]) => n > 0).map(([n, word]) => plural(n, word));
  return (
    <div role="status" style={{ fontSize: 12 }}>
      {(plan.problems || []).map((p) => <div key={p} style={{ color: "var(--havn-red)" }}>{p[0].toUpperCase() + p.slice(1)}</div>)}
      {plan.steps.length === 0 ? <div style={{ color: "var(--havn-yellow)" }}>This runs nothing.</div> : (
        <details>
          <summary style={{ cursor: "pointer" }}>Runs {listed(counts)}</summary>
          <ol style={{ margin: "6px 0 0", paddingLeft: 24, maxHeight: 220, overflow: "auto" }}>
            {plan.steps.map((step) => <li key={step.step}><code style={s.codeSm}>{step.target}</code></li>)}
          </ol>
        </details>
      )}
    </div>
  );
}

let zones;
function allZones() {
  if (!zones) {
    try { zones = Intl.supportedValuesOf("timeZone"); } catch { zones = []; }
  }
  return zones;
}

/** The time zone the schedules are read in. Empty is the project's. */
export function TimeZoneField({ value, projectZone, onChange }) {
  return (
    <label style={{ ...s.formLabel, flex: "0 0 220px" }}>
      <span style={s.formLabelText}>Time zone</span>
      <input style={s.input} list="havn-time-zones" value={value} placeholder={projectZone || "The project's"} onChange={(e) => onChange(e.target.value)} />
      <datalist id="havn-time-zones">{allZones().map((z) => <option key={z} value={z} />)}</datalist>
    </label>
  );
}

/** Who is told when the job ends. `alerts` is what Settings, Alerts has; [] in `notify` follows it. */
export function WhoIsTold({ notify, alerts, onChange }) {
  const set = alerts ? [...["slack", "webhook"].filter((c) => alerts.addresses?.[c]), ...(alerts.mail_ready && alerts.email_count ? ["email"] : [])] : [];
  const now = notify.join(",");
  const choices = [
    ["", alerts?.told?.length ? `As in Settings: ${channelNames(alerts.told)}` : "As in Settings"],
    ...(set.length > 1 ? set.map((c) => [c, `Only ${CHANNEL[c]}`]) : []),
    ["log", "Only the server's log"],
    ["none", "Nobody"],
  ];
  if (!choices.some(([v]) => v === now)) choices.push([now, `Only ${channelNames(notify)}`]);
  return (
    <div>
      <label style={{ ...s.formLabel, flex: "0 0 240px" }}>
        <span style={s.formLabelText}>Tell when it fails</span>
        <select style={{ ...s.input, maxWidth: 320 }} value={now} onChange={(e) => onChange(e.target.value ? e.target.value.split(",") : [])}>
          {choices.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
        </select>
      </label>
      {alerts && !now && !alerts.told?.length && <div style={{ marginTop: 4 }}><NobodyIsTold /></div>}
    </div>
  );
}
