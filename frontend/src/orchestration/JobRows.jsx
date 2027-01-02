import { duration } from "../units";
import { useState } from "react";
import { formatIn, onItsClock } from "./format";
import { timeAgoSeconds } from "../timeAgo";
import { s } from "./styles";
import { Icon } from "../shell/icons";
import { Menu } from "../shell/Menu";
import { $t } from "../words";
import { afterWhich, describeCron, isIntervalSchedule, isValidSchedule, scheduleProblem } from "./cron";
import { StatusBadge } from "./badges";
import { TargetsBox, TimeZoneField, WhatRuns, WhoIsTold } from "./JobFormFields";

/** A schedule in words, with the time zone where it goes by the clock. */
function inWords(sched, zone) {
  const byTheClock = isValidSchedule(sched) && !isIntervalSchedule(sched) && !afterWhich(sched) && /\d$/.test(describeCron(sched));
  return byTheClock && zone ? `${describeCron(sched)}, ${zone}` : describeCron(sched);
}

/* History sparkline: last 10 runs as colored dots --------------------- */
function Sparkline({ runs }) {
  if (!runs || runs.length === 0) {
    return <span style={{ color: "var(--havn-text-dim)", fontSize: 11 }}>–</span>;
  }
  const dots = runs.slice(-10);
  const maxMs = Math.max(...dots.map((r) => r.duration_ms || 0), 1);
  return (
    <div style={{ display: "flex", alignItems: "flex-end", gap: 2, height: 24 }}>
      {dots.map((r, i) => {
        const h = Math.max(4, Math.round(((r.duration_ms || 0) / maxMs) * 20));
        const color =
          r.status === "success"
            ? "var(--havn-green)"
            : r.status === "failure" || r.status === "error" || r.status === "timeout"
              ? "var(--havn-red)"
              : r.status === "cancelled"
                ? "var(--havn-text-dim)"
                : "var(--havn-accent)";
        return (
          <div
            key={i}
            title={`${r.status}${r.duration_ms ? ` · ${duration(r.duration_ms)}` : ""}${r.started_at ? ` · ${timeAgoSeconds(r.started_at)}` : ""}`}
            style={{
              width: 6,
              height: h,
              background: color,
              borderRadius: 1,
            }}
          />
        );
      })}
    </div>
  );
}

