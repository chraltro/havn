import { useState, useEffect, useRef } from "react";
import { api } from "../api";
import { hasUnsavedNotebooks } from "../notebookDrafts";
import { useFileTabs } from "./useFileTabs";

/** The file open in the editor and its unsaved text. */
export function useEditorBuffer() {
  // Editor state
  const [activeFile, setActiveFile] = useState(null);
  const activeFileRef = useRef(null);
  const [fileContent, setFileContent] = useState("");
  const [fileLang, setFileLang] = useState("sql");
  const [dirty, setDirty] = useState(false);
  const dirtyRef = useRef(false);
  // Hash of the open file as last read or saved. Every save sends it, so the
  // server refuses to overwrite a file that changed on disk in between
  // (another tab, an agent, git, a rename) instead of silently clobbering it.
  const fileHashRef = useRef(null);
  const fileContentRef = useRef("");

  // Keep refs in sync for use in callbacks with stale closures
  activeFileRef.current = activeFile;
  dirtyRef.current = dirty;
  fileContentRef.current = fileContent;

  const tabs = useFileTabs({ activeFile, activeFileRef, dirty, dirtyRef, fileHashRef, fileContentRef, fileLang });
  const hasUnsavedRef = useRef(tabs.hasUnsaved);
  hasUnsavedRef.current = tabs.hasUnsaved;

  // Reloading or closing the tab threw away unsaved editor and notebook
  // changes without a word. The browser asks first now.
  useEffect(() => {
    function onBeforeUnload(e) {
      if (!dirtyRef.current && !hasUnsavedRef.current() && !hasUnsavedNotebooks()) return;
      e.preventDefault();
      e.returnValue = "";
    }
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, []);

  // Something other than a save from this editor wrote the open file (a
  // format, a lint fix, a rename): adopt the new hash, or the next save
  // would be refused as a conflict with our own write.
  async function refreshFileHash(path) {
    try {
      const d = await api.readFile(path);
      if (activeFileRef.current === path) fileHashRef.current = d.file_hash || null;
    } catch { /* the file may be gone; the save will say so */ }
  }

  return {
    activeFile, setActiveFile, activeFileRef, fileContent, setFileContent, fileLang, setFileLang,
    dirty, setDirty, dirtyRef, fileHashRef, fileContentRef, refreshFileHash, tabs,
  };
}
