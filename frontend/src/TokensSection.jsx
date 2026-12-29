import React, { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { copyText } from "./clipboard";
import { clockText } from "./timeAgo";
import WideTable from "./WideTable";

const LASTS = [[7, "7 days"], [30, "30 days"], [90, "90 days"], [365, "1 year"]];

/** The tokens a person makes for programs that work as them. */
export default function TokensSection({ sec }) {
  const [tokens, setTokens] = useState([]);
  const [name, setName] = useState("");
  const [days, setDays] = useState(90);
  const [password, setPassword] = useState("");
  const [made, setMade] = useState(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const field = useRef(null);

  const load = () => api.listTokens().then(setTokens).catch((e) => setError(e.message || "Could not load the tokens"));
  useEffect(() => { load(); }, []);

  async function create(e) {
    e.preventDefault();
    setError("");
    setCopied(false);
    try {
      setMade(await api.createToken(name.trim(), days, password));
      setName("");
      load();
    } catch (err) {
      setError(err.message || "Could not make the token");
    }
    setPassword("");
  }

  async function withdraw(t) {
    setError("");
    try {
      await api.withdrawToken(t.id);
      if (made?.id === t.id) setMade(null);
      load();
    } catch (err) {
      setError(err.message || "Could not withdraw the token");
    }
  }

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Tokens</h3>
      <p style={sec.desc}>
        A token lets a program or a command on another machine work as you, with what you may do. Put it in the environment variable <code style={sec.code}>HAVN_TOKEN</code>.
        Commands you run as the user who started the server need none. A new password ends all your tokens.
      </p>
      {tokens.length > 0 && (
        <WideTable style={sec.table}>
          <thead>
            <tr><th style={sec.th}>Name</th><th style={sec.th}>Made</th><th style={sec.th}>Works until</th><th style={sec.th}></th></tr>
          </thead>
          <tbody>
            {tokens.map((t) => (
              <tr key={t.id}>
                <td style={sec.td}>{t.name}</td>
                <td style={sec.td}>{clockText(t.created_at)}</td>
                <td style={sec.td}>{clockText(t.expires_at)}</td>
                <td style={{ ...sec.td, textAlign: "right" }}>
                  <button type="button" data-havn-danger="" onClick={() => withdraw(t)} style={sec.delBtn} aria-label={`Withdraw ${t.name}`}>Withdraw</button>
                </td>
              </tr>
            ))}
          </tbody>
        </WideTable>
      )}
      {made && (
        <div role="status" style={{ marginBottom: 12 }}>
          <p style={{ ...sec.desc, color: "var(--havn-text)", margin: "0 0 6px" }}>Copy the token now. It is not shown again.</p>
          <div className="havn-form-row" style={sec.addRow}>
            <input ref={field} readOnly value={made.token} aria-label={`The token ${made.name}`} onFocus={(e) => e.target.select()} style={{ ...sec.input, fontFamily: "var(--havn-font-mono)" }} />
            <button type="button" style={sec.addBtn} onClick={async () => setCopied(await copyText(made.token, field.current))}>{copied ? "Copied" : "Copy"}</button>
          </div>
        </div>
      )}
      <form className="havn-form-row" style={sec.addRow} onSubmit={create}>
        <input value={name} maxLength={60} onChange={(e) => setName(e.target.value)} placeholder="What it is for" style={sec.input} aria-label="Token name" />
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} style={sec.roleSelect} aria-label="How long the token works">
          {LASTS.map(([n, label]) => <option key={n} value={n}>{label}</option>)}
        </select>
        <input value={password} type="password" autoComplete="current-password" onChange={(e) => setPassword(e.target.value)} placeholder="Your password" style={sec.input} aria-label="Your password" />
        <button type="submit" style={sec.addBtn} disabled={!name.trim() || !password}>Make token</button>
      </form>
      {error && <p role="alert" style={{ color: "var(--havn-red)", fontSize: "12px", margin: "6px 0 0" }}>{error}</p>}
    </div>
  );
}
