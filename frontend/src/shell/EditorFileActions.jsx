import React from "react";
import { useCan } from "../AuthContext";
import { styles } from "./styles";

/** The open file's name, diagnostics, save and run, at the end of the tab bar. */
export function EditorFileActions({
  running, bindStatus, activeFile, dirty, setGoToLine, runOnSave, setRunOnSave, saveFile,
  runCurrentFile, isTransformFile, runnable, bindStatusText, previewExport, previewRunning, onVersions,
}) {
  const can = useCan();
  const runs = can("execute") && (runnable || isTransformFile);
  return (
    <div className="havn-file-actions" style={styles.fileActions} data-havn-hint="editor-toolbar">
      <span style={styles.fileName}>
        {activeFile}
        {dirty && <span style={styles.modifiedDot}> *</span>}
      </span>
      {bindStatusText && (bindStatus?.first ? (
        <button
          type="button"
          onClick={() => setGoToLine({ line: bindStatus.first.line, col: bindStatus.first.col })}
          style={{
            ...styles.bindStatus,
            ...styles.bindStatusButton,
            color: bindStatus.errorCount > 0 ? "var(--havn-red)" : "var(--havn-yellow)",
          }}
          title={`${bindStatus.messages.join("\n")}\n\nClick to jump to the first one.`}
          aria-label={`${bindStatusText}: jump to the first diagnostic`}
        >
          {bindStatusText}
        </button>
      ) : (
        <span
          style={{
            ...styles.bindStatus,
            color: bindStatus?.errorCount > 0 ? "var(--havn-red)" : "var(--havn-text-dim)",
          }}
          title="Live SQL diagnostics for this model"
        >
          {bindStatusText}
        </span>
      ))}
      {!can("write") && <span style={styles.fileNote}>Read only</span>}
      <button onClick={onVersions} style={styles.btn} title="Earlier versions of this file, to compare and put back">Versions</button>
      {!isTransformFile && can("write") && (
        <button onClick={() => saveFile()} disabled={!dirty} style={styles.btn}>
          Save
        </button>
      )}
      {runs && can("write") && <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 12, opacity: 0.8, cursor: "pointer" }} title="Re-run this model/script automatically after save">
        <input
          type="checkbox"
          checked={runOnSave}
          onChange={(e) => setRunOnSave(e.target.checked)}
        />
        Run on save
      </label>}
      {previewExport && can("execute") && (
        <button
          onClick={previewExport} disabled={previewRunning} style={styles.btn}
          title="Show the files this export would write, without writing them, sending anything or changing the warehouse"
        >
          {previewRunning ? "Previewing\u2026" : "Preview"}
        </button>
      )}
      {!isTransformFile && runs && (
        <button onClick={runCurrentFile} disabled={running} style={styles.btnPrimary} title={running ? "A run is already in progress" : "Run this file"}>
          Run
        </button>
      )}
    </div>
  );
}
