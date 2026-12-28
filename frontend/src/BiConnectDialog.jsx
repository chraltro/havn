import React, { useCallback, useEffect, useMemo, useState } from "react";
import Waiting from "./Waiting";
import { copyText } from "./clipboard";
import { biConnection, biState, downloadBiFile, openable, powerBiPath, tableauPath } from "./bi";
import { useTr } from "./biConnectCopy";
import FocusTrap from "./FocusTrap";

/*
 * Where Power BI, Tableau and Excel find this warehouse: the files that open
 * the first two, the address the third wants, and the plain connection
 * details for anything else that speaks PostgreSQL. `table` is the one the
 * dialog was opened from, as "schema.name": the Tableau file is for it
 * unless another is chosen.
 */

const NOTICE = {
  off: "The PostgreSQL endpoint is not running, so Power BI and Tableau cannot connect. Start havn with --pg-port to turn it on. Excel already works.",
  local: "Only this machine can connect to the PostgreSQL endpoint. Give havn a certificate with --pg-cert and --pg-key to let other machines in.",
  open: "The PostgreSQL endpoint is not encrypted. Use it only on a network you trust.",
};

/** A command-line option stays on one line and reads as something to type. */
function withOptions(text) {
  return text.split(/(--[a-z-]+)/).map((part, i) => (part.startsWith("--") ? <code key={i} style={st.option}>{part}</code> : part));
}

const MODES = [
  { value: "DirectQuery", label: "Live (DirectQuery)" },
  { value: "Import", label: "Copy of the data (Import)" },
];

const DETAILS = [
  ["Server", "server", (c) => c.postgres.host],
  ["Port", "port", (c) => String(c.postgres.port)],
  ["Database", "database", (c) => c.postgres.database],
  ["Username", "username", (c) => c.username],
];

