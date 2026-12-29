import React, { useEffect, useState } from "react";
import { biEndpoint, switchBiEndpoint } from "./bi";

/** What the endpoint lets in, in one sentence. */
function reach({ on, port, postgres }) {
  if (!on) return "Off. No port is open. Excel works anyway.";
  if (postgres.local_only) return `On, at port ${port}, for programs on this machine only. To let other machines in, give it a certificate below.`;
  if (!postgres.encrypted) return `On, at port ${port}, without encryption. Use it only on a network you trust.`;
  return `On, at port ${port}, encrypted.`;
}

/** The switch that lets Power BI and Tableau in. Off from the start, because it opens a port. */
export default function BiSection({ sec }) {
  const [state, setState] = useState(null);
  const [port, setPort] = useState("");
  const [cert, setCert] = useState("");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const take = (s) => {
    setState(s);
    setPort(String(s.port));
    setCert(s.cert);
    setKey(s.key);
  };
  useEffect(() => {
    biEndpoint().then(take).catch((e) => setError(e.message || "Could not load the setting"));
  }, []);

  const send = (on) => {
    setBusy(true);
    setError("");
    switchBiEndpoint({ on, port: Number(port), cert, key })
      .then(take)
      .catch((e) => setError(e.message || "Could not change the setting"))
      .finally(() => setBusy(false));
  };

  const goodPort = Number.isInteger(Number(port)) && Number(port) > 0 && Number(port) < 65536;
  const changed = state && (port !== String(state.port) || cert !== state.cert || key !== state.key);
  const field = { ...sec.input, flex: "none" };

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Power BI and Tableau</h3>
      <p style={sec.desc}>
        Opens a port on this server that Power BI, Tableau and other PostgreSQL programs connect to. They sign in as a havn user and see what that user sees. They can read, and change nothing.
      </p>
      {state && <p style={{ ...sec.desc, color: "var(--havn-text)" }} aria-live="polite">{reach(state)}</p>}
      {state?.fixed_by && <p style={sec.desc}>{state.fixed_by}</p>}
      {state && !state.fixed_by && (
        <>
          <div style={{ display: "flex", gap: "12px", alignItems: "flex-end", flexWrap: "wrap" }}>
            <div>
              <label htmlFor="settings-bi-port" style={sec.label}>Port</label>
              <input id="settings-bi-port" inputMode="numeric" style={{ ...field, width: 80 }} value={port} onChange={(e) => setPort(e.target.value)} />
            </div>
            <div>
              <label htmlFor="settings-bi-cert" style={sec.label}>Certificate file on the server</label>
              <input id="settings-bi-cert" style={{ ...field, width: 200 }} value={cert} placeholder="certs/fullchain.pem" onChange={(e) => setCert(e.target.value)} />
            </div>
            <div>
              <label htmlFor="settings-bi-key" style={sec.label}>Its key file</label>
              <input id="settings-bi-key" style={{ ...field, width: 200 }} value={key} placeholder="certs/privkey.pem" onChange={(e) => setKey(e.target.value)} />
            </div>
          </div>
          <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
            {!state.on && <button type="button" style={sec.addBtn} disabled={busy || !goodPort} onClick={() => send(true)}>Turn on</button>}
            {state.on && changed && <button type="button" style={sec.addBtn} disabled={busy || !goodPort} onClick={() => send(true)}>Save</button>}
            {state.on && <button type="button" style={sec.delBtn} disabled={busy} onClick={() => send(false)}>Turn off</button>}
          </div>
          {state.on && <p style={{ ...sec.desc, margin: "8px 0 0" }}>Turning it off, or saving a change, ends the connections that are open now.</p>}
        </>
      )}
      {error && <p role="alert" style={{ color: "var(--havn-red)", fontSize: "12px", margin: "8px 0 0" }}>{error}</p>}
    </div>
  );
}
