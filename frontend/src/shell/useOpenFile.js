import { useState, useRef } from "react";
import { api } from "../api";
import { useFilesChanged } from "../filesChanged";
import { isPythonModelPath } from "../modelFiles";

/** Opening a file from anywhere in the app, and reloading the open one. */
export function useOpenFile({
  files, loadFiles, addOutput, showConfirm, setActiveTab, activeFile, setActiveFile, activeFileRef,
  setFileContent, setFileLang, dirty, setDirty, dirtyRef, fileHashRef, setPreview, setPreviewError,
}) {
  // Bumped by every openFile call; a slower readFile for an earlier click
  // checks it and drops its result instead of replacing the newer file.
  const openFileSeqRef = useRef(0);
  // /api/models result, cached for model-path resolution (see resolveModelPath)
  const modelsCacheRef = useRef(null);
  const [goToLine, setGoToLine] = useState(null);
  const [notebookPath, setNotebookPath] = useState(null);
  const [modelNotebookName, setModelNotebookName] = useState(null);
  // Agent file conflict dialog state
  const [agentConflict, setAgentConflict] = useState(null);
  const agentConflictResolveRef = useRef(null);

  async function openFile(path, opts = {}) {
    const seq = ++openFileSeqRef.current;
    path = path.replace(/\\/g, "/");
    if (path.endsWith(".dpnb")) {
      // Opening a notebook over unsaved edits stranded them: the buffer kept
      // the text, but coming back to that file meant discarding it.
      if (dirty && activeFile && activeFile !== path) {
        const ok = await showConfirm("Unsaved changes", `Discard unsaved changes to ${activeFile} and open ${path}?`, "Discard", true);
        if (!ok || seq !== openFileSeqRef.current) return;
        setDirty(false);
      }
      setNotebookPath(path);
      setActiveFile(path);
      fileHashRef.current = null; // the notebook panel saves notebooks itself
      setActiveTab("Editor");
      return;
    }
    if ((path.endsWith(".sql") || isPythonModelPath(path)) && path.startsWith("transform/") && opts.notebookView) {
      const parts = path.replace("transform/", "").replace(/\.(sql|py)$/, "").split("/");
      if (parts.length >= 2) {
        setModelNotebookName(`${parts[0]}.${parts[1]}`);
        return;
      }
    }
    // If the user is "opening" the file that's already in the editor (e.g.
    // clicking back to it after viewing a table), just switch to the Editor
    // tab. Don't prompt about unsaved changes and don't reload from disk —
    // we'd lose the in-memory dirty buffer.
    if (activeFile === path) {
      setActiveTab("Editor");
      return;
    }
    if (dirty && activeFile) {
      const ok = await showConfirm("Unsaved changes", "Discard unsaved changes and open another file?", "Discard", true);
      if (!ok || seq !== openFileSeqRef.current) return;
    }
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

      setActiveFile(path);
      setFileContent(content);
      fileHashRef.current = data.file_hash || null;
      setFileLang(data.language);
      setDirty(false);
      setPreview(null);
      setPreviewError(null);
      setActiveTab("Editor");
    } catch (e) {
      if (seq !== openFileSeqRef.current) return;
      addOutput("error", `Failed to open: ${e.message}`);
    }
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
    // The same guard as openFile: jumping to an error or a model in another
    // file replaced the buffer and dropped unsaved edits without asking.
    if (dirty && activeFile) {
      const ok = await showConfirm("Unsaved changes", `Discard unsaved changes to ${activeFile} and open ${path}?`, "Discard", true);
      if (!ok || seq !== openFileSeqRef.current) return;
    }
    try {
      const data = await api.readFile(path);
      if (seq !== openFileSeqRef.current) return;
      setActiveFile(path);
      setFileContent(data.content);
      fileHashRef.current = data.file_hash || null;
      setFileLang(data.language);
      setDirty(false);
      setPreview(null);
      setPreviewError(null);
      setActiveTab("Editor");
      setTimeout(() => setGoToLine({ line, col: col || 1 }), 50);
    } catch (e) {
      if (seq !== openFileSeqRef.current) return;
      addOutput("error", `Failed to open: ${e.message}`);
    }
  }

  // A column rename rewrites files the editor never opened, so the tree and
  // the cached model list both went stale when it returned.
  useFilesChanged(() => {
    modelsCacheRef.current = null;
    loadFiles();
  });

  // Reload the currently open file from disk (used when agent edits it)
  async function reloadActiveFile() {
    const file = activeFileRef.current;
    if (!file) return;
    if (dirtyRef.current) {
      // User has unsaved changes — show custom dialog
      const choice = await new Promise((resolve) => {
        agentConflictResolveRef.current = resolve;
        setAgentConflict({ path: file });
      });
      if (choice !== "load") return;
    }
    try {
      const data = await api.readFile(file);
      setFileContent(data.content);
      fileHashRef.current = data.file_hash || null;
      setDirty(false);
    } catch {
      // file may have been deleted — ignore
    }
  }

  function resolveAgentConflict(choice) {
    setAgentConflict(null);
    if (agentConflictResolveRef.current) {
      agentConflictResolveRef.current(choice);
      agentConflictResolveRef.current = null;
    }
  }

  return {
    goToLine, setGoToLine, notebookPath, modelNotebookName, setModelNotebookName, agentConflict,
    openFile, resolveModelPath, openFileAtLine, reloadActiveFile, resolveAgentConflict,
  };
}
