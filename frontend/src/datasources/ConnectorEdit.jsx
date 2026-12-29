import React, { useState } from "react";
import { api } from "../api";
import LineDiff from "../LineDiff";
import { describeCron, isValidSchedule, scheduleProblem } from "../orchestration/cron";
import { FilePicker } from "./FilePicker";
import { READS } from "./ConnectorSetupWizard";
import { st } from "./styles";

const label = (name) => name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
const text = (value) => (value == null ? "" : String(value));

/** The lines a script loses and gets when havn writes it again, and the button that does it. */
export function ScriptChange({ path, change, busy, button, onWrite, onCancel }) {
  return (
    <div style={{ ...st.section, paddingTop: 12 }} role="group" aria-label={`Changes in ${path}`}>
      <p style={{ margin: "0 0 8px", fontSize: 13 }}>
        <strong>Writes {path} again. Your edits are lost.</strong> The red lines go and the green ones come. Some can come from a newer havn, and not from you.
      </p>
      <div style={{ ...st.actions, margin: "0 0 8px" }}>
        <button type="button" onClick={onWrite} disabled={busy} style={st.btnDanger}>{busy ? "Writing..." : button}</button>
        <button type="button" onClick={onCancel} style={st.btn}>Keep the script</button>
      </div>
      <LineDiff file={change} />
    </div>
  );
}

/** Change the settings of a connection that exists, and when it runs. */
export function ConnectorEdit({ connector, type, onSaved, onCancel }) {
  const shown = connector.params || {};
  // What the list shows with stars is a secret: the field starts empty, and stays as it is until something is typed.
  const kept = (p) => p.secret || text(shown[p.name]).includes("***");
  const params = type?.params || [];
  const [values, setValues] = useState(() => Object.fromEntries(params.map((p) => [p.name, kept(p) ? "" : text(shown[p.name] ?? p.default)])));
  const [schedule, setSchedule] = useState(connector.schedule || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [change, setChange] = useState(null);

  const config = Object.fromEntries(params
    .filter((p) => (kept(p) ? values[p.name] !== "" : values[p.name] !== text(shown[p.name] ?? p.default)))
    .map((p) => [p.name, values[p.name]]));
  const newTime = schedule.trim() !== (connector.schedule || "");
  const dirty = newTime || Object.keys(config).length > 0;
  const when = !schedule.trim() ? "Only when you press Sync." : isValidSchedule(schedule) ? `${describeCron(schedule)}.` : scheduleProblem(schedule);

  async function save(overwrite = false) {
    setBusy(true);
    setError(null);
    try {
      const result = await api.editConnector(connector.name, { config, schedule: newTime ? schedule.trim() : undefined, overwrite });
      if (result.status === "edited") setChange(result.change);
      else onSaved();
    } catch (e) {
      setChange(null);
      setError(e.message || "Request failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form style={{ ...st.section, paddingTop: 12 }} aria-label={`Edit ${connector.name}`} onSubmit={(e) => { e.preventDefault(); save(); }}>
      {params.map((p) => (
        <div key={p.name} style={st.formGroup}>
          <label style={st.label} htmlFor={`edit-${connector.name}-${p.name}`}>{label(p.name)}{p.secret && <span style={st.secretBadge}>secret</span>}</label>
          <input
            id={`edit-${connector.name}-${p.name}`} type={p.secret ? "password" : "text"} autoComplete="off" value={values[p.name]} style={st.input}
            placeholder={kept(p) && shown[p.name] ? "Leave empty to keep the one you have" : p.description}
            onChange={(e) => { setChange(null); setValues({ ...values, [p.name]: e.target.value }); }}
          />
          {p.description && <span style={st.hint}>{p.description}</span>}
          {p.param_type === "path" && <FilePicker accept={READS[type.name]} onPicked={(path) => setValues((now) => ({ ...now, [p.name]: path }))} />}
        </div>
      ))}
      <div style={st.formGroup}>
        <label style={st.label} htmlFor={`edit-${connector.name}-schedule`}>Schedule (cron)</label>
        <input id={`edit-${connector.name}-schedule`} value={schedule} onChange={(e) => setSchedule(e.target.value)} style={st.input} placeholder="e.g. 0 6 * * *" />
        <span style={st.hint}>{when}</span>
      </div>
      {error && <div style={{ ...st.testError, marginBottom: 8 }} role="alert">{error}</div>}
      {change ? (
        <ScriptChange path={connector.script_path} change={change} busy={busy} button="Save and write the script again" onWrite={() => save(true)} onCancel={() => setChange(null)} />
      ) : (
        <div style={st.actions}>
          <button type="submit" disabled={!dirty || busy} style={st.btnPrimary}>{busy ? "Testing..." : "Save"}</button>
          <button type="button" onClick={onCancel} style={st.btn}>Cancel</button>
        </div>
      )}
    </form>
  );
}
