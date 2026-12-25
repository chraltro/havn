import { TYPE_NUMBER, TYPE_DATE, TYPE_BOOL } from "./columnTypes";

/* ───────────────────────── type helpers ───────────────────────── */

export function compareValues(a, b) {
  if (a === null && b === null) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  const numA = Number(a);
  const numB = Number(b);
  if (!isNaN(numA) && !isNaN(numB)) return numA - numB;
  return String(a).localeCompare(String(b));
}

/* ───────────────── formatting helpers ───────────────── */

export const numFmt = new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 });
const dateFmt = new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
const dateFmtShort = new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric" });

export function formatCell(value, colType) {
  if (value === null || value === undefined) return null;
  if (colType === TYPE_NUMBER) {
    const n = Number(value);
    if (!isNaN(n)) return numFmt.format(n);
  }
  if (colType === TYPE_DATE) {
    const d = new Date(value);
    if (!isNaN(d.getTime())) {
      const s = String(value);
      return s.includes("T") || s.includes(" ") ? dateFmt.format(d) : dateFmtShort.format(d);
    }
  }
  if (colType === TYPE_BOOL) {
    const s = String(value).toLowerCase();
    return s === "true" || s === "1" ? "true" : "false";
  }
  return String(value);
}

/* ───────────────── CSV export helper ───────────────── */

export function downloadCSV(columns, rows) {
  const esc = (v) => {
    const s = v === null || v === undefined ? "" : String(v);
    return s.includes(",") || s.includes('"') || s.includes("\n") ? '"' + s.replace(/"/g, '""') + '"' : s;
  };
  const lines = [columns.map(esc).join(",")];
  for (const row of rows) lines.push(row.map(esc).join(","));
  const blob = new Blob([lines.join("\n")], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "export.csv";
  a.click();
  URL.revokeObjectURL(url);
}
