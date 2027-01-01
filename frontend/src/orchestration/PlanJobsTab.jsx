import { useState, useEffect, useCallback, useMemo } from "react";
import Waiting from "../Waiting";
import { api } from "../api";
import { many } from "../plural";
import { mayBuildHere } from "../sharedBuild";
import { isValidSchedule, scheduleProblem } from "./cron";
import { s } from "./styles";
import { JobFormRow, JobTableRow } from "./JobRows";
import { NobodyIsTold } from "./JobFormFields";
import { CronWizardModal } from "./CronWizardModal";
import { DagPickerModal } from "./DagPickerModal";
import WideTable from "../WideTable";

/* ------------------------------------------------------------------ */
/* Plan Jobs Tab                                                       */
/* ------------------------------------------------------------------ */

const EMPTY_FORM = {
  name: "",
  targets: [],
  // resolve is still sent to the backend for BC but the UI no longer
  // exposes it — selector syntax on each target replaces it.
  resolve: "none",
  schedules: [],          // multi-schedule list
  tags: [],
  enabled: true,
  retry: "",              // empty: as the server does when the file does not say
  retry_delay: 10,
  timeout_minutes: 60,
  description: "",
  notify: [],             // empty: the channels in Settings, Alerts
  timezone: "",           // empty: the project's
  unit_tests: null,       // null: as the project says, on unless turned off
};

/** "3 jobs and 1 stream". */
function counted(list) {
  const streams = list.filter((j) => j.kind === "stream").length;
  return many(list.length - streams, "job") + (streams ? ` and ${many(streams, "stream")}` : "");
}