export default function BiConnectDialog({ table = null, tables = [], onClose }) {
  const tr = useTr();
  const [connection, setConnection] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState("DirectQuery");
  const [copied, setCopied] = useState(null);
  const [refused, setRefused] = useState(null);
  const choices = useMemo(() => openable(tables).map((t) => `${t.schema}.${t.name}`), [tables]);
  const [chosen, setChosen] = useState(table && choices.includes(table) ? table : "");
  const selected = chosen || choices[0] || "";

  const load = useCallback(() => {
    setLoadError(null);
    biConnection().then(setConnection, (e) => setLoadError(e.message || "Request failed"));
  }, []);
  useEffect(load, [load]);

  async function fetchFile(path, name) {
    setBusy(true);
    setError(null);
    try {
      await downloadBiFile(path, name);
    } catch (e) {
      setError(e.message || "Request failed");
    } finally {
      setBusy(false);
    }
  }

  async function copy(key, text, from) {
    const done = await copyText(text, from);
    setCopied(done ? key : null);
    setRefused(done ? null : key);
  }

  function openTableau() {
    const dot = selected.lastIndexOf(".");
    fetchFile(tableauPath(selected.slice(0, dot), selected.slice(dot + 1)), `${selected}.tds`);
  }

  const state = connection ? biState(connection) : null;

  return (
    <FocusTrap
      labelledBy="havn-bi-title"
      style={st.overlay}
      onClick={(e) => e.target === e.currentTarget && onClose()}
      onEscape={onClose}
    >
      <div style={st.panel}>
        <div style={st.header}>
          <div>
            <h3 id="havn-bi-title" style={st.heading}>{tr("Connect a BI tool")}</h3>
            <div style={st.sub}>
              {tr("Everyone signs in with their own havn username and password. Masks and row policies apply, and nothing can be changed from the tool.")}
            </div>
          </div>
          <button type="button" style={st.close} onClick={onClose} aria-label={tr("Close")}>×</button>
        </div>

        <div style={st.body}>
          {loadError && (
            <div style={st.error} role="alert">
              {loadError}{" "}
              <button type="button" style={st.linkBtn} onClick={load}>{tr("Try again")}</button>
            </div>
          )}
          {!connection && !loadError && <Waiting label={tr("Loading the connection details")} />}
          {error && <div style={st.error} role="alert">{error}</div>}
          {state && state !== "ready" && <div style={st.notice} role="note">{withOptions(tr(NOTICE[state]))}</div>}

          {connection && state !== "off" && (
            <>
              <section>
                <h4 style={st.sectionTitle}>Power BI</h4>
                <div style={st.row}>
                  <label style={st.label} htmlFor="havn-bi-mode">{tr("Mode")}</label>
                  <select id="havn-bi-mode" style={{ ...st.select, flex: "1 1 200px" }} value={mode} onChange={(e) => setMode(e.target.value)}>
                    {MODES.map((m) => <option key={m.value} value={m.value}>{tr(m.label)}</option>)}
                  </select>
                  <button type="button" style={st.primary} disabled={busy} onClick={() => fetchFile(powerBiPath(mode), "havn.pbids")}>
                    {tr("Open in Power BI")}
                  </button>
                </div>
                <div style={st.hint}>
                  {selected
                    ? tr("The file opens Power BI Desktop on this warehouse. Pick {table} in its navigator.", { table: selected })
                    : tr("The file opens Power BI Desktop on this warehouse. Pick the tables in its navigator.")}
                </div>
              </section>

              <section>
                <h4 style={st.sectionTitle}>Tableau</h4>
                {choices.length === 0 ? (
                  <div style={st.hint}>{tr("There are no tables to open yet.")}</div>
                ) : (
                  <>
                    <div style={st.row}>
                      <label style={st.label} htmlFor="havn-bi-table">{tr("Table")}</label>
                      <select
                        id="havn-bi-table"
                        style={{ ...st.select, flex: "1 1 200px", fontFamily: "var(--havn-font-mono)", fontSize: 12 }}
                        value={selected}
                        onChange={(e) => setChosen(e.target.value)}
                      >
                        {choices.map((name) => <option key={name} value={name}>{name}</option>)}
                      </select>
                      <button type="button" style={st.primary} disabled={busy} onClick={openTableau}>
                        {tr("Open in Tableau")}
                      </button>
                    </div>
                    <div style={st.hint}>{tr("The file opens Tableau on that table and asks for the password.")}</div>
                  </>
                )}
              </section>
            </>
          )}

          {connection && (
            <section>
              <h4 style={st.sectionTitle}>Excel</h4>
              <div style={st.row}>
                <input
                  id="havn-bi-odata"
                  style={{ ...st.input, flex: "1 1 220px", fontFamily: "var(--havn-font-mono)", fontSize: 12 }}
                  readOnly
                  value={connection.odata.url}
                  onFocus={(e) => e.target.select()}
                  aria-label={tr("OData address")}
                />
                <button
                  type="button"
                  style={st.secondary}
                  onClick={() => copy("odata", connection.odata.url, document.getElementById("havn-bi-odata"))}
                >
                  {tr(copied === "odata" ? "Copied" : refused === "odata" ? "Text selected" : "Copy address")}
                </button>
              </div>
              <div style={st.hint}>
                {tr("In Excel: Data, Get Data, From Other Sources, From OData Feed. Paste the address, choose Basic and sign in.")}
              </div>
            </section>
          )}

          {connection && state !== "off" && (
            <section>
              <h4 style={st.sectionTitle}>{tr("Any PostgreSQL client")}</h4>
              <div style={st.details}>
                {DETAILS.map(([label, what, value]) => (
                  <div key={label} style={st.detail}>
                    <span style={st.detailLabel}>{tr(label)}</span>
                    <span style={st.detailValue}>{value(connection)}</span>
                    <button
                      type="button"
                      style={st.secondary}
                      aria-label={tr("Copy the {what}", { what: tr(what) })}
                      onClick={(e) => copy(label, value(connection), e.currentTarget.previousElementSibling)}
                    >
                      {tr(copied === label ? "Copied" : refused === label ? "Text selected" : "Copy")}
                    </button>
                  </div>
                ))}
              </div>
              <div style={st.hint}>{tr("The password is the havn password of whoever connects.")}</div>
            </section>
          )}
        </div>
      </div>
    </FocusTrap>
  );
}

