import React, { useState } from "react";
import { formatDuration, formatAbsolute, formatIn } from "./format";
import { timeAgoSeconds } from "../timeAgo";
import { s } from "./styles";
import { describeCron, isValidSchedule } from "./cron";
import { StatusBadge } from "./badges";
import { parseSelector, buildSelector } from "./targetSelectors";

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
            title={`${r.status}${r.duration_ms ? ` · ${formatDuration(r.duration_ms)}` : ""}${r.started_at ? ` · ${timeAgoSeconds(r.started_at)}` : ""}`}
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
export function JobTableRow({ job, onRun, onEdit, onClone, onDelete, onToggle, onTagClick, disabled, startingJob }) {
  const targets = Array.isArray(job.targets) && job.targets.length > 0
    ? job.targets
    : job.target ? [job.target] : [];
  const schedules = Array.isArray(job.schedules) && job.schedules.length > 0
    ? job.schedules
    : job.cron ? [job.cron] : [];
  const tags = Array.isArray(job.tags) ? job.tags : [];

  return (
    <tr>
      <td style={s.td}>
        <div style={{ fontWeight: 500, overflowWrap: "anywhere", minWidth: 110 }}>{job.name}</div>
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
      <td style={s.td}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 4, minWidth: 190 }}>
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
      <td style={s.td}>
        {schedules.length === 0 ? (
          <span style={{ color: "var(--havn-text-dim)", fontSize: 11 }}>on-demand</span>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
            {schedules.map((sched, i) => (
              <div key={i}>
                <code style={{ ...s.codeSm, whiteSpace: "nowrap" }}>{sched}</code>
                <div style={{ fontSize: 10, color: "var(--havn-text-dim)", marginTop: 1 }}>
                  {describeCron(sched)}
                </div>
              </div>
            ))}
          </div>
        )}
      </td>
      <td style={s.td}>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer", fontSize: 12 }}>
          <input
            type="checkbox"
            checked={job.enabled}
            onChange={(e) => onToggle(e.target.checked)}
            disabled={disabled}
          />
          {job.enabled ? "on" : "off"}
        </label>
      </td>
      <td style={s.td}>
        <Sparkline runs={job.sparkline || []} />
      </td>
      <td style={s.td}>
        {job.last_run ? (
          <div>
            <StatusBadge status={job.last_run.status} />
            <div style={{ fontSize: 10, color: "var(--havn-text-dim)", marginTop: 2, whiteSpace: "nowrap" }}>
              {timeAgoSeconds(job.last_run.started_at)}
            </div>
          </div>
        ) : <span style={{ color: "var(--havn-text-dim)", fontSize: 11 }}>never</span>}
      </td>
      <td style={s.td}>
        {job.next_run ? (
          <div title={formatAbsolute(job.next_run)}>
            <div style={{ fontSize: 12, whiteSpace: "nowrap" }}>{formatIn(job.next_run)}</div>
            <div style={{ fontSize: 10, color: "var(--havn-text-dim)", marginTop: 2, minWidth: 80 }}>
              {formatAbsolute(job.next_run)}
            </div>
          </div>
        ) : <span style={{ color: "var(--havn-text-dim)", fontSize: 11 }}>–</span>}
      </td>
      <td style={{ ...s.td, ...s.stays }}>
        <div style={{ display: "flex", gap: 4, justifyContent: "flex-end" }}>
          <button style={s.btn} onClick={onRun} disabled={disabled || startingJob != null}>
            {startingJob === job.name ? "Starting…" : "Run"}
          </button>
          <button style={s.btn} onClick={onEdit} disabled={disabled}>Edit</button>
          <button style={s.btn} onClick={onClone} disabled={disabled} title="Clone this job">Clone</button>
          <button
            style={s.btnDanger}
            onClick={onDelete}
            disabled={disabled}
            aria-label={`Delete job ${job.name}`}
            title={`Delete job ${job.name}`}
          >×</button>
        </div>
      </td>
    </tr>
  );
}

