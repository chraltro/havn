import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { useCan } from "./AuthContext";
import { btn } from "./buttonStyle";
import { many as count } from "./plural";
import { GIT_CHECKOUT_EVENT } from "./EnvironmentSwitcher";

const some = (names, most = 5) => names.slice(0, most).join(", ") + (names.length > most ? ` and ${names.length - most} more` : "");

/** "This server runs feature/hr, 6 commits ahead of master" and what follows from it. */
export function runsSentence(n) {
  const where = n.branch || "a commit that is on no branch";
  const ahead = n.ahead ? `${count(n.ahead, "commit")} ahead of` : "";
  const behind = n.behind ? `${ahead ? `${n.behind}` : count(n.behind, "commit")} behind` : "";
  const from = [ahead, behind].filter(Boolean).join(" and ");
  return `This server runs ${where}${from ? `, ${from} ${n.main}` : ""}.`;
}

/**
 * Which branch the numbers on this server come from. Quiet on the main branch
 * with nothing else built, yellow when the tables come from other work.
 * `quiet` shows it only when there is something to say. It is read again when `version` changes.
 */
export default function NumbersFrom({ quiet = false, version, showConfirm, onChanged }) {
  const canWrite = useCan()("write");
  const [n, setN] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const load = useCallback(() => {
    Promise.resolve(api.getBranchNumbers?.()).then((x) => setN(x || null)).catch(() => setN(null));
  }, []);
  useEffect(() => {
    load();
    window.addEventListener("focus", load);
    window.addEventListener(GIT_CHECKOUT_EVENT, load);
    return () => { window.removeEventListener("focus", load); window.removeEventListener(GIT_CHECKOUT_EVENT, load); };
  }, [load, version]);

  if (!n?.in_repo || !n.main) return null;
  const unlike = n.unlike || [];
  if (quiet && !n.shared && !unlike.length) return null;
  const more = unlike.length > 0 || (n.shared && (n.unlike || n.sign_in)) || n.uncommitted > 0 || n.starts?.branch;
  const own = !n.shared && n.branch && n.branch !== n.main;
  const said = own ? <>The numbers here come from <b style={s.ref}>{n.branch}</b>, in a database of its own.</>
  : n.shared ? <>{runsSentence(n)} {n.starts?.branch ? "What is built by hand writes" : "Jobs and builds write"} its work into the database everybody reads.</>
    : unlike.length ? <>This server runs {n.main}, but not all of its tables come from there.</>
      : n.unlike ? <>The numbers here come from <b style={s.ref}>{n.main}</b>.</>
        : <>This server runs <b style={s.ref}>{n.main}</b>. Which branch its tables were built from is not known.</>;

  async function act(fn) {
    setBusy(true);
    setError(null);
    try { await fn(); load(); onChanged?.(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  async function toMain() {
    const ok = await showConfirm?.(`Switch to ${n.main}`, `Files and builds on this server follow ${n.main} from then on. Tables keep what they hold until they are built again.`, `Switch to ${n.main}`);
    if (!ok) return;
    await act(async () => { await api.gitCheckout(n.main); window.dispatchEvent(new Event(GIT_CHECKOUT_EVENT)); });
  }

  return (
    <div style={{ ...s.box, ...(n.shared || unlike.length ? s.warn : null) }} role="status" aria-label="Where the numbers come from">
      {more ? (
        <details className="havn-fold havn-fold-says">
          <summary>{said}</summary>
          {unlike.length > 0 && <div style={s.line}>{count(unlike.length, "table")} {unlike.length === 1 ? "is" : "are"} not what {n.main} gives: <span style={s.ref}>{some(unlike)}</span></div>}
          {n.shared && n.unlike && unlike.length === 0 && <div style={s.line}>So far every table is what {n.main} gives.</div>}
          {n.uncommitted > 0 && <div style={s.line}>{count(n.uncommitted, "file")} {n.uncommitted === 1 ? "has" : "have"} changes that are not committed. Builds use them.</div>}
          {n.starts?.branch && <div style={s.line}>What starts by itself runs {n.starts.branch} as it is committed.</div>}
          {n.sign_in && n.shared && <div style={s.line}>A server with sign-in has one database for all branches.</div>}
        </details>
      ) : <div>{said}</div>}
      {n.undecided && !n.sign_in && (
        <div style={s.line}>
          Every branch builds into one database. A database for each branch keeps unfinished work out of it.
        </div>
      )}
      {n.starts?.error && <div style={{ ...s.line, color: "var(--havn-red)" }} role="alert">Nothing starts by itself: {n.starts.error}.</div>}
      {canWrite && (n.shared || (n.undecided && !n.sign_in)) && (
        <div style={s.actions}>
          {n.shared && n.branch && <button style={btn} disabled={busy} onClick={toMain}>Switch this server to {n.main}</button>}
          {n.undecided && !n.sign_in && <>
            <button style={btn} disabled={busy} onClick={() => act(() => api.setBranchWarehouses(true))}>Give each branch its own</button>
            <button style={btn} disabled={busy} onClick={() => act(() => api.setBranchWarehouses(false))}>Keep one for all</button>
          </>}
        </div>
      )}
      {error && <div style={{ ...s.line, color: "var(--havn-red)" }} role="alert">{error}</div>}
    </div>
  );
}

const s = {
  box: { gridColumn: "1 / -1", fontSize: 13, lineHeight: 1.5, padding: "10px 14px", marginBottom: 12, color: "var(--havn-text-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)" },
  warn: { border: "1px solid color-mix(in srgb, var(--havn-yellow) 45%, var(--havn-border))", color: "var(--havn-text)" },
  ref: { fontFamily: "var(--havn-font-mono)", fontWeight: 400 },
  line: { marginTop: 4, color: "var(--havn-text-secondary)" },
  actions: { display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 },
};