/* Single job row (read-only) ----------------------------------------- */
export function JobTableRow({ job, onOpenFile, onRun, onEdit, onClone, onDelete, onToggle, onTagClick, disabled, startingJob }) {
  const targets = Array.isArray(job.targets) && job.targets.length > 0
    ? job.targets
    : job.target ? [job.target] : [];
  const schedules = Array.isArray(job.schedules) && job.schedules.length > 0
    ? job.schedules
    : job.cron ? [job.cron] : [];
  const tags = Array.isArray(job.tags) ? job.tags : [];
  const stream = job.kind === "stream";

  return (
    <tr>
      <td style={s.td}>
        <div className="havn-job-name" style={{ fontWeight: 500, overflowWrap: "anywhere", minWidth: 110 }}>{job.name}{stream && <span style={{ marginLeft: 6, whiteSpace: "nowrap", display: "inline-block", fontSize: 11, fontWeight: 400, color: "var(--havn-text-dim)" }}>Stream</span>}</div>
        {job.description && (
          <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginTop: 2 }}>
            {job.description}
          </div>
        )}
        {tags.length > 0 && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 4 }}>
            {tags.map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => onTagClick(t)}
                style={s.tagBadge}
                title={`Filter by tag: ${t}`}
              >
                #{t}
              </button>
            ))}
          </div>
        )}
      </td>
      <td data-label={$t("Targets")} data-empty={targets.length ? undefined : ""} style={s.td}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 4, minWidth: 150 }}>
          {targets.slice(0, 4).map((t) => (
            <code key={t} style={{ ...s.codeSm, overflowWrap: "anywhere" }}>{t}</code>
          ))}
          {targets.length > 4 && (
            <span style={{ fontSize: 11, color: "var(--havn-text-dim)" }}>
              + {targets.length - 4} more
            </span>
          )}
        </div>
      </td>
      <td data-label={$t("Schedules")} style={s.td}>
        {schedules.length === 0 ? (
          <span style={{ color: "var(--havn-text-dim)", fontSize: 11 }}>on-demand</span>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
            {schedules.map((sched, i) => (
              <div key={i}>
                <code style={{ ...s.codeSm, whiteSpace: "nowrap" }}>{sched}</code>
                <div style={{ fontSize: 10, color: "var(--havn-text-dim)", marginTop: 1 }}>
                  {inWords(sched, job.runs_in)}
                </div>
              </div>
            ))}
          </div>
        )}
      </td>
      <td data-label={$t("Enabled")} data-empty={stream ? "" : undefined} style={s.td}>
        {!stream && <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer", fontSize: 12 }}>
          <input
            type="checkbox"
            checked={job.enabled}
            onChange={(e) => onToggle(e.target.checked)}
            disabled={disabled}
          />
          {job.enabled ? "on" : "off"}
        </label>}
      </td>
      <td data-label={$t("History")} data-empty={job.sparkline?.length ? undefined : ""} style={s.td}>
        <Sparkline runs={job.sparkline || []} />
      </td>
      <td data-label={$t("Last run")} style={s.td}>
        {job.last_run ? (
          <div>
            <StatusBadge status={job.last_run.status} />
            <div style={{ fontSize: 10, color: "var(--havn-text-dim)", marginTop: 2, whiteSpace: "nowrap" }}>
              {timeAgoSeconds(job.last_run.started_at)}
            </div>
          </div>
        ) : <span style={{ color: "var(--havn-text-dim)", fontSize: 11 }}>never</span>}
      </td>
      <td data-label={$t("Next run")} data-empty={job.next_run ? undefined : ""} style={s.td}>
        {job.next_run ? (
          <div>
            <div style={{ fontSize: 12, whiteSpace: "nowrap" }}>{formatIn(job.next_run)}</div>
            <div style={{ fontSize: 10, color: "var(--havn-text-dim)", marginTop: 2, minWidth: 80 }}>
              {onItsClock(job.next_run, job.runs_in)}
            </div>
          </div>
        ) : <span style={{ color: "var(--havn-text-dim)", fontSize: 11 }}>–</span>}
      </td>
      <td style={{ ...s.td, ...s.stays }}>
        <div style={{ display: "flex", gap: 4, justifyContent: "flex-end" }}>
          <button style={s.btn} onClick={onRun} disabled={disabled || startingJob != null}>
            {startingJob === `${job.kind || "job"}:${job.name}` ? (stream ? "Running…" : "Starting…") : "Run"}
          </button>
          {stream && onOpenFile && (
            <button style={s.btn} onClick={() => onOpenFile("project.yml")} title="A stream is written in project.yml">project.yml</button>
          )}
          {!stream && <button style={s.btn} onClick={onEdit} disabled={disabled}>Edit</button>}
          {!stream && (
            <Menu
              floating align="right" className="havn-pop-dots" title={`More for ${job.name}`} disabled={disabled}
              items={[
                { label: "Clone", about: "A new job with the same settings", onPick: onClone },
                { label: "Delete", danger: true, onPick: onDelete },
              ]}
            ><Icon name="more" /></Menu>
          )}
        </div>
      </td>
    </tr>
  );
}

