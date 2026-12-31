import { BIND_MARKER_OWNER, LINT_MARKER_OWNER } from "./diagnostics";

// ---------------------------------------------------------------------------
// Editor context shared with the language providers
//
// Completion, hover, definition and code lens providers are registered once
// against the `sql` language when Monaco loads, so they cannot close over React
// state. This module-level object is the bridge: the Editor component keeps it
// in sync with the active file, and the providers read it.
// ---------------------------------------------------------------------------

export const editorContext = {
  /** Project-relative path of the file in the editor, e.g. "transform/silver/customers.sql". */
  activeFile: null,
  /**
   * Whether the buffer on screen has unsaved edits.
   *
   * The rename plan is computed against the file on disk, so its offsets mean
   * nothing once the buffer has moved. The providers refuse rather than splice
   * a disk offset into text that is not on disk.
   */
  dirty: false,
  /**
   * Put a file's content back into the buffer, unmodified: (path, text) => void.
   * Set by the component, used after a rename the API already wrote.
   */
  reloadFile: null,
  /** Latest bind result, keyed by project-relative path. Feeds hover types. */
  bindResults: new Map(),
  /** App navigation hook: (path, line, col) => void. Set by the component. */
  openModel: null,
  /** App preview hook: (sql, label) => void. Set by the component. */
  previewSql: null,
  /**
   * Ask the user whether to go ahead despite blockers: (blocked) => Promise<bool>.
   * Left null the rename refuses, which is the safe default: a blocker means
   * the index could not see the whole picture.
   */
  confirmBlockers: null,
  /**
   * Ask the user to confirm a rename that reaches outside the model on
   * screen: ({ model, column, files }) => Promise<bool>. Left null the rename
   * refuses, for the same reason as `confirmBlockers`.
   */
  confirmTarget: null,
  /** Show a list of column reference sites: (result) => void. */
  showReferences: null,
};

/** Monaco model URI for a project file, so every open file gets its own model. */
export function modelUriFor(path) {
  if (!path) return undefined;
  return `file:///${String(path).replace(/^\/+/, "")}`;
}

/** Inverse of `modelUriFor`: project-relative path from a Monaco model URI. */
export function pathFromUri(uri) {
  if (!uri) return null;
  const p = String(uri.path || "");
  return p.startsWith("/") ? p.slice(1) : p;
}

/**
 * The project file a URI names, or null when it names something else.
 *
 * Monaco asks the opener about every URI it wants on screen, including its
 * own `inmemory://model/17` buffers behind a diff or a peek widget. Those are
 * Monaco's to open; claiming them navigated the app to a file that does not
 * exist. Only a `file:` URI pointing inside the project is the app's.
 */
export function projectPathFromUri(uri) {
  if (!uri || String(uri.scheme || "") !== "file") return null;
  const path = pathFromUri(uri);
  if (!path || path.startsWith("/") || path.split("/").includes("..")) return null;
  return path;
}

/**
 * How many file models stay alive at once.
 *
 * @monaco-editor/react creates a model per `path` and only disposes it when
 * the component unmounts, so a session that opens fifty files keeps fifty
 * buffers in memory. Keeping the recent ones means switching back and forth
 * between a handful of files never pays for a reload.
 */
export const MAX_OPEN_MODELS = 8;

/**
 * Dispose the models of files that fell out of the recent list.
 *
 * `recent` is most-recently-opened first; everything past `keep` goes. The
 * file on screen is the head of the list, so it is never a candidate, and
 * each model's markers are cleared before it goes to keep the marker owners
 * from outliving it.
 */
export function pruneOpenModels(monaco, recent, keep = MAX_OPEN_MODELS) {
  if (!monaco) return [];
  const disposed = [];
  for (const path of (recent || []).slice(keep)) {
    let model;
    try {
      model = monaco.editor.getModel(monaco.Uri.parse(modelUriFor(path)));
    } catch {
      model = null;
    }
    if (!model || (model.isDisposed && model.isDisposed())) continue;
    try {
      monaco.editor.setModelMarkers(model, BIND_MARKER_OWNER, []);
      monaco.editor.setModelMarkers(model, LINT_MARKER_OWNER, []);
      model.dispose();
      disposed.push(path);
    } catch {
      // A model Monaco already let go of is nothing to worry about.
    }
  }
  return disposed;
}

/** True for files the SQL model features (bind, lint, definition) apply to. */
export function isTransformSql(path) {
  return !!path && path.endsWith(".sql") && path.replace(/\\/g, "/").startsWith("transform/");
}

/** True for files that are checked while they are written: SQL models, and the settings in project.yml. */
export function isChecked(path) {
  return isTransformSql(path) || path === "project.yml";
}

/**
 * True when the buffer for `path` holds unsaved edits.
 *
 * The rename plan's offsets are offsets into the file on disk. A buffer that
 * has moved since the last save is a different string, so those offsets point
 * at the wrong characters and the rename must not touch it.
 */
export function bufferIsDirty(path) {
  if (!editorContext.dirty) return false;
  return !editorContext.activeFile || path === editorContext.activeFile;
}

/** The message shown when a rename is refused because the buffer is dirty. */
export const DIRTY_BUFFER_REJECTION = "Save the file before renaming";

// ---------------------------------------------------------------------------
// CTE preview
// ---------------------------------------------------------------------------

/** Monaco command the "Preview" code lens invokes. */
export const PREVIEW_CTE_COMMAND = "havn.previewCte";

/** Monaco command the "Find column references" action invokes. */
export const FIND_COLUMN_REFERENCES_COMMAND = "havn.findColumnReferences";
