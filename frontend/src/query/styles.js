// Size of the completion list; useCompletions places it by these.
export const AC_WIDTH = 360;
export const AC_MAX_HEIGHT = 220;

export const st = {
  container: { display: "flex", flexDirection: "column", height: "100%", overflow: "hidden" },
  main: { display: "flex", flex: 1, overflow: "hidden" },

  queryArea: { flex: 1, display: "flex", flexDirection: "column", overflow: "hidden" },
  toolbar: { display: "flex", flexWrap: "wrap", alignItems: "center", gap: "8px", padding: "6px 12px", borderBottom: "1px solid var(--havn-border)", background: "var(--havn-bg-secondary)", flexShrink: 0 },
  runBtn: {
    padding: "5px 16px",
    background: "var(--havn-accent)",
    border: "1px solid var(--havn-accent)",
    borderRadius: "var(--havn-radius-lg)",
    color: "var(--havn-bg)",
    cursor: "pointer",
    fontSize: "12px",
    whiteSpace: "nowrap",
    fontWeight: 600,
    display: "flex",
    alignItems: "center",
    gap: "6px",
  },
  runBtnDisabled: {
    padding: "5px 16px",
    background: "var(--havn-btn-bg)",
    border: "1px solid var(--havn-btn-border)",
    borderRadius: "var(--havn-radius-lg)",
    color: "var(--havn-text-dim)",
    cursor: "default",
    fontSize: "12px",
    whiteSpace: "nowrap",
    fontWeight: 600,
    display: "flex",
    alignItems: "center",
    gap: "6px",
    opacity: 0.6,
  },
  cancelBtn: {
    padding: "5px 16px",
    background: "var(--havn-red)",
    border: "1px solid var(--havn-red)",
    borderRadius: "var(--havn-radius-lg)",
    color: "var(--havn-on-red)",
    cursor: "pointer",
    fontSize: "12px",
    whiteSpace: "nowrap",
    fontWeight: 600,
    display: "flex",
    alignItems: "center",
    gap: "6px",
  },
  shortcut: { fontSize: "10px", opacity: 0.7 },
  fmtBtn: { padding: "5px 10px", background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "12px", fontWeight: 500, display: "flex", alignItems: "center", gap: "6px", whiteSpace: "nowrap" },

  historyWrapper: { position: "relative", marginLeft: "auto" },
  historyBtn: { background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text-secondary)", cursor: "pointer", padding: "5px 10px", fontSize: "12px", fontWeight: 500, display: "flex", alignItems: "center", gap: "4px", whiteSpace: "nowrap" },
  historyCount: { fontSize: "10px", background: "var(--havn-bg-tertiary)", padding: "0 5px", borderRadius: "8px", color: "var(--havn-text-dim)", fontWeight: 500 },
  historyDropdown: { position: "absolute", top: "100%", right: 0, marginTop: "4px", background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)", zIndex: 100, width: "400px", maxHeight: "300px", overflow: "auto", boxShadow: "0 4px 12px rgba(0,0,0,0.3)" },
  historyHeader: { display: "flex", alignItems: "center", justifyContent: "space-between", padding: "6px 12px", fontSize: "11px", fontWeight: 600, color: "var(--havn-text-secondary)", borderBottom: "1px solid var(--havn-border)" },
  historyClear: { background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "10px", fontWeight: 500, padding: "0 2px", textDecoration: "underline" },
  historyEmpty: { padding: "16px", color: "var(--havn-text-dim)", fontSize: "12px", textAlign: "center" },
  historyItem: { display: "block", width: "100%", padding: "6px 12px", background: "none", border: "none", borderBottom: "1px solid var(--havn-border)", color: "var(--havn-text)", cursor: "pointer", textAlign: "left", fontSize: "12px" },
  historySQL: { fontFamily: "var(--havn-font-mono)", fontSize: "11px", color: "var(--havn-text)", display: "block", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  historyMeta: { display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px", marginTop: "2px" },
  historyParams: { fontFamily: "var(--havn-font-mono)", fontSize: "10px", color: "var(--havn-accent)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  historyTime: { fontSize: "10px", color: "var(--havn-text-dim)", flexShrink: 0, marginLeft: "auto" },


  editorWrapper: { flexShrink: 0, borderBottom: "1px solid var(--havn-border)", position: "relative" },
  textarea: { width: "100%", height: "100%", padding: "12px 14px", background: "var(--havn-bg)", border: "none", color: "var(--havn-text)", fontFamily: "var(--havn-font-mono)", fontSize: "13px", resize: "none", outline: "none", boxSizing: "border-box", lineHeight: 1.6, display: "block" },
  shortcutHint: { height: "22px", display: "flex", alignItems: "center", padding: "0 10px", gap: "2px", fontSize: "10px", color: "var(--havn-text-dim)", background: "var(--havn-bg)", borderBottom: "1px solid var(--havn-border)", flexShrink: 0 },
  shortcutKey: { background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)", borderRadius: "3px", padding: "0 4px", fontSize: "10px", fontFamily: "var(--havn-font-mono)", color: "var(--havn-text-secondary)" },
  acDropdown: { position: "absolute", zIndex: 30, width: `${AC_WIDTH}px`, maxWidth: "calc(100% - 8px)", maxHeight: `${AC_MAX_HEIGHT}px`, overflowY: "auto", background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)", boxShadow: "0 6px 20px rgba(0, 0, 0, 0.3)", padding: "3px 0", boxSizing: "border-box" },
  acItem: { display: "flex", alignItems: "center", gap: "8px", padding: "5px 10px", cursor: "pointer", fontSize: "12px" },
  acItemActive: { display: "flex", alignItems: "center", gap: "8px", padding: "5px 10px", cursor: "pointer", fontSize: "12px", background: "var(--havn-btn-bg)" },
  acKind: { fontSize: "9px", fontFamily: "var(--havn-font-mono)", color: "var(--havn-text-dim)", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border)", borderRadius: "3px", padding: "0 4px", flexShrink: 0, width: "22px", textAlign: "center" },
  acLabel: { fontFamily: "var(--havn-font-mono)", color: "var(--havn-text)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", minWidth: 0 },
  acDetail: { marginLeft: "auto", paddingLeft: "12px", fontFamily: "var(--havn-font-mono)", fontSize: "11px", color: "var(--havn-text-dim)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", flexShrink: 1, maxWidth: "45%" },

  paramRow: { display: "flex", alignItems: "center", gap: "10px", padding: "5px 12px", flexWrap: "wrap", background: "var(--havn-bg-secondary)", borderBottom: "1px solid var(--havn-border)", flexShrink: 0 },
  paramLabel: { fontSize: "10px", fontWeight: 600, color: "var(--havn-text-secondary)", textTransform: "uppercase", letterSpacing: "0.3px", cursor: "help" },
  paramItem: { display: "flex", alignItems: "center", gap: "5px" },
  paramName: { fontFamily: "var(--havn-font-mono)", fontSize: "11px", color: "var(--havn-accent)", fontWeight: 500 },
  paramInput: { width: "120px", padding: "3px 6px", background: "var(--havn-bg)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "11px", fontFamily: "var(--havn-font-mono)", outline: "none" },

  suggestions: { display: "flex", alignItems: "center", gap: "6px", padding: "8px 12px", flexWrap: "wrap", borderBottom: "1px solid var(--havn-border)" },
  suggestLabel: { fontSize: "11px", color: "var(--havn-text-dim)", fontWeight: 500 },
  suggestBtn: { padding: "3px 10px", background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-accent)", cursor: "pointer", fontSize: "11px", fontFamily: "var(--havn-font-mono)", fontWeight: 500 },

  // Capped and scrollable: a long DuckDB error (a binder error lists every
  // candidate column) used to push the results off the bottom of the panel.
  error: { padding: "10px 12px", background: "color-mix(in srgb, var(--havn-red) 8%, transparent)", borderLeft: "3px solid var(--havn-red)", margin: "0", color: "var(--havn-text)", fontSize: "12px", fontFamily: "var(--havn-font-mono)", whiteSpace: "pre-wrap", lineHeight: 1.5, maxHeight: "35%", overflow: "auto", flexShrink: 0 },
  errorLabel: { fontWeight: 600, color: "var(--havn-red)", fontSize: "11px", textTransform: "uppercase", letterSpacing: "0.3px", flexShrink: 0 },
  errorMessage: { color: "var(--havn-red)", wordBreak: "break-word" },
  errorDismiss: { background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "16px", lineHeight: 1, flexShrink: 0, padding: "0 2px" },

  results: { flex: 1, minHeight: 0, display: "flex", flexDirection: "column", overflow: "hidden" },
  resultsHeader: { display: "flex", alignItems: "center", flexWrap: "wrap", gap: "6px", padding: "6px 12px", fontSize: "11px", color: "var(--havn-text-dim)", borderBottom: "1px solid var(--havn-border)", flexShrink: 0, fontFamily: "var(--havn-font-mono)" },
  resultsCount: { color: "var(--havn-text-secondary)", fontWeight: 500 },
  resultsSep: { opacity: 0.4 },
  resultsTruncated: { marginLeft: "4px", color: "var(--havn-yellow)", fontSize: "11px", fontWeight: 500, display: "inline-flex", alignItems: "center", gap: "8px", flexWrap: "wrap" },
  resultsTruncatedBtn: { background: "none", border: "1px solid currentColor", borderRadius: "var(--havn-radius)", color: "inherit", cursor: "pointer", font: "inherit", fontSize: "10px", padding: "1px 6px" },
  resultsRunning: { marginLeft: "auto", color: "var(--havn-accent)", fontWeight: 500 },
  resultsStale: { opacity: 0.55 },
  // No scrolling here: the table (fill mode) is the one scroll container, so
  // its header stays pinned. A second scroller around it defeated that.
  resultsBody: { flex: 1, minHeight: 0, overflow: "hidden", display: "flex", flexDirection: "column" },

  emptyState: { flex: 1, display: "flex", alignItems: "center", justifyContent: "center", padding: "32px" },
  emptyText: { fontSize: "13px", color: "var(--havn-text-dim)", fontFamily: "var(--havn-font-mono)" },
};
