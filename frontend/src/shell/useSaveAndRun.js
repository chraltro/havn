import { many } from "../plural";
import { useState, useEffect } from "react";
import { api } from "../api";
import { isModelFile, modelNameFromPath } from "../modelFiles";

/** Saving, formatting and running the open file. */
export function useSaveAndRun({
  running, addOutput, runTransformAll, runLint, runCurrentScript, runSingleModel, runSelection,
  runContracts, askConflict, setHintTrigger, activeFile, activeFileRef, fileContent, setFileContent,
  dirty, setDirty, dirtyRef, fileHashRef, fileContentRef, refreshFileHash, tabs, setFileProblem,
}) {
  // "Run on save" toggle, persisted in localStorage so it survives reloads.
  // When on, saving a transform .sql file triggers `havn transform --target <model>`;
  // saving a script under ingest/ or export/ triggers `havn run <path>`.
  const [runOnSave, setRunOnSave] = useState(() => {
    try { return localStorage.getItem("havn.runOnSave") === "1"; } catch { return false; }
  });
  useEffect(() => {
    try { localStorage.setItem("havn.runOnSave", runOnSave ? "1" : "0"); } catch {}
  }, [runOnSave]);

  // Returns whether the save succeeded, so callers that build right after a
  // save can stop instead of building the stale file on disk. Those callers
  // pass runAfter: false -- they are about to build anyway, and a second,
  // run-on-save build started here raced theirs ("already running") and
  // flipped the UI to idle mid-run.
  async function saveFile({ runAfter = true } = {}) {
    if (!activeFile) return false;
    const path = activeFile;
    // The ref, not the state: Ctrl+S within the same few milliseconds as the
    // last keystroke runs before the state has rendered, and wrote a file
    // without the last characters.
    const content = fileContentRef.current;
    try {
      let res;
      for (let expectedHash = fileHashRef.current; !res;) {
        try {
          res = await api.saveFile(path, content, { expectedHash });
        } catch (e) {
          if (!e.conflict) throw e;
          const disk = await api.readFile(path);
          const choice = await askConflict({ path, disk: disk.content, mine: content, language: disk.language, saving: true });
          if (choice === "overwrite") {
            // The version just shown, and no other, is the one to write over.
            expectedHash = disk.file_hash;
            continue;
          }
          if (choice === "load" && activeFileRef.current === path) {
            fileContentRef.current = disk.content;
            setFileContent(disk.content);
            fileHashRef.current = disk.file_hash || null;
            setDirty(false);
            addOutput("info", `${path} is read from disk again. Nothing was saved.`);
          } else {
            addOutput("warn", `Not saved: ${path} changed on disk. Your edits are still in the editor.`);
          }
          return false;
        }
      }
      if (activeFileRef.current === path) {
        fileHashRef.current = res?.file_hash || null;
        // Typing during the save made the buffer newer than what was written.
        if (fileContentRef.current === content) setDirty(false);
      } else {
        tabs.wroteElsewhere(path, content, res?.file_hash);
      }
      addOutput("info", `Saved ${path}`);
      for (const note of res?.notes || []) addOutput("warn", note);
      setFileProblem?.(null);
      // Saving is the cue for a lint pass: SQLFluff is too slow to run per
      // keystroke, so the editor listens for this rather than polling.
      window.dispatchEvent(new CustomEvent("havn-file-saved", { detail: { path } }));
      setHintTrigger("firstFileEdited", true);
      // Run on save: rebuild this single model / re-run this single
      // script after a successful save, if the toggle is on.
      if (runAfter && runOnSave && !running) {
        if (isModelFile(path, content)) {
          const modelName = modelNameFromPath(path);
          runSingleModel(modelName).catch(e => addOutput("error", `Run on save failed: ${e.message}`));
        } else if ((path.startsWith("ingest/") || path.startsWith("export/")) && path.endsWith(".py")) {
          runCurrentScript(path).catch(e => addOutput("error", `Run on save failed: ${e.message}`));
        }
      }
      return true;
    } catch (e) {
      addOutput("error", `Failed to save: ${e.message}`);
      setFileProblem?.({ what: `${path} was not saved. Your text is still here`, why: e.message });
      return false;
    }
  }

  async function runCurrentFile() {
    if (!activeFile) return;
    if (dirty && !(await saveFile({ runAfter: false }))) return;
    if (activeFile.endsWith(".sql")) {
      await runTransformAll(false);
    } else if (isModelFile(activeFile, fileContent)) {
      await runSingleModel(modelNameFromPath(activeFile));
    } else if (activeFile.endsWith(".py") && activeFile.startsWith("transform/")) {
      // A helper module: it only runs inside the models that import it.
      addOutput("warn", `${activeFile} is a helper module, not a model; build the models that import it.`);
    } else if (activeFile.endsWith(".py")) {
      await runCurrentScript(activeFile);
    } else if (activeFile.endsWith(".yml") && activeFile.startsWith("contracts/")) {
      await runContracts();
    }
  }

  async function handleRunSingleModel() {
    if (!activeFile || !isModelFile(activeFile, fileContent)) return;
    if (dirty && !(await saveFile({ runAfter: false }))) return;
    const modelName = modelNameFromPath(activeFile);
    await runSingleModel(modelName);
  }

  async function formatCurrentFile() {
    if (!activeFile || !activeFile.endsWith(".sql")) return;
    addOutput("info", `Formatting ${activeFile}...`);
    const path = activeFile;
    const sent = fileContent;
    try {
      const data = await api.lintFile(path, true, sent);
      for (const v of data.violations || []) {
        addOutput("warn", `${activeFile}:${v.line}:${v.col} [${v.code}] ${v.description} (unfixable)`);
      }
      const fixed = data.fixed ?? 0;
      if (fixed > 0) addOutput("info", `${many(fixed, "issue")} fixed.`);
      else if (data.count === 0) addOutput("info", "No violations found.");
      if (data.content != null && data.content !== sent) {
        // The fix was written to disk, unsaved edits included, so the file
        // and the buffer match again: nothing is left to save.
        if (activeFileRef.current !== path) {
          tabs.wroteElsewhere(path, sent);
        } else if (fileContentRef.current === sent) {
          setFileContent(data.content);
          setDirty(false);
        }
        refreshFileHash(path);
      }
    } catch (e) {
      addOutput("error", e.message);
    }
  }

  async function handleBuildSelection(selector) {
    if (dirty && !(await saveFile({ runAfter: false }))) return;
    await runSelection(selector);
  }

  async function handleRunLintWithReload(fix = false) {
    await runLint(fix);
    if (!fix || !activeFile) return;
    const path = activeFile;
    try {
      const d = await api.readFile(path);
      if (activeFileRef.current !== path || d.file_hash === fileHashRef.current) return;
      if (dirtyRef.current) {
        // The fix rewrote the file on disk, not the unsaved edits in the
        // editor. Reloading here threw those edits away.
        addOutput("warn", `Lint fixed ${path} on disk. Your unsaved edits are kept (unfixed); saving will ask before overwriting the fixed file.`);
        return;
      }
      setFileContent(d.content);
      fileHashRef.current = d.file_hash || null;
    } catch { /* the file may be gone */ }
  }

  return {
    runOnSave, setRunOnSave, saveFile, runCurrentFile, handleRunSingleModel, formatCurrentFile,
    handleBuildSelection, handleRunLintWithReload,
  };
}
