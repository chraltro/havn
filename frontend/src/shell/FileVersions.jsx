import React, { lazy, Suspense, useEffect, useState } from "react";
import { api } from "../api";
import FocusTrap from "../FocusTrap";
import { formatAbsolute } from "../orchestration/format";
import Waiting from "../Waiting";
import { dcStyles } from "./styles";

const FileCompare = lazy(() => import("./FileCompare"));

const WHAT = { commit: "Commit", deleted: "Deleted", outside: "Changed outside this page" };

/** What happened to the file at a version, in one line. */
const saidOf = (v) => (v.how === "commit" ? `${WHAT.commit}: ${v.message}` : WHAT[v.how] || "Saved");

/**
 * Earlier versions of the open file, compared with what is in the editor. "Put this back" is a save like any other,
 * so what stood there is in the list afterwards.
 */
export default function FileVersions({ path, mine, language, canWrite, onPutBack, onClose }) {
  const [versions, setVersions] = useState(null);
  const [picked, setPicked] = useState(null);
  const [text, setText] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api.listFileVersions(path).then((d) => {
      setVersions(d.versions);
      setPicked(d.versions.find((v) => !v.current && !v.withheld && v.how !== "deleted") || null);
    }).catch((e) => setError(e.message));
  }, [path]);
  useEffect(() => {
    if (!picked) return undefined;
    let alive = true;
    setText(null);
    setError(null);
    api.readFileVersion(path, picked.id).then((d) => alive && setText(d.content)).catch((e) => alive && setError(e.message));
    return () => { alive = false; };
  }, [path, picked]);

  const others = (versions || []).filter((v) => !v.current);
  return (
    <FocusTrap labelledBy="havn-versions-title" style={dcStyles.overlay} onClick={onClose}>
      <div style={{ ...dcStyles.dialog, width: 1100, maxWidth: "94vw" }} onClick={(e) => e.stopPropagation()}>
        <div id="havn-versions-title" style={dcStyles.title}>Versions of {path}</div>
        {error && <div role="alert" style={{ ...dcStyles.body, color: "var(--havn-red)" }}>{error}</div>}
        {!versions && !error && <div style={dcStyles.body}><Waiting label="Loading versions" /></div>}
        {versions && !others.length && (
          <div style={dcStyles.body}>There is no earlier version yet. Each time the file is saved here, the one before is kept.</div>
        )}
        {others.length > 0 && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 14, minHeight: 0 }}>
            <div role="listbox" aria-label="Versions" style={{ flex: "0 1 250px", minWidth: 200, maxHeight: "50vh", overflowY: "auto" }}>
              {versions.map((v) => {
                const open = v.current || v.withheld || v.how === "deleted" ? undefined : () => setPicked(v);
                return (
                  <button key={v.id} type="button" role="option" aria-selected={picked?.id === v.id} disabled={!open} onClick={open}
                          title={v.withheld ? "It held a password or a token, so the text was not kept" : saidOf(v)}
                          style={{ ...st.version, ...(picked?.id === v.id ? st.picked : null), cursor: open ? "pointer" : "default" }}>
                    <span style={{ color: open ? "var(--havn-text)" : "var(--havn-text-dim)" }}>{formatAbsolute(v.at)}{v.current ? ", now" : ""}</span>
                    <span style={st.what}>{v.by ? `${v.by}. ` : ""}{v.withheld ? "Held a password, not kept" : saidOf(v)}</span>
                  </button>
                );
              })}
            </div>
            <div style={{ flex: "1 1 480px", minWidth: 0 }}>
              {picked && text !== null && (text === mine
                ? <div style={dcStyles.body}>The same text as in the editor.</div>
                : <Suspense fallback={null}><FileCompare key={picked.id} disk={text} mine={mine} language={language} names={[formatAbsolute(picked.at), "In the editor now"]} /></Suspense>)}
            </div>
          </div>
        )}
        <div style={{ ...dcStyles.footer, marginTop: 14 }}>
          <button onClick={onClose} style={dcStyles.btnCancel}>Close</button>
          {canWrite && others.length > 0 && (
            <button disabled={text === null || text === mine} onClick={() => { onPutBack(text, formatAbsolute(picked.at)); onClose(); }} style={dcStyles.btnSecondary}>Put this back</button>
          )}
        </div>
      </div>
    </FocusTrap>
  );
}

const st = {
  version: { display: "flex", flexDirection: "column", gap: 2, width: "100%", padding: "6px 8px", background: "none", border: "none", borderBottom: "1px solid var(--havn-border)", textAlign: "left", fontSize: 12 },
  picked: { background: "color-mix(in srgb, var(--havn-accent) 12%, transparent)" },
  what: { fontSize: 11, color: "var(--havn-text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: "100%" },
};
