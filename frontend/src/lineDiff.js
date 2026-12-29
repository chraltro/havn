/** Git's lines for one file, as rows to draw: { kind: "hunk" | "same" | "add" | "del", text, old, now }. */
export function diffRows(patch) {
  const rows = [];
  let old = 0, now = 0;
  const lines = (patch || "").split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  for (const line of lines) {
    const at = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)/.exec(line);
    if (at) {
      old = Number(at[1]); now = Number(at[2]);
      rows.push({ kind: "hunk", text: at[3].trim(), old, now });
    } else if (line.startsWith("+")) rows.push({ kind: "add", text: line.slice(1), old: null, now: now++ });
    else if (line.startsWith("-")) rows.push({ kind: "del", text: line.slice(1), old: old++, now: null });
    else if (line.startsWith("\\")) { if (rows.length) rows[rows.length - 1].noEnd = true; }
    else rows.push({ kind: "same", text: line.slice(1), old: old++, now: now++ });
  }
  return rows;
}

/** The rows two and two, what was taken out beside what came in its place: { left, right } or { hunk }. */
export function sideBySide(rows) {
  const out = [];
  for (let i = 0; i < rows.length;) {
    const row = rows[i];
    if (row.kind === "hunk") { out.push({ hunk: row }); i++; continue; }
    if (row.kind === "same") { out.push({ left: row, right: row }); i++; continue; }
    const gone = [], came = [];
    while (rows[i]?.kind === "del") gone.push(rows[i++]);
    while (rows[i]?.kind === "add") came.push(rows[i++]);
    for (let j = 0; j < Math.max(gone.length, came.length); j++) out.push({ left: gone[j] || null, right: came[j] || null });
  }
  return out;
}

/** Where two versions of a line differ: [length of the same start, length of the same end]. Null when little is alike. */
export function changedPart(a, b) {
  const most = Math.min(a.length, b.length);
  let start = 0, end = 0;
  while (start < most && a[start] === b[start]) start++;
  while (end < most - start && a[a.length - 1 - end] === b[b.length - 1 - end]) end++;
  return a !== b && start + end >= Math.max(a.length, b.length) * 0.3 ? [start, end] : null;
}
