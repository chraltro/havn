import { useEffect, useRef, useState } from "react";

const OPEN_FILES_KEY = "havn_open_files";

function lastOpen() {
  try {
    const paths = JSON.parse(sessionStorage.getItem(OPEN_FILES_KEY) || "[]");
    return Array.isArray(paths) ? paths.filter((p) => typeof p === "string") : [];
  } catch { return []; }
}

/**
 * The files open in the editor. The one on screen is in useEditorBuffer; the
 * others are kept here while they have unsaved text, and are read from disk
 * again when they are opened if they have none.
 */
export function useFileTabs({ activeFile, activeFileRef, dirty, dirtyRef, fileHashRef, fileContentRef, fileLang }) {
  const [paths, setPaths] = useState(lastOpen);
  const keptRef = useRef(new Map());
  const [, redraw] = useState(0);

  useEffect(() => {
    if (activeFile) setPaths((open) => (open.includes(activeFile) ? open : [...open, activeFile]));
  }, [activeFile]);
  useEffect(() => {
    try { sessionStorage.setItem(OPEN_FILES_KEY, JSON.stringify(paths)); } catch { /* full or closed: they are not remembered */ }
  }, [paths]);

  // Before another file takes the editor.
  function keepActive() {
    const path = activeFileRef.current;
    if (!path || path.endsWith(".dpnb")) return;
    if (dirtyRef.current) keptRef.current.set(path, { content: fileContentRef.current, hash: fileHashRef.current, lang: fileLang });
    else keptRef.current.delete(path);
  }

  function take(path) {
    const found = keptRef.current.get(path);
    keptRef.current.delete(path);
    return found;
  }

  function forget(path) {
    keptRef.current.delete(path);
    setPaths((open) => open.filter((p) => p !== path));
  }

  function renamed(from, to) {
    const text = take(from);
    if (text) keptRef.current.set(to, text);
    setPaths((open) => open.filter((p) => p !== to).map((p) => (p === from ? to : p)));
  }

  // A save or a format that ended after its file had left the screen.
  function wroteElsewhere(path, sent, hash) {
    const found = keptRef.current.get(path);
    if (!found) return;
    if (found.content === sent) keptRef.current.delete(path);
    else if (hash) found.hash = hash;
    redraw((n) => n + 1);
  }

  const isDirty = (path) => (path === activeFile ? dirty : keptRef.current.has(path));
  const hasUnsaved = () => keptRef.current.size > 0;

  return { paths, keepActive, take, forget, renamed, wroteElsewhere, isDirty, hasUnsaved };
}
