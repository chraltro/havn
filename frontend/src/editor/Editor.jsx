import React, { useEffect, useRef, useState } from "react";
import "./providers";
import MonacoEditor from "@monaco-editor/react";
import { useTypedText } from "./useTypedText";
import { useTheme } from "../ThemeProvider";
import { api } from "../api";
import { packageOfPath } from "../FileTree";
import { createRequestGuard, bindErrorsToMarkers, BIND_MARKER_OWNER, BIND_DEBOUNCE_MS, LINT_MARKER_OWNER, lintViolationsToMarkers, LINT_DEBOUNCE_MS } from "./diagnostics";
import { editorContext, isTransformSql, pruneOpenModels, MAX_OPEN_MODELS, modelUriFor } from "./editorContext";
import { getModelsCache, seedColumnsFromBind, getCtes } from "./caches";
import { defineHavnThemes } from "./monacoThemes";
import { renameTargetAt, qualifierBefore, extractTableRefs, cteLocalNames, pickActiveCte } from "./references";
import { styles } from "./styles";
import usePhone from "../usePhone";
import { ColumnReferencesPanel } from "./ColumnReferencesPanel";
import { BlockerDialog, TargetDialog } from "./RenameDialogs";

const JUMP_SETTLE_MS = 1500;
const shownJumps = new WeakSet();

// The files opened last, newest first, and who had them open. Their text models outlive the editor, so that undo
// still works after a visit to another page.
const opened = { user: undefined, recent: [] };

const sameText = (a, b) => a.replace(/\r/g, "") === b.replace(/\r/g, "");

