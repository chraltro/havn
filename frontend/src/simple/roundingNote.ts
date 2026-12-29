import { addsUp, rounded } from "../charts/rounding";
import { isNumeric } from "./format";
import { totalOf } from "./rowsOf";
import type { Column } from "./types";

/** Columns of one kind that can be held against each other: a table for people has no more than these. */
const MOST = 8;

const numbersOf = (rows: any[][], at: number) => rows.map((r) => (r[at] === null || r[at] === undefined || r[at] === "" || !Number.isFinite(Number(r[at])) ? null : Number(r[at])));

/** Whether column `d` is `a` less `b` on every row that has all three. */
function isGap(a: (number | null)[], b: (number | null)[], d: (number | null)[]): boolean {
  let any = false;
  for (let i = 0; i < d.length; i++) {
    if (a[i] === null || b[i] === null || d[i] === null) continue;
    if (Math.abs(a[i]! - b[i]! - d[i]!) > 0.006) return false;
    any ||= !!a[i] && !!b[i];
  }
  return any;
}

/**
 * Whether a table as it is written adds up to something else than it says: its rows to the sum under them, or a column
 * that is the difference of two others. `digits` are the decimals each column is written with.
 */
export function roundsApart(columns: Column[], rows: any[][], digits: (number | undefined)[], sums: boolean): boolean {
  if (rows.length === 0) return false;
  const at = columns.flatMap((c, j) => (isNumeric(c.type) && !c.hidden && digits[j] !== undefined ? [j] : []));
  if (sums && rows.length > 1 && at.some((j) => columns[j].adds && !addsUp(numbersOf(rows, j), totalOf(rows, j), digits[j]!))) return true;
  const some = at.slice(0, MOST).map((j) => ({ j, held: numbersOf(rows, j), percent: !!columns[j].percent }));
  for (const d of some)
    for (const a of some)
      for (const b of some) {
        if (a === b || d === a || d === b || a.percent !== b.percent || !isGap(a.held, b.held, d.held)) continue;
        const lines = [...rows.keys(), ...(sums && [a, b, d].every((x) => columns[x.j].adds) ? [-1] : [])];
        const read = (x: typeof a, i: number) => (i < 0 ? totalOf(rows, x.j) : x.held[i]);
        if (lines.some((i) => {
          const [x, y, z] = [read(a, i), read(b, i), read(d, i)];
          return x !== null && y !== null && z !== null && rounded(rounded(x, digits[a.j]) - rounded(y, digits[b.j]), 2) !== rounded(z, digits[d.j]);
        }))
          return true;
      }
  return false;
}
