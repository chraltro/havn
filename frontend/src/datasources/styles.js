export const st = {
  container: { display: "flex", flexDirection: "column", height: "100%", overflow: "hidden" },
  center: { display: "flex", alignItems: "center", justifyContent: "center", height: "100%", color: "var(--havn-text-secondary)", fontSize: "13px" },
  header: { display: "flex", alignItems: "center", justifyContent: "space-between", padding: "8px 12px", borderBottom: "1px solid var(--havn-border)" },
  title: { fontWeight: 600, fontSize: "13px" },
  content: { flex: 1, overflow: "auto", padding: "16px" },

  // Home view
  homeDesc: { fontSize: "14px", color: "var(--havn-text-secondary)", marginBottom: "20px" },
  methodGrid: { display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: "12px", maxWidth: "800px", marginBottom: "24px" },
  methodCard: {
    padding: "24px 20px",
    background: "var(--havn-bg-secondary)",
    border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius-lg)",
    cursor: "pointer",
    textAlign: "center",
    transition: "border-color 0.15s",
  },
  methodIcon: {
    width: "40px",
    height: "40px",
    margin: "0 auto 12px",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    background: "var(--havn-bg-tertiary)",
    borderRadius: "var(--havn-radius-lg)",
    color: "var(--havn-accent)",
  },
  methodName: { fontSize: "14px", fontWeight: 600, color: "var(--havn-text)", marginBottom: "6px" },
  methodDesc: { fontSize: "12px", color: "var(--havn-text-secondary)", lineHeight: 1.5 },

  // Configured connectors on home
  configuredSection: {
    borderTop: "1px solid var(--havn-border)",
    paddingTop: "16px",
    maxWidth: "600px",
  },
  configuredHeader: { fontSize: "12px", fontWeight: 600, color: "var(--havn-text-secondary)", marginBottom: "8px", textTransform: "uppercase", letterSpacing: "0.3px" },
  configuredRow: { display: "flex", alignItems: "center", gap: "8px", padding: "6px 0", fontSize: "13px" },
  manageLink: {
    background: "none",
    border: "none",
    color: "var(--havn-accent)",
    cursor: "pointer",
    fontSize: "12px",
    fontWeight: 500,
    padding: "8px 0 0",
  },

  // Shared styles
  btn: { padding: "4px 12px", background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text)", cursor: "pointer", fontSize: "11px", fontWeight: 500 },
  btnPrimary: { padding: "4px 12px", background: "var(--havn-green)", border: "1px solid var(--havn-green-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-on-green)", cursor: "pointer", fontSize: "11px", fontWeight: 500 },
  btnDanger: { padding: "4px 12px", background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-red)", cursor: "pointer", fontSize: "11px", fontWeight: 500 },
  btnText: { background: "none", border: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "11px", fontWeight: 500 },
  btnSmall: { padding: "2px 8px", background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius)", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "11px" },

  // Forms
  wizard: { maxWidth: "600px" },
  formGroup: { marginBottom: "12px", flex: 1 },
  formRow: { display: "flex", gap: "12px" },
  label: { display: "block", fontSize: "11px", color: "var(--havn-text-secondary)", marginBottom: "4px", fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.3px" },
  required: { color: "var(--havn-red)", marginLeft: "2px" },
  secretBadge: { marginLeft: "6px", fontSize: "9px", color: "var(--havn-yellow)", background: "var(--havn-bg-tertiary)", padding: "1px 4px", borderRadius: "var(--havn-radius)", fontWeight: 500, textTransform: "none", letterSpacing: 0 },
  input: { width: "100%", padding: "6px 10px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text)", fontSize: "13px", boxSizing: "border-box" },
  select: { width: "100%", padding: "6px 10px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text)", fontSize: "13px" },
  hint: { display: "block", fontSize: "11px", color: "var(--havn-text-dim)", marginTop: "2px" },
  actions: { display: "flex", gap: "8px", marginTop: "12px" },

  // File upload
  drop: { display: "flex", alignItems: "center", gap: 10, padding: "16px", border: "1px dashed var(--havn-border)", borderRadius: "var(--havn-radius-lg)", fontSize: "12px", color: "var(--havn-text-secondary)" },
  dropOver: { border: "1px dashed var(--havn-accent)", background: "color-mix(in srgb, var(--havn-accent) 8%, transparent)" },
  uploadInfo: { fontSize: "12px", color: "var(--havn-accent)", marginTop: "4px" },

  // Preview table
  previewSection: { marginTop: "24px", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius-lg)", overflow: "hidden" },
  previewHeader: { padding: "8px 12px", background: "var(--havn-bg-secondary)", borderBottom: "1px solid var(--havn-border)", fontSize: "12px", color: "var(--havn-text-secondary)" },
  tableWrap: { maxHeight: "300px", overflow: "auto" },
  table: { width: "100%", borderCollapse: "collapse", fontSize: "12px", fontFamily: "var(--havn-font-mono)" },
  th: { textAlign: "left", padding: "4px 8px", borderBottom: "1px solid var(--havn-border-light)", color: "var(--havn-text-secondary)", fontWeight: 600, position: "sticky", top: 0, background: "var(--havn-bg-tertiary)" },
  td: { padding: "3px 8px", borderBottom: "1px solid var(--havn-border)", color: "var(--havn-text)" },
  colType: { color: "var(--havn-text-dim)", fontWeight: 400, fontSize: "10px" },
  null: { color: "var(--havn-text-dim)" },

  // Connector wizard
  section: { marginBottom: "24px", paddingBottom: "16px", borderBottom: "1px solid var(--havn-border)" },
  sectionTitle: { fontSize: "14px", fontWeight: 600, margin: "0 0 12px" },
  steps: { display: "flex", gap: "4px", marginBottom: "24px" },
  step: { display: "flex", alignItems: "center", gap: "6px", padding: "6px 12px", borderRadius: "var(--havn-radius-lg)", fontSize: "12px", color: "var(--havn-text-dim)", background: "var(--havn-bg-tertiary)" },
  stepActive: { color: "var(--havn-text)", background: "var(--havn-btn-bg)", fontWeight: 500 },
  stepNum: { width: "18px", height: "18px", borderRadius: "50%", display: "inline-flex", alignItems: "center", justifyContent: "center", fontSize: "10px", fontWeight: 700, background: "var(--havn-bg-tertiary)", color: "var(--havn-text-secondary)" },
  stepNumActive: { background: "var(--havn-accent)", color: "var(--havn-on-accent)" },
  stepLabel: {},

  // Test
  testResult: { padding: "10px 14px", border: "1px solid", borderRadius: "var(--havn-radius-lg)", marginBottom: "8px" },
  testError: { fontSize: "12px", color: "var(--havn-text-secondary)", marginTop: "4px" },

  // Resources
  discovering: { fontSize: "12px", color: "var(--havn-text-secondary)", fontWeight: 400 },
  resourceList: { display: "flex", flexDirection: "column", gap: "2px", marginBottom: "8px" },
  resourceItem: { display: "flex", alignItems: "center", gap: "8px", padding: "4px 8px", borderRadius: "var(--havn-radius)", cursor: "pointer", fontSize: "13px" },
  checkbox: { accentColor: "var(--havn-green)" },
  resourceName: { fontFamily: "var(--havn-font-mono)", fontWeight: 500 },
  resourceDesc: { color: "var(--havn-text-secondary)", fontSize: "12px" },
  resourceActions: { display: "flex", gap: "6px", alignItems: "center", marginBottom: "8px" },
  resourceCount: { fontSize: "11px", color: "var(--havn-text-dim)" },

  // Summary
  summary: { background: "var(--havn-bg-tertiary)", borderRadius: "var(--havn-radius-lg)", padding: "12px 16px", marginBottom: "12px" },
  summaryRow: { display: "flex", justifyContent: "space-between", padding: "4px 0", fontSize: "13px", borderBottom: "1px solid var(--havn-border)" },
  summaryLabel: { color: "var(--havn-text-secondary)", fontWeight: 500 },
  mono: { fontFamily: "var(--havn-font-mono)" },
  dimText: { fontSize: "12px", color: "var(--havn-text-dim)", marginBottom: "8px" },

  // Connector catalog
  catalog: { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))", gap: "12px", maxWidth: "900px" },
  card: { padding: "16px", background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius-lg)", cursor: "pointer", transition: "border-color 0.15s" },
  cardName: { fontWeight: 600, fontSize: "14px", marginBottom: "8px" },
  cardDesc: { fontSize: "12px", color: "var(--havn-text-secondary)", lineHeight: 1.5, marginBottom: "12px" },
  cardMeta: { display: "flex", gap: "8px", alignItems: "center" },
  cardType: { fontSize: "11px", color: "var(--havn-text-dim)", fontFamily: "var(--havn-font-mono)", background: "var(--havn-bg-tertiary)", padding: "1px 6px", borderRadius: "var(--havn-radius)" },
  cardSchedule: { fontSize: "10px", color: "var(--havn-text-dim)" },

  // Manage connectors
  connectorList: { display: "flex", flexDirection: "column", gap: "8px", maxWidth: "800px" },
  connectorItem: { display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 16px", background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius-lg)", gap: "16px" },
  connectorMain: { flex: 1, minWidth: 0 },
  connectorNameRow: { display: "flex", alignItems: "center", gap: "8px", marginBottom: "4px" },
  connectorName: { fontWeight: 600, fontSize: "14px", fontFamily: "var(--havn-font-mono)" },
  connectorType: { fontSize: "11px", color: "var(--havn-text-secondary)", background: "var(--havn-bg-tertiary)", padding: "1px 6px", borderRadius: "var(--havn-radius)", fontWeight: 500 },
  statusDot: { width: "8px", height: "8px", borderRadius: "50%", flexShrink: 0 },
  connectorParams: { display: "flex", flexWrap: "wrap", gap: "4px" },
  paramChip: { fontSize: "11px", color: "var(--havn-text-dim)", fontFamily: "var(--havn-font-mono)" },
  connectorActions: { display: "flex", gap: "6px", flexShrink: 0 },

  emptyState: { display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", padding: "48px 24px", textAlign: "center" },
  emptyIcon: { color: "var(--havn-text-dim)", marginBottom: "16px", opacity: 0.5 },
  emptyTitle: { fontSize: "14px", fontWeight: 600, color: "var(--havn-text-secondary)", marginBottom: "6px" },
  emptyHint: { fontSize: "12px", color: "var(--havn-text-dim)", maxWidth: "320px", lineHeight: "1.5" },

  // Success banner
  successBanner: {
    padding: "10px 16px",
    background: "rgba(46, 160, 67, 0.1)",
    border: "1px solid var(--havn-green)",
    borderRadius: "var(--havn-radius-lg)",
    color: "var(--havn-green)",
    fontSize: "13px",
    marginBottom: "16px",
    cursor: "pointer",
  },
  problem: { color: "var(--havn-red)", fontSize: "13px", margin: "12px 0 0", overflowWrap: "anywhere", whiteSpace: "pre-wrap" },
  // Health info
  healthInfo: { fontSize: "11px", marginLeft: "auto" },
};