/* Inline form row (new or edit) -------------------------------------- */
export function JobFormRow({ form, setForm, editing, saving, onSave, onCancel, onOpenCronWizard, onOpenDagPicker, projectZone, alerts, jobs = [] }) {
  const [tagInput, setTagInput] = useState("");

  const removeSchedule = (idx) => {
    setForm((f) => ({ ...f, schedules: f.schedules.filter((_, i) => i !== idx) }));
  };
  const updateSchedule = (idx, value) => {
    setForm((f) => {
      const next = [...f.schedules];
      next[idx] = value;
      return { ...f, schedules: next };
    });
  };
  const addSchedule = (sched = "") => {
    setForm((f) => (sched && f.schedules.includes(sched) ? f : { ...f, schedules: [...f.schedules, sched] }));
  };
  const buttons = (
    <div style={{ display: "flex", gap: 6 }}>
      <button style={s.btn} onClick={onCancel}>Cancel</button>
      <button style={s.btnPrimary} onClick={onSave} disabled={saving}>
        {saving ? "Saving..." : editing ? "Save" : "Create"}
      </button>
    </div>
  );
  const addTag = () => {
    const t = tagInput.trim();
    if (!t) return;
    if (!form.tags.includes(t)) {
      setForm((f) => ({ ...f, tags: [...f.tags, t] }));
    }
    setTagInput("");
  };
  const removeTag = (tag) => {
    setForm((f) => ({ ...f, tags: f.tags.filter((t) => t !== tag) }));
  };

  return (
    <tr style={{ background: "var(--havn-bg-secondary)" }}>
      <td colSpan={8} style={{ padding: "14px 16px", borderBottom: "1px solid var(--havn-border)" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            <div style={{ fontSize: 13, fontWeight: 600 }}>
              {editing ? `Editing: ${form.name}` : "New job"}
            </div>
            {buttons}
          </div>

          {/* Row: name + description */}
          <div className="havn-one-col" style={{ display: "grid", gridTemplateColumns: "280px 1fr", gap: 12 }}>
            <label style={s.formLabel}>
              <span style={s.formLabelText}>Name</span>
              <input
                style={s.input}
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="daily-refresh"
                disabled={editing}
              />
            </label>
            <label style={s.formLabel}>
              <span style={s.formLabelText}>Description</span>
              <input
                style={s.input}
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
                placeholder="Optional human-readable description"
              />
            </label>
          </div>

          <TargetsBox
            targets={form.targets}
            onChange={(targets) => setForm((f) => ({ ...f, targets }))}
            onPick={onOpenDagPicker}
          />
          <WhatRuns targets={form.targets} resolve={form.resolve} />

          {/* Schedules — multi-cron */}
          <div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 6 }}>
              <span style={s.formLabelText}>
                Schedules {form.schedules.length > 0 && `(${form.schedules.length})`}
              </span>
              <div style={{ display: "flex", gap: 6 }}>
                {jobs.length > 0 && (
                  <select aria-label="Start after another job" style={{ ...s.btn, maxWidth: 220 }} value="" onChange={(e) => addSchedule(`after ${e.target.value}`)}>
                    <option value="" disabled>+ After another job</option>
                    {jobs.map((name) => <option key={name} value={name}>{name}</option>)}
                  </select>
                )}
                <button style={s.btn} onClick={() => addSchedule()}>+ Add schedule</button>
              </div>
            </div>
            {form.schedules.length === 0 ? (
              <div style={{ padding: "10px 12px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: 6, fontSize: 12, color: "var(--havn-text-dim)" }}>
                No schedules. This job will only run when triggered manually.
                Click <strong>+ Add schedule</strong> to run it automatically.
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {form.schedules.map((sched, i) => {
                  const isInvalid = sched && !isValidSchedule(sched);
                  return (
                    <div key={i} style={s.scheduleRow}>
                      <div style={{ flex: 1 }}>
                        <div style={{ display: "flex", gap: 6 }}>
                          <input
                            style={{ ...s.input, flex: 1, fontFamily: "var(--havn-font-mono)", border: `1px solid var(--havn-${isInvalid ? "red" : "border-light"})` }}
                            value={sched}
                            onChange={(e) => updateSchedule(i, e.target.value)}
                            placeholder="0 6 * * *"
                          />
                          <button style={s.btn} onClick={() => onOpenCronWizard(i)} type="button">
                            Wizard
                          </button>
                          <button style={s.btnDanger} onClick={() => removeSchedule(i)} type="button" title="Remove schedule" aria-label={`Remove schedule ${sched || i + 1}`}>
                            ×
                          </button>
                        </div>
                        <div style={{
                          fontSize: 11,
                          color: isInvalid ? "var(--havn-red)" : "var(--havn-text-dim)",
                          marginTop: 4
                        }}>
                          {isInvalid ? scheduleProblem(sched) : sched ? inWords(sched, form.timezone || projectZone) : "Empty schedule"}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Tags */}
          <div>
            <div>
              <div style={{ ...s.formLabelText, marginBottom: 4 }}>
                Tags {form.tags.length > 0 && `(${form.tags.length})`}
              </div>
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  style={{ ...s.input, flex: 1 }}
                  value={tagInput}
                  onChange={(e) => setTagInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") { e.preventDefault(); addTag(); }
                  }}
                  placeholder="Type a tag and press Enter"
                />
                <button type="button" style={{ ...s.btn, ...(tagInput.trim() ? {} : { opacity: 0.45, cursor: "default" }) }} disabled={!tagInput.trim()} onClick={addTag}>Add</button>
              </div>
              {form.tags.length > 0 && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 6 }}>
                  {form.tags.map((t) => (
                    <span key={t} style={s.tagBadge}>
                      #{t}
                      <button type="button" style={s.chipRemove} onClick={() => removeTag(t)} aria-label={`Remove tag ${t}`}>×</button>
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Retry / timeout / enabled */}
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end" }}>
            <TimeZoneField value={form.timezone} projectZone={projectZone} onChange={(timezone) => setForm({ ...form, timezone })} />
            <label style={{ ...s.formLabel, flex: "0 0 110px" }} title="How many more times a step that fails is tried. Left empty: a load that fails in a scheduled run is tried twice more, a minute apart.">
              <span style={s.formLabelText}>Retry</span>
              <input
                type="number" min="0" max="10"
                style={s.input}
                value={form.retry}
                placeholder="2 for loads"
                onChange={(e) => setForm({ ...form, retry: e.target.value })}
              />
            </label>
            <label style={{ ...s.formLabel, flex: "0 0 110px" }}>
              <span style={s.formLabelText}>Retry delay (s)</span>
              <input
                type="number" min="0"
                style={s.input}
                value={form.retry_delay}
                onChange={(e) => setForm({ ...form, retry_delay: e.target.value })}
              />
            </label>
            <label style={{ ...s.formLabel, flex: "0 0 110px" }}>
              <span style={s.formLabelText}>Timeout (min)</span>
              <input
                type="number" min="1"
                style={s.input}
                value={form.timeout_minutes}
                onChange={(e) => setForm({ ...form, timeout_minutes: e.target.value })}
              />
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, paddingBottom: 2, fontSize: 12, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={form.enabled}
                onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
              />
              Enabled
            </label>
            <label
              style={{ display: "inline-flex", alignItems: "center", gap: 6, paddingBottom: 2, fontSize: 12, cursor: "pointer" }}
              title="A model with a failing unit test is not built, nor what is below it. Their tables stay as they were, and the run is red."
            >
              <input
                type="checkbox"
                checked={form.unit_tests !== false}
                onChange={(e) => setForm({ ...form, unit_tests: e.target.checked })}
              />
              Run unit tests first
            </label>
          </div>
          <WhoIsTold notify={form.notify} alerts={alerts} onChange={(notify) => setForm((f) => ({ ...f, notify }))} />
          <div style={{ display: "flex", justifyContent: "flex-end" }}>{buttons}</div>
        </div>
      </td>
    </tr>
  );
}
