import { useEffect, useState, useRef } from "react";
import { api } from "../api";
import { useFilesChanged } from "../filesChanged";
import { isPythonModelPath } from "../modelFiles";

/** Opening a file from anywhere in the app, and reloading the open one. */
export function useOpenFile({
  files, loadFiles, addOutput, showConfirm, setActiveTab, activeFile, setActiveFile, activeFileRef,
  setFileContent, setFileLang, setDirty, dirtyRef, fileHashRef, setPreview, setPreviewError,
  fileContentRef, activeTab, askConflict, tabs, setFileProblem,
}) {
  // Bumped by every openFile call; a slower readFile for an earlier click
  // checks it and drops its result instead of replacing the newer file.
  const openFileSeqRef = useRef(0);
  // /api/models result, cached for model-path resolution (see resolveModelPath)
  const modelsCacheRef = useRef(null);
  const [goToLine, setGoToLine] = useState(null);
  const [notebookPath, setNotebookPath] = useState(null);
  const [modelNotebookName, setModelNotebookName] = useState(null);

  async function openFile(path, opts = {}) {
    const seq = ++openFileSeqRef.current;
    path = path.replace(/\\/g, "/");
    if (path.endsWith(".dpnb")) {
      if (activeFile !== path) {
        if (!opts.closing) tabs.keepActive();
        setDirty(false);
      }
      setNotebookPath(path);
      setActiveFile(path);
      fileHashRef.current = null; // the notebook panel saves notebooks itself
      setActiveTab("Editor");
      return true;
    }
    if ((path.endsWith(".sql") || isPythonModelPath(path)) && path.startsWith("transform/") && opts.notebookView) {
      const parts = path.replace("transform/", "").replace(/\.(sql|py)$/, "").split("/");
      if (parts.length >= 2) {
        setModelNotebookName(`${parts[0]}.${parts[1]}`);
        return true;
      }
    }
    // If the user is "opening" the file that's already in the editor (e.g.
    // clicking back to it after viewing a table), just switch to the Editor
    // tab. Don't prompt about unsaved changes and don't reload from disk —
    // we'd lose the in-memory dirty buffer.
    if (activeFile === path) {
      setActiveTab("Editor");
      return true;
    }
    if (showKept(path, opts)) return true;
    try {
      const data = await api.readFile(path);
      if (seq !== openFileSeqRef.current) return;
      const content = data.content || "";

      // Binary file check: look for null bytes in first 1000 chars
      const sample = content.substring(0, 1000);
      if (sample.indexOf("\0") !== -1) {
        addOutput("warn", "This appears to be a binary file and cannot be opened in the editor.");
        return;
      }

      const sizeMB = (content.length / 1_000_000).toFixed(1);

      // Hard limit: refuse files > 10MB
      if (content.length > 10_000_000) {
        addOutput("error", `This file is too large to edit (${sizeMB}MB). Use an external editor or the query panel to inspect the data.`);
        return;
      }

      // Soft limit: warn for files > 1MB
      if (content.length > 1_000_000) {
        const ok = await showConfirm(
          "Large file",
          `This file is large (${sizeMB}MB). Large files may slow down the editor. Open anyway?`,
          "Open anyway",
          false
        );
        if (!ok || seq !== openFileSeqRef.current) return;
      }

      show(path, { ...data, content }, opts);
      return true;
    } catch (e) {
      if (seq !== openFileSeqRef.current) return;
      addOutput("error", `Failed to open: ${e.message}`);
      setFileProblem?.({ what: `${path} was not opened`, why: e.message });
      if (e.status === 404) tabs.forget(path);
    }
  }

  // Put a file in the editor. The one that leaves it keeps its unsaved text, unless it is being closed.
  function show(path, { content, file_hash, language }, { closing = false, unsaved = false } = {}) {
    if (!closing) tabs.keepActive();
    setActiveFile(path);
    setFileContent(content);
    setFileProblem?.(null);
    fileHashRef.current = file_hash || null;
    setFileLang(language);
    setDirty(unsaved);
    setPreview(null);
    setPreviewError(null);
    setActiveTab("Editor");
  }

  // Unsaved text that was left in a tab is shown as it was. It says so if the file has changed since.
  function showKept(path, opts) {
    const kept = tabs.take(path);
    if (!kept) return false;
    show(path, { content: kept.content, file_hash: kept.hash, language: kept.lang }, { ...opts, unsaved: true });
    setTimeout(() => syncRef.current(), 0);
    return true;
  }

  async function closeFile(path) {
    if (tabs.isDirty(path)) {
      const ok = await showConfirm("Unsaved changes", `Close ${path} without saving it?`, "Close without saving", true);
      if (!ok) return;
    }
    if (path === activeFileRef.current) {
      const at = tabs.paths.indexOf(path);
      const next = tabs.paths[at + 1] || tabs.paths[at - 1];
      if (!next || !(await openFile(next, { closing: true }))) {
        setActiveFile(null);
        setFileContent("");
        setDirty(false);
        fileHashRef.current = null;
      }
    }
    tabs.forget(path);
  }

  function closeOthers() {
    for (const path of tabs.paths) if (path !== activeFileRef.current && !tabs.isDirty(path)) tabs.forget(path);
  }

  // Resolve "schema.name" to the file that declares the model. The folder is
  // only the *default* schema: `@config schema=` can point a model at another
  // one, so transform/{schema}/{name}.sql is a guess. /api/models knows the
  // real path; the convention stays as the fallback for models it doesn't list
  // (unsaved file, API error, stale cache).
  async function resolveModelPath(fullName) {
    const [schema, name] = fullName.split(".");
    const byConvention = `transform/${schema}/${name}.sql`;
    if (!schema || !name) return byConvention;
    try {
      let match = (modelsCacheRef.current || []).find((m) => m.full_name === fullName);
      if (!match) {
        modelsCacheRef.current = await api.listModels();
        match = (modelsCacheRef.current || []).find((m) => m.full_name === fullName);
      }
      return match && match.path ? match.path : byConvention;
    } catch {
      return byConvention;
    }
  }

  async function resolveFilePath(ref) {
    const normalized = ref.replace(/\\/g, "/");
    const hasExtension = /\.(sql|py|yml|yaml|json|csv|md|txt|dpnb)$/i.test(normalized);

    if (!hasExtension && !normalized.includes("/") && /^\w+\.\w+$/.test(normalized)) {
      return resolveModelPath(normalized);
    }

    if (!normalized.includes("/")) {
      const allPaths = [];
      const collect = (nodes) => {
        for (const n of nodes) {
          if (n.type === "file") allPaths.push(n.path);
          if (n.children) collect(n.children);
        }
      };
      collect(files);
      const match = allPaths.find((f) => f.endsWith("/" + normalized) || f === normalized);
      if (match) return match;
    }

    return normalized;
  }

  async function openFileAtLine(ref, line, col) {
    const seq = ++openFileSeqRef.current;
    const path = await resolveFilePath(ref);
    if (seq !== openFileSeqRef.current) return;
    if (activeFile === path) {
      setGoToLine({ line, col: col || 1 });
      setActiveTab("Editor");
      return;
    }
    if (showKept(path)) {
      setTimeout(() => setGoToLine({ line, col: col || 1 }), 50);
      return;
    }
    try {
      const data = await api.readFile(path);
      if (seq !== openFileSeqRef.current) return;
      show(path, data);
      setTimeout(() => setGoToLine({ line, col: col || 1 }), 50);
    } catch (e) {
      if (seq !== openFileSeqRef.current) return;
      addOutput("error", `Failed to open: ${e.message}`);
      setFileProblem?.({ what: `${path} was not opened`, why: e.message });
    }
  }

  // A column rename rewrites files the editor never opened, so the tree and
  // the cached model list both went stale when it returned.
  useFilesChanged(() => {
    modelsCacheRef.current = null;
    loadFiles();
    syncWithDisk();
  });

  // Take over what is on disk when the open file changed there (Git, another
  // tab, a terminal). The editor kept showing the old text, and the next save
  // put it back. Unsaved edits stay, and saving them shows the difference.
  const warnedRef = useRef(null);
  async function syncWithDisk() {
    const file = activeFileRef.current;
    if (!file || !fileHashRef.current) return;
    try {
      const data = await api.readFile(file);
      if (activeFileRef.current !== file || (data.file_hash || null) === fileHashRef.current) return;
      if (!dirtyRef.current) {
        setFileContent(data.content);
        fileHashRef.current = data.file_hash || null;
        addOutput("info", `${file} changed on disk, and is read again.`);
      } else if (warnedRef.current !== data.file_hash) {
        warnedRef.current = data.file_hash;
        addOutput("warn", `${file} changed on disk. Your unsaved changes are kept; saving shows you both.`);
      }
    } catch { /* the file may be gone; a save writes it again */ }
  }
  const syncRef = useRef(syncWithDisk);
  syncRef.current = syncWithDisk;
  useEffect(() => { if (activeTab === "Editor") syncRef.current(); }, [activeTab]);
  useEffect(() => {
    const onFocus = () => syncRef.current();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, []);

  // Reload the currently open file from disk (used when agent edits it)
  async function reloadActiveFile() {
    const file = activeFileRef.current;
    if (!file) return;
    try {
      const data = await api.readFile(file);
      if (dirtyRef.current) {
        if ((data.file_hash || null) === fileHashRef.current) return;
        const choice = await askConflict({ path: file, disk: data.content, mine: fileContentRef.current, language: data.language, by: "The agent" });
        if (choice !== "load" || activeFileRef.current !== file) return;
      }
      setFileContent(data.content);
      fileHashRef.current = data.file_hash || null;
      setDirty(false);
    } catch {
      // file may have been deleted — ignore
    }
  }

  return {
    goToLine, setGoToLine, notebookPath, modelNotebookName, setModelNotebookName,
    openFile, closeFile, closeOthers, resolveModelPath, openFileAtLine, reloadActiveFile,
  };
}