const st = {
  overlay: { position: "fixed", inset: 0, background: "rgba(0,0,0,0.5)", zIndex: 10000, display: "flex", alignItems: "center", justifyContent: "center", padding: 16 },
  panel: { background: "var(--havn-bg)", border: "1px solid var(--havn-border)", borderRadius: 12, width: 560, maxWidth: "100%", maxHeight: "90vh", display: "flex", flexDirection: "column", boxShadow: "0 12px 40px rgba(0,0,0,0.35)" },
  header: { display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, padding: "18px 20px 14px", borderBottom: "1px solid var(--havn-border)" },
  heading: { margin: 0, fontSize: 16, fontWeight: 600, color: "var(--havn-text)" },
  sub: { fontSize: 12.5, color: "var(--havn-text-secondary)", marginTop: 4, lineHeight: 1.45 },
  close: { background: "none", border: "none", color: "var(--havn-text-secondary)", fontSize: 22, cursor: "pointer", fontFamily: "inherit", lineHeight: 1 },
  body: { padding: "6px 20px 20px", overflowY: "auto", display: "flex", flexDirection: "column", gap: 14 },
  sectionTitle: { margin: "12px 0 10px", fontSize: 13, fontWeight: 600, color: "var(--havn-text)" },
  label: { fontSize: 12, color: "var(--havn-text-secondary)" },
  hint: { fontSize: 12, color: "var(--havn-text-secondary)", lineHeight: 1.45, marginTop: 6 },
  input: { background: "var(--havn-bg-secondary, var(--havn-bg))", border: "1px solid var(--havn-border)", borderRadius: 6, color: "var(--havn-text)", padding: "7px 9px", fontSize: 13, minWidth: 0, fontFamily: "inherit" },
  select: { background: "var(--havn-bg-secondary, var(--havn-bg))", border: "1px solid var(--havn-border)", borderRadius: 6, color: "var(--havn-text)", padding: "7px 8px", fontSize: 13, minWidth: 0, fontFamily: "inherit" },
  row: { display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" },
  primary: { background: "var(--havn-accent)", color: "var(--havn-bg)", border: "none", borderRadius: 6, padding: "8px 14px", fontSize: 13, fontWeight: 600, cursor: "pointer", fontFamily: "inherit", whiteSpace: "nowrap" },
  secondary: { background: "none", border: "1px solid var(--havn-border)", color: "var(--havn-text)", borderRadius: 6, padding: "5px 10px", fontSize: 12, cursor: "pointer", fontFamily: "inherit", whiteSpace: "nowrap" },
  linkBtn: { background: "none", border: "none", color: "inherit", textDecoration: "underline", padding: 0, fontSize: "inherit", cursor: "pointer", fontFamily: "inherit" },
  error: { background: "color-mix(in srgb, var(--havn-red) 12%, transparent)", color: "var(--havn-red)", border: "1px solid color-mix(in srgb, var(--havn-red) 35%, transparent)", borderRadius: 6, padding: "8px 10px", fontSize: 12.5, marginTop: 10 },
  notice: { background: "color-mix(in srgb, var(--havn-yellow) 10%, transparent)", color: "var(--havn-text)", border: "1px solid color-mix(in srgb, var(--havn-yellow) 40%, transparent)", borderRadius: 6, padding: "8px 10px", fontSize: 12.5, lineHeight: 1.45, marginTop: 10 },
  option: { fontFamily: "var(--havn-font-mono)", fontSize: "0.95em", whiteSpace: "nowrap" },
  details: { display: "flex", flexDirection: "column" },
  detail: { display: "flex", alignItems: "center", gap: 10, padding: "6px 0", borderTop: "1px solid var(--havn-border)" },
  detailLabel: { flex: "0 0 84px", fontSize: 12, color: "var(--havn-text-secondary)" },
  detailValue: { flex: 1, minWidth: 0, overflowWrap: "anywhere", fontFamily: "var(--havn-font-mono)", fontSize: 12.5, color: "var(--havn-text)" },
};
