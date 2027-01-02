import { useCan } from "../AuthContext";
import { Menu } from "./Menu";
import { styles } from "./styles";

/** The open file's name, diagnostics, save and run, at the end of the tab bar. */
export function EditorFileActions({
  running, bindStatus, activeFile, dirty, setGoToLine, runOnSave, setRunOnSave, saveFile,
  runCurrentFile, isTransformFile, runnable, bindStatusText, previewExport, previewRunning, onVersions, named = false,
}) {
  const can = useCan();
  const runs = can("execute") && (runnable || isTransformFile);
  return (
    <div className="havn-file-actions" style={styles.fileActions} data-havn-hint="editor-toolbar">
      {!named && (
        <span style={styles.fileName}>
          {activeFile}
          {dirty && <span style={styles.modifiedDot}> *</span>}
        </span>
      )}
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
      {!isTransformFile && can("write") && (
        <button onClick={() => saveFile()} disabled={!dirty} style={styles.btn}>
          Save
        </button>
      )}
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
      <Menu
        label="More" align="right" className="havn-pop-plain"
        items={[
          runs && can("write") && { label: "Run on save", about: "Run this file every time it is saved", on: runOnSave, onPick: () => setRunOnSave(!runOnSave) },
          { label: "Versions", about: "Earlier versions of this file, to compare and put back", onPick: onVersions },
        ]}
      />
    </div>
  );
}
