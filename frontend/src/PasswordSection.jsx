import React, { useState } from "react";
import { api } from "./api";

/** The password of whoever is signed in. */
export default function PasswordSection({ sec }) {
  const [now, setNow] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [told, setTold] = useState(null);

  async function save(e) {
    e.preventDefault();
    setBusy(true);
    setTold(null);
    try {
      await api.changePassword(now, next);
      setNow("");
      setNext("");
      setTold({ ok: true, text: "Your password is changed. You are signed out everywhere else." });
    } catch (err) {
      setTold({ ok: false, text: err.message || "The password could not be changed" });
    }
    setBusy(false);
  }

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Your password</h3>
      <p style={sec.desc}>At least 8 characters. A new one signs you out everywhere else and ends your tokens.</p>
      <form className="havn-form-row" style={sec.addRow} onSubmit={save}>
        <input type="password" autoComplete="current-password" value={now} onChange={(e) => setNow(e.target.value)}
          placeholder="password now" aria-label="Your password now" style={sec.input} />
        <input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)}
          placeholder="new password" aria-label="Your new password" style={sec.input} />
        <button type="submit" disabled={busy || !now || next.length < 8} style={sec.addBtn}>{busy ? "Changing..." : "Change password"}</button>
      </form>
      {told && <p role={told.ok ? "status" : "alert"} style={{ fontSize: 12, margin: "8px 0 0", color: told.ok ? "var(--havn-text)" : "var(--havn-red)" }}>{told.text}</p>}
    </div>
  );
}
