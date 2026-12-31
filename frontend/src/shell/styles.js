/* ------------------------------------------------------------------ */
/* Styles                                                              */
/* ------------------------------------------------------------------ */

export const styles = {
  frame: { display: "flex", height: "100vh", background: "var(--havn-bg)", color: "var(--havn-text)", fontFamily: "var(--havn-font)" },
  container: { display: "flex", flexDirection: "column", flex: 1, minWidth: 0, height: "100vh", background: "var(--havn-bg)", color: "var(--havn-text)", fontFamily: "var(--havn-font)" },
  loading: { display: "flex", alignItems: "center", justifyContent: "center", height: "100vh", background: "var(--havn-bg)", color: "var(--havn-text-secondary)", fontFamily: "var(--havn-font)", fontSize: "14px" },

  // Header
  header: { display: "flex", alignItems: "center", padding: "0 16px", borderBottom: "1px solid var(--havn-border)", background: "var(--havn-bg-secondary)", minHeight: "48px", gap: "12px", minWidth: 0 },
  crumb: { fontSize: "13px", color: "var(--havn-text-secondary)", whiteSpace: "nowrap", flexShrink: 0 },
  crumbTab: { color: "var(--havn-text)", fontWeight: 500 },
  omnibox: {
    flex: "1 1 auto", maxWidth: 520, minWidth: 0, margin: "0 auto", display: "flex", alignItems: "center", gap: 8,
    padding: "6px 10px", background: "var(--havn-bg)", border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius)", color: "var(--havn-text-dim)", fontSize: "13px", fontFamily: "var(--havn-font)",
    cursor: "text", textAlign: "left",
  },
  omniboxText: { flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  omniboxKbd: {
    fontFamily: "var(--havn-font-mono)", fontSize: "10.5px", color: "var(--havn-text-secondary)",
    border: "1px solid var(--havn-border-light)", borderBottom: "2px solid var(--havn-border-light)", borderRadius: 4, padding: "0 5px",
    background: "var(--havn-bg-tertiary)", flexShrink: 0,
  },
  // Header right side
  headerRight: { display: "flex", alignItems: "center", gap: "8px", flexShrink: 0 },
  userInfo: { display: "flex", alignItems: "center", gap: "6px", marginLeft: "4px" },
  userName: { background: "none", border: "none", padding: "2px 4px", cursor: "pointer", fontFamily: "inherit", fontSize: "11.5px", color: "var(--havn-text-secondary)", fontWeight: 500 },
  userRole: { fontSize: "10px", color: "var(--havn-text-secondary)", background: "var(--havn-btn-bg)", padding: "2px 8px", borderRadius: "10px", fontWeight: 500, textTransform: "capitalize" },
  logoutBtn: { padding: "3px 8px", background: "none", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "11px" },

  // Layout
  main: { display: "flex", flex: 1, overflow: "hidden" },
  sidebar: { borderRight: "1px solid var(--havn-border)", overflow: "hidden", background: "var(--havn-bg)", padding: "0", flexShrink: 0, display: "flex", flexDirection: "column" },
  sidebarPane: { flex: 1, minHeight: 0, display: "flex", flexDirection: "column" },
  sidebarPaneContent: { flex: 1, overflow: "auto", minHeight: 0, padding: "0 0 8px" },
  sidebarDivider: { height: "1px", background: "var(--havn-border)", margin: "4px 12px", flexShrink: 0 },
  sidebarSectionHeader: { display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 12px 6px", fontSize: "10px", fontWeight: "600", color: "var(--havn-text-dim)", letterSpacing: "0.8px", textTransform: "uppercase", flexShrink: 0 },
  sidebarNewBtn: { background: "none", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "14px", lineHeight: 1, padding: "0 5px", fontWeight: 600 },
  sidebarRefreshBtn: { background: "none", border: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "13px", padding: "0 2px", lineHeight: 1 },
  content: { flex: 1, display: "flex", flexDirection: "column", overflow: "hidden" },
  agentPanel: { flexShrink: 0, overflow: "hidden", height: "100%", display: "flex", flexDirection: "column" },

  // Sub-tab bar
  fileProblem: {
    display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16, padding: "12px 20px", fontSize: 14, lineHeight: 1.5,
    color: "var(--havn-text)", background: "color-mix(in srgb, var(--havn-red) 10%, var(--havn-bg))", borderBottom: "1px solid var(--havn-red)",
  },
  subTabBar: {
    display: "flex", alignItems: "center", borderBottom: "1px solid var(--havn-border)",
    padding: "0 12px", background: "var(--havn-bg)", minHeight: "34px", gap: "2px",
  },
  subTab: {
    padding: "7px 12px", background: "none", border: "none", borderBottom: "none",
    color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "11.5px", whiteSpace: "nowrap", fontWeight: 500,
    borderRadius: "var(--havn-radius) var(--havn-radius) 0 0",
  },
  subTabActive: {
    padding: "7px 12px", background: "var(--havn-bg)", border: "1px solid var(--havn-border)",
    borderBottom: "1px solid var(--havn-bg)",
    color: "var(--havn-text)", cursor: "pointer", fontSize: "11.5px", whiteSpace: "nowrap", fontWeight: 600,
    borderRadius: "var(--havn-radius) var(--havn-radius) 0 0", marginBottom: "-1px",
  },

  // File actions (inline in sub-tab bar)
  fileActions: { marginLeft: "auto", display: "flex", alignItems: "center", gap: "8px", paddingLeft: "16px" },
  fileNote: { fontSize: "11px", color: "var(--havn-text-secondary)", whiteSpace: "nowrap" },
  fileName: { fontSize: "11px", color: "var(--havn-text-dim)", fontFamily: "var(--havn-font-mono)", maxWidth: "280px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  bindStatus: { fontSize: "11px", fontFamily: "var(--havn-font-mono)", whiteSpace: "nowrap" },
  bindStatusButton: {
    background: "none", border: "none", padding: 0, cursor: "pointer",
    textDecoration: "underline dotted", textUnderlineOffset: "3px",
  },
  fileTabs: { display: "flex", alignItems: "stretch", overflow: "auto hidden", flexShrink: 0, background: "var(--havn-bg-secondary)", borderBottom: "1px solid var(--havn-border)" },
  fileTab: { display: "flex", alignItems: "center", flexShrink: 0, borderRight: "1px solid var(--havn-border)", color: "var(--havn-text-secondary)" },
  fileTabActive: { background: "var(--havn-bg)", color: "var(--havn-text)" },
  fileTabName: { padding: "5px 2px 5px 10px", background: "none", border: "none", color: "inherit", cursor: "pointer", fontSize: "11.5px", whiteSpace: "nowrap", fontFamily: "var(--havn-font-mono)" },
  fileTabClose: { padding: "5px 8px 5px 4px", background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "13px", lineHeight: 1 },
  fileTabOthers: { padding: "5px 10px", background: "none", border: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "11px", whiteSpace: "nowrap", flexShrink: 0 },
  modifiedDot: { color: "var(--havn-accent)", fontWeight: 700 },

  // Panel
  panel: { flex: 1, overflow: "hidden", minHeight: 0 },

  // Buttons
  btn: { padding: "5px 12px", background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text)", cursor: "pointer", fontSize: "12px", fontWeight: 500 },
  btnPrimary: { padding: "5px 12px", background: "var(--havn-green)", border: "1px solid var(--havn-green-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-on-green)", cursor: "pointer", fontSize: "12px", fontWeight: 500 },
};

export const dcStyles = {
  // Modal tier (10000, as Share and Reports): above fullscreen surfaces
  // (9999), so a confirm raised from a fullscreen dashboard is not hidden
  // behind it. App's dialogs come last in the DOM, so they top other modals.
  overlay: { position: "fixed", inset: 0, background: "rgba(0,0,0,0.5)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 10000 },
  dialog: { background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "8px", padding: "20px", width: "420px", maxWidth: "90vw" },
  title: { fontSize: "14px", fontWeight: 600, color: "var(--havn-text)", marginBottom: "8px" },
  body: { fontSize: "13px", color: "var(--havn-text-secondary)", marginBottom: "16px", lineHeight: 1.5 },
  footer: { display: "flex", justifyContent: "flex-end", gap: "8px" },
  btnCancel: { padding: "6px 14px", background: "none", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "12px", fontWeight: 500 },
  btnSecondary: { padding: "6px 14px", background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text)", cursor: "pointer", fontSize: "12px", fontWeight: 500 },
  btnDanger: { padding: "6px 14px", background: "var(--havn-red, #c53030)", border: "1px solid var(--havn-red, #c53030)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-on-red)", cursor: "pointer", fontSize: "12px", fontWeight: 500 },
};
