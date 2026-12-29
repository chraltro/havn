/* ───────────────── styles (all var(--havn-*)) ───────────────── */

export const S = {
  table: {
    width: "100%",
    borderCollapse: "collapse",
    fontSize: "12px",
    fontFamily: "var(--havn-font-mono)",
  },
  reportTable: { fontFamily: "var(--havn-font)", fontSize: "13px", fontVariantNumeric: "tabular-nums" },
  th: {
    textAlign: "left",
    padding: "6px 12px",
    // A shadow, not a border: with border-collapse the table paints cell
    // borders itself, so a stuck header row would leave its divider behind
    // and scroll it away with the first rows.
    borderBottom: "none",
    boxShadow: "inset 0 -2px 0 var(--havn-border-light)",
    color: "var(--havn-text-secondary)",
    fontWeight: 600,
    background: "var(--havn-bg)",
    position: "relative",
    whiteSpace: "nowrap",
  },
  thInner: {
    display: "flex",
    alignItems: "center",
    gap: "6px",
    width: "100%",
  },
  thName: { overflow: "hidden", textOverflow: "ellipsis" },
  // Always in sight, however long the table.
  totals: { position: "sticky", bottom: 0, zIndex: 3 },
  apart: { flexShrink: 0, padding: "6px 12px", fontSize: 12, lineHeight: 1.4, color: "var(--havn-text-secondary)", borderTop: "1px solid var(--havn-border)" },
  total: { background: "var(--havn-bg)", boxShadow: "inset 0 2px 0 var(--havn-border-light)", fontWeight: 700, cursor: "default" },
  maskIcon: { fontSize: "10px", opacity: 0.7, flexShrink: 0 },
  typeSymbol: { fontSize: "9px", fontWeight: 500, opacity: 0.8 },
  sortIcon: { fontSize: "8px", lineHeight: 1, marginLeft: "auto", flexShrink: 0 },
  td: {
    padding: "4px 12px",
    borderBottom: "1px solid var(--havn-border)",
    color: "var(--havn-text)",
    whiteSpace: "nowrap",
    overflow: "hidden",
    textOverflow: "ellipsis",
    maxWidth: "300px",
    cursor: "pointer",
  },
  null: { color: "var(--havn-text-dim)", fontSize: "11px" },
  dataRow: {},
  resizeHandle: {
    position: "absolute",
    right: 0,
    top: 0,
    bottom: 0,
    width: 5,
    cursor: "col-resize",
    zIndex: 5,
  },
  toolbar: {
    display: "flex",
    alignItems: "center",
    gap: "4px",
    padding: "4px 8px",
    borderBottom: "1px solid var(--havn-border)",
    fontSize: "11px",
    fontFamily: "var(--havn-font)",
    background: "var(--havn-bg)",
  },
  toolbarBtn: {
    background: "none",
    border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius, 4px)",
    color: "var(--havn-text-secondary)",
    padding: "2px 8px",
    cursor: "pointer",
    fontSize: "11px",
    fontFamily: "var(--havn-font)",
  },
  filterInput: {
    width: "100%",
    boxSizing: "border-box",
    padding: "2px 4px",
    fontSize: "11px",
    fontFamily: "var(--havn-font-mono)",
    background: "var(--havn-bg)",
    border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius, 4px)",
    color: "var(--havn-text)",
    outline: "none",
  },
  // Over the end of the header row where nothing else gives the button a place.
  toolsOver: { position: "absolute", right: 2, top: 2, zIndex: 6 },
  toolsBtn: { background: "var(--havn-bg)", border: "none", borderRadius: "var(--havn-radius, 4px)", color: "var(--havn-text-secondary)", padding: "2px 6px", cursor: "pointer", fontSize: 13 },
  menuRow: { display: "block", width: "100%", background: "none", border: "none", padding: "5px 12px", cursor: "pointer", fontSize: 12, fontFamily: "var(--havn-font)", color: "var(--havn-text)", textAlign: "left", whiteSpace: "nowrap" },
  menuTitle: { padding: "6px 12px 2px", borderTop: "1px solid var(--havn-border)", marginTop: 4, fontSize: 11, color: "var(--havn-text-secondary)" },
  columnMenu: {
    position: "absolute",
    right: 0,
    top: "100%",
    background: "var(--havn-bg)",
    border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius, 4px)",
    padding: "4px 0",
    zIndex: 100,
    minWidth: 160,
    maxHeight: 300,
    overflowY: "auto",
    boxShadow: "0 4px 12px rgba(0,0,0,0.2)",
  },
  columnMenuItem: {
    display: "flex",
    alignItems: "center",
    padding: "4px 12px",
    cursor: "pointer",
    fontSize: "11px",
    color: "var(--havn-text)",
    whiteSpace: "nowrap",
  },
  contextMenu: {
    position: "fixed",
    background: "var(--havn-bg)",
    border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius, 4px)",
    padding: "4px 0",
    zIndex: 200,
    minWidth: 120,
    boxShadow: "0 4px 12px rgba(0,0,0,0.3)",
  },
  contextMenuItem: {
    display: "block",
    width: "100%",
    background: "none",
    border: "none",
    textAlign: "left",
    font: "inherit",
    padding: "6px 14px",
    cursor: "pointer",
    fontSize: "12px",
    color: "var(--havn-text)",
    whiteSpace: "nowrap",
  },
  groupToggle: {
    background: "none",
    border: "none",
    padding: 0,
    font: "inherit",
    color: "inherit",
    cursor: "pointer",
    textAlign: "left",
  },
};

if (typeof document !== "undefined" && !document.getElementById("havn-sortable-table-styles")) {
  const sheet = document.createElement("style");
  sheet.id = "havn-sortable-table-styles";
  sheet.textContent = `
    .havn-st-ctx-item:hover { background: rgba(99,102,241,0.1); }
    .havn-table-tools { opacity: 0; transition: opacity 0.12s; }
    :is(.havn-has-table-tools, .havn-report-table):is(:hover, :focus-within) .havn-table-tools { opacity: 1; }
    @media (hover: none) { .havn-table-tools { opacity: 1; } }
    @media print { .havn-table-tools { display: none; } }
    table.havn-sortable-table tr:hover td { background-color: rgba(99,102,241,0.06); }
  `;
  document.head.appendChild(sheet);
}
