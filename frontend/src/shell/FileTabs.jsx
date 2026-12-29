import React, { useEffect, useRef } from "react";
import { styles } from "./styles";

/** The file's name, with its folder when another open file has the same name. */
export function tabLabel(path, paths) {
  const name = path.split("/").pop();
  const same = paths.filter((p) => p.split("/").pop() === name).length > 1;
  return same ? path.split("/").slice(-2).join("/") : name;
}

/** The open files, when there is more than one. */
export function FileTabs({ paths, activeFile, isDirty, onOpen, onClose, onCloseOthers }) {
  const activeRef = useRef(null);
  useEffect(() => { activeRef.current?.scrollIntoView?.({ block: "nearest", inline: "nearest" }); }, [activeFile]);
  if (paths.length < 2) return null;
  return (
    <nav aria-label="Open files" style={styles.fileTabs}>
      {paths.map((path) => {
        const active = path === activeFile;
        const unsaved = isDirty(path);
        const label = tabLabel(path, paths);
        return (
          <span
            key={path} ref={active ? activeRef : null} title={path}
            style={active ? { ...styles.fileTab, ...styles.fileTabActive } : styles.fileTab}
            onAuxClick={(e) => { if (e.button === 1) { e.preventDefault(); onClose(path); } }}
          >
            <button type="button" aria-current={active ? "true" : undefined} onClick={() => onOpen(path)} style={styles.fileTabName}>
              {label}{unsaved && <span style={styles.modifiedDot} aria-label="unsaved changes"> *</span>}
            </button>
            <button type="button" aria-label={`Close ${label}`} onClick={() => onClose(path)} style={styles.fileTabClose}>{"\u00D7"}</button>
          </span>
        );
      })}
      {paths.length > 2 && (
        <button type="button" onClick={onCloseOthers} style={styles.fileTabOthers} title="Close the other files. Those with unsaved changes stay open.">Close others</button>
      )}
    </nav>
  );
}
