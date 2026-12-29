import React, { lazy, Suspense, useEffect, useState } from "react";
import FocusTrap from "../FocusTrap";
import Waiting from "../Waiting";
import { api } from "../api";
import { dcStyles } from "./styles";

const FileCompare = lazy(() => import("./FileCompare"));

/** What a lint fix would change in each file. Nothing is written before `onFix`. */
export function LintFixDialog({ onFix, onClose }) {
  const [files, setFiles] = useState(null);
  const [error, setError] = useState(null);
  const [shown, setShown] = useState(0);
  useEffect(() => {
    let here = true;
    api.getLintFixes().then((r) => here && setFiles(r.files), (e) => here && setError(e.message));
    return () => { here = false; };
  }, []);
  const file = files?.[shown];
  const count = files?.length ?? 0;
  return (
    <FocusTrap labelledBy="havn-lint-fix-title" style={dcStyles.overlay} onClick={onClose}>
      <div style={{ ...dcStyles.dialog, width: file ? 960 : 420, maxWidth: "94vw" }} onClick={(e) => e.stopPropagation()}>
        <div id="havn-lint-fix-title" style={dcStyles.title}>Fix lint issues</div>
        {error && <div role="alert" style={{ ...dcStyles.body, color: "var(--havn-red)" }}>{error}</div>}
        {!files && !error && <div style={dcStyles.body}><Waiting label="Checking the files" /></div>}
        {files && !file && <div style={dcStyles.body}>There is nothing a fix can change.</div>}
        {file && (
          <>
            <div style={dcStyles.body}>
              {count === 1 ? "This file changes" : `These ${count} files change`} if you go on. Nothing is changed yet.
            </div>
            <select aria-label="File" value={shown} onChange={(e) => setShown(Number(e.target.value))} style={{ ...dcStyles.btnSecondary, marginBottom: 10, maxWidth: "100%" }}>
              {files.map((f, i) => <option key={f.path} value={i}>{f.path}</option>)}
            </select>
            <Suspense fallback={null}>
              <FileCompare key={file.path} disk={file.before} mine={file.after} language="sql" names={["Now", "After the fix"]} height="40vh" />
            </Suspense>
          </>
        )}
        <div style={{ ...dcStyles.footer, marginTop: 14 }}>
          <button onClick={onClose} style={dcStyles.btnCancel}>{file ? "Cancel" : "Close"}</button>
          {file && <button onClick={onFix} style={dcStyles.btnSecondary}>{count === 1 ? "Change the file" : `Change ${count} files`}</button>}
        </div>
      </div>
    </FocusTrap>
  );
}