/* Inline form row (new or edit) -------------------------------------- */
export function JobFormRow({ form, setForm, editing, saving, onSave, onCancel, onOpenCronWizard, onOpenDagPicker }) {
  const [tagInput, setTagInput] = useState("");

  const removeTarget = (idx) => {
    setForm((f) => ({ ...f, targets: f.targets.filter((_, i) => i !== idx) }));
  };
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
  const addSchedule = () => {
    setForm((f) => ({ ...f, schedules: [...f.schedules, ""] }));
  };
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
            <div style={{ display: "flex", gap: 6 }}>
              <button style={s.btn} onClick={onCancel}>Cancel</button>
              <button style={s.btnPrimary} onClick={onSave} disabled={saving}>
                {saving ? "Saving..." : editing ? "Save" : "Create"}
              </button>
            </div>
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

          {/* Targets: chip editor with per-chip upstream/downstream toggles */}
          <div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 4 }}>
              <span style={s.formLabelText}>
                Targets {form.targets.length > 0 && `(${form.targets.length})`}
              </span>
              <button style={s.btn} onClick={onOpenDagPicker}>
                Pick from DAG
              </button>
            </div>
            <div style={s.chipBox}>
              {form.targets.length === 0 ? (
                <span style={{ fontSize: 12, color: "var(--havn-text-dim)", padding: "4px 0" }}>
                  No targets selected. Click <strong>Pick from DAG</strong> to choose, or
                  use dbt-style selectors: <code style={s.codeSm}>+silver.orders</code> (upstream),{" "}
                  <code style={s.codeSm}>bronze.orders+</code> (downstream),{" "}
                  <code style={s.codeSm}>+gold.*+</code> (both).
                </span>
              ) : (
                form.targets.map((t, i) => {
                  const { up, down, inner } = parseSelector(t);
                  return (
                    <span key={`${t}-${i}`} style={s.targetChip}>
                      <button
                        type="button"
                        style={{ ...s.selectorBtn, background: up ? "var(--havn-accent)" : "transparent", color: up ? "var(--havn-on-accent)" : "var(--havn-accent)" }}
                        onClick={() => {
                          const next = [...form.targets];
                          next[i] = buildSelector(inner, !up, down);
                          setForm((f) => ({ ...f, targets: next }));
                        }}
                        title={up ? "Remove upstream" : "Include upstream"}
                        aria-label={`Include upstream of ${inner}`}
                        aria-pressed={up}
                      >
                        +
                      </button>
                      <code style={{ fontSize: 11 }}>{inner}</code>
                      <button
                        type="button"
                        style={{ ...s.selectorBtn, background: down ? "var(--havn-accent)" : "transparent", color: down ? "var(--havn-on-accent)" : "var(--havn-accent)" }}
                        onClick={() => {
                          const next = [...form.targets];
                          next[i] = buildSelector(inner, up, !down);
                          setForm((f) => ({ ...f, targets: next }));
                        }}
                        title={down ? "Remove downstream" : "Include downstream"}
                        aria-label={`Include downstream of ${inner}`}
                        aria-pressed={down}
                      >
                        +
                      </button>
                      <button
                        type="button"
                        style={s.chipRemove}
                        onClick={() => removeTarget(i)}
                        title="Remove"
                        aria-label={`Remove target ${t}`}
                      >
                        ×
                      </button>
                    </span>
                  );
                })
              )}
            </div>
          </div>

          {/* Schedules — multi-cron */}
          <div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 6 }}>
              <span style={s.formLabelText}>
                Schedules {form.schedules.length > 0 && `(${form.schedules.length})`}
              </span>
              <button style={s.btn} onClick={addSchedule}>+ Add schedule</button>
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
                            style={{ ...s.input, flex: 1, fontFamily: "var(--havn-font-mono)", borderColor: isInvalid ? "var(--havn-red)" : undefined }}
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
                          {isInvalid ? "Invalid schedule: use cron (5 fields) or 'every N unit'" : sched ? describeCron(sched) : "Empty schedule"}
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
            <label style={{ ...s.formLabel, flex: "0 0 80px" }}>
              <span style={s.formLabelText}>Retry</span>
              <input
                type="number" min="0" max="10"
                style={s.input}
                value={form.retry}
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
          </div>
        </div>
      </td>
    </tr>
  );
}
