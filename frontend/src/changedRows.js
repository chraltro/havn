import { $tag } from "./words";

const count = (n) => Number(n).toLocaleString($tag());

/** "salary_cost (1,174), name (3)": the columns that changed, and in how many rows. */
export function sayChanged(columns, most = 4) {
  const named = (columns || []).slice(0, most).map((c) => `${c.column} (${count(c.rows)})`);
  if ((columns || []).length > most) named.push(`${columns.length - most} more`);
  return named.join(", ");
}

/** Why a changed row stands as one removed and one added. */
export const keyProblem = (r) =>
  r.key_problem && (r.added || r.removed) ? `${r.key_problem}, so a changed row counts as one removed and one added.` : null;

/** Changed rows to show: what a column held before stands beside what it holds now. */
export function beforeAndAfter(rows, before) {
  return (rows || []).map((row, i) => {
    const was = before?.[i] || {};
    return Object.fromEntries(Object.keys(row).flatMap((c) => (c in was ? [[`${c} (before)`, was[c]], [c, row[c]]] : [[c, row[c]]])));
  });
}
