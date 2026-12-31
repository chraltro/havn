// ---------------------------------------------------------------------------
// Diagnostics: bind markers and lint markers
// ---------------------------------------------------------------------------

/** Marker owner for binder and validator diagnostics from POST /api/bind. */
export const BIND_MARKER_OWNER = "havn-bind";
/** Marker owner for SQLFluff violations from POST /api/lint/file. */
export const LINT_MARKER_OWNER = "havn-lint";

/** Bind is cheap, so it can follow the keyboard. */
export const BIND_DEBOUNCE_MS = 400;
/** SQLFluff is ~150 ms per call, so it waits for the typing to stop. */
export const LINT_DEBOUNCE_MS = 1500;

/**
 * Drop stale in-flight responses.
 *
 * Every request takes a ticket; only the newest ticket may write to the
 * editor. Without this a slow bind of an older buffer can land after a fast
 * bind of the current one and paint markers for text that is no longer there.
 * Same shape as QueryPanel's `acRequestRef`.
 */
export function createRequestGuard() {
  let current = 0;
  return {
    next: () => ++current,
    isStale: (id) => id !== current,
    current: () => current,
  };
}

/**
 * Map /api/bind diagnostics onto Monaco markers.
 *
 * `severity` carries the monaco.MarkerSeverity values, so this stays a pure
 * function that can be tested without a Monaco instance. An error with no
 * line is a whole-file error: rather than drop it, put it on line 1 spanning
 * that line, so the message is still visible.
 */
export function bindErrorsToMarkers(errors, severity, wholeFileEndColumn = 2) {
  return (errors || []).map((err) => {
    const sev = err.severity === "warning" ? severity.warning : severity.error;
    const base = { severity: sev, message: err.message, source: err.source || "bind" };
    if (err.line == null) {
      return {
        ...base,
        startLineNumber: 1,
        startColumn: 1,
        endLineNumber: 1,
        endColumn: Math.max(2, wholeFileEndColumn),
      };
    }
    const startLineNumber = Math.max(1, err.line);
    const startColumn = Math.max(1, err.col == null ? 1 : err.col);
    const endLineNumber = Math.max(startLineNumber, err.end_line == null ? startLineNumber : err.end_line);
    let endColumn;
    if (err.end_col != null) endColumn = err.end_col;
    else if (endLineNumber > startLineNumber) endColumn = 1;
    else endColumn = startColumn + 1;
    return { ...base, startLineNumber, startColumn, endLineNumber, endColumn };
  });
}

/** Map /api/lint/file violations onto Monaco markers. Lint is advisory, so always a warning. */
export function lintViolationsToMarkers(violations, warningSeverity) {
  return (violations || []).map((v) => {
    const line = Math.max(1, v.line || 1);
    const col = Math.max(1, v.col || 1);
    return {
      severity: warningSeverity,
      message: v.code ? `[${v.code}] ${v.description}` : v.description,
      ...(v.code && v.fixable ? { code: v.code } : {}),
      source: "havn lint",
      startLineNumber: line,
      startColumn: col,
      endLineNumber: line,
      endColumn: Math.max(col + 1, v.end_col || 0),
    };
  });
}
