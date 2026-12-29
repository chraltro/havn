import React, { lazy, Suspense } from "react";
import FocusTrap from "../FocusTrap";
import { dcStyles } from "./styles";

const FileCompare = lazy(() => import("./FileCompare"));

/**
 * The file on disk is not the one the editor started from. Shows both, so
 * nobody writes an old version over a new one without having seen the difference.
 *
 * `conflict`: { path, disk, mine, language, by?, saving? }. `onChoose` gets "keep", "load" or "overwrite".
 */
export function FileConflictDialog({ conflict, onChoose }) {
  const { path, disk, mine, language, by, saving } = conflict;
  return (
    <FocusTrap labelledBy="havn-conflict-dialog-title" style={dcStyles.overlay} onClick={() => onChoose("keep")}>
      <div style={{ ...dcStyles.dialog, width: 960, maxWidth: "94vw" }} onClick={(e) => e.stopPropagation()}>
        <div id="havn-conflict-dialog-title" style={dcStyles.title}>{by ? `${by} edited ${path}` : `${path} changed on disk`}</div>
        <div style={dcStyles.body}>
          {saving
            ? "It was changed outside this editor after you opened it: another tab, an agent, Git or a havn command. Nothing is saved yet."
            : "You have changes to this file that are not saved."}
        </div>
        <Suspense fallback={null}><FileCompare disk={disk} mine={mine} language={language} /></Suspense>
        <div style={{ ...dcStyles.footer, marginTop: 14, flexWrap: "wrap" }}>
          <button onClick={() => onChoose("keep")} style={dcStyles.btnCancel}>{saving ? "Cancel" : "Keep my changes"}</button>
          <button onClick={() => onChoose("load")} style={dcStyles.btnSecondary}>Use the file on disk</button>
          {saving && <button onClick={() => onChoose("overwrite")} style={dcStyles.btnDanger}>Overwrite with mine</button>}
        </div>
      </div>
    </FocusTrap>
  );
}