export function PlanJobsTab({ onSwitchToResults, onOpenFile, showConfirm }) {
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [formMode, setFormMode] = useState(null); // "new" | { editing: jobName } | null
  const [form, setForm] = useState(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  // Cron wizard is scoped to a specific schedule index within form.schedules
  const [cronWizardIdx, setCronWizardIdx] = useState(null);
  const [showDagPicker, setShowDagPicker] = useState(false);
  const [filterTag, setFilterTag] = useState("");
  // The job whose Run request is in flight. Run stays disabled meanwhile, so
  // a double click does not start the job twice.
  const [startingJob, setStartingJob] = useState(null);

  // What failed to load leaves an empty list, which must not read as "there are none".
  const [unread, setUnread] = useState(false);
  const loadJobs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.listJobs({ streams: true });
      setJobs(Array.isArray(data) ? data : []);
      setUnread(false);
    } catch (e) {
      setUnread(true);
      setError(e.message || "Failed to load jobs");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadJobs(); }, [loadJobs]);

  // What holds for a job whose file does not say: the time zone, and who is told.
  const [projectZone, setProjectZone] = useState("");
  const [alerts, setAlerts] = useState(null);
  useEffect(() => {
    api.getScheduler?.().then((r) => setProjectZone(r?.timezone || "")).catch(() => {});
    api.getAlertSettings?.().then(setAlerts).catch(() => {});
  }, []);
  const unwatched = alerts && jobs.some((j) => j.enabled && j.schedules?.length > 0 && j.told?.length === 0 && !j.notify?.includes("none"));

  const openCreate = () => {
    setForm(EMPTY_FORM);
    setFormMode("new");
  };

  const openEdit = (job) => {
    setForm({
      name: job.name || "",
      targets: Array.isArray(job.targets) && job.targets.length > 0
        ? [...job.targets]
        : (job.target ? [job.target] : []),
      resolve: job.resolve || "upstream",
      schedules: Array.isArray(job.schedules) && job.schedules.length > 0
        ? [...job.schedules]
        : (job.cron ? [job.cron] : []),
      tags: Array.isArray(job.tags) ? [...job.tags] : [],
      enabled: job.enabled !== false,
      retry: job.retry ?? "",
      retry_delay: job.retry_delay ?? 10,
      timeout_minutes: job.timeout_minutes || 60,
      description: job.description || "",
      notify: job.notify || [],
      timezone: job.timezone || "",
      unit_tests: job.unit_tests !== false,
    });
    setFormMode({ editing: job.name });
  };

  const openClone = (job) => {
    setForm({
      name: `${job.name}-copy`,
      targets: Array.isArray(job.targets) ? [...job.targets] : (job.target ? [job.target] : []),
      resolve: job.resolve || "upstream",
      schedules: Array.isArray(job.schedules) ? [...job.schedules] : (job.cron ? [job.cron] : []),
      tags: Array.isArray(job.tags) ? [...job.tags] : [],
      enabled: false,  // start disabled so the clone doesn't fire unexpectedly
      retry: job.retry ?? "",
      retry_delay: job.retry_delay ?? 10,
      timeout_minutes: job.timeout_minutes || 60,
      description: job.description || "",
      notify: job.notify || [],
      timezone: job.timezone || "",
      unit_tests: job.unit_tests !== false,
    });
    setFormMode("new");
  };

  const closeForm = () => {
    setFormMode(null);
    setCronWizardIdx(null);
    setShowDagPicker(false);
  };

  const handleSave = async () => {
    if (!form.name.trim()) {
      setError("Name is required");
      return;
    }
    if (form.targets.length === 0) {
      setError("At least one target is required");
      return;
    }
    // Validate every schedule client-side (accepts cron OR interval)
    for (const sched of form.schedules) {
      if (!isValidSchedule(sched)) {
        setError(`The schedule ${sched} cannot be used. ${scheduleProblem(sched)}`);
        return;
      }
    }
    setSaving(true);
    setError(null);
    try {
      // Numeric fields hold the raw string while the user types; coerce and
      // clamp here so a field cleared at save time falls back to its default.
      const toInt = (v, lo, hi, fallback) => {
        const num = parseInt(v, 10);
        return Number.isNaN(num) ? fallback : Math.min(hi, Math.max(lo, num));
      };
      const payload = {
        targets: form.targets,
        resolve: form.resolve,
        schedules: form.schedules,
        tags: form.tags,
        enabled: form.enabled,
        retry: toInt(form.retry, 0, 10, null),
        retry_delay: toInt(form.retry_delay, 0, 3600, 10),
        timeout_minutes: toInt(form.timeout_minutes, 1, 24 * 60, 60),
        description: form.description,
        notify: form.notify,
        timezone: form.timezone.trim(),
        ...(form.unit_tests == null ? {} : { unit_tests: form.unit_tests }),
      };
      if (formMode && formMode.editing) {
        await api.updateJob(formMode.editing, payload);
      } else {
        await api.createJob({ name: form.name, ...payload });
      }
      closeForm();
      await loadJobs();
    } catch (e) {
      setError(e.message || "Failed to save job");
    } finally {
      setSaving(false);
    }
  };

  const handleRun = async ({ name, kind }) => {
    if (startingJob) return;
    setStartingJob(`${kind || "job"}:${name}`);
    try {
      if (!(await mayBuildHere())) return;
      await (kind === "stream" ? api.runStream(name) : api.runJob(name));
      onSwitchToResults();
    } catch (e) {
      setError(e.message || "Failed to run job");
    } finally {
      setStartingJob(null);
    }
  };

  const handleToggle = async (name, enabled) => {
    try {
      await api.updateJob(name, { enabled });
      await loadJobs();
    } catch (e) {
      setError(e.message || "Failed to toggle job");
    }
  };

  const handleDelete = async (name) => {
    const ok = await showConfirm("Delete Job", `Are you sure you want to delete job "${name}"?`, "Delete", true);
    if (!ok) return;
    try {
      await api.deleteJob(name);
      await loadJobs();
    } catch (e) {
      setError(e.message || "Failed to delete job");
    }
  };

  const editing = formMode && formMode.editing;

  const otherJobs = jobs.filter((j) => j.kind !== "stream").map((j) => j.name).filter((n) => n !== (editing || form.name));

  // Collect all unique tags from the loaded jobs
  const allTags = useMemo(() => {
    const set = new Set();
    for (const j of jobs) {
      for (const t of (j.tags || [])) set.add(t);
    }
    return [...set].sort();
  }, [jobs]);

  const visibleJobs = useMemo(() => {
    if (!filterTag) return jobs;
    return jobs.filter((j) => (j.tags || []).includes(filterTag));
  }, [jobs, filterTag]);

  return (
    <div style={s.content}>
      <div style={s.toolbar}>
        <button style={s.btnPrimary} onClick={openCreate} disabled={formMode != null}>
          + New job
        </button>
        <button style={s.btn} onClick={loadJobs} disabled={loading}>
          Refresh
        </button>
        {allTags.length > 0 && (
          <select
            style={s.filterSelect}
            value={filterTag}
            onChange={(e) => setFilterTag(e.target.value)}
          >
            <option value="">All tags</option>
            {allTags.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
        )}
        <span style={s.count}>
          {(loading || unread) && jobs.length === 0 ? "" : counted(visibleJobs)}
          {filterTag && ` (${jobs.length} total)`}
        </span>
      </div>

      {error && (
        <div style={s.errorBanner}>
          <span>{error}</span>
          <button style={s.errorClose} onClick={() => setError(null)} aria-label="Dismiss error">×</button>
        </div>
      )}

      {unwatched && formMode == null && <div style={{ marginBottom: 12 }}><NobodyIsTold /></div>}

      {loading && jobs.length === 0 ? (
        <div style={s.emptyState}>
          <div style={s.emptyTitle}><Waiting label="Loading jobs" /></div>
        </div>
      ) : jobs.length === 0 && unread ? null : jobs.length === 0 && formMode == null ? (
        <div style={s.emptyState}>
          <div style={s.emptyTitle}>No orchestration jobs yet</div>
          <div style={s.emptyText}>
            Click <strong>+ New job</strong> to define a pipeline, or create YAML files
            in <code style={s.emptyCode}>orchestration/</code>.
          </div>
        </div>
      ) : (
        // overflow: clip, not hidden: it rounds the corners the same way but
        // is not a scroll container, so the sticky header below still sticks
        // to the panel's scroller instead of to this box.
        <div style={{ border: "1px solid var(--havn-border)", borderRadius: 4, overflow: "clip" }}>
          <WideTable className="havn-lines" style={s.table}>
            <thead>
              <tr>
                <th style={s.th}>Name / Tags</th>
                <th style={s.th}>Targets</th>
                <th style={s.th}>Schedules</th>
                <th style={s.th}>Enabled</th>
                <th style={s.th}>History</th>
                <th style={s.th}>Last run</th>
                <th style={s.th}>Next run</th>
                <th style={{ ...s.th, ...s.stays, zIndex: 2, background: s.th.background }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {formMode === "new" && (
                <JobFormRow
                  form={form}
                  setForm={setForm}
                  editing={false}
                  saving={saving}
                  onSave={handleSave}
                  onCancel={closeForm}
                  onOpenCronWizard={(idx) => setCronWizardIdx(idx)}
                  onOpenDagPicker={() => setShowDagPicker(true)}
                  projectZone={projectZone}
                  alerts={alerts}
                  jobs={otherJobs}
                />
              )}
              {visibleJobs.map((job) => {
                const isBeingEdited = editing === job.name && job.kind !== "stream";
                if (isBeingEdited) {
                  return (
                    <JobFormRow
                      key={job.name}
                      form={form}
                      setForm={setForm}
                      editing={true}
                      saving={saving}
                      onSave={handleSave}
                      onCancel={closeForm}
                      onOpenCronWizard={(idx) => setCronWizardIdx(idx)}
                      onOpenDagPicker={() => setShowDagPicker(true)}
                      projectZone={projectZone}
                      alerts={alerts}
                  jobs={otherJobs}
                    />
                  );
                }
                return (
                  <JobTableRow
                    key={`${job.kind || "job"}:${job.name}`}
                    job={job}
                    onOpenFile={onOpenFile}
                    onRun={() => handleRun(job)}
                    onEdit={() => openEdit(job)}
                    onClone={() => openClone(job)}
                    onDelete={() => handleDelete(job.name)}
                    onToggle={(enabled) => handleToggle(job.name, enabled)}
                    onTagClick={(tag) => setFilterTag(tag)}
                    disabled={formMode != null}
                    startingJob={startingJob}
                  />
                );
              })}
            </tbody>
          </WideTable>
        </div>
      )}

      {cronWizardIdx != null && (
        <CronWizardModal
          jobs={otherJobs}
          initial={form.schedules[cronWizardIdx] || ""}
          onCancel={() => setCronWizardIdx(null)}
          onSave={(expr) => {
            setForm((f) => {
              const next = [...f.schedules];
              if (cronWizardIdx < next.length) {
                next[cronWizardIdx] = expr;
              } else {
                next.push(expr);
              }
              return { ...f, schedules: next };
            });
            setCronWizardIdx(null);
          }}
        />
      )}

      {showDagPicker && (
        <DagPickerModal
          initialTargets={form.targets}
          resolve={form.resolve}
          onCancel={() => setShowDagPicker(false)}
          onSave={(targets) => {
            setForm((f) => ({ ...f, targets }));
            setShowDagPicker(false);
          }}
        />
      )}
    </div>
  );
}
