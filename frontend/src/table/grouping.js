import { TYPE_NUMBER } from "./columnTypes";

/* ───────────────── grouping helpers ───────────────── */

/** `given` is what each row gives to the sum of a column, where that is not what stands in it (table/differences.ts). */
export function buildGroupTree(rows, groupColIndices, allColTypes, given = {}) {
  if (!groupColIndices.length) return null;
  const root = { key: "__root__", label: "", depth: -1, children: [], rows: [], expanded: true };

  for (let ri = 0; ri < rows.length; ri++) {
    const row = rows[ri];
    let node = root;
    for (let gi = 0; gi < groupColIndices.length; gi++) {
      const ci = groupColIndices[gi];
      const val = row[ci] === null ? "(null)" : String(row[ci]);
      let child = node.children.find((c) => c.key === val);
      if (!child) {
        child = { key: val, label: val, depth: gi, children: [], rows: [], expanded: true, colIndex: ci };
        node.children.push(child);
      }
      node = child;
    }
    node.rows.push(ri);
  }

  /* Compute subtotals for numeric columns */
  function computeSubtotals(node, rows, colCount) {
    const subs = new Array(colCount).fill(null);
    const allRowIndices = collectRowIndices(node);
    for (let ci = 0; ci < colCount; ci++) {
      if (allColTypes[ci] !== TYPE_NUMBER) continue;
      let sum = 0;
      let count = 0;
      for (const ri of allRowIndices) {
        const v = Number(given[ci] ? given[ci][ri] : rows[ri][ci]);
        if (!isNaN(v)) { sum += v; count++; }
      }
      if (count > 0) subs[ci] = sum;
    }
    node.subtotals = subs;
    node.rowCount = allRowIndices.length;
    for (const ch of node.children) computeSubtotals(ch, rows, colCount);
  }

  function collectRowIndices(node) {
    let indices = [...node.rows];
    for (const ch of node.children) indices = indices.concat(collectRowIndices(ch));
    return indices;
  }

  computeSubtotals(root, rows, rows[0]?.length || 0);
  return root;
}
