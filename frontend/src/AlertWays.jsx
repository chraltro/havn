import React, { useEffect, useState } from "react";
import { api } from "./api";
import { timeAgo } from "./timeAgo";

const gap = { display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" };

/** Runs something, one thing at a time, and says how it went. `onTold` gets {success, message}. */
function useAct(onTold) {
  const [busy, setBusy] = useState(null);
  async function act(what, run, done) {
    setBusy(what);
    onTold(null);
    try {
      const result = await run();
      onTold({ success: true, message: typeof done === "function" ? done(result) : done });
      setBusy(null);
      return result;
    } catch (e) {
      onTold({ success: false, message: e.message || "Request failed" });
      setBusy(null);
      return null;
    }
  }
  return [busy, act];
}

/** Who gets an alert by e-mail. */
export function EmailAlerts({ sec, settings, maySave, onSaved, onTold }) {
  const saved = (settings.email_to || []).join(", ");
  const [text, setText] = useState(saved);
  const [busy, act] = useAct(onTold);
  useEffect(() => setText(saved), [saved]);
  const save = async () => {
    const result = await act("save", () => api.saveAlertSettings({ email_to: text.split(/[,;\s]+/).filter(Boolean) }),
      text.trim() ? "Addresses saved." : "Nobody gets alerts by e-mail now.");
    if (result) onSaved(result);
  };
  return (
    <div style={{ marginBottom: 16 }}>
      <label style={sec.label} htmlFor="alert-email">E-mail</label>
      <div style={{ ...gap, maxWidth: 820 }}>
        <input id="alert-email" style={{ ...sec.input, flex: 1, minWidth: 240 }} value={text} onChange={(e) => setText(e.target.value)}
          readOnly={!maySave} placeholder="kari@example.com, on-call@example.com" />
        {maySave && <button style={sec.addBtn} disabled={busy || text.trim() === saved} onClick={save}>{busy === "save" ? "Saving..." : "Save addresses"}</button>}
        <button style={sec.addBtn} disabled={busy || !saved || !settings.mail_ready}
          onClick={() => act("test", () => api.testAlert("email", {}), `Test sent to ${saved}.`)}>{busy === "test" ? "Sending..." : "Test e-mail"}</button>
      </div>
      {!settings.mail_ready && (saved || text.trim()) && (
        <div role="note" style={{ fontSize: 12, color: "var(--havn-yellow)", marginTop: 4 }}>No mail server is set up, so nothing is sent by e-mail yet.</div>
      )}
    </div>
  );
}

const ENCRYPTION = [["starttls", "STARTTLS (587)", 587], ["tls", "TLS (465)", 465], ["none", "None (25)", 25]];

/** The one mail server that reports and alerts go through. */
export function MailServer({ sec, settings, onSaved, onTold }) {
  const mail = settings.mail;
  const [form, setForm] = useState({ ...mail, password: "" });
  const [to, setTo] = useState("");
  const [busy, act] = useAct(onTold);
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const box = (key, label, width, more = {}) => (
    <label style={{ flex: `1 1 ${width}px`, maxWidth: width * 1.6 }}>
      <span style={sec.label}>{label}</span>
      <input style={{ ...sec.input, width: "100%", boxSizing: "border-box" }} value={form[key]} onChange={set(key)} {...more} />
    </label>
  );
  const encryption = (e) => {
    const [value, , port] = ENCRYPTION.find(([v]) => v === e.target.value);
    setForm((f) => ({ ...f, encryption: value, port }));
  };
  const changed = form.password || ["host", "port", "username", "from_address", "encryption"].some((k) => String(form[k]) !== String(mail[k]));

  async function save(host) {
    const { password, ...rest } = form;
    const body = { ...rest, host, port: Number(form.port) || 587, ...(password ? { password } : {}) };
    delete body.password_saved;
    const result = await act("save", () => api.saveMailServer(body), host ? "Mail server saved. Send a test to see that it works." : "Mail server removed.");
    if (result) {
      onSaved(result);
      setForm({ ...result.mail, password: "" });
    }
  }

  return (
    <div style={{ marginBottom: 20 }}>
      <h4 id="mail-server" style={{ ...sec.heading, fontSize: 14 }}>Mail server</h4>
      <p style={sec.desc}>Reports and alerts are sent through this one. The password is kept with the secrets and is not shown again.</p>
      <form onSubmit={(e) => { e.preventDefault(); save(form.host.trim()); }}>
        <div style={{ ...gap, marginBottom: 8 }}>
          {box("host", "Server", 200, { placeholder: "smtp.example.com" })}
          <label>
            <span style={sec.label}>Encryption</span>
            <select style={sec.roleSelect} value={form.encryption} onChange={encryption}>
              {ENCRYPTION.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
            </select>
          </label>
          {box("port", "Port", 70, { inputMode: "numeric" })}
          {box("from_address", "Sent from", 200, { placeholder: "havn@example.com" })}
        </div>
        <div style={{ ...gap, marginBottom: 8 }}>
          {box("username", "User name", 200, { autoComplete: "off", placeholder: "Empty when it asks for none" })}
          {box("password", "Password", 200, { type: "password", autoComplete: "new-password", placeholder: mail.password_saved ? "Saved. Type a new one to replace it" : "" })}
          <button type="submit" style={sec.addBtn} disabled={busy || !form.host.trim() || !changed}>{busy === "save" ? "Saving..." : "Save mail server"}</button>
          {mail.host && <button type="button" style={sec.delBtn} disabled={busy} onClick={() => save("")}>Remove</button>}
        </div>
      </form>
      {mail.host && (
        <form style={gap} onSubmit={(e) => { e.preventDefault(); act("test", () => api.testMail(to.trim()), `Test sent to ${to.trim()}. Look in the inbox.`); }}>
          <label style={{ flex: "1 1 200px", maxWidth: 320 }}>
            <span style={sec.label}>Send a test to</span>
            <input style={{ ...sec.input, width: "100%", boxSizing: "border-box" }} type="email" value={to} onChange={(e) => setTo(e.target.value)} placeholder="you@example.com" />
          </label>
          <button type="submit" style={sec.addBtn} disabled={busy || !to.trim()}>{busy === "test" ? "Sending..." : "Send test"}</button>
        </form>
      )}
    </div>
  );
}

const WAITS = [[0, "Never"], [5, "5 minutes"], [15, "15 minutes"], [30, "30 minutes"], [60, "1 hour"], [180, "3 hours"]];

/** An alarm for a run that never started. */
export function NotStarted({ sec, settings, maySave, onSaved, onTold }) {
  const [busy, act] = useAct(onTold);
  const now = settings.not_started_minutes ?? 0;
  const choices = WAITS.some(([v]) => v === now) ? WAITS : [...WAITS, [now, `${now} minutes`]];
  const pick = async (e) => {
    const minutes = Number(e.target.value);
    const result = await act("save", () => api.saveAlertSettings({ not_started_minutes: minutes }), "Saved.");
    if (result) onSaved(result);
  };
  return (
    <div style={{ marginBottom: 16 }}>
      <label style={{ fontSize: 13 }}>
        Tell when a scheduled run has not started after{" "}
        <select style={sec.roleSelect} value={now} disabled={!maySave || busy} onChange={pick}>
          {choices.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
        </select>
      </label>
      <p style={{ ...sec.desc, margin: "4px 0 0" }}>Also looked for when the server starts again. While it is down it cannot tell anybody: that takes a watcher outside of it.</p>
    </div>
  );
}

/** The address of a watcher outside of the server, which tells somebody when the calls stop. */
export function Watcher({ sec, settings, maySave, onSaved, onTold }) {
  const beat = settings.heartbeat || {};
  const saved = settings.addresses?.heartbeat;
  const [url, setUrl] = useState("");
  const [busy, act] = useAct(onTold);
  const save = async (body, done) => {
    const result = await act("save", () => api.saveAlertSettings(body), done);
    if (result) { setUrl(""); onSaved(result); }
  };
  return (
    <div style={{ marginBottom: 20 }}>
      <h4 style={{ ...sec.heading, fontSize: 14 }}>Outside watcher</h4>
      <p style={sec.desc}>
        A service such as Healthchecks, Better Stack or Uptime Kuma gives you an address. havn calls it while all is well, and the service tells you when the calls stop.
        No call is made when the scheduler has stopped or the warehouse does not answer.
      </p>
      <div style={{ ...gap, maxWidth: 820 }}>
        <input style={{ ...sec.input, flex: 1, minWidth: 240 }} aria-label="Address of the watcher" value={url} onChange={(e) => setUrl(e.target.value)} disabled={!maySave}
          placeholder={saved ? `Saved, at ${saved}. Type a new one to replace it` : "https://hc-ping.com/..."} />
        <label style={{ fontSize: 13 }}>
          every{" "}
          <select style={sec.roleSelect} aria-label="How often the watcher is called" value={beat.minutes || 5} disabled={!maySave || busy}
            onChange={(e) => save({ heartbeat_minutes: Number(e.target.value) }, "Saved.")}>
            {[...new Set([1, 5, 15, 60, beat.minutes || 5])].sort((a, b) => a - b).map((m) => <option key={m} value={m}>{m === 1 ? "minute" : `${m} minutes`}</option>)}
          </select>
        </label>
        {maySave && <button style={sec.addBtn} disabled={busy || !url.trim()} onClick={() => save({ heartbeat_url: url.trim() }, "Watcher saved.")}>Save watcher</button>}
        {maySave && saved && <button style={sec.addBtn} disabled={busy} onClick={() => act("test", () => api.testHeartbeat(), `${saved} answered.`)}>{busy === "test" ? "Calling..." : "Call it now"}</button>}
        {maySave && saved && <button style={sec.delBtn} disabled={busy} onClick={() => save({ heartbeat_url: "" }, "Watcher removed.")}>Remove</button>}
      </div>
      <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13, marginTop: 8 }}>
        <input type="checkbox" checked={!!beat.internal} disabled={!maySave || busy} onChange={(e) => save({ heartbeat_internal: e.target.checked }, "Saved.")} />
        The watcher stands in our own network
      </label>
      {saved && (beat.problem || beat.last_ok) && (
        <p style={{ ...sec.desc, margin: "4px 0 0", ...(beat.problem ? { color: "var(--havn-yellow)" } : {}) }}>
          {beat.problem ? `The last call was not answered or not made: ${beat.problem}.` : `Last answered ${timeAgo(beat.last_ok)}.`}
        </p>
      )}
    </div>
  );
}