export default function Editor({ content, language, onChange, activeFile, dirty, onReloadFile, onMount, goToLine, onFormat, onPreview, onOpenModel, onPreviewCte, onStatus, readOnly = false, user }) {
  const phone = usePhone();
  const { themeId } = useTheme();
  const monacoTheme = `havn-${themeId}`;
  const editorRef = useRef(null);
  const onFormatRef = useRef(onFormat);
  onFormatRef.current = onFormat;
  const onPreviewRef = useRef(onPreview);
  onPreviewRef.current = onPreview;

  const monacoRef = useRef(null);
  const [monacoReady, setMonacoReady] = useState(false);
  const bindGuardRef = useRef(createRequestGuard());
  const lintGuardRef = useRef(createRequestGuard());
  const onStatusRef = useRef(onStatus);
  onStatusRef.current = onStatus;
  const contentRef = useRef(content);
  contentRef.current = content;
  const [editorText, reportText] = useTypedText(content, activeFile, onChange);
  const activeFileRef = useRef(activeFile);
  activeFileRef.current = activeFile;

  const onPreviewCteRef = useRef(onPreviewCte);
  onPreviewCteRef.current = onPreviewCte;

  // Column references panel and the blocker confirmation it shares with the
  // rename provider.
  const [columnRefs, setColumnRefs] = useState(null);
  const [blockers, setBlockers] = useState(null);
  const blockerResolveRef = useRef(null);
  const [renameTarget, setRenameTarget] = useState(null);
  const targetResolveRef = useRef(null);

  function answerBlockers(proceed) {
    const resolve = blockerResolveRef.current;
    blockerResolveRef.current = null;
    setBlockers(null);
    if (resolve) resolve(proceed);
  }

  function answerTarget(proceed) {
    const resolve = targetResolveRef.current;
    targetResolveRef.current = null;
    setRenameTarget(null);
    if (resolve) resolve(proceed);
  }

  /**
   * Answer "no" for a dialog nobody can answer any more.
   *
   * A rename waits on these promises. If the file changes under the dialog,
   * or the editor unmounts while it is up, nothing will ever click a button
   * and the rename would wait forever, holding Monaco's rename session open.
   */
  function settlePendingDialogs() {
    if (blockerResolveRef.current) answerBlockers(false);
    if (targetResolveRef.current) answerTarget(false);
  }

  // Keep the module-level provider context pointed at the file on screen.
  editorContext.activeFile = activeFile || null;
  editorContext.dirty = !!dirty;
  editorContext.reloadFile = onReloadFile || null;
  editorContext.openModel = onOpenModel || null;
  editorContext.previewSql = onPreviewCte || null;
  editorContext.showReferences = setColumnRefs;
  editorContext.confirmBlockers = (blocked) =>
    new Promise((resolve) => {
      blockerResolveRef.current = resolve;
      setBlockers(blocked);
    });
  editorContext.confirmTarget = (target) =>
    new Promise((resolve) => {
      targetResolveRef.current = resolve;
      setRenameTarget(target);
    });

  // Warm the model list so go-to-definition resolves on the first try.
  useEffect(() => {
    if (isTransformSql(activeFile)) getModelsCache();
  }, [activeFile]);

  // The dialogs belong to the rename that opened them, and that rename is
  // about the file on screen.
  useEffect(() => settlePendingDialogs, [activeFile]);

  // --- Keep the number of live text models bounded ---
  // Every file opened gets its own model, which is kept with its undo when
  // another file or page is shown. The recent ones stay; the rest are disposed.
  useEffect(() => {
    if (!activeFile) return;
    const recent = [activeFile, ...opened.recent.filter((p) => p !== activeFile)];
    pruneOpenModels(monacoRef.current, recent);
    opened.recent = monacoRef.current ? recent.slice(0, MAX_OPEN_MODELS) : recent;
  }, [activeFile, monacoReady]);

  /** A kept model can be behind the file. What the file holds now goes in as an edit, so undo leads past it. */
  const catchingUpRef = useRef(false);
  function catchUp() {
    const editor = editorRef.current;
    const model = editor?.getModel?.();
    const text = contentRef.current || "";
    if (!model || sameText(model.getValue(), text)) return;
    catchingUpRef.current = true;
    if (readOnly) {
      model.setValue(text);
    } else {
      editor.pushUndoStop();
      editor.executeEdits("", [{ range: model.getFullModelRange(), text, forceMoveMarkers: true }]);
      editor.pushUndoStop();
    }
    catchingUpRef.current = false;
  }
  useEffect(catchUp, [activeFile]);

  function reportStatus(state) {
    if (onStatusRef.current) onStatusRef.current(state);
  }

  /** The Monaco model backing `path`, or null if it is not open. */
  function modelFor(path) {
    const monaco = monacoRef.current;
    if (!monaco || !path) return null;
    try {
      return monaco.editor.getModel(monaco.Uri.parse(modelUriFor(path)));
    } catch {
      return null;
    }
  }

  // --- Toolbar status belongs to the file on screen ---
  // A new file has no counts until its own bind lands, so the toolbar is
  // cleared on every switch. Leaving the previous file's number up made the
  // toolbar claim an error in a model that does not have one.
  useEffect(() => {
    reportStatus(null);
  }, [activeFile]);

  // --- Bind diagnostics: debounced, follows the keyboard ---
  useEffect(() => {
    if (!monacoReady || !isTransformSql(activeFile)) return undefined;
    const timer = setTimeout(async () => {
      const monaco = monacoRef.current;
      const guard = bindGuardRef.current;
      const reqId = guard.next();
      const path = activeFile;
      reportStatus({ running: true, errorCount: 0, warningCount: 0 });
      let result;
      try {
        result = await api.bindSql(path, contentRef.current);
      } catch {
        if (guard.isStale(reqId)) return;
        reportStatus(null);
        return;
      }
      if (guard.isStale(reqId)) return;
      const model = modelFor(path);
      if (!model) return;
      editorContext.bindResults.set(path, result);
      seedColumnsFromBind(result);
      const errors = result.errors || [];
      const markers = bindErrorsToMarkers(
        errors,
        { error: monaco.MarkerSeverity.Error, warning: monaco.MarkerSeverity.Warning },
        model.getLineMaxColumn(1),
      );
      monaco.editor.setModelMarkers(model, BIND_MARKER_OWNER, markers);
      // The same resolved positions let the status badge say what the
      // diagnostics are and jump to the first one.
      const ordered = [...markers].sort(
        (a, b) => a.startLineNumber - b.startLineNumber || a.startColumn - b.startColumn,
      );
      reportStatus({
        running: false,
        errorCount: errors.filter((e) => e.severity !== "warning").length,
        warningCount: errors.filter((e) => e.severity === "warning").length,
        first: ordered.length ? { line: ordered[0].startLineNumber, col: ordered[0].startColumn } : null,
        messages: ordered.map((m) => `Line ${m.startLineNumber}: ${m.message}`),
      });
    }, BIND_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [content, activeFile, monacoReady]);

  // --- Lint diagnostics: on idle and on save, never per keystroke ---
  const runLintMarkersRef = useRef(null);
  runLintMarkersRef.current = async function runLintMarkers() {
    const monaco = monacoRef.current;
    const path = activeFileRef.current;
    if (!monaco || !isTransformSql(path)) return;
    const guard = lintGuardRef.current;
    const reqId = guard.next();
    let data;
    try {
      data = await api.lintFile(path, false, contentRef.current);
    } catch {
      return;
    }
    if (guard.isStale(reqId)) return;
    const model = modelFor(path);
    if (!model) return;
    monaco.editor.setModelMarkers(
      model,
      LINT_MARKER_OWNER,
      lintViolationsToMarkers(data.violations, monaco.MarkerSeverity.Warning),
    );
  };

  useEffect(() => {
    if (!monacoReady || !isTransformSql(activeFile)) return undefined;
    const timer = setTimeout(() => { runLintMarkersRef.current(); }, LINT_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [content, activeFile, monacoReady]);

  useEffect(() => {
    const onSaved = () => { runLintMarkersRef.current(); };
    window.addEventListener("havn-file-saved", onSaved);
    return () => window.removeEventListener("havn-file-saved", onSaved);
  }, []);

  // --- Clear both marker sets when the file leaves the editor ---
  useEffect(() => {
    const path = activeFile;
    return () => {
      if (!path) return;
      const monaco = monacoRef.current;
      const model = modelFor(path);
      if (monaco && model) {
        monaco.editor.setModelMarkers(model, BIND_MARKER_OWNER, []);
        monaco.editor.setModelMarkers(model, LINT_MARKER_OWNER, []);
      }
      editorContext.bindResults.delete(path);
      // Anything still in flight belongs to a file that is no longer open.
      bindGuardRef.current.next();
      lintGuardRef.current.next();
    };
  }, [activeFile]);

  function handleBeforeMount(monaco) {
    defineHavnThemes(monaco);
    // What one person typed is not for the next one to undo their way back to.
    if (opened.user !== user) pruneOpenModels(monaco, opened.recent, 0);
    opened.user = user;
  }

  function handleEditorMount(editor, monaco) {
    editorRef.current = editor;
    monacoRef.current = monaco;
    catchUp();
    setMonacoReady(true);
    if (onMount) onMount(editor);

    editor.addAction({
      id: "havn-format-sql",
      label: "Format SQL (havn lint --fix)",
      keybindings: [monaco.KeyMod.CtrlCmd | monaco.KeyMod.Shift | monaco.KeyCode.KeyF],
      precondition: null,
      keybindingContext: null,
      run: () => { if (onFormatRef.current) onFormatRef.current(); },
    });

    editor.addAction({
      id: "havn-preview-sql",
      label: "Preview SQL results",
      keybindings: [monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter],
      precondition: null,
      keybindingContext: null,
      run: () => { if (onPreviewRef.current) onPreviewRef.current(); },
    });

    editor.addAction({
      id: "havn-preview-cte",
      label: "Preview CTE at cursor",
      keybindings: [monaco.KeyMod.CtrlCmd | monaco.KeyMod.Shift | monaco.KeyCode.Enter],
      precondition: null,
      keybindingContext: null,
      run: (ed) => { previewCteAtCursor(ed); },
    });

    editor.addAction({
      id: "havn-find-column-references",
      label: "Find column references",
      precondition: null,
      keybindingContext: null,
      contextMenuGroupId: "navigation",
      contextMenuOrder: 1.6,
      run: (ed) => { findColumnReferencesAtCursor(ed); },
    });
  }

  /**
   * List every place the column under the cursor is written.
   *
   * The same resolution the rename uses, without the edit: a model that only
   * filters on the column shows up here, which is the part a text search over
   * the project cannot tell you.
   */
  async function findColumnReferencesAtCursor(ed) {
    const path = activeFileRef.current;
    if (!isTransformSql(path)) return;
    const position = ed.getPosition();
    const model = ed.getModel();
    if (!position || !model) return;
    const word = model.getWordAtPosition(position);
    if (!word) return;
    const target = renameTargetAt({
      word: word.word,
      qualifier: qualifierBefore(model.getLineContent(position.lineNumber), word),
      bind: editorContext.bindResults.get(path),
      tableRefs: extractTableRefs(model.getValue()),
      cteLocal: cteLocalNames(model.getValue()),
    });
    if (!target) {
      setColumnRefs({ model: "", column: word.word, sites: [], blocked: [], error: `${word.word} is not a column this editor can resolve` });
      return;
    }
    setColumnRefs({ model: target.model, column: target.column, sites: [], blocked: [], loading: true });
    try {
      const result = await api.columnReferences(target.model, target.column);
      setColumnRefs(result);
    } catch (e) {
      setColumnRefs({ model: target.model, column: target.column, sites: [], blocked: [], error: e.message });
    }
  }

  /** Preview the CTE the cursor sits in, falling back to the last one. */
  async function previewCteAtCursor(ed) {
    const path = activeFileRef.current;
    if (!isTransformSql(path) || !onPreviewCteRef.current) return;
    const position = ed.getPosition();
    let result;
    try {
      result = await getCtes(contentRef.current, position ? position.lineNumber : null);
    } catch {
      return;
    }
    const cte = pickActiveCte(result);
    if (cte) onPreviewCteRef.current(cte.preview_sql, cte.name);
  }

  // A jump to a line is asked for once but may arrive before the editor is on
  // the page (the jump came from another tab), and the bars around the editor
  // settle after the file opens, which on a phone halves it and leaves the line
  // out of view. So the jump waits for the editor and holds the line until the
  // layout has come to rest.
  useEffect(() => {
    const editor = editorRef.current;
    if (!goToLine || !editor || shownJumps.has(goToLine)) return;
    shownJumps.add(goToLine);
    const { line, col } = goToLine;
    const show = () => editor.revealLineInCenter(line);
    show();
    editor.setPosition({ lineNumber: line, column: col || 1 });
    editor.focus();
    const layout = editor.onDidLayoutChange?.(show);
    const settled = setTimeout(() => layout?.dispose(), JUMP_SETTLE_MS);
    return () => { clearTimeout(settled); layout?.dispose(); };
  }, [goToLine, monacoReady]);

  if (!activeFile) {
    return (
      <div style={styles.empty}>
        <div style={styles.emptyIcon}>
          <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="var(--havn-text-dim)" strokeWidth="1" strokeLinecap="round" strokeLinejoin="round">
            <path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z" />
            <polyline points="14,2 14,8 20,8" />
            <line x1="16" y1="13" x2="8" y2="13" />
            <line x1="16" y1="17" x2="8" y2="17" />
            <polyline points="10,9 9,9 8,9" />
          </svg>
        </div>
        <p style={styles.emptyText}>Select a file to edit</p>
        <p style={styles.emptyHint}>
          SQL files in <code style={styles.code}>transform/</code> are transformation models, and so are Python files there with a <code style={styles.code}>@model</code> function.
          <br />
          Python files in <code style={styles.code}>ingest/</code> and <code style={styles.code}>export/</code> are data scripts.
        </p>
      </div>
    );
  }

  // Adjust Monaco options based on file size for performance
  const contentLen = (content || "").length;
  const disableMinimap = phone || contentLen > 500_000;    // a phone has no width to spare; > 500KB is slow
  const disableFolding = contentLen > 1_000_000;  // > 1MB

  // Installed package files are still editable -- sometimes you need a quick
  // local patch to find out whether a fix works -- but the next
  // `havn packages install` replaces the whole checkout, so say so up front
  // rather than letting the edit quietly disappear.
  const activePackage = packageOfPath(activeFile);

  const editorElement = (
    <MonacoEditor
      height="100%"
      language={language}
      path={modelUriFor(activeFile)}
      value={editorText}
      defaultValue={content}
      keepCurrentModel
      onChange={(text) => { if (!catchingUpRef.current) reportText(text); }}
      theme={monacoTheme}
      beforeMount={handleBeforeMount}
      onMount={(editor, monaco) => handleEditorMount(editor, monaco)}
      wrapperProps={{ "aria-label": "Code editor" }}
      options={{
        readOnly,
        minimap: { enabled: !disableMinimap },
        hover: { above: false },
        fontSize: 13,
        lineNumbers: "on",
        lineNumbersMinChars: phone ? 2 : 5,
        renderLineHighlight: "all",
        scrollBeyondLastLine: false,
        wordWrap: "on",
        padding: { top: 12, bottom: 12 },
        tabSize: 4,
        insertSpaces: true,
        smoothScrolling: true,
        cursorBlinking: "smooth",
        cursorSmoothCaretAnimation: "on",
        fontFamily: "var(--havn-font-mono)",
        quickSuggestions: true,
        suggestOnTriggerCharacters: true,
        folding: !phone && !disableFolding,
      }}
    />
  );

  return (
    <div style={styles.shell}>
      {activePackage !== null && (
        <div style={styles.packageBanner} role="status">
          From installed package
          {activePackage ? <strong>{` ${activePackage}`}</strong> : null}
          {". The next "}
          <code style={styles.code}>havn packages install</code>
          {" overwrites your edits."}
        </div>
      )}
      <div style={styles.editorArea}>{editorElement}</div>
      {columnRefs && (
        <ColumnReferencesPanel
          result={columnRefs}
          onClose={() => setColumnRefs(null)}
          onJump={(site) => {
            if (editorContext.openModel) editorContext.openModel(site.path, site.line || 1, site.col || 1);
          }}
        />
      )}
      {blockers && <BlockerDialog blocked={blockers} onAnswer={answerBlockers} />}
      {renameTarget && <TargetDialog target={renameTarget} onAnswer={answerTarget} />}
    </div>
  );
}
